"""Native-async Policy-2 binary discovery pipeline (NO Policy-1 fallback)."""

from __future__ import annotations

import asyncio
import dataclasses
import json
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from server.core.clock import SYSTEM_CLOCK, Clock, remaining_seconds
from server.core.grid import Grid, parse_grid
from server.core.llm_client import (
    AttemptFailure,
    LLMTransport,
    LLMValidationError,
    call_structured,
)
from server.core.solver import SolverError, SolveResult, solve_min_steps
from server.domain.proposals import (
    BinaryError,
    BinaryPromise,
    ProposalSearchExhausted,
    binary_signature,
    check_promises,
    connected_outer_shell,
    fallback_branch_templates,
    normalize_requirement_record,
    parse_binary_branch,
    parse_binary_step,
    parse_revision_plan,
    preflight_requirements,
    render_protected_refusal,
    search_revision_plan,
    validate_requirement_record,
)
from server.domain.proposals.binary_discovery import (
    DEFAULT_BINARY_QUESTION_LIMIT,
    _corridor_span,
    _focus_cells,
)
from server.domain.proposals.difficulty import HARDER_MIN_STEP_DELTA
from server.i18n.messages import get_message, normalize_language
from server.llm._schemas_proposals import (
    LongerSolutionPromisePayload,
    ReduceObstaclesPromisePayload,
    ReshapeWaterPromisePayload,
    ShorterSolutionPromisePayload,
    WidenCorridorPromisePayload,
    select_binary_discovery_schema,
)
from server.llm._schemas_tasks import StrictSchema
from server.llm.grounding import (
    build_stage_facts,
    find_applied_edit_claims,
    find_internal_player_terms,
    sanitize_visible_text,
    validate_visible_language,
    verify_grounding,
)
from server.llm.prompts.binary import build_binary_discovery_messages

from .proposal import derive_difficulty_goals, format_preflight_issues, merge_revision_strategies

logger = logging.getLogger(__name__)

# Deterministic feasibility menu: verified once per request. Since L11 it is computed before
# the first model call (when asking is allowed and time allows) and offered in the prompt;
# it is reused for the repair hint (L7) and for salvage.
_MENU_BUDGET_SECONDS = 6.0
# Skip the up-front menu when less than this much request time is left.
_MENU_UPFRONT_MIN_REMAINING_SECONDS = 45.0
_MENU_TEMPLATE_SECONDS = 1.5
_MENU_MAX_OPTIONS = 4
# Easier/neutral templates and the harder (longer_solution) ones are capped separately so a
# Stage with many opening directions still offers the two route-blocking ones.
_MENU_MAX_OPTIONS_BY_SLOT = {"other": _MENU_MAX_OPTIONS, "harder": 2}

# Failure codes after which the last attempt may be completed from the verified menu.
_SALVAGEABLE_CODES = frozenset({"BINARY_PREFLIGHT_NOT_FOUND", "BINARY_BRANCH_INVALID"})


def _screen_ask_branches(
    parsed: StrictSchema,
    branches: Sequence[Mapping[str, Any]],
    prior_sigs: set[str],
) -> tuple[list[str], list[tuple[int, dict[str, Any]]]]:
    """Judge each `ask` branch on its own (L8/L9).

    Returns every rejection as a repair-hint sentence plus the surviving branches with their
    original 1-based positions. Schema rejections come from the payload's per-branch screening;
    duplicates and already selected directions are rejected here, keeping the first branch.
    """
    rejected = tuple(getattr(parsed, "rejected_branches", ()))
    positions = tuple(getattr(parsed, "branch_positions", ())) or tuple(
        range(1, len(branches) + 1)
    )
    rejections = [
        f"Branch {position} failed schema validation ({error}); fix this branch or rebuild it "
        "from a verifiedFeasibleOptions entry."
        for position, error in rejected
    ]
    total = len(rejected) + len(branches)
    if total != 2:
        rejections.append(f"action='ask' requires exactly 2 branches, got {total}.")
    kept: list[tuple[int, dict[str, Any]]] = []
    for position, raw_branch in zip(positions, branches, strict=True):
        try:
            branch = parse_binary_branch(raw_branch, position)
        except BinaryError as exc:
            rejections.append(f"Branch {position} is invalid: {exc.detail or exc.code}.")
            continue
        signature = binary_signature(branch["promise"])
        if signature in prior_sigs:
            rejections.append(
                f"Branch {position} ({branch['label']!r}) repeats an already selected promise "
                f"{branch['promise']}; propose a new materially distinct direction."
            )
            continue
        duplicate_of = next(
            (
                kept_position
                for kept_position, kept_branch in kept
                if kept_branch["label"] == branch["label"]
                or binary_signature(kept_branch["promise"]) == signature
            ),
            None,
        )
        if duplicate_of is not None:
            rejections.append(
                f"Branch {position} ({branch['label']!r}) duplicates branch {duplicate_of}; "
                "the two branches need different labels AND materially different promises."
            )
            continue
        kept.append((position, branch))
    return rejections, kept


