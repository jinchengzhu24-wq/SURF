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
from server.core.space_features import space_features
from server.domain.notes import prompt_note_texts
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
from server.domain.proposals.binary_discovery import DEFAULT_BINARY_QUESTION_LIMIT
from server.domain.proposals.difficulty import EASIER_MIN_STEP_DELTA, HARDER_MIN_STEP_DELTA
from server.domain.proposals.directions import (
    CONCRETE_DIRECTIONS,
    DIRECTION_BY_ID,
    SPACE_DIRECTION_IDS,
    DirectionContext,
    difficulty_goals,
    direction_candidate_order,
    direction_from_record,
    direction_search_goals,
    meets_direction,
    meets_step_goals,
    miss_reason,
    tactic_serves,
)
from server.domain.proposals.plan_parser import _map_fingerprint
from server.domain.proposals.strategies import (
    MENU_SLOT_CAPS,
    METRIC_PROMISE_KINDS,
    STRATEGIES,
    STRATEGY_BY_KIND,
    candidate_order_for,
    search_goals_for,
    strategy_for,
)
from server.i18n.messages import get_message, normalize_language
from server.llm._schemas_proposals import (
    PROMISE_PAYLOAD_BY_KIND,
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
# Per-slot caps live in the strategy table (MENU_SLOT_CAPS): easier/neutral templates and the
# harder ones are capped separately so a Stage with many opening directions still offers the
# route-blocking ones.
_MENU_MAX_OPTIONS = MENU_SLOT_CAPS["other"]
# call_structured keeps 4000 characters of a repair hint; leave room for the joining newline.
_REPAIR_HINT_BUDGET = 3900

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
    spec = strategy_for(promise)
    if spec is None or spec.precondition is None:
        return
    problem = spec.precondition(rows, outer_shell, branch_index, promise, strategy)
    if problem is not None:
        raise LLMValidationError("BINARY_PREFLIGHT_NOT_FOUND", problem)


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
    spec = strategy_for(promise)
    alt_hint = (
        spec.alt_hint
        if spec is not None
        else "switching to 'reduce_obstacles' or 'shorter_solution'"
    )
    return (
        f"{detail} Try broadening/aligning strategy.focus and promise.focus (or focus=null), "
        f"increasing editBudget, {alt_hint}, or returning action='blocked' if the request is "
        "contradictory/impossible."
    )




def _prompt_promise(promise: Mapping[str, Any]) -> dict[str, Any]:
    """Promise in the exact shape the response schema accepts for its kind.

    The domain `BinaryPromise` dump carries every optional key (e.g. corridor=None on
    reduce_obstacles), which the strict per-kind payload rejects; a model copying a menu
    entry verbatim must get a valid branch.
    """
    payload_cls = PROMISE_PAYLOAD_BY_KIND[str(promise.get("kind"))]
    shaped = {key: value for key, value in promise.items() if key in payload_cls.model_fields}
    return payload_cls.model_validate(shaped).model_dump(by_alias=True)


def _measured_effect(
    candidate_solve: SolveResult,
    base: SolveResult,
    base_rows: Sequence[str] | None = None,
    candidate_rows: Sequence[str] | None = None,
    promises: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    """Verified route and space change of one menu option (before -> after on this Stage)."""
    effect: dict[str, Any] = {
        "solutionSteps": {
            "before": base.solution_steps,
            "after": candidate_solve.solution_steps,
        },
        "solutionPushes": {
            "before": base.solution_pushes,
            "after": candidate_solve.solution_pushes,
        },
        "shortensSolution": (
            base.solution_steps - candidate_solve.solution_steps >= EASIER_MIN_STEP_DELTA
        ),
        "lengthensSolution": (
            candidate_solve.solution_steps - base.solution_steps >= HARDER_MIN_STEP_DELTA
        ),
    }
    if base_rows is not None and candidate_rows is not None:
        before, after = space_features(base_rows), space_features(candidate_rows)
        effect["openBlocks"] = {"before": before["openBlocks"], "after": after["openBlocks"]}
        ctx = DirectionContext(
            base_rows=tuple(base_rows),
            candidate_rows=tuple(candidate_rows),
            base_solve=base,
            candidate_solve=candidate_solve,
            promises=tuple(promises),
        )
        for direction in ("roomier", "cramped"):
            flag = DIRECTION_BY_ID[direction].measured_flag
            if flag is not None:
                effect[flag] = meets_direction(direction, ctx)
    # A flag means "usable for that direction": the tactic must also be one the direction
    # accepts (a roomier edit that happens to shorten the route is not an easier option).
    spec = strategy_for(promises[0]) if promises else None
    if spec is not None:
        for direction_spec in DIRECTION_BY_ID.values():
            flag = direction_spec.measured_flag
            if flag in effect and not tactic_serves(direction_spec.id, spec.serves):
                effect[flag] = False
    return effect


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
            option["measuredEffect"] = _measured_effect(
                item["candidate"].solve_result,
                base,
                item.get("baseRows"),
                item["candidate"].rows,
                [item["branch"]["promise"]],
            )
        options.append(option)
    return options


DIFFICULTY_GOAL_QUESTION_LIMIT = 1
# Kept for callers/tests written when only the easier direction existed.
EASIER_GOAL_QUESTION_LIMIT = DIFFICULTY_GOAL_QUESTION_LIMIT

DifficultyGoals = frozenset[tuple[str, str]]
# Phase-1 names, now provided by the direction layer.
_difficulty_goals = difficulty_goals


def _meets_difficulty_goals(
    candidate: SolveResult, base: SolveResult, goals: DifficultyGoals
) -> bool:
    """True when no step/push goal exists or the candidate moves one of them the right way."""
    return meets_step_goals(candidate, base, goals)


def _resolve_direction(
    direction: str | None, record: Mapping[str, Any] | None
) -> str:
    """Explicit topic direction (phase-4 buttons) or the one the verified record encodes."""
    if direction in DIRECTION_BY_ID:
        return str(direction)
    return direction_from_record(record)


def _question_limit(
    verified_initial_requirements: Mapping[str, Any] | None, direction: str | None = None
) -> int:
    """Topic question cap: one answer suffices once the direction is concrete.

    The first ask of such a topic only offers branches verified to achieve the direction, so
    after one answer such a branch exists and the next step plans it.
    """
    if (
        _resolve_direction(direction, verified_initial_requirements) in CONCRETE_DIRECTIONS
        or _difficulty_goals(verified_initial_requirements)
    ):
        return DIFFICULTY_GOAL_QUESTION_LIMIT
    return DEFAULT_BINARY_QUESTION_LIMIT


def _direction_context(
    base_rows: Sequence[str],
    candidate: BranchPreflightCandidate,
    base: SolveResult,
    promises: Sequence[Mapping[str, Any]],
    goals: DifficultyGoals,
) -> DirectionContext:
    return DirectionContext(
        base_rows=tuple(base_rows),
        candidate_rows=candidate.rows,
        base_solve=base,
        candidate_solve=candidate.solve_result,
        promises=tuple(promises),
        goals=goals,
    )


def _goal_menu(
    menu: Sequence[Mapping[str, Any]],
    base: SolveResult,
    goals: DifficultyGoals,
    *,
    direction: str = "other",
    base_rows: Sequence[str] = (),
    prior_promises: Sequence[Mapping[str, Any]] = (),
) -> list[Mapping[str, Any]]:
    """Verified options that achieve the direction (judged once, by the direction layer).

    Tactics declared for the direction come before general ones (reduce/reshape), so a
    repair hint or a filled-in A/B prefers e.g. longer_solution + narrow_corridor for harder.
    """
    accepted = [
        option
        for option in menu
        if _serves(direction, option["branch"]["promise"])
        and meets_direction(
            direction,
            _direction_context(
                option.get("baseRows") or base_rows,
                option["candidate"],
                base,
                [*prior_promises, option["branch"]["promise"]],
                goals,
            ),
        )
    ]
    if direction not in CONCRETE_DIRECTIONS:
        return accepted
    return sorted(
        accepted,
        key=lambda option: direction
        not in (strategy_for(option["branch"]["promise"]) or STRATEGIES[0]).serves,
    )


def _strategy_key(strategy: Mapping[str, Any]) -> str:
    return json.dumps(
        {k: v for k, v in strategy.items() if k != "metricGoals"}, sort_keys=True, default=str
    )


def _menu_entries_for_plan(
    plan_strategies: Sequence[Mapping[str, Any]], menu: Sequence[Mapping[str, Any]]
) -> list[Mapping[str, Any]]:
    """Verified menu entries whose strategy the plan copied (first match per strategy)."""
    keys = {
        _strategy_key(strategy) for strategy in plan_strategies if isinstance(strategy, Mapping)
    }
    matched: list[Mapping[str, Any]] = []
    for item in menu:
        key = _strategy_key(item["branch"]["strategy"])
        if key in keys:
            matched.append(item)
            keys.discard(key)
    return matched


def _merge_goals(
    tactic_goals: Sequence[Mapping[str, Any]], direction_goals: Sequence[Mapping[str, Any]]
) -> list[dict[str, Any]]:
    """Tactic goals first; a direction goal is added only for a metric not yet covered."""
    merged = [dict(goal) for goal in tactic_goals]
    covered = {goal["metric"] for goal in merged}
    merged += [dict(goal) for goal in direction_goals if goal["metric"] not in covered]
    return merged


def _goal_miss_reason(goals: DifficultyGoals, direction: str = "other") -> str:
    return miss_reason(direction, goals)


def _serves(direction: str, promise: Mapping[str, Any]) -> bool:
    spec = strategy_for(promise)
    return spec is not None and tactic_serves(direction, spec.serves)


def _menu_hint(menu: Sequence[Mapping[str, Any]], base: SolveResult | None = None) -> str:
    """Repair hint listing branches verified feasible on this Stage (L7)."""
    if not menu:
        return (
            "No deterministic branch was verified feasible on this Stage; return "
            "action='blocked' if no safe editable change exists."
        )
    options = _menu_options(menu, base)
    prefix = (
        "verifiedFeasibleOptions (each realized by deterministic search on this Stage; build "
        "BOTH branches from two different entries, copying strategy and promise exactly, and "
        "write your own labels and question): "
    )
    text = prefix + json.dumps(options, ensure_ascii=False, separators=(",", ":"))
    # The retry prompt keeps only the first _MAX_REPAIR_HINT_CHARS characters of a hint; drop
    # trailing entries rather than send the model a truncated, invalid JSON list.
    while len(text) > _REPAIR_HINT_BUDGET and len(options) > 2:
        options = options[:-1]
        text = prefix + json.dumps(options, ensure_ascii=False, separators=(",", ":"))
    return text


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
    # Direction the step was judged against (topic direction or read from the record).
    direction: str = "other"
    # Verified-menu cost: templates, verified, skippedByBudget, elapsedMs (reports only).
    menu_stats: dict[str, Any] = field(default_factory=dict)
    # Verified maps backing a planned step (passed to the final proposal as seeds).
    seed_rows: tuple[tuple[str, ...], ...] = ()
    # Promises of the verified option(s) a planned step copied (final proposal promises).
    plan_promises: tuple[dict[str, Any], ...] = ()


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
        design_notes: Sequence[Mapping[str, Any]] = (),
        entity_bindings: Mapping[str, Any] | None = None,
        language: str = "en",
        deadline: float | None = None,
        preflight_budget_seconds: float = 20.0,
        request_id: str = "",
        max_attempts: int = 2,
        direction: str | None = None,
        preset: bool = False,
    ) -> BinaryDiscoveryResult:
        """Execute Policy-2 single-slot binary discovery with bounded deterministic preflight.

        `direction` is the topic's direction (easier/harder/roomier/cramped/other); when absent
        it is read from the verified requirement record. `preset` marks a topic started from a
        phase-4 direction button: the caller passes the code-derived record, the model only
        writes the A/B question and labels, and when no option of that direction is verified
        on this Stage the step reports `directions_exhausted` without calling the model.
        """
        locale = normalize_language(language)
        grid = parse_grid(grid_or_rows)
        outer_shell = connected_outer_shell(grid.rows)
        snapshot = build_stage_facts(grid, entity_bindings).to_prompt_dict()
        question_limit = _question_limit(verified_initial_requirements, direction)
        can_ask = question_count < question_limit
        messages = build_binary_discovery_messages(
            stage_snapshot=snapshot,
            initial_request=initial_request,
            initial_designer_turns=initial_designer_turns,
            question_count=question_count,
            selected_choices=selected_choices,
            verified_initial_requirements=verified_initial_requirements,
            design_notes=design_notes,
            language=locale,
            question_limit=question_limit,
            preset_direction=direction if preset else None,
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

        def _preflight_direction() -> str:
            """Topic direction once the record is verified (before that: explicit or other)."""
            return str(
                state_holder.get("direction")
                or _resolve_direction(direction, verified_initial_requirements)
            )

        async def _preflight_branch(
            idx: int,
            branch: Mapping[str, Any],
            base_solve: SolveResult,
            branch_deadline: float,
            excluded: Sequence[str] = (),
        ) -> BranchPreflightCandidate:
            """Deterministically realize one branch (strategy + cumulative promises)."""
            cumulative_promises = [*prior_promises, branch["promise"]]
            # Binary strategies omit metricGoals (always empty in Policy 2, see
            # _validate_binary_strategy_dict); the revision-plan parser requires the key. A
            # longer_solution promise searches with a "more steps" goal so added tiles are
            # tried on the current solution route first (off-route tiles rarely lengthen it).
            plan = parse_revision_plan(
                {
                    "strategies": [
                        {
                            **_effective_strategy(branch["strategy"]),
                            "metricGoals": _merge_goals(
                                search_goals_for(cumulative_promises),
                                direction_search_goals(
                                    _preflight_direction(), cumulative_promises
                                ),
                            ),
                        }
                    ]
                }
            )
            outcomes_holder: dict[str, list[dict[str, Any]]] = {}

            map_promises = [
                promise
                for promise in cumulative_promises
                if promise.get("kind") not in METRIC_PROMISE_KINDS
            ]

            def _branch_validator(rows: list[str]) -> SolveResult:
                if map_promises:
                    # Promises read off the map (space, obstacles, corridor) fail fast, before
                    # the solver runs; the full check below repeats them with the metrics.
                    check_promises(grid.rows, rows, map_promises)
                rem = remaining_seconds(branch_deadline, clock=self.clock)
                solved = solve_min_steps(rows, deadline_seconds=min(2.0, rem), clock=self.clock)
                outcomes_holder["outcomes"] = check_promises(
                    grid.rows, rows, cumulative_promises, base_solve, solved
                )
                space_direction = _preflight_direction()
                if space_direction in SPACE_DIRECTION_IDS and not meets_direction(
                    space_direction,
                    DirectionContext(
                        base_rows=tuple(grid.rows),
                        candidate_rows=tuple(rows),
                        base_solve=base_solve,
                        candidate_solve=solved,
                        promises=tuple(cumulative_promises),
                    ),
                ):
                    # Keep searching for a candidate that achieves the space direction (a
                    # one-tile corridor change passes the promise, not the direction).
                    raise ValueError("DIRECTION_NOT_MET")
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
                    # A/B must show two different maps: skip maps already offered.
                    excluded_map_fingerprints=set(excluded),
                    monotonic_fn=self.clock.monotonic,
                    candidate_order=candidate_order_for(cumulative_promises)
                    or direction_candidate_order(_preflight_direction()),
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
            counts = dict.fromkeys(MENU_SLOT_CAPS, 0)
            started = self.clock.monotonic()
            templates = fallback_branch_templates(grid.rows, locale)
            # Once the direction is known (a direction button, or a verified record) only the
            # tactics declared for it are preflighted; before that, every tactic is.
            menu_direction = _resolve_direction(direction, verified_initial_requirements)
            if menu_direction in CONCRETE_DIRECTIONS:
                templates = [
                    template
                    for template in templates
                    if menu_direction in STRATEGY_BY_KIND[template["promise"]["kind"]].serves
                ]
            stats = {
                "direction": menu_direction,
                "templates": len(templates),
                "verified": 0,
                "skippedByBudget": 0,
            }
            for position, template in enumerate(templates):
                if self.clock.monotonic() >= menu_deadline:
                    stats["skippedByBudget"] = len(templates) - position
                    break
                spec = STRATEGY_BY_KIND[template["promise"]["kind"]]
                slot = spec.menu_slot
                if counts[slot] >= spec.menu_cap:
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
                        [_map_fingerprint(item["candidate"].rows) for item in menu],
                    )
                except LLMValidationError:
                    continue
                menu.append({"branch": branch, "candidate": candidate, "baseRows": grid.rows})
                counts[slot] += 1
            stats["verified"] = len(menu)
            stats["elapsedMs"] = round((self.clock.monotonic() - started) * 1000)
            state_holder["menu_stats"] = stats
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
                        note_texts=prompt_note_texts(design_notes),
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
            topic_direction = _resolve_direction(direction, initial_req)
            state_holder["direction"] = topic_direction
            if step["action"] == "ask":
                failures: list[str] = []
                passing: list[tuple[int, Mapping[str, Any]]] = []
                for idx, branch in zip(branch_positions, step["branches"], strict=True):
                    if not _serves(topic_direction, branch["promise"]):
                        eligible = [
                            spec.kind
                            for spec in STRATEGIES
                            if tactic_serves(topic_direction, spec.serves)
                        ]
                        failures.append(
                            f"Branch {idx} (promise={branch['promise']['kind']}) is not a "
                            f"{topic_direction} tactic; use one of {eligible}."
                        )
                        continue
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
                                    idx,
                                    branch,
                                    base_solve,
                                    branch_deadline,
                                    [_map_fingerprint(c.rows) for c in candidates],
                                )
                            except LLMValidationError as exc:
                                failures.append(str(exc))
                                continue
                            if not meets_direction(
                                topic_direction,
                                _direction_context(
                                    grid.rows,
                                    candidate,
                                    base_solve,
                                    [*prior_promises, branch["promise"]],
                                    difficulty_goals,
                                ),
                            ):
                                failures.append(
                                    f"Branch {idx} (promise={branch['promise']['kind']}/"
                                    f"{branch['promise']['component']}) "
                                    f"{_goal_miss_reason(difficulty_goals, topic_direction)} "
                                    "(steps "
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
                        await _feasible_menu(base_solve),
                        base_solve,
                        difficulty_goals,
                        direction=topic_direction,
                        base_rows=grid.rows,
                        prior_promises=prior_promises,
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
            if step["action"] == "plan":
                # A plan copied from a verified option carries that option's verified map, so
                # the final proposal can deliver it instead of searching from scratch.
                matched = _menu_entries_for_plan(
                    step.get("planStrategies") or (), state_holder.get("menu") or ()
                )
                state_holder["seed_rows"] = tuple(tuple(m["candidate"].rows) for m in matched)
                # The plan's tactic promise travels with it (e.g. which corridor to widen), so
                # the final proposal is judged against the same promise as the verified option.
                state_holder["plan_promises"] = tuple(dict(m["branch"]["promise"]) for m in matched)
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
            # Fill with a different tactic first, then another variant of a chosen one; the
            # two branches never share a map.
            for same_kind_allowed in (False, True):
                for option in menu:
                    if len(chosen) >= 2:
                        break
                    sigs = {binary_signature(branch["promise"]) for branch, _ in chosen}
                    labels = {branch["label"] for branch, _ in chosen}
                    kinds = {branch["promise"]["kind"] for branch, _ in chosen}
                    maps = {cand.rows for _, cand in chosen}
                    branch = option["branch"]
                    if (
                        binary_signature(branch["promise"]) in sigs
                        or branch["label"] in labels
                        or option["candidate"].rows in maps
                        or (not same_kind_allowed and branch["promise"]["kind"] in kinds)
                    ):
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
                        direction=_resolve_direction(direction, partial["initial_requirements"]),
                        branch_candidates=(),
                        attempts_used=exc.attempts_used,
                        request_id=exc.request_id,
                        deterministic_branch_indices=() if kept else (1,),
                        attempt_failures=exc.attempt_failures,
                        menu_stats=dict(state_holder.get("menu_stats") or {}),
                        single_direction_plan=True,
                        seed_rows=(tuple(chosen[0][1].rows),),
                        plan_promises=(dict(branch["promise"]),),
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
                    direction=_resolve_direction(direction, partial["initial_requirements"]),
                    branch_candidates=(),
                    attempts_used=exc.attempts_used,
                    request_id=exc.request_id,
                    directions_exhausted=True,
                    attempt_failures=exc.attempt_failures,
                    menu_stats=dict(state_holder.get("menu_stats") or {}),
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
                direction=_resolve_direction(direction, partial["initial_requirements"]),
                branch_candidates=tuple(
                    dataclasses.replace(cand, branch_index=i, label=b["label"])
                    for i, (b, cand) in enumerate(chosen, start=1)
                ),
                attempts_used=exc.attempts_used,
                request_id=exc.request_id,
                deterministic_branch_indices=filled,
                attempt_failures=exc.attempt_failures,
                menu_stats=dict(state_holder.get("menu_stats") or {}),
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
                    direction=_resolve_direction(direction, verified_initial_requirements),
                    base_rows=grid.rows,
                    prior_promises=prior_promises,
                )
            except (SolverError, TimeoutError, ValueError):
                upfront_menu = []
                state_holder.pop("menu", None)
            menu_complete = "menu" in state_holder and not (
                state_holder.get("menu_stats") or {}
            ).get("skippedByBudget")
            if preset and not upfront_menu and menu_complete:
                # Every option of the button's direction was tried and none is verified on
                # this Stage: say so (no greyed-out buttons, user decision 2026-12-04) instead
                # of letting the model guess branches that cannot pass.
                logger.warning(
                    "binary discovery preset direction has no verified option request_id=%s "
                    "direction=%s menu=%s",
                    request_id,
                    direction,
                    state_holder.get("menu_stats"),
                )
                return BinaryDiscoveryResult(
                    step={
                        "action": "blocked",
                        "question": "",
                        "note": "",
                        "branches": [],
                        "planStrategies": [],
                        "protectedEntities": [],
                        "initialRequirements": None,
                    },
                    initial_requirements=(
                        dict(verified_initial_requirements)
                        if verified_initial_requirements is not None
                        else None
                    ),
                    direction=_resolve_direction(direction, verified_initial_requirements),
                    branch_candidates=(),
                    request_id=request_id,
                    directions_exhausted=True,
                    menu_stats=dict(state_holder.get("menu_stats") or {}),
                )
            if upfront_menu:
                messages = build_binary_discovery_messages(
                    stage_snapshot=snapshot,
                    initial_request=initial_request,
                    initial_designer_turns=initial_designer_turns,
                    question_count=question_count,
                    selected_choices=selected_choices,
                    verified_initial_requirements=verified_initial_requirements,
                    design_notes=design_notes,
                    language=locale,
                    verified_feasible_options=_menu_options(upfront_menu, upfront_base),
                    question_limit=question_limit,
                    preset_direction=direction if preset else None,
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
            direction=_resolve_direction(direction, state_holder.get("initial_requirements")),
            branch_candidates=state_holder.get("candidates", ()),
            refusal_message=refusal,
            attempts_used=result.attempts_used,
            request_id=result.request_id,
            latency_ms=result.latency_ms,
            usage=result.usage,
            attempt_failures=result.attempt_failures,
            menu_stats=dict(state_holder.get("menu_stats") or {}),
            seed_rows=tuple(state_holder.get("seed_rows") or ()),
            plan_promises=tuple(state_holder.get("plan_promises") or ()),
        )
