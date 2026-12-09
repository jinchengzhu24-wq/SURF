"""Native-async proposal pipeline: requirements -> plan -> map ops -> fallback beam search."""

from __future__ import annotations

import asyncio
import re
from collections.abc import Mapping, Sequence
from typing import Any

from server.core.clock import SYSTEM_CLOCK, Clock
from server.core.grid import (
    HEIGHT,
    WIDTH,
    Grid,
    GridValidationError,
    apply_operations,
    diff_grids,
    map_fingerprint,
    parse_grid,
)
from server.core.llm_client import (
    AttemptFailure,
    LLMError,
    LLMTransport,
    LLMValidationError,
    attempt_failure_records,
    call_structured,
)
from server.core.solver import (
    SolverDeadlineExceededError,
    SolverError,
    SolveResult,
    solve_min_pushes,
    solve_min_steps,
)
from server.domain.notes import prompt_note_texts
from server.domain.proposals import (
    EDITABLE_OPERATORS,
    EFFECT_OPERATORS,
    MAX_EDIT_BUDGET,
    OPERATOR_COMPONENT,
    PRESERVE_COMPONENTS,
    ProposalSearchExhausted,
    RevisionPlan,
    build_tradeoff_notice,
    normalize_requirement_record,
    parse_revision_plan,
    preflight_requirements,
    search_revision_plan,
    validate_requirement_record,
    validate_revision_plan_against_map,
)
from server.domain.proposals.difficulty import (
    EASIER_MIN_STEP_DELTA,
    HARDER_MIN_STEP_DELTA,
    DifficultyDirectionError,
    apply_direction,
)
from server.domain.proposals.directions import (
    DIRECTION_BY_ID,
    SPACE_DIRECTION_IDS,
    SPACE_MIN_DELTA,
    DirectionContext,
    difficulty_goals,
    direction_candidate_order,
    direction_from_record,
    direction_search_goals,
    meets_direction,
)
from server.domain.proposals.strategies import candidate_order_for
from server.i18n.messages import normalize_language
from server.llm._schemas_proposals import (
    MapOperationsPayload,
    ProposalFailureAnalysisPayload,
    RequirementRecordPayload,
    RevisionPlanPayload,
)
from server.llm.grounding import (
    build_stage_facts,
    find_internal_player_terms,
    sanitize_visible_text,
)
from server.llm.prompts.proposal import (
    build_failure_analysis_messages,
    build_map_operations_messages,
    build_requirements_messages,
    build_revision_plan_messages,
)

from ._proposal_eval import (
    ProposalResult,
    build_candidate_validator,
    compute_route_features,
    requirements_mention_pushes,
    select_best_llm_candidate,
    step_budget,
)


def format_preflight_issues(issues: Sequence[Mapping[str, Any]]) -> str:
    """Format requirement preflight conflicts as concise, actionable repair guidance."""
    parts: list[str] = []
    for issue in list(issues)[:3]:
        reason = str(issue.get("reason") or "conflict")
        req_id = issue.get("requirementId")
        point = issue.get("point")
        if reason == "protected_entity_change":
            parts.append(
                f"{req_id or 'requirement'} requests modifying a protected entity "
                "(player, boxes, and targets cannot be added, removed, or moved)"
            )
        elif reason == "conflicting_fixed_requirements":
            parts.append(
                f"{req_id or 'requirement'} conflicts with another invariant requirement"
            )
        elif reason == "exact_transition_conflicts_with_snapshot":
            parts.append(
                f"exactTransition at {point} does not match the current editable tile "
                "or targets the immutable outer_shell"
            )
        elif reason == "conflicting_exact_transitions":
            parts.append(f"exactTransitions specify conflicting target tiles at {point}")
        elif reason == "exact_transition_conflicts_with_preservation":
            parts.append(
                f"exactTransition conflicts with preserved invariant {req_id or 'requirement'}"
            )
        else:
            detail = req_id or point or "conflict"
            parts.append(f"{reason} ({detail})")
    return "; ".join(parts)