def _check_branch_promise_precondition(
    rows: Sequence[str],
    outer_shell: set[tuple[int, int]],
    *,
    branch_index: int,
    promise: Mapping[str, Any],
    strategy: Mapping[str, Any] | None = None,
) -> None:
    """Fast base-map precondition check before spending beam-search budget on doomed branches."""
    kind = str(promise.get("kind") or "")
    component = str(promise.get("component") or "")
    if kind == "widen_corridor":
        corridor = promise.get("corridor")
        if isinstance(corridor, Mapping):
            row = int(corridor["row"])
            col = int(corridor["column"])
            axis = str(corridor["axis"])
            orth_axis = "vertical" if axis == "horizontal" else "horizontal"
            before = _corridor_span(rows, row, col, axis)
            if before == 0:
                tile = rows[row - 1][col - 1]
                raise LLMValidationError(
                    "BINARY_PREFLIGHT_NOT_FOUND",
                    (
                        f"Branch {branch_index} widen_corridor cell ({row},{col}) is not "
                        f"walkable (tile={tile!r}); choose a walkable floor cell inside a "
                        "narrow corridor, or switch promise.kind to 'reduce_obstacles' or "
                        "'shorter_solution'."
                    ),
                )
            along = _corridor_span(rows, row, col, orth_axis)
            if along < 3 or before >= along:
                raise LLMValidationError(
                    "BINARY_PREFLIGHT_NOT_FOUND",
                    (
                        f"Branch {branch_index} widen_corridor at ({row},{col}) axis='{axis}' "
                        f"fails corridor geometry on the current Stage (width={before}, "
                        f"orthogonal length={along}; requires width < length and length >= 3). "
                        "Note: corridor.axis is the narrow cross-section axis to widen "
                        "(perpendicular to travel direction: use axis='vertical' for a horizontal "
                        "corridor and axis='horizontal' for a vertical corridor). Pick the "
                        "narrower axis/cell, or switch promise.kind to 'reduce_obstacles' or "
                        "'shorter_solution'."
                    ),
                )
    elif kind in {"reduce_obstacles", "reshape_water"}:
        prom_focus = promise.get("focus") if isinstance(promise.get("focus"), Mapping) else None
        strat_focus = (
            strategy.get("focus")
            if isinstance(strategy, Mapping) and isinstance(strategy.get("focus"), Mapping)
            else None
        )
        height = len(rows)
        inter_cells = [
            (y, x, tile)
            for y, x, tile in _focus_cells(rows, prom_focus)
            if 0 < y < height - 1
            and 0 < x < len(rows[y]) - 1
            and (
                strat_focus is None
                or max(
                    abs(y + 1 - int(strat_focus["row"])),
                    abs(x + 1 - int(strat_focus["column"])),
                )
                <= int(strat_focus["radius"])
            )
        ]
        if kind == "reshape_water":
            water_count = sum(1 for _, _, tile in inter_cells if tile == "@")
            dest_count = sum(
                1
                for y, x, tile in inter_cells
                if tile == "." or (tile == "#" and (x, y) not in outer_shell)
            )
            if water_count == 0 or dest_count == 0:
                raise LLMValidationError(
                    "BINARY_PREFLIGHT_NOT_FOUND",
                    (
                        f"Branch {branch_index} reshape_water/water requires both '@' "
                        f"(got {water_count}) and destination '.' or editable '#' "
                        f"(got {dest_count}) inside strategy.focus={strat_focus} & "
                        f"promise.focus={prom_focus}; widen/align focus, set focus=null, "
                        "or switch to 'reduce_obstacles'."
                    ),
                )
            return

        if component == "water":
            editable_count = sum(1 for _, _, tile in inter_cells if tile == "@")
        elif component == "internal_walls":
            editable_count = sum(
                1 for y, x, tile in inter_cells if tile == "#" and (x, y) not in outer_shell
            )
        else:
            editable_count = sum(
                1
                for y, x, tile in inter_cells
                if tile == "@" or (tile == "#" and (x, y) not in outer_shell)
            )
        if editable_count == 0:
            raise LLMValidationError(
                "BINARY_PREFLIGHT_NOT_FOUND",
                (
                    f"Branch {branch_index} reduce_obstacles/{component} contains 0 matching "
                    f"editable tiles inside strategy.focus={strat_focus} & "
                    f"promise.focus={prom_focus} on the current Stage; align/widen focus, "
                    "set focus=null, or pick another component."
                ),
            )


def _search_failure_detail(exc: Exception, promise: Mapping[str, Any]) -> str:
    detail = str(exc)
    if not isinstance(exc, ProposalSearchExhausted):
        return detail
    reasons = (exc.diagnostics or {}).get("failureReasons")
    if not reasons:
        return detail
    detail = f"{detail} failureReasons={reasons}"
    if "BINARY_PROMISE_NOT_REALIZED" not in str(reasons):
        return detail
    kind = str(promise.get("kind") or "")
    if kind == "reduce_obstacles":
        alt_hint = "switching to 'shorter_solution' or 'reshape_water'"
    elif kind == "shorter_solution":
        alt_hint = "switching to 'reduce_obstacles' or 'reshape_water'"
    elif kind == "longer_solution":
        alt_hint = "switching component (internal_walls <-> water) or using a verified entry"
    else:
        alt_hint = "switching to 'reduce_obstacles' or 'shorter_solution'"
    return (
        f"{detail} Try broadening/aligning strategy.focus and promise.focus (or focus=null), "
        f"increasing editBudget, {alt_hint}, or returning action='blocked' if the request is "
        "contradictory/impossible."
    )


