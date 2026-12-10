"""Prompt builder for Policy-2 single-slot binary discovery (no Policy-1 fallback)."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from server.domain.proposals.strategies import promise_kinds_prompt, wish_guidance_prompt
from server.i18n.messages import normalize_language

from .proposal import REQUIREMENT_VALUE_RULE


def _build_binary_discovery_system(
    *,
    needs_initial_requirements: bool,
    can_ask: bool,
    has_verified_options: bool = False,
    question_limit: int = 3,
    preset: bool = False,
) -> str:
    lines = [
        "You are the Policy-2 Sokoban co-creation binary discovery planner. Return ONLY JSON "
        "matching the active schema in the requested responseLanguage.",
        "designNotes are the player's earlier decisions (stage = where recorded); do not offer a "
        "rejected_ai_change again or a branch that undoes a player_goal.",
        "Permissions: ONLY water (@) and internal walls (# in editableInternalWallCells) may be "
        "edited. Player, boxes, targets, and outer_shell are strictly FIXED by the "
        "platform. In strategy.preserve, list ONLY 'water' and/or 'walls' when needed (never "
        "include 'walls' while editing walls, or 'water' while editing water).",
        "Strategy fields: effect, focus, operators (unique subset of add_wall/remove_wall/"
        "add_water/remove_water with >=1 usable operator matching effect: open_route -> "
        "remove_wall|remove_water; narrow_route -> add_wall|add_water; adjust_internal_walls -> "
        "add_wall|remove_wall; reshape_water -> add_water|remove_water), preserve ([] or "
        "['water']/['walls']), and editBudget (1..12). Do NOT output metricGoals or extra keys.",
        "Choose action:",
        "- 'protected_refusal': ONLY when the designer explicitly requests moving/adding/removing/"
        "reshaping player, boxes, targets, or outer_shell. Set protectedEntities (1..4 unique), "
        "note='', planStrategies=[]"
        + (", question='', branches=[]" if can_ask else "")
        + (", initialRequirements=null" if needs_initial_requirements else "")
        + ". Do NOT confuse landmarks or preservation wishes ('keep boxes fixed') with protected "
        "edit requests.",
        "- 'plan': when prior selectedChoices already suffice or when turn 0 already specifies a "
        "concrete editable direction. Set note='', protectedEntities=[]"
        + (", question='', branches=[]" if can_ask else "")
        + ". "
        + (
            "Populate planStrategies with 1..3 executable strategies."
            if needs_initial_requirements
            else "Leave planStrategies=[] (or 1..3 strategies if overriding)."
        ),
    ]
    if can_ask:
        lines.append(
            "- 'ask': ONLY for an unresolved consequential choice on broad wishes. Provide ONE "
            "short non-blank question, optional 1-sentence note (nothing has been applied to the "
            "map yet: never say an edit was already made, e.g. '已经移除了' / 'I have removed'), "
            "EXACTLY two materially distinct "
            "branches (different label AND promise), planStrategies=[], protectedEntities=[]. "
            "Each branch has label (short natural action without letter prefixes), strategy, and "
            "tagged promise: "
            + promise_kinds_prompt()
            + wish_guidance_prompt()
            + "When selectedChoices is non-empty, each "
            "branch strategy MUST satisfy ALL prior promises plus its new promise on the ORIGINAL "
            "Stage."
        )
        if has_verified_options:
            lines.append(
                "verifiedFeasibleOptions lists strategy+promise pairs the platform has ALREADY "
                "realized by deterministic search on this Stage. For action='ask', build each "
                "branch from a DIFFERENT entry that fits the designer's request (preferably two "
                "different promise kinds, i.e. two different tactics), copying its "
                "strategy and promise exactly; write your own short natural labels and question "
                "in responseLanguage, tied to the designer's words (do not echo the entry). Use a "
                "branch outside the list ONLY when no listed entry fits the request; such a "
                "branch must still satisfy every rule above and may be rejected. Each entry's "
                "measuredEffect is the verified minimum moves/pushes and open 2x2 floor areas "
                "(openBlocks) before -> after (never copy it into a branch). For more open "
                "space build branches ONLY from entries with measuredEffect.opensSpace=true; "
                "for a tighter layout ONLY from entries with measuredEffect.tightensSpace=true. "
                "When the request is to make the level "
                "easier/simpler or the route shorter, build branches ONLY from entries with "
                "measuredEffect.shortensSolution=true; when it is to make the level harder or "
                "the route longer, build them ONLY from entries with "
                "measuredEffect.lengthensSolution=true. Branches that move the solution length "
                "the wrong way are rejected for such requests."
            )
    elif question_limit < 3:
        lines.append(
            "- Asking is disabled: the player wants an easier or harder level and already chose "
            "a verified direction in selectedChoices (question and branches are omitted from "
            "the schema); choose 'plan' with that direction, 'protected_refusal', or "
            "'blocked'."
        )
    else:
        lines.append(
            "- Asking is disabled because questionCount >= 3 (question and branches are omitted "
            "from the schema); choose 'plan', 'protected_refusal', or 'blocked'."
        )
    if preset and can_ask:
        lines.append(
            "topic.presetDirection is set: the player pressed a direction button instead of "
            "describing the change, so the direction is already decided and only HOW is open. "
            "Prefer action='ask' with two branches that achieve that direction in different "
            "ways (copied from verifiedFeasibleOptions when present); label each branch by "
            "what it does on this map, and ask which way the player prefers."
        )
    lines.append(
        "- If only ONE verified direction can satisfy the request, choose 'plan' with that "
        "strategy instead of 'blocked' or a forced second branch.\n"
        "- 'blocked': when the request is contradictory/impossible or no safe editable path "
        "exists (do NOT guess unachievable ask branches); provide a brief non-blank note "
        "written to the player in the second person (no analysis jargon) and keep all other "
        "action fields empty"
        + (" (initialRequirements=null)." if needs_initial_requirements else ".")
    )
    if needs_initial_requirements:
        lines.append(
            "initialRequirements rule: for action='ask' or action='plan', populate "
            "initialRequirements using ONLY initialDesignerTurns with verbatim sourceTurnId/"
            "evidenceSpan (NEVER copy text from designNotes into evidenceSpan). OMIT clauses "
            "that merely keep platform-locked entities (player, boxes, "
            "targets, outer_shell) fixed — NEVER remap them onto component='wall' or "
            "property='change_scope'. Use property='change_scope' ONLY when the designer gives an "
            "explicit numeric cell-change cap (value >= 1); never use change_scope with "
            "value=null. Allowed (property -> relations): count/distribution/change_scope/"
            "solutionSteps/minimumPushes/solutionPushes/boxAlternations/longestPushRun -> "
            "increase|decrease|equal|preserve; positions -> preserve|equal|relocate; distance -> "
            "nearer|farther|equal|preserve; appearance -> seek|avoid (value=null, unit='none'); "
            "experience/dependency -> seek|avoid (use component='gameplay', "
            "property='experience', relation='seek', value=null, unit='none' for qualitative "
            "corridor/route/feel wishes); timing -> early|later|seek|avoid. "
            + REQUIREMENT_VALUE_RULE
            + "Set initialRequirements.direction: 'harder' when the designer wants this level "
            "harder/more challenging or the route longer, 'easier' when they want it easier/"
            "simpler or the route shorter, 'roomier' for more open space, 'cramped' for a "
            "tighter, more cramped layout, otherwise 'none' (judge it from "
            "initialDesignerTurns only; designNotes never set it). The platform derives the "
            "matching goal from it (harder -> solutionSteps increase, easier -> solutionSteps "
            "decrease, "
            "roomier/cramped -> more/fewer open 2x2 floor areas); any solutionSteps/"
            "solutionPushes goal you write MUST point the same way (harder is NEVER "
            "'decrease'). "
            "Write each requirement statement as a short goal phrase in the designer's "
            "language, never mentioning 'the designer', 'the user' or the platform; write "
            "question and note to the player in the second person. "
            "For action='protected_refusal' or action='blocked', set initialRequirements=null."
        )
    else:
        lines.append(
            "initialRequirements is already verified and omitted from the schema; do NOT include "
            "an initialRequirements key."
        )
    return "\n".join(lines)


def build_binary_discovery_messages(
    *,
    stage_snapshot: Mapping[str, Any],
    initial_request: str,
    initial_designer_turns: Sequence[Mapping[str, Any]],
    question_count: int,
    selected_choices: Sequence[Mapping[str, Any]] = (),
    verified_initial_requirements: Mapping[str, Any] | None = None,
    design_notes: Sequence[Mapping[str, Any]] = (),
    language: str = "en",
    verified_feasible_options: Sequence[Mapping[str, Any]] = (),
    question_limit: int = 3,
    preset_direction: str | None = None,
) -> list[dict[str, str]]:
    """Build Policy-2 binary discovery messages with all user/topic data in JSON.

    `verified_feasible_options` (L11): branches already realized by deterministic search on
    this Stage, offered on the first attempt so the model does not guess infeasible ones.
    `preset_direction`: the phase-4 direction button the topic started from (if any).
    """
    locale = normalize_language(language)
    can_ask = int(question_count) < int(question_limit)
    options = [dict(option) for option in verified_feasible_options] if can_ask else []
    system_prompt = _build_binary_discovery_system(
        needs_initial_requirements=verified_initial_requirements is None,
        can_ask=can_ask,
        has_verified_options=bool(options),
        question_limit=int(question_limit),
        preset=preset_direction is not None,
    )
    payload = {
        "responseLanguage": locale,
        "stageSnapshot": dict(stage_snapshot),
        "topic": {
            "initialRequest": str(initial_request),
            "questionCount": int(question_count),
            "selectedChoices": [dict(c) for c in selected_choices],
            **({"presetDirection": preset_direction} if preset_direction else {}),
        },
        "verifiedInitialRequirements": (
            dict(verified_initial_requirements)
            if verified_initial_requirements is not None
            else None
        ),
        "initialDesignerTurns": [dict(t) for t in list(initial_designer_turns)[:1]],
        "designNotes": [dict(note) for note in design_notes],
    }
    if options:
        payload["verifiedFeasibleOptions"] = options
    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False, separators=(",", ":"))},
    ]
