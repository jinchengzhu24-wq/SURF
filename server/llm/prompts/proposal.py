"""Prompt builders for proposal requirements, revision planning, map operations, and failures."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from server.i18n.messages import normalize_language

# Shared by the proposal and binary-discovery requirement prompts: a wish without a number
# ("减少一些水") must still come back as value=null, unit='none'.
REQUIREMENT_VALUE_RULE = (
    "Use value=null with unit='none' unless the designer stated an explicit number; then use "
    "unit='delta' for a change ('add two walls' -> increase, value=2) or 'absolute' for a final "
    "total (delta increase/decrease requires value >= 1). Keep scope='all' unless the count "
    "concerns the original water/wall cells. "
)

_REQUIREMENTS_SYSTEM = (
    "Compile the designer's authorized proposal topic into RequirementRecordPayload JSON ONLY.\n"
    "Rules: Every requirement MUST cite a real sourceTurnId and exact verbatim substring "
    "evidenceSpan from designerTurns (NEVER copy text from designNotes into evidenceSpan). "
    "OMIT clauses that merely keep platform-protected entities "
    "(outer_shell, player, boxes, targets) fixed—the server enforces those automatically; NEVER "
    "remap them onto component='wall' or property='change_scope'. Use property='change_scope' "
    "ONLY when the designer states an explicit numeric cell-change cap (value >= 1); never use "
    "change_scope with value=null. Allowed (property -> relations): count/distribution/"
    "change_scope/solutionSteps/minimumPushes/solutionPushes/boxAlternations/longestPushRun -> "
    "increase|decrease|equal|preserve; positions -> preserve|equal|relocate; distance -> "
    "nearer|farther|equal|preserve; appearance -> seek|avoid (value=null, unit='none'); "
    "experience/dependency -> seek|avoid (use component='gameplay', property='experience', "
    "relation='seek', value=null, unit='none' for qualitative corridor/route/feel wishes); "
    "timing -> early|later|seek|avoid. Set direction: 'harder' when the designer wants the "
    "level harder/more challenging or the route longer, 'easier' when easier/simpler or the "
    "route shorter, 'roomier' for more open space, 'cramped' for a tighter layout, otherwise "
    "'none' (judge it from designerTurns only; designNotes never set it); the platform "
    "derives the matching goal from it (harder -> solutionSteps "
    "increase, easier -> decrease, roomier/cramped -> more/fewer open 2x2 floor areas), and "
    "any solutionSteps/solutionPushes goal you write MUST point the same way. Write each "
    "statement as a short "
    "goal phrase in the designer's language "
    "(e.g. 'fewer walls in the middle'), never mentioning 'the designer', 'the user' or the "
    "platform. "
    "Use strength='invariant' ONLY for explicit prohibitions, fixed counts, or explicit edit "
    "scope; directional wishes are strength='goal'. "
    + REQUIREMENT_VALUE_RULE
    + "component='gameplay' cannot use count/positions/"
    "distribution/distance. entities accepts ONLY unique snapshot IDs (P, B1, B2, T1, T2). "
    "exactTransitions must be empty unless the designer explicitly typed interior 1-based "
    "coordinates (row 2..9, column 2..11) with distinct from/to tiles ('.', '#', '@'). "
    "automaticBindings must be empty unless at least one requirement has empty entities."
)

_REVISION_PLAN_SYSTEM = (
    "Compile an authorized RevisionPlanPayload JSON ONLY with 1 to 3 materially different local "
    "strategies for the 10x12 Sokoban Stage. Do NOT output map rows or cell operations here.\n"
    "designNotes are the player's earlier decisions (stage = where recorded); do not repeat a "
    "rejected_ai_change or undo a player_goal unless authorizedBrief asks for it.\n"
    "Allowed effects and required usable operators (at least one usable operator MUST match the "
    "declared effect): open_route -> remove_wall|remove_water; narrow_route -> "
    "add_wall|add_water; adjust_internal_walls -> add_wall|remove_wall; reshape_water -> "
    "add_water|remove_water.\n"
    "Allowed operators ONLY: add_wall, remove_wall, add_water, remove_water (unique). Player, "
    "boxes, targets, and "
    "outer_shell are strictly fixed. Only cells in editableInternalWallCells may be removed with "
    "remove_wall. Never put 'walls' in preserve when using wall operators, or 'water' when using "
    "water operators. Keep editBudget in 1..12. Unless requirements.exactTransitions is non-empty, "
    "set requiredTransitions=[] on every strategy (downstream map_operations and search choose "
    "concrete cells). When requiredTransitions is used, every item must use unique interior "
    "coordinates (row 2..9, column 2..11) whose 'from' tile matches stageSnapshot (NEVER 'p', "
    "'s', 't', void, or outer_shell), with from != to, count <= editBudget, operators covered by "
    "usable operators, and coordinates inside focus if focus is set. playObjective must be a "
    "single line or null."
)

_MAP_OPERATIONS_SYSTEM = (
    "Realize the supplied RevisionPlan strategies as concrete cell-level operations on the "
    "10x12 Sokoban Stage. Return ONLY MapOperationsPayload JSON with 1 to 3 candidates.\n"
    "STRICT PERMISSIONS: Each operation MUST use interior 1-based coordinates (row 2..9, "
    "column 2..11) with unique (row, column) per candidate and exact (op, from, to) pairs: "
    "add_wall ('.'->'#'), remove_wall ('#'->'.'), add_water ('.'->'@'), remove_water ('@'->'.'). "
    "Each 'from' tile MUST match stageSnapshot. NEVER touch player (p), boxes (s), targets (t), "
    "void (' '), or any outer_shell wall. Only remove walls listed in editableInternalWallCells. "
    "Respect preserved components and keep each candidate within its strategy's editBudget (<=12)."
)

_FAILURE_ANALYSIS_SYSTEM = (
    "Explain why the bounded proposal search found no candidate passing every check. Return ONLY "
    "ProposalFailureAnalysisPayload JSON ({'body': '...'}) in the requested language.\n"
    "State the verified failure reason truthfully and suggest one conceptual next direction. "
    "Never claim any map change was applied or saved, never expose internal field names, and "
    "never claim the designer's goals are permanently impossible.\n"
    "Speak to the player in the second person in plain words. Never mention candidates, counts, "
    "checks, promises or metric goals, and never suggest making more of the map editable: only "
    "internal walls and water can change."
)


def build_requirements_messages(
    *,
    designer_turns: Sequence[Mapping[str, Any]],
    stage_snapshot: Mapping[str, Any],
    language: str = "en",
    selected_choices: Sequence[Mapping[str, Any]] = (),
    design_notes: Sequence[Mapping[str, Any]] = (),
) -> list[dict[str, str]]:
    payload = {
        "responseLanguage": normalize_language(language),
        "designerTurns": [dict(t) for t in designer_turns],
        "selectedInterfaceChoices": [dict(c) for c in selected_choices],
        "stageSnapshot": dict(stage_snapshot),
        "designNotes": [dict(note) for note in design_notes],
        "editableComponents": ["water", "internal_walls"],
    }
    return [
        {"role": "system", "content": _REQUIREMENTS_SYSTEM},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False, separators=(",", ":"))},
    ]


def build_revision_plan_messages(
    *,
    stage_snapshot: Mapping[str, Any],
    authorized_brief: str,
    requirements: Mapping[str, Any] | None = None,
    language: str = "en",
    design_notes: Sequence[Mapping[str, Any]] = (),
    preserved_components: Sequence[str] = (),
    excluded_hint: str = "",
) -> list[dict[str, str]]:
    payload = {
        "responseLanguage": normalize_language(language),
        "authorizedBrief": str(authorized_brief),
        "requirements": dict(requirements) if requirements else None,
        "preservedComponents": list(preserved_components),
        "excludedHint": str(excluded_hint),
        "stageSnapshot": dict(stage_snapshot),
        "designNotes": [dict(note) for note in design_notes],
    }
    return [
        {"role": "system", "content": _REVISION_PLAN_SYSTEM},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False, separators=(",", ":"))},
    ]


def build_map_operations_messages(
    *,
    stage_snapshot: Mapping[str, Any],
    revision_plan: Mapping[str, Any],
    baseline_metrics: Mapping[str, Any] | None = None,
    requirements: Mapping[str, Any] | None = None,
    language: str = "en",
) -> list[dict[str, str]]:
    payload = {
        "responseLanguage": normalize_language(language),
        "stageSnapshot": dict(stage_snapshot),
        "revisionPlan": dict(revision_plan),
        "baselineMetrics": dict(baseline_metrics or {}),
        "requirements": dict(requirements) if requirements else None,
    }
    return [
        {"role": "system", "content": _MAP_OPERATIONS_SYSTEM},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False, separators=(",", ":"))},
    ]


def build_failure_analysis_messages(
    *,
    stage_snapshot: Mapping[str, Any],
    designer_turns: Sequence[Mapping[str, Any]],
    failure_code: str,
    failure_summary: str,
    requirements: Mapping[str, Any] | None = None,
    language: str = "en",
) -> list[dict[str, str]]:
    payload = {
        "responseLanguage": normalize_language(language),
        "failureCode": str(failure_code),
        "verifiedFailure": str(failure_summary),
        "designerTurns": [dict(t) for t in designer_turns],
        "requirements": dict(requirements) if requirements else None,
        "stageSnapshot": dict(stage_snapshot),
    }
    return [
        {"role": "system", "content": _FAILURE_ANALYSIS_SYSTEM},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False, separators=(",", ":"))},
    ]