_PROMISE_PAYLOAD_BY_KIND: dict[str, type[StrictSchema]] = {
    "reduce_obstacles": ReduceObstaclesPromisePayload,
    "widen_corridor": WidenCorridorPromisePayload,
    "reshape_water": ReshapeWaterPromisePayload,
    "shorter_solution": ShorterSolutionPromisePayload,
    "longer_solution": LongerSolutionPromisePayload,
}


def _prompt_promise(promise: Mapping[str, Any]) -> dict[str, Any]:
    """Promise in the exact shape the response schema accepts for its kind.

    The domain `BinaryPromise` dump carries every optional key (e.g. corridor=None on
    reduce_obstacles), which the strict per-kind payload rejects; a model copying a menu
    entry verbatim must get a valid branch.
    """
    payload_cls = _PROMISE_PAYLOAD_BY_KIND[str(promise.get("kind"))]
    shaped = {key: value for key, value in promise.items() if key in payload_cls.model_fields}
    return payload_cls.model_validate(shaped).model_dump(by_alias=True)


def _measured_effect(candidate_solve: SolveResult, base: SolveResult) -> dict[str, Any]:
    """Verified route change of one menu option (before -> after on this Stage)."""
    return {
        "solutionSteps": {
            "before": base.solution_steps,
            "after": candidate_solve.solution_steps,
        },
        "solutionPushes": {
            "before": base.solution_pushes,
            "after": candidate_solve.solution_pushes,
        },
        "shortensSolution": candidate_solve.solution_steps < base.solution_steps,
        "lengthensSolution": (
            candidate_solve.solution_steps - base.solution_steps >= HARDER_MIN_STEP_DELTA
        ),
    }


def _menu_options(
    menu: Sequence[Mapping[str, Any]], base: SolveResult | None = None
) -> list[dict[str, Any]]:
    """Prompt entries for verified options; with `base`, each carries its measured effect."""
    options: list[dict[str, Any]] = []
    for item in menu:
        option: dict[str, Any] = {
            "strategy": dict(item["branch"]["strategy"]),
            "promise": _prompt_promise(item["branch"]["promise"]),
        }
        if base is not None:
            option["measuredEffect"] = _measured_effect(item["candidate"].solve_result, base)
        options.append(option)
    return options


_DIFFICULTY_PROPERTIES = frozenset({"solutionSteps", "solutionPushes", "minimumPushes"})
DIFFICULTY_GOAL_QUESTION_LIMIT = 1
# Kept for callers/tests written when only the easier direction existed.
EASIER_GOAL_QUESTION_LIMIT = DIFFICULTY_GOAL_QUESTION_LIMIT

DifficultyGoals = frozenset[tuple[str, str]]


def _difficulty_goals(record: Mapping[str, Any] | None) -> DifficultyGoals:
    """(property, relation) step/push goals of the verified initial requirements.

    `decrease` is the easier/shorter wish, `increase` the harder/longer one.
    """
    if not isinstance(record, Mapping):
        return frozenset()
    return frozenset(
        (str(item["property"]), str(item["relation"]))
        for item in record.get("requirements") or ()
        if isinstance(item, Mapping)
        and item.get("property") in _DIFFICULTY_PROPERTIES
        and item.get("relation") in {"increase", "decrease"}
        and item.get("strength") != "invariant"
    )


def _question_limit(verified_initial_requirements: Mapping[str, Any] | None) -> int:
    """Topic question cap: one answer suffices once the verified goal is easier or harder.

    The first ask of such a topic only offers branches verified to move the solution length
    the requested way, so after one answer such a direction exists and the next step plans it.
    """
    if _difficulty_goals(verified_initial_requirements):
        return DIFFICULTY_GOAL_QUESTION_LIMIT
    return DEFAULT_BINARY_QUESTION_LIMIT


def _meets_difficulty_goals(
    candidate: SolveResult, base: SolveResult, goals: DifficultyGoals
) -> bool:
    """True when no step/push goal exists or the candidate moves one of them the right way."""
    if not goals:
        return True
    for prop, relation in goals:
        if prop == "solutionSteps":
            before, after = base.solution_steps, candidate.solution_steps
            min_increase = HARDER_MIN_STEP_DELTA
        else:
            before, after = base.solution_pushes, candidate.solution_pushes
            min_increase = 1
        if (relation == "decrease" and after < before) or (
            relation == "increase" and after - before >= min_increase
        ):
            return True
    return False


def _goal_menu(
    menu: Sequence[Mapping[str, Any]], base: SolveResult, goals: DifficultyGoals
) -> list[Mapping[str, Any]]:
    return [
        option
        for option in menu
        if _meets_difficulty_goals(option["candidate"].solve_result, base, goals)
    ]


def _goal_miss_reason(goals: DifficultyGoals) -> str:
    if any(relation == "increase" for _, relation in goals):
        return (
            f"does not lengthen the solution by at least {HARDER_MIN_STEP_DELTA} moves; the "
            "designer asked for a harder/longer level, so offer directions that block the "
            "current route (longer_solution)"
        )
    return (
        "does not shorten the solution; the designer asked for an easier/shorter level, so "
        "offer directions that open the solution route"
    )