def merge_revision_strategies(strategies: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Merge multiple single-branch strategies into one joint RevisionStrategy dict."""
    if len(strategies) == 1:
        return dict(strategies[0])
    operators: list[str] = []
    for strat in strategies:
        for op in strat.get("operators") or ():
            if op in EDITABLE_OPERATORS and op not in operators:
                operators.append(str(op))

    edited_components = {
        OPERATOR_COMPONENT[op] for op in operators if op in OPERATOR_COMPONENT
    }
    preserve_sets = [
        {str(c) for c in (strat.get("preserve") or ()) if str(c) in PRESERVE_COMPONENTS}
        for strat in strategies
    ]
    if preserve_sets:
        merged_preserve = set.intersection(*preserve_sets) - edited_components
    else:
        merged_preserve = set()
    merged_preserve.update({"outer_shell", "player", "boxes", "targets", "unrelated_areas"})

    focuses = [strat.get("focus") for strat in strategies]
    if any(f is None for f in focuses):
        merged_focus: dict[str, int] | None = None
    else:
        parsed_focuses = [f for f in focuses if isinstance(f, Mapping)]
        if not parsed_focuses:
            merged_focus = None
        else:
            min_r = max(1, min(int(f["row"]) - int(f["radius"]) for f in parsed_focuses))
            max_r = min(HEIGHT, max(int(f["row"]) + int(f["radius"]) for f in parsed_focuses))
            min_c = max(1, min(int(f["column"]) - int(f["radius"]) for f in parsed_focuses))
            max_c = min(WIDTH, max(int(f["column"]) + int(f["radius"]) for f in parsed_focuses))
            center_r = (min_r + max_r) // 2
            center_c = (min_c + max_c) // 2
            req_radius = max(
                1,
                center_r - min_r,
                max_r - center_r,
                center_c - min_c,
                max_c - center_c,
            )
            merged_focus = (
                {"row": center_r, "column": center_c, "radius": req_radius}
                if req_radius <= 3
                else None
            )

    total_budget = sum(max(1, int(strat.get("editBudget") or 1)) for strat in strategies)
    merged_budget = min(MAX_EDIT_BUDGET, max(1, total_budget))

    last_effect = str(strategies[-1].get("effect") or "open_route")
    op_set = set(operators)
    if last_effect in EFFECT_OPERATORS and (op_set & EFFECT_OPERATORS[last_effect]):
        merged_effect = last_effect
    else:
        merged_effect = next(
            (eff for eff, eff_ops in EFFECT_OPERATORS.items() if op_set & eff_ops),
            "open_route",
        )

    merged_goals: list[dict[str, Any]] = []
    seen_metrics: set[str] = set()
    for strat in strategies:
        for goal in strat.get("metricGoals") or ():
            if not isinstance(goal, Mapping):
                continue
            metric = str(goal.get("metric") or "")
            if metric and metric not in seen_metrics and len(merged_goals) < 3:
                seen_metrics.add(metric)
                merged_goals.append(dict(goal))

    merged_anchors: list[str] = []
    for strat in strategies:
        for anchor in strat.get("anchorEntities") or ():
            a = str(anchor)
            if a and a not in merged_anchors and len(merged_anchors) < 5:
                merged_anchors.append(a)

    merged_transitions: list[dict[str, Any]] = []
    if all(strat.get("requiredTransitions") for strat in strategies):
        seen_coords: set[tuple[int, int]] = set()
        for strat in strategies:
            for tr in strat.get("requiredTransitions") or ():
                if not isinstance(tr, Mapping):
                    continue
                coord = (int(tr["row"]), int(tr["column"]))
                if coord not in seen_coords and len(merged_transitions) < MAX_EDIT_BUDGET:
                    seen_coords.add(coord)
                    merged_transitions.append(dict(tr))

    play_objective = next(
        (
            str(strat["playObjective"]).strip()
            for strat in reversed(strategies)
            if strat.get("playObjective")
        ),
        None,
    )
    display_reason = next(
        (
            str(strat["displayReason"]).strip()
            for strat in reversed(strategies)
            if strat.get("displayReason")
        ),
        None,
    )

    effective_budget = (
        max(merged_budget, len(merged_transitions)) if merged_transitions else merged_budget
    )
    return {
        "effect": merged_effect,
        "focus": merged_focus,
        "operators": operators[:4],
        "preserve": sorted(merged_preserve),
        "editBudget": min(MAX_EDIT_BUDGET, effective_budget),
        "metricGoals": merged_goals,
        "requiredTransitions": merged_transitions,
        "anchorEntities": merged_anchors,
        "playObjective": play_objective,
        "displayReason": display_reason,
    }


def _needs_joint_strategy(strategies: Sequence[Mapping[str, Any]]) -> bool:
    if len(strategies) < 2:
        return False
    all_ops: set[str] = set()
    for strat in strategies:
        all_ops.update(str(op) for op in (strat.get("operators") or ()))
    for strat in strategies:
        ops = {str(op) for op in (strat.get("operators") or ())}
        preserve = {str(c) for c in (strat.get("preserve") or ())}
        usable = {op for op in ops if OPERATOR_COMPONENT.get(op) not in preserve}
        if all_ops.issubset(usable):
            return False
    return True


def _minimum_pushes_or_none(rows: Sequence[str], *, deadline: float, clock: Clock) -> int | None:
    """Return a candidate's minimum pushes, or None when the push solver cannot decide it.

    Deadline exhaustion propagates so the caller's shared budget is honored; any
    non-solver exception is a code defect and propagates as well.
    """
    try:
        return solve_min_pushes(
            rows,
            deadline_seconds=step_budget(deadline, clock),
            clock=clock,
        ).minimum_pushes
    except SolverDeadlineExceededError:
        raise
    except SolverError:
        return None


_SEARCHABLE_GOAL_METRICS = frozenset(
    {"solutionSteps", "solutionPushes", "minimumPushes", "openBlocks", "corridorCells"}
)


def derive_difficulty_goals(
    raw_record: Mapping[str, Any],
    designer_turns: Sequence[Mapping[str, Any]],
    language: str | None,
) -> dict[str, Any]:
    """Strip the model's `difficultyDirection` and derive the step goal from it in code.

    A record whose wording, explicit numbers or the designer's words contradict the
    direction is a retryable validation failure (`REQUIREMENT_DIRECTION_CONFLICT`).
    """
    payload = dict(raw_record)
    legacy = payload.pop("difficultyDirection", None)
    direction = str(payload.pop("direction", None) or legacy or "none")
    try:
        return apply_direction(payload, direction, designer_turns, language=language)
    except DifficultyDirectionError as exc:
        raise LLMValidationError("REQUIREMENT_DIRECTION_CONFLICT", str(exc)) from exc


def _searchable_goal_properties(record: Mapping[str, Any] | None) -> frozenset[str]:
    return frozenset(
        str(item["property"])
        for item in (record or {}).get("requirements") or ()
        if isinstance(item, Mapping)
        and item.get("property") in _SEARCHABLE_GOAL_METRICS
        and item.get("relation") in {"increase", "decrease"}
        and item.get("strength") == "goal"
    )


def _meets_goal_properties(
    outcomes: Sequence[Mapping[str, Any]], properties: frozenset[str]
) -> bool:
    return all(
        any(
            outcome.get("property") == prop and outcome.get("status") == "fulfilled"
            for outcome in outcomes
        )
        for prop in properties
    )


_STEP_GOAL_MINIMUM = {"increase": HARDER_MIN_STEP_DELTA, "decrease": EASIER_MIN_STEP_DELTA}


def _goal_minimum_delta(metric: str, direction: str) -> int | None:
    """Smallest change that counts for a goal (None: any change in that direction)."""
    if metric == "solutionSteps":
        return _STEP_GOAL_MINIMUM.get(direction)
    if metric in {"openBlocks", "corridorCells"} and direction in {"increase", "decrease"}:
        return SPACE_MIN_DELTA
    return None


def _meets_topic_direction(
    direction: str | None,
    record: Mapping[str, Any] | None,
    base_rows: Sequence[str],
    baseline: SolveResult,
    candidate_rows: Sequence[str],
    candidate: SolveResult,
    promises: Sequence[Mapping[str, Any]],
) -> bool:
    """Delivery guard: the candidate achieves the topic direction (judged by the direction
    layer, every step/push goal of the record included: easier/harder need at least 2 moves).

    The requirement evaluation marks any change in the right direction as fulfilled; a level
    27 -> 28 (or 27 -> 26) is not delivered as harder (or easier).
    """
    resolved = direction if direction in DIRECTION_BY_ID else direction_from_record(record)
    ctx = DirectionContext(
        base_rows=tuple(base_rows),
        candidate_rows=tuple(candidate_rows),
        base_solve=baseline,
        candidate_solve=candidate,
        promises=tuple(promises),
        goals=difficulty_goals(record),
    )
    return meets_direction(resolved, ctx, require_all=True)


def _with_requirement_metric_goals(
    strategies: Sequence[Mapping[str, Any]] | None,
    record: Mapping[str, Any] | None,
) -> list[dict[str, Any]] | None:
    """Carry metric goals from the requirement record into precompiled strategies.

    Policy-2 (binary) strategies always arrive with empty metricGoals, so a verified
    "fewer steps" goal was checked but never searched for: 83 of 84 single-direction plans
    on generated maps came back with the same solution length. The beam search treats
    strategy metricGoals as hard filters, which is what an explicit easier/shorter goal asks.
    """
    if not strategies:
        return None if strategies is None else []
    directions = {
        str(item["property"]): str(item["relation"])
        for item in (record or {}).get("requirements") or ()
        if isinstance(item, Mapping)
        and str(item.get("property")) in _searchable_goal_properties(record)
    }
    goals = [
        {
            "metric": metric,
            "direction": direction,
            **(
                {"minimumDelta": minimum}
                if (minimum := _goal_minimum_delta(metric, direction)) is not None
                else {}
            ),
        }
        for metric, direction in directions.items()
    ]
    if not goals:
        return [dict(item) for item in strategies]
    record_metrics = {goal["metric"] for goal in goals}
    merged: list[dict[str, Any]] = []
    for item in strategies:
        strategy = dict(item)
        # The verified requirement owns the direction of its metric: a strategy goal on the
        # same metric that points elsewhere is replaced, never searched for.
        existing = [
            dict(goal)
            for goal in strategy.get("metricGoals") or ()
            if isinstance(goal, Mapping) and goal.get("metric") not in record_metrics
        ]
        for goal in goals:
            if len(existing) < 3:
                existing.append(dict(goal))
        strategy["metricGoals"] = existing
        merged.append(strategy)
    return merged


# Search internals the failure analysis must not repeat to the player (candidate counts, check
# names, promises/metric goals, or "expand the editable area", which the player cannot do).
_FAILURE_ANALYSIS_LEAK_RE = re.compile(
    r"\bcandidates?\b|\bpromises?\b|\bmetric goals?\b|\bchecks? failed\b"
    r"|\beditable (?:region|area|cells?|zone)\b|候选|承诺|指标目标|可编辑(?:区域|范围|格子)",
    re.IGNORECASE,
)


class ProposalPipeline:
    """Native-async proposal generation with lazy min-push solving and beam-search fallback."""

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

    async def compile_requirements(
        self,
        *,
        designer_turns: Sequence[Mapping[str, Any]],
        grid_or_rows: Grid | Sequence[str],
        language: str = "en",
        selected_choices: Sequence[Mapping[str, Any]] = (),
        design_notes: Sequence[Mapping[str, Any]] = (),
        entity_bindings: Mapping[str, Any] | None = None,
        deadline: float | None = None,
        request_id: str = "",
        max_attempts: int = 2,
        attempt_log: list[AttemptFailure] | None = None,
    ) -> dict[str, Any]:
        """Compile and strictly validate an evidence-bound RequirementRecord.

        `attempt_log`, when given, receives the failed attempts of a successful call.
        """
        grid = parse_grid(grid_or_rows)
        snapshot = build_stage_facts(grid, entity_bindings).to_prompt_dict()
        messages = build_requirements_messages(
            designer_turns=designer_turns,
            stage_snapshot=snapshot,
            language=language,
            selected_choices=selected_choices,
            design_notes=design_notes,
        )
        holder: dict[str, Any] = {}

        def _validate(parsed: RequirementRecordPayload) -> RequirementRecordPayload:
            normalized_payload, _ = normalize_requirement_record(
                derive_difficulty_goals(
                    parsed.model_dump(by_alias=True), designer_turns, language
                ),
                designer_turns,
                snapshot,
                note_texts=prompt_note_texts(design_notes),
            )
            record = validate_requirement_record(normalized_payload, designer_turns, snapshot)
            issues = preflight_requirements(grid.rows, record)
            if issues:
                formatted = format_preflight_issues(issues)
                raise LLMValidationError(
                    "REQUIREMENT_PREFLIGHT_CONFLICT",
                    f"Requirements conflict with map permissions: {formatted}",
                )
            holder["record"] = record
            return parsed

        req_res = await call_structured(
            self.transport,
            task="revision_requirements",
            model=self.model,
            messages=messages,
            response_model=RequirementRecordPayload,
            validator=_validate,
            deadline=deadline,
            max_attempts=max_attempts,
            temperature=0.6,
            max_tokens=3600,
            attempt_timeout_seconds=25.0,
            extra_body=self.extra_body,
            clock=self.clock,
            request_id=request_id,
        )
        if attempt_log is not None:
            attempt_log.extend(req_res.attempt_failures)
        return holder["record"]

    async def compile_revision_plan(
        self,
        *,
        grid_or_rows: Grid | Sequence[str],
        authorized_brief: str,
        requirements: Mapping[str, Any] | None = None,
        precompiled_strategies: Sequence[Mapping[str, Any]] | None = None,
        language: str = "en",
        design_notes: Sequence[Mapping[str, Any]] = (),
        preserved_components: Sequence[str] = (),
        excluded_hint: str = "",
        entity_bindings: Mapping[str, Any] | None = None,
        deadline: float | None = None,
        request_id: str = "",
        max_attempts: int = 2,
        attempt_log: list[AttemptFailure] | None = None,
    ) -> tuple[RevisionPlan, int]:
        """Reuse validated precompiled strategies or compile a RevisionPlan via LLM."""
        grid = parse_grid(grid_or_rows)
        if precompiled_strategies:
            raw_list = [dict(item) for item in precompiled_strategies]
            candidate_strategies = (
                [merge_revision_strategies(raw_list), *raw_list][:3]
                if _needs_joint_strategy(raw_list)
                else raw_list
            )
            try:
                reused = parse_revision_plan({"strategies": candidate_strategies})
                validate_revision_plan_against_map(grid.rows, reused)
                return reused, 0
            except ValueError:
                pass

        snapshot = build_stage_facts(grid, entity_bindings).to_prompt_dict()
        messages = build_revision_plan_messages(
            stage_snapshot=snapshot,
            authorized_brief=authorized_brief,
            requirements=requirements,
            language=language,
            design_notes=design_notes,
            preserved_components=preserved_components,
            excluded_hint=excluded_hint,
        )
        holder: dict[str, RevisionPlan] = {}
        has_exact_transitions = bool(
            isinstance(requirements, Mapping) and requirements.get("exactTransitions")
        )

        def _validate(parsed: RevisionPlanPayload) -> RevisionPlanPayload:
            raw_plan = parsed.model_dump(by_alias=True)
            if has_exact_transitions:
                plan = parse_revision_plan(raw_plan)
                validate_revision_plan_against_map(grid.rows, plan)
                holder["plan"] = plan
                return parsed

            valid_strategy_dicts: list[dict[str, Any]] = []
            for strat_dict in raw_plan.get("strategies") or ():
                try:
                    single = parse_revision_plan({"strategies": [strat_dict]})
                    validate_revision_plan_against_map(grid.rows, single)
                    valid_strategy_dicts.append(strat_dict)
                except ValueError:
                    if strat_dict.get("requiredTransitions"):
                        stripped = {**strat_dict, "requiredTransitions": []}
                        try:
                            single_clean = parse_revision_plan({"strategies": [stripped]})
                            validate_revision_plan_against_map(grid.rows, single_clean)
                            valid_strategy_dicts.append(stripped)
                        except ValueError:
                            continue
            if not valid_strategy_dicts:
                plan = parse_revision_plan(raw_plan)
                validate_revision_plan_against_map(grid.rows, plan)
            else:
                plan = parse_revision_plan({"strategies": valid_strategy_dicts})
                validate_revision_plan_against_map(grid.rows, plan)
            holder["plan"] = plan
            return parsed

        result = await call_structured(
            self.transport,
            task="revision_plan",
            model=self.model,
            messages=messages,
            response_model=RevisionPlanPayload,
            validator=_validate,
            deadline=deadline,
            max_attempts=max_attempts,
            temperature=0.6,
            max_tokens=2000,
            attempt_timeout_seconds=35.0,
            extra_body=self.extra_body,
            clock=self.clock,
            request_id=request_id,
        )
        if attempt_log is not None:
            attempt_log.extend(result.attempt_failures)
        return holder["plan"], result.attempts_used

    async def generate_proposal(
        self,
        *,
        grid_or_rows: Grid | Sequence[str],
        authorized_brief: str,
        designer_turns: Sequence[Mapping[str, Any]] = (),
        requirement_record: Mapping[str, Any] | None = None,
        precompiled_strategies: Sequence[Mapping[str, Any]] | None = None,
        binary_promises: Sequence[Mapping[str, Any]] = (),
        excluded_fingerprints: Sequence[str] | set[str] = (),
        preserved_components: Sequence[str] = (),
        design_notes: Sequence[Mapping[str, Any]] = (),
        entity_bindings: Mapping[str, Any] | None = None,
        language: str = "en",
        deadline: float | None = None,
        request_id: str = "",
        direction: str | None = None,
        seed_candidates: Sequence[Sequence[str]] = (),
    ) -> ProposalResult:
        """Run full proposal pipeline with lazy min-push solving and beam-search fallback.

        `direction` is the topic direction; every delivered candidate must achieve it
        (absent: read from the requirement record). `seed_candidates` are maps the A/B step
        already verified for this choice; one that still passes every check is delivered
        before a new beam search.
        """
        started = self.clock.perf_counter()
        locale = normalize_language(language)
        base_grid = parse_grid(grid_or_rows)
        attempts_total = 0
        failures: list[AttemptFailure] = []

        resolved_record = dict(requirement_record) if requirement_record is not None else None
        if resolved_record is None and designer_turns:
            resolved_record = await self.compile_requirements(
                designer_turns=designer_turns,
                grid_or_rows=base_grid,
                language=locale,
                design_notes=design_notes,
                entity_bindings=entity_bindings,
                deadline=deadline,
                request_id=request_id,
                attempt_log=failures,
            )
            # A successful call used one attempt more than it failed.
            attempts_total += 1 + sum(
                1 for failure in failures if failure.task == "revision_requirements"
            )

        try:
            plan, plan_attempts = await self.compile_revision_plan(
                grid_or_rows=base_grid,
                authorized_brief=authorized_brief,
                requirements=resolved_record,
                precompiled_strategies=_with_requirement_metric_goals(
                    precompiled_strategies, resolved_record
                ),
                language=locale,
                design_notes=design_notes,
                preserved_components=preserved_components,
                entity_bindings=entity_bindings,
                deadline=deadline,
                request_id=request_id,
                attempt_log=failures,
            )
        except LLMError as exc:
            exc.attempt_failures = (*failures, *exc.attempt_failures)
            raise
        attempts_total += plan_attempts
        if precompiled_strategies is None and _searchable_goal_properties(resolved_record):
            # A model-compiled plan gets the requirement's step/push goals too, so the beam
            # search below only accepts candidates that move them the requested way. If the
            # merged plan does not parse, the final direction guard below still applies.
            try:
                plan = parse_revision_plan(
                    {
                        "strategies": _with_requirement_metric_goals(
                            plan.as_dict()["strategies"], resolved_record
                        )
                    }
                )
            except ValueError:
                pass

        topic_direction = (
            direction if direction in DIRECTION_BY_ID else direction_from_record(resolved_record)
        )
        space_goals = direction_search_goals(topic_direction, binary_promises)
        if space_goals:
            # Space directions steer the search toward candidates that achieve them (the
            # delivery guard below would otherwise reject a merely "fewer obstacles" result).
            strategies = []
            for item in plan.as_dict()["strategies"]:
                covered = {goal["metric"] for goal in item.get("metricGoals") or ()}
                extra = [goal for goal in space_goals if goal["metric"] not in covered]
                strategies.append(
                    {**item, "metricGoals": [*(item.get("metricGoals") or ()), *extra][:3]}
                )
            try:
                plan = parse_revision_plan({"strategies": strategies})
            except ValueError:
                pass

        need_pushes = requirements_mention_pushes(resolved_record, plan)
        budget = step_budget(deadline, self.clock)

        def _solve_baseline() -> tuple[SolveResult, dict[str, Any]]:
            solved = solve_min_steps(base_grid, deadline_seconds=budget, clock=self.clock)
            features = compute_route_features(
                base_grid,
                solved,
                entity_bindings=entity_bindings,
                need_min_pushes=need_pushes,
                deadline_seconds=budget,
                clock=self.clock,
            )
            return solved, features

        # CPU-bound BFS (plus optional min-push search) must not block the event loop.
        baseline_solve, baseline_features = await asyncio.to_thread(_solve_baseline)
        excluded_set = set(excluded_fingerprints)
        outcomes_by_fp: dict[str, list[dict[str, Any]]] = {}
        validate_candidate = build_candidate_validator(
            base_grid=base_grid,
            baseline_solve=baseline_solve,
            baseline_features=baseline_features,
            resolved_record=resolved_record,
            binary_promises=binary_promises,
            excluded_set=excluded_set,
            need_pushes=need_pushes,
            deadline=deadline,
            clock=self.clock,
            outcomes_by_fp=outcomes_by_fp,
            entity_bindings=entity_bindings,
        )
        if topic_direction in SPACE_DIRECTION_IDS:
            # Space directions: candidates must achieve the direction during the search, not
            # only at the delivery guard (a one-tile corridor change passes the promise only).
            promise_validator = validate_candidate

            def validate_candidate(candidate_rows: Sequence[str]) -> SolveResult:
                solved = promise_validator(candidate_rows)
                if not _meets_topic_direction(
                    topic_direction,
                    resolved_record,
                    base_grid.rows,
                    baseline_solve,
                    candidate_rows,
                    solved,
                    binary_promises,
                ):
                    raise ValueError("DIRECTION_NOT_MET")
                return solved

        goal_properties = _searchable_goal_properties(resolved_record)
        # Maps the A/B step already verified for this choice (the chosen option, or the only
        # verified direction it planned) are re-validated FIRST and delivered when they pass:
        # the player gets the map behind the option they picked, without a model map_operations
        # call (2026-12-05 decision). The beam search is width-limited and can miss a map the
        # step found (2026-12-04: a verified 31 -> 29 option came back "not found"), and model
        # map operations passed only 11/18 first time in the live run.
        def _accept_seed(seed: Sequence[str]) -> tuple[Grid, SolveResult] | None:
            try:
                seed_grid = parse_grid(seed)
                solved = validate_candidate(seed_grid.rows)
            except (GridValidationError, SolverError, ValueError):
                return None
            seed_fp = map_fingerprint(seed_grid.rows)
            goals_ok = not goal_properties or _meets_goal_properties(
                outcomes_by_fp.get(seed_fp, []), goal_properties
            )
            if not goals_ok or not _meets_topic_direction(
                direction,
                resolved_record,
                base_grid.rows,
                baseline_solve,
                seed_grid.rows,
                solved,
                binary_promises,
            ):
                return None
            return seed_grid, solved

        for seed in seed_candidates:
            accepted = await asyncio.to_thread(_accept_seed, seed)
            if accepted is None:
                continue
            seed_grid, seed_solve = accepted
            seed_fp = map_fingerprint(seed_grid.rows)
            return ProposalResult(
                candidate_grid=seed_grid,
                solve_result=seed_solve,
                changes=tuple(diff_grids(base_grid, seed_grid)),
                requirement_record=resolved_record,
                revision_plan=plan.as_dict(),
                tradeoff_notice=build_tradeoff_notice(
                    resolved_record, outcomes_by_fp.get(seed_fp, []), locale
                ),
                source="verified_choice_candidate",
                attempts_used=attempts_total,
                request_id=request_id,
                latency_ms=round((self.clock.perf_counter() - started) * 1000),
                diagnostics={"lazyMinPushes": need_pushes, "seedCandidates": len(seed_candidates)},
                attempt_failures=tuple(failures),
            )

        verified: list[tuple[Grid, SolveResult, int]] = []
        op_messages = build_map_operations_messages(
            stage_snapshot=build_stage_facts(base_grid, entity_bindings).to_prompt_dict(),
            revision_plan=plan.as_dict(),
            baseline_metrics=baseline_features,
            requirements=resolved_record,
            language=locale,
        )
        preserved_base = set(preserved_components)
        applicable_candidates: list[tuple[Grid, int]] = []

        def _validate_map_operations(parsed: MapOperationsPayload) -> MapOperationsPayload:
            applicable_candidates.clear()
            failure_reasons: list[str] = []
            for c_idx, cand in enumerate(parsed.candidates, start=1):
                if not (1 <= cand.strategy_index <= len(plan.strategies)):
                    failure_reasons.append(
                        f"candidate {c_idx}: strategyIndex={cand.strategy_index} is outside "
                        f"1..{len(plan.strategies)}"
                    )
                    continue
                strategy = plan.strategies[cand.strategy_index - 1]
                max_ops = min(MAX_EDIT_BUDGET, strategy.edit_budget)
                raw_ops = [item.model_dump(by_alias=True) for item in cand.operations]
                if not raw_ops or len(raw_ops) > max_ops:
                    failure_reasons.append(
                        f"candidate {c_idx}: {len(raw_ops)} operation(s) exceed "
                        f"editBudget={max_ops}"
                    )
                    continue
                effective_preserved = preserved_base | set(strategy.preserve)
                blocked_ops = sorted(
                    {
                        item["op"]
                        for item in raw_ops
                        if OPERATOR_COMPONENT.get(item["op"]) in effective_preserved
                    }
                )
                if blocked_ops:
                    blocked_components = sorted(effective_preserved & {"walls", "water"})
                    failure_reasons.append(
                        f"candidate {c_idx}: operator(s) {blocked_ops} edit preserved "
                        f"component(s) {blocked_components}"
                    )
                    continue
                try:
                    cand_grid = apply_operations(base_grid, raw_ops)
                except GridValidationError as exc:
                    failure_reasons.append(f"candidate {c_idx}: {exc.code} ({exc})")
                    continue
                changed_count = len(diff_grids(base_grid, cand_grid))
                if changed_count > max_ops:
                    failure_reasons.append(
                        f"candidate {c_idx}: {changed_count} changed cells exceed "
                        f"editBudget={max_ops}"
                    )
                    continue
                applicable_candidates.append((cand_grid, cand.strategy_index))

            if not applicable_candidates:
                raise LLMValidationError(
                    "MAP_OPERATIONS_INVALID",
                    (
                        "No map_operations candidate applied cleanly to the saved Stage: "
                        + "; ".join(failure_reasons[:3])
                    ),
                )
            return parsed

        try:
            op_res = await call_structured(
                self.transport,
                task="map_operations",
                model=self.model,
                messages=op_messages,
                response_model=MapOperationsPayload,
                validator=_validate_map_operations,
                deadline=deadline,
                max_attempts=2,
                temperature=0.6,
                max_tokens=1600,
                attempt_timeout_seconds=30.0,
                extra_body=self.extra_body,
                clock=self.clock,
                request_id=request_id,
            )
            attempts_total += op_res.attempts_used
            failures.extend(op_res.attempt_failures)

            def _verify_candidates() -> list[tuple[Grid, SolveResult, int]]:
                accepted: list[tuple[Grid, SolveResult, int]] = []
                for cand_grid, strategy_index in applicable_candidates:
                    try:
                        solved = validate_candidate(cand_grid.rows)
                        accepted.append((cand_grid, solved, strategy_index))
                    except (GridValidationError, SolverError, ValueError):
                        continue
                return accepted

            # Candidates are validated sequentially in one worker thread, so the shared
            # `outcomes_by_fp` dict is never written concurrently.
            verified.extend(await asyncio.to_thread(_verify_candidates))
        except LLMError as exc:
            # Fall back to the deterministic search below, but keep the spent attempts visible.
            attempts_total += exc.attempts_used
            failures.extend(exc.attempt_failures)

        if goal_properties:
            # A model candidate that passes validation can still leave an explicit
            # fewer-steps goal merely "deferred"; only keep ones that meet it and otherwise
            # let the beam search (which enforces metricGoals) find one.
            verified = [
                item
                for item in verified
                if _meets_goal_properties(
                    outcomes_by_fp.get(item[0].fingerprint(), []), goal_properties
                )
            ]
        verified = [
            item
            for item in verified
            if _meets_topic_direction(
                direction,
                resolved_record,
                base_grid.rows,
                baseline_solve,
                item[0].rows,
                item[1],
                binary_promises,
            )
        ]

        if verified:
            return select_best_llm_candidate(
                verified,
                base_grid=base_grid,
                outcomes_by_fp=outcomes_by_fp,
                resolved_record=resolved_record,
                plan=plan,
                locale=locale,
                attempts_used=attempts_total,
                request_id=request_id,
                latency_ms=round((self.clock.perf_counter() - started) * 1000),
                need_pushes=need_pushes,
                attempt_failures=tuple(failures),
            )

        search_cap = self.clock.monotonic() + 20.0
        search_deadline = min(deadline, search_cap) if deadline is not None else search_cap
        clock = self.clock
        min_pushes_fn = (
            (lambda rows: _minimum_pushes_or_none(rows, deadline=search_deadline, clock=clock))
            if need_pushes
            else None
        )
        try:
            search_res = await asyncio.to_thread(
                search_revision_plan,
                base_grid.rows,
                plan,
                validate_candidate,
                baseline_metrics=baseline_features,
                deadline=search_deadline,
                preserved_components=preserved_components,
                excluded_map_fingerprints=excluded_set,
                monotonic_fn=self.clock.monotonic,
                min_pushes_fn=min_pushes_fn,
                candidate_order=candidate_order_for(binary_promises)
                or direction_candidate_order(topic_direction),
            )
        except ProposalSearchExhausted as exc:
            # Handlers audit these; the search itself makes no model calls.
            exc.diagnostics.setdefault("attemptsUsed", attempts_total)
            exc.diagnostics["attemptFailures"] = attempt_failure_records(failures)
            raise
        cand_grid = parse_grid(search_res.rows)
        fp = map_fingerprint(cand_grid.rows)
        if not (
            (
                not goal_properties
                or _meets_goal_properties(outcomes_by_fp.get(fp, []), goal_properties)
            )
            and _meets_topic_direction(
                direction,
                resolved_record,
                base_grid.rows,
                baseline_solve,
                cand_grid.rows,
                search_res.validation,
                binary_promises,
            )
        ):
            # Last line of defence: a candidate that misses the verified step/push direction
            # (e.g. fewer steps for a harder request) is never delivered.
            raise ProposalSearchExhausted(
                {
                    **search_res.diagnostics,
                    "failureReasons": {"metric_goal_direction_not_met": 1},
                    "attemptsUsed": attempts_total,
                    "attemptFailures": attempt_failure_records(failures),
                }
            )
        return ProposalResult(
            candidate_grid=cand_grid,
            solve_result=search_res.validation,
            changes=tuple(diff_grids(base_grid, cand_grid)),
            requirement_record=resolved_record,
            revision_plan=plan.as_dict(),
            tradeoff_notice=build_tradeoff_notice(
                resolved_record, outcomes_by_fp.get(fp, []), locale
            ),
            source="deterministic_beam_search",
            attempts_used=attempts_total,
            request_id=request_id,
            latency_ms=round((self.clock.perf_counter() - started) * 1000),
            diagnostics={**search_res.diagnostics, "lazyMinPushes": need_pushes},
            attempt_failures=tuple(failures),
        )

    async def generate_failure_analysis(
        self,
        *,
        grid_or_rows: Grid | Sequence[str],
        designer_turns: Sequence[Mapping[str, Any]],
        failure_code: str,
        failure_summary: str,
        requirements: Mapping[str, Any] | None = None,
        entity_bindings: Mapping[str, Any] | None = None,
        language: str = "en",
        deadline: float | None = None,
        request_id: str = "",
    ) -> str:
        """Explain an exhausted proposal search cleanly without claiming map edits."""
        locale = normalize_language(language)
        snapshot = build_stage_facts(parse_grid(grid_or_rows), entity_bindings).to_prompt_dict()
        messages = build_failure_analysis_messages(
            stage_snapshot=snapshot,
            designer_turns=designer_turns,
            failure_code=failure_code,
            failure_summary=failure_summary,
            requirements=requirements,
            language=locale,
        )
        def _validate_player_text(
            parsed: ProposalFailureAnalysisPayload,
        ) -> ProposalFailureAnalysisPayload:
            leaked = find_internal_player_terms(parsed.body) + _FAILURE_ANALYSIS_LEAK_RE.findall(
                parsed.body
            )
            if leaked:
                # Single attempt: the caller falls back to the deterministic message.
                raise LLMValidationError(
                    "PLAYER_TEXT_INTERNAL_TERMS",
                    "Failure analysis exposes internal search details: "
                    + ", ".join(dict.fromkeys(str(t).strip() for t in leaked)),
                )
            return parsed

        result = await call_structured(
            self.transport,
            task="proposal_failure_analysis",
            model=self.model,
            messages=messages,
            response_model=ProposalFailureAnalysisPayload,
            deadline=deadline,
            max_attempts=1,
            temperature=0.3,
            max_tokens=700,
            validator=_validate_player_text,
            attempt_timeout_seconds=18.0,
            extra_body=self.extra_body,
            clock=self.clock,
            request_id=request_id,
        )
        return sanitize_visible_text(result.parsed.body, locale)


__all__ = [
    "ProposalPipeline",
    "ProposalResult",
    "ProposalSearchExhausted",
    "requirements_mention_pushes",
]