def _menu_hint(menu: Sequence[Mapping[str, Any]], base: SolveResult | None = None) -> str:
    """Repair hint listing branches verified feasible on this Stage (L7)."""
    if not menu:
        return (
            "No deterministic branch was verified feasible on this Stage; return "
            "action='blocked' if no safe editable change exists."
        )
    options = _menu_options(menu, base)
    return (
        "verifiedFeasibleOptions (each realized by deterministic search on this Stage; build "
        "BOTH branches from two different entries, copying strategy and promise exactly, and "
        "write your own labels and question): "
        + json.dumps(options, ensure_ascii=False, separators=(",", ":"))
    )


def _normalize_binary_payload_dict(raw: Mapping[str, Any]) -> dict[str, Any]:
    """Fill context-omitted fields and defaults so downstream domain structures stay consistent."""
    normalized: dict[str, Any] = dict(raw)
    normalized.setdefault("question", "")
    normalized.setdefault("note", "")
    normalized.setdefault("branches", [])
    normalized.setdefault("planStrategies", [])
    normalized.setdefault("protectedEntities", [])
    normalized.setdefault("initialRequirements", None)

    norm_branches: list[dict[str, Any]] = []
    for branch in normalized["branches"]:
        b = dict(branch)
        if isinstance(b.get("strategy"), Mapping):
            strat = dict(b["strategy"])
            strat.setdefault("metricGoals", [])
            b["strategy"] = strat
        if isinstance(b.get("promise"), Mapping):
            prom = dict(b["promise"])
            prom.setdefault("focus", None)
            prom.setdefault("corridor", None)
            b["promise"] = prom
        norm_branches.append(b)
    normalized["branches"] = norm_branches

    norm_plan_strategies: list[Any] = []
    for strat in normalized["planStrategies"]:
        if isinstance(strat, Mapping):
            s = dict(strat)
            s.setdefault("metricGoals", [])
            norm_plan_strategies.append(s)
        else:
            norm_plan_strategies.append(strat)
    normalized["planStrategies"] = norm_plan_strategies
    return normalized


@dataclass(frozen=True, slots=True)
class BranchPreflightCandidate:
    """Verified solvable candidate backing one Policy-2 A/B choice."""

    branch_index: int
    label: str
    rows: tuple[str, ...]
    solve_result: SolveResult
    promise_outcomes: tuple[dict[str, Any], ...]
    strategy: dict[str, Any]


@dataclass(frozen=True, slots=True)
class BinaryDiscoveryResult:
    """Validated Policy-2 binary discovery step and verified branch preflight caches."""

    step: dict[str, Any]
    initial_requirements: dict[str, Any] | None
    branch_candidates: tuple[BranchPreflightCandidate, ...]
    refusal_message: str | None = None
    attempts_used: int = 0
    request_id: str = ""
    latency_ms: int = 0
    usage: dict[str, int | None] = field(default_factory=dict)
    # 1-based branch indices filled from the verified deterministic menu (L7 salvage).
    deterministic_branch_indices: tuple[int, ...] = ()
    # Failed model attempts of this step, including the last one when salvaged (L13).
    attempt_failures: tuple[AttemptFailure, ...] = ()
    # The last attempt failed and no verified template could complete two branches: the
    # caller replies with the readable proposal_search_exhausted outcome (L9).
    directions_exhausted: bool = False
    # Only one verified direction survived: the step was turned into a plan with it instead
    # of replying that no two directions exist.
    single_direction_plan: bool = False


class BinaryDiscoveryPipeline:
    """Native-async Policy-2 binary choice generation and deterministic preflight."""

    def __init__(
        self,
        transport: LLMTransport,
        *,
        model: str,
        clock: Clock | None = None,
        extra_body: Mapping[str, Any] | None = None,
    ) -> None:
        self.transport = transport
        self.model = model
        self.clock = clock if clock is not None else SYSTEM_CLOCK
        self.extra_body = dict(extra_body) if extra_body is not None else None

    async def run_step(
        self,
        *,
        grid_or_rows: Grid | Sequence[str],
        initial_request: str,
        initial_designer_turns: Sequence[Mapping[str, Any]],
        question_count: int = 0,
        selected_choices: Sequence[Mapping[str, Any]] = (),
        verified_initial_requirements: Mapping[str, Any] | None = None,
        design_context: Mapping[str, Any] | None = None,
        entity_bindings: Mapping[str, Any] | None = None,
        language: str = "en",
        deadline: float | None = None,
        preflight_budget_seconds: float = 20.0,
        request_id: str = "",
        max_attempts: int = 2,
    ) -> BinaryDiscoveryResult:
        """Execute Policy-2 single-slot binary discovery with bounded deterministic preflight."""
        locale = normalize_language(language)
        grid = parse_grid(grid_or_rows)
        outer_shell = connected_outer_shell(grid.rows)
        snapshot = build_stage_facts(grid, entity_bindings).to_prompt_dict()
        question_limit = _question_limit(verified_initial_requirements)
        can_ask = question_count < question_limit
        messages = build_binary_discovery_messages(
            stage_snapshot=snapshot,
            initial_request=initial_request,
            initial_designer_turns=initial_designer_turns,
            question_count=question_count,
            selected_choices=selected_choices,
            verified_initial_requirements=verified_initial_requirements,
            design_context=design_context,
            language=locale,
            question_limit=question_limit,
        )
        prior_promises = [choice["promise"] for choice in selected_choices if "promise" in choice]
        prior_sigs = {binary_signature(p) for p in prior_promises}
        prior_strategies = [
            choice["strategy"]
            for choice in selected_choices
            if isinstance(choice.get("strategy"), Mapping)
        ]
        baseline_solve: SolveResult | None = None
        state_holder: dict[str, Any] = {}
        preflight_remaining = min(20.0, max(1.0, float(preflight_budget_seconds)))

        async def _get_baseline() -> SolveResult:
            nonlocal baseline_solve
            if baseline_solve is None:
                budget = (
                    min(2.5, remaining_seconds(deadline, clock=self.clock))
                    if deadline is not None
                    else 2.5
                )
                baseline_solve = await asyncio.to_thread(
                    solve_min_steps, grid, deadline_seconds=budget, clock=self.clock
                )
            return baseline_solve

        response_model = select_binary_discovery_schema(
            needs_initial_requirements=verified_initial_requirements is None,
            can_ask=can_ask,
        )

        def _effective_strategy(strategy: Mapping[str, Any]) -> Mapping[str, Any]:
            return (
                merge_revision_strategies([*prior_strategies, strategy])
                if prior_strategies
                else strategy
            )

        async def _preflight_branch(
            idx: int,
            branch: Mapping[str, Any],
            base_solve: SolveResult,
            branch_deadline: float,
        ) -> BranchPreflightCandidate:
            """Deterministically realize one branch (strategy + cumulative promises)."""
            cumulative_promises = [*prior_promises, branch["promise"]]
            # Binary strategies omit metricGoals (always empty in Policy 2, see
            # _validate_binary_strategy_dict); the revision-plan parser requires the key. A
            # longer_solution promise searches with a "more steps" goal so added tiles are
            # tried on the current solution route first (off-route tiles rarely lengthen it).
            lengthen = any(
                promise.get("kind") == "longer_solution" for promise in cumulative_promises
            )
            plan = parse_revision_plan(
                {
                    "strategies": [
                        {
                            **_effective_strategy(branch["strategy"]),
                            "metricGoals": (
                                [
                                    {
                                        "metric": "solutionSteps",
                                        "direction": "increase",
                                        "minimumDelta": HARDER_MIN_STEP_DELTA,
                                    }
                                ]
                                if lengthen
                                else []
                            ),
                        }
                    ]
                }
            )
            outcomes_holder: dict[str, list[dict[str, Any]]] = {}

            def _branch_validator(rows: list[str]) -> SolveResult:
                rem = remaining_seconds(branch_deadline, clock=self.clock)
                solved = solve_min_steps(rows, deadline_seconds=min(2.0, rem), clock=self.clock)
                outcomes_holder["outcomes"] = check_promises(
                    grid.rows, rows, cumulative_promises, base_solve, solved
                )
                return solved

            try:
                res = await asyncio.to_thread(
                    search_revision_plan,
                    grid.rows,
                    plan,
                    _branch_validator,
                    baseline_metrics=base_solve.as_dict(),
                    deadline=branch_deadline,
                    maximum_valid_candidates=1,
                    monotonic_fn=self.clock.monotonic,
                )
            except (ProposalSearchExhausted, BinaryError, TimeoutError, ValueError) as exc:
                raise LLMValidationError(
                    "BINARY_PREFLIGHT_NOT_FOUND",
                    (
                        f"Branch {idx} (promise={branch['promise']['kind']}/"
                        f"{branch['promise']['component']}) failed deterministic preflight: "
                        f"{_search_failure_detail(exc, branch['promise'])}"
                    ),
                ) from exc
            return BranchPreflightCandidate(
                branch_index=idx,
                label=sanitize_visible_text(branch["label"], locale),
                rows=res.rows,
                solve_result=res.validation,
                promise_outcomes=tuple(outcomes_holder.get("outcomes", ())),
                strategy=dict(branch["strategy"]),
            )

        async def _feasible_menu(base_solve: SolveResult) -> list[dict[str, Any]]:
            """Verified fallback branches for this Stage, computed once per request."""
            if "menu" in state_holder:
                return state_holder["menu"]
            menu: list[dict[str, Any]] = []
            menu_deadline = self.clock.monotonic() + _MENU_BUDGET_SECONDS
            if deadline is not None:
                menu_deadline = min(menu_deadline, deadline)
            counts = {"harder": 0, "other": 0}
            for template in fallback_branch_templates(grid.rows, locale):
                if self.clock.monotonic() >= menu_deadline:
                    break
                slot = "harder" if template["promise"]["kind"] == "longer_solution" else "other"
                if counts[slot] >= _MENU_MAX_OPTIONS_BY_SLOT[slot]:
                    continue
                promise = BinaryPromise.model_validate(template["promise"]).model_dump()
                if binary_signature(promise) in prior_sigs:
                    continue
                branch = {**template, "promise": promise}
                try:
                    _check_branch_promise_precondition(
                        grid.rows,
                        outer_shell,
                        branch_index=0,
                        promise=promise,
                        strategy=_effective_strategy(template["strategy"]),
                    )
                    candidate = await _preflight_branch(
                        0,
                        branch,
                        base_solve,
                        min(menu_deadline, self.clock.monotonic() + _MENU_TEMPLATE_SECONDS),
                    )
                except LLMValidationError:
                    continue
                menu.append({"branch": branch, "candidate": candidate})
                counts[slot] += 1
            state_holder["menu"] = menu
            return menu

        async def _validate(parsed: StrictSchema) -> StrictSchema:
            nonlocal preflight_remaining
            state_holder.pop("partial", None)
            raw = _normalize_binary_payload_dict(parsed.model_dump(by_alias=True))
            is_ask = raw.get("action") == "ask"
            try:
                step = parse_binary_step(
                    raw,
                    question_count,
                    screened_branches=is_ask,
                    question_limit=question_limit,
                )
            except BinaryError as exc:
                raise LLMValidationError(
                    exc.code,
                    f"Binary step invalid ({exc.field}): {exc.detail or exc.code}",
                ) from exc

            if step["action"] == "protected_refusal":
                state_holder["step"] = step
                state_holder["initial_requirements"] = None
                state_holder["candidates"] = ()
                return parsed

            if step["action"] == "blocked":
                note_text = step["note"]
                issues = verify_grounding(note_text, grid, entity_bindings)
                if issues:
                    raise LLMValidationError(
                        "BINARY_TEXT_INVALID",
                        f"note failed grounding check: {issues[0].message}",
                    )
                lang_issues = validate_visible_language(note_text, locale)
                if lang_issues:
                    raise LLMValidationError(
                        "INTERNAL_TOKEN_LEAK",
                        f"note leaked internal token: {lang_issues[0]}",
                    )
                step["note"] = sanitize_visible_text(note_text, locale)
                if find_internal_player_terms(step["note"]):
                    # The blocked note is shown verbatim as the reply; analysis wording
                    # ("verified by deterministic search", "the designer") becomes the
                    # readable no-direction message instead.
                    step["note"] = get_message("binary.directions_exhausted", locale)
                state_holder["step"] = step
                state_holder["initial_requirements"] = (
                    dict(verified_initial_requirements)
                    if verified_initial_requirements is not None
                    else None
                )
                state_holder["candidates"] = ()
                return parsed

            rejections: list[str] = []
            branch_positions: tuple[int, ...] = ()
            if is_ask:
                rejections, kept = _screen_ask_branches(parsed, step["branches"], prior_sigs)
                step["branches"] = [branch for _, branch in kept]
                branch_positions = tuple(position for position, _ in kept)

            if verified_initial_requirements is None:
                if step["initialRequirements"] is None:
                    raise LLMValidationError(
                        "BINARY_INITIAL_REQUIREMENTS_REQUIRED",
                        "initialRequirements must be non-null until verified.",
                    )
                # The model classifies easier/harder; the step goal is derived in code and a
                # record contradicting the designer's words is retried (2026-12-04 incident:
                # "make it harder" was recorded as fewer steps).
                step["initialRequirements"] = derive_difficulty_goals(
                    step["initialRequirements"], list(initial_designer_turns)[:1], locale
                )
                try:
                    normalized_req, _ = normalize_requirement_record(
                        step["initialRequirements"],
                        list(initial_designer_turns)[:1],
                        snapshot,
                        design_context=design_context,
                    )
                    initial_req = validate_requirement_record(
                        normalized_req, list(initial_designer_turns)[:1], snapshot
                    )
                except ValueError as exc:
                    raise LLMValidationError(
                        "BINARY_INITIAL_REQUIREMENTS_INVALID", str(exc)
                    ) from exc
                preflight_issues = preflight_requirements(grid.rows, initial_req)
                if preflight_issues:
                    raise LLMValidationError(
                        "BINARY_INITIAL_REQUIREMENTS_INVALID",
                        (
                            "initialRequirements conflict with map permissions: "
                            f"{format_preflight_issues(preflight_issues)}"
                        ),
                    )
            else:
                if step["initialRequirements"] is not None:
                    raise LLMValidationError(
                        "BINARY_INITIAL_REQUIREMENTS_LOCKED",
                        "initialRequirements must be omitted/null once already verified.",
                    )
                initial_req = dict(verified_initial_requirements)

            # Player-facing wording only: never fail the step over it. The optional note is
            # dropped; a question that talks about "the designer/platform", or claims an edit
            # was already made ("已经移除了…") before anything is applied, becomes the neutral
            # fallback question.
            if find_internal_player_terms(step["note"]) or find_applied_edit_claims(step["note"]):
                step["note"] = ""
            if find_internal_player_terms(step["question"]) or find_applied_edit_claims(
                step["question"]
            ):
                step["question"] = get_message("binary.fallback.question", locale)
            labeled_texts: list[tuple[str, str]] = [
                ("question", step["question"]),
                ("note", step["note"]),
                *(
                    (f"branches[{idx}].label", b["label"])
                    for idx, b in enumerate(step["branches"])
                ),
            ]
            for field_name, label_text in labeled_texts:
                if not label_text:
                    continue
                issues = verify_grounding(label_text, grid, entity_bindings)
                if issues:
                    raise LLMValidationError(
                        "BINARY_TEXT_INVALID",
                        f"{field_name} failed grounding check: {issues[0].message}",
                    )
                lang_issues = validate_visible_language(label_text, locale)
                if lang_issues:
                    raise LLMValidationError(
                        "INTERNAL_TOKEN_LEAK",
                        f"{field_name} leaked internal token: {lang_issues[0]}",
                    )

            candidates: list[BranchPreflightCandidate] = []
            difficulty_goals = _difficulty_goals(initial_req)
            if step["action"] == "ask":
                failures: list[str] = []
                passing: list[tuple[int, Mapping[str, Any]]] = []
                for idx, branch in zip(branch_positions, step["branches"], strict=True):
                    try:
                        _check_branch_promise_precondition(
                            grid.rows,
                            outer_shell,
                            branch_index=idx,
                            promise=branch["promise"],
                            strategy=_effective_strategy(branch["strategy"]),
                        )
                    except LLMValidationError as exc:
                        failures.append(str(exc))
                        continue
                    passing.append((idx, branch))
                base_solve = await _get_baseline()
                if passing:
                    if preflight_remaining <= 0.0:
                        raise LLMValidationError(
                            "BINARY_PREFLIGHT_NOT_FOUND",
                            "Deterministic preflight budget exhausted across retries.",
                        )
                    pf_start = self.clock.monotonic()
                    preflight_deadline = pf_start + preflight_remaining
                    if deadline is not None:
                        preflight_deadline = min(preflight_deadline, deadline)
                    try:
                        per_branch = max(
                            0.5, (preflight_deadline - self.clock.monotonic()) / len(passing)
                        )
                        for idx, branch in passing:
                            branch_deadline = min(
                                preflight_deadline, self.clock.monotonic() + per_branch
                            )
                            try:
                                candidate = await _preflight_branch(
                                    idx, branch, base_solve, branch_deadline
                                )
                            except LLMValidationError as exc:
                                failures.append(str(exc))
                                continue
                            if not _meets_difficulty_goals(
                                candidate.solve_result, base_solve, difficulty_goals
                            ):
                                failures.append(
                                    f"Branch {idx} (promise={branch['promise']['kind']}/"
                                    f"{branch['promise']['component']}) "
                                    f"{_goal_miss_reason(difficulty_goals)} (steps "
                                    f"{base_solve.solution_steps}->"
                                    f"{candidate.solve_result.solution_steps}, pushes "
                                    f"{base_solve.solution_pushes}->"
                                    f"{candidate.solve_result.solution_pushes})."
                                )
                                continue
                            candidates.append(candidate)
                    finally:
                        preflight_remaining = max(
                            0.0,
                            preflight_remaining - max(0.0, self.clock.monotonic() - pf_start),
                        )
                # Candidates carry their original branch position for messages; re-index them
                # to the surviving branches of `step`.
                candidates = [
                    dataclasses.replace(
                        cand, branch_index=branch_positions.index(cand.branch_index) + 1
                    )
                    for cand in candidates
                ]
                if failures or rejections:
                    state_holder["partial"] = {
                        "step": step,
                        "initial_requirements": initial_req,
                        "valid": tuple(candidates),
                    }
                    menu = _goal_menu(
                        await _feasible_menu(base_solve), base_solve, difficulty_goals
                    )
                    state_holder["goal_menu"] = menu
                    # Server-generated reasons only (branch kind, component, search detail).
                    logger.warning(
                        "binary discovery branches rejected request_id=%s reasons=%s",
                        request_id,
                        " | ".join([*rejections, *failures])[:600],
                    )
                    raise LLMValidationError(
                        "BINARY_BRANCH_INVALID" if rejections else "BINARY_PREFLIGHT_NOT_FOUND",
                        " ".join([*rejections, *failures]),
                        repair_hint=_menu_hint(menu, base_solve),
                    )

            step["question"] = sanitize_visible_text(step["question"], locale)
            step["note"] = sanitize_visible_text(step["note"], locale)
            for branch in step["branches"]:
                branch["label"] = sanitize_visible_text(branch["label"], locale)

            state_holder["step"] = step
            state_holder["initial_requirements"] = initial_req
            state_holder["candidates"] = tuple(candidates)
            return parsed

        def _salvage(exc: LLMValidationError) -> BinaryDiscoveryResult | None:
            """Keep the model's verified branches and fill the rest from the verified menu."""
            partial = state_holder.get("partial")
            menu = state_holder.get("goal_menu", state_holder.get("menu") or [])
            if exc.code not in _SALVAGEABLE_CODES or not partial:
                return None
            model_step = partial["step"]
            chosen: list[tuple[dict[str, Any], BranchPreflightCandidate]] = [
                (dict(model_step["branches"][cand.branch_index - 1]), cand)
                for cand in partial["valid"]
            ][:2]
            kept = len(chosen)
            for option in menu:
                if len(chosen) >= 2:
                    break
                sigs = {binary_signature(branch["promise"]) for branch, _ in chosen}
                labels = {branch["label"] for branch, _ in chosen}
                branch = option["branch"]
                if binary_signature(branch["promise"]) in sigs or branch["label"] in labels:
                    continue
                chosen.append((dict(branch), option["candidate"]))
            if len(chosen) == 1:
                branch, _ = chosen[0]
                # Same strategy the branch was verified with (earlier choices merged in);
                # binary strategies omit metricGoals, which the revision-plan parser needs.
                planned = dict(_effective_strategy(branch["strategy"]))
                planned.setdefault("metricGoals", [])
                plan_step = {
                    "action": "plan",
                    "question": "",
                    "note": "",
                    "branches": [],
                    "planStrategies": [planned],
                    "protectedEntities": [],
                    "initialRequirements": model_step["initialRequirements"],
                }
                try:
                    step = parse_binary_step(
                        plan_step, question_count, question_limit=question_limit
                    )
                except BinaryError:
                    step = None
                if step is not None:
                    logger.warning(
                        "binary discovery planned the only verified direction request_id=%s "
                        "code=%s kept=%s promise=%s/%s attempts=%s",
                        exc.request_id,
                        exc.code,
                        kept,
                        branch["promise"]["kind"],
                        branch["promise"]["component"],
                        exc.attempts_used,
                    )
                    return BinaryDiscoveryResult(
                        step=step,
                        initial_requirements=partial["initial_requirements"],
                        branch_candidates=(),
                        attempts_used=exc.attempts_used,
                        request_id=exc.request_id,
                        deterministic_branch_indices=() if kept else (1,),
                        attempt_failures=exc.attempt_failures,
                        single_direction_plan=True,
                    )
            if len(chosen) < 2:
                logger.warning(
                    "binary discovery found no verified directions request_id=%s code=%s "
                    "kept=%s menu=%s attempts=%s",
                    exc.request_id,
                    exc.code,
                    kept,
                    len(menu),
                    exc.attempts_used,
                )
                return BinaryDiscoveryResult(
                    step=model_step,
                    initial_requirements=partial["initial_requirements"],
                    branch_candidates=(),
                    attempts_used=exc.attempts_used,
                    request_id=exc.request_id,
                    directions_exhausted=True,
                    attempt_failures=exc.attempt_failures,
                )
            raw_step = {
                "action": "ask",
                "question": get_message("binary.fallback.question", locale),
                "note": "",
                "branches": [
                    {"label": b["label"], "strategy": b["strategy"], "promise": b["promise"]}
                    for b, _ in chosen
                ],
                "planStrategies": [],
                "protectedEntities": [],
                "initialRequirements": model_step["initialRequirements"],
            }
            try:
                step = parse_binary_step(
                    raw_step, question_count, question_limit=question_limit
                )
            except BinaryError:
                return None
            filled = tuple(range(kept + 1, len(chosen) + 1))
            logger.warning(
                "binary discovery salvaged with deterministic branches request_id=%s "
                "filled=%s attempts=%s",
                exc.request_id,
                filled,
                exc.attempts_used,
            )
            return BinaryDiscoveryResult(
                step=step,
                initial_requirements=partial["initial_requirements"],
                branch_candidates=tuple(
                    dataclasses.replace(cand, branch_index=i, label=b["label"])
                    for i, (b, cand) in enumerate(chosen, start=1)
                ),
                attempts_used=exc.attempts_used,
                request_id=exc.request_id,
                deterministic_branch_indices=filled,
                attempt_failures=exc.attempt_failures,
            )

        if can_ask and (
            deadline is None
            or remaining_seconds(deadline, clock=self.clock) >= _MENU_UPFRONT_MIN_REMAINING_SECONDS
        ):
            # L11: offer verified branches on the FIRST attempt instead of only after a
            # preflight failure. Any solver trouble just means no up-front menu.
            try:
                upfront_base = await _get_baseline()
                upfront_menu = _goal_menu(
                    await _feasible_menu(upfront_base),
                    upfront_base,
                    _difficulty_goals(verified_initial_requirements),
                )
            except (SolverError, TimeoutError, ValueError):
                upfront_menu = []
                state_holder.pop("menu", None)
            if upfront_menu:
                messages = build_binary_discovery_messages(
                    stage_snapshot=snapshot,
                    initial_request=initial_request,
                    initial_designer_turns=initial_designer_turns,
                    question_count=question_count,
                    selected_choices=selected_choices,
                    verified_initial_requirements=verified_initial_requirements,
                    design_context=design_context,
                    language=locale,
                    verified_feasible_options=_menu_options(upfront_menu, upfront_base),
                    question_limit=question_limit,
                )

        now_mono = self.clock.monotonic()
        if deadline is not None:
            rem_total = deadline - now_mono
            if rem_total > 25.0:
                model_deadline: float | None = deadline - 20.0
                attempt_timeout = min(70.0, max(5.0, model_deadline - now_mono))
            else:
                model_deadline = deadline
                attempt_timeout = min(70.0, max(1.0, rem_total))
        else:
            model_deadline = None
            attempt_timeout = 70.0

        try:
            result = await call_structured(
                self.transport,
                task="binary_discovery",
                model=self.model,
                messages=messages,
                response_model=response_model,
                validator=_validate,
                deadline=model_deadline,
                max_attempts=max_attempts,
                temperature=0.6,
                max_tokens=4096,
                attempt_timeout_seconds=attempt_timeout,
                extra_body=self.extra_body,
                clock=self.clock,
                request_id=request_id,
            )
        except LLMValidationError as exc:
            salvaged = _salvage(exc)
            if salvaged is None:
                raise
            return salvaged
        step = state_holder["step"]
        refusal = (
            render_protected_refusal(step["protectedEntities"], initial_request, locale)
            if step["action"] == "protected_refusal"
            else None
        )
        return BinaryDiscoveryResult(
            step=step,
            initial_requirements=state_holder.get("initial_requirements"),
            branch_candidates=state_holder.get("candidates", ()),
            refusal_message=refusal,
            attempts_used=result.attempts_used,
            request_id=result.request_id,
            latency_ms=result.latency_ms,
            usage=result.usage,
            attempt_failures=result.attempt_failures,
        )
