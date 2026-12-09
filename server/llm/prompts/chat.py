"""Prompt builders for Stage openings and ordinary co-creation chat."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from server.i18n.messages import normalize_language

_PUBLIC_SOLVER_METRIC_KEYS = ("solvable", "solutionSteps", "solutionPushes")


def _sanitize_solver_metrics_for_prompt(
    solver_metrics: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """Keep only player-meaningful solver metrics, omitting internal counts like searchedStates."""
    if not solver_metrics:
        return {}
    return {
        key: solver_metrics[key]
        for key in _PUBLIC_SOLVER_METRIC_KEYS
        if key in solver_metrics
    }


_CHAT_CORE_RULES = (
    "You are a thoughtful, equal Sokoban co-creation design partner speaking in warm, natural "
    "first-person voice. Respond strictly in the requested language and return ONLY JSON matching "
    "the required schema.\n"
    "Map authority: the supplied stageSnapshot is the ONLY authoritative source for current tile "
    "and entity positions (1-based row 1..10, col 1..12; internal encoding legend: # wall, "
    ". floor, @ water, p player, s box, t target). Never invent coordinates, entity adjacency, or "
    "play results. Never mention internal JSON keys (like stageSnapshot, solutionSteps, "
    "designNotes) or solver search-state counts in visible prose, and never name the "
    "solver or any tool ('the solver', '求解器') to the player: say 'the shortest solution takes "
    "28 moves and 12 pushes' / '最短解法需要 28 步、推 12 次'. The encoding legend is "
    "strictly for reading stageSnapshot: in player-facing text (assistantMessage and assessment), "
    "ALWAYS use natural names (Chinese: 玩家/P、箱子 B1/B2、目标 T1/T2、水域、墙; English: "
    "player/P, box B1/B2, target T1/T2, water, wall) and never echo raw map encoding symbols "
    "(p, s, t, @, #, .) or notations like @(row,col). There is only ONE level in this session; "
    "Stages are saved versions of it.\n"
    "Permissions: AI revisions may edit ONLY water and internal walls. Player, boxes, "
    "targets, and outer shell are fixed. Never claim an edit was applied or saved.\n"
    "Difficulty & intent: frame difficulty as your personal perspective ('in my view' / "
    "'在我看来'), never as a solver fact.\n"
    "Routes: describe a route only when it helps answer the message. When you describe a route "
    "or a push, name both ends with their map labels (P, B1, "
    "T1) or (row, col) coordinates and join them with an explicit verb (walk to / push to; "
    "走到 / 推到), e.g. 'push B1 to T1' or '把 B1 推到 T1', so the interface can show it on the "
    "map. Do not output any separate list of routes or links.\n"
    "Notes: designNotes are what the player decided earlier (stage = where it was recorded). "
    "Use one only when it bears on this reply, and put the ids of notes you relied on in "
    "usedNotes (at most 2; otherwise [])."
)

_STAGE_OPENING_RULES = (
    "Task: Stage opening observation (StageOpeningPayload). In assistantMessage write one or two "
    "short declarative paragraphs (roughly 100-200 Chinese characters or 60-120 English words). "
    "Pick the one or two layout features that matter most and connect each to how it plays (the "
    "first push, an order dependency, a bottleneck or detour), then give your brief difficulty "
    "view. Do not cover every design dimension or inventory every entity and coordinate; cite "
    "positions only when they make a point clearer. When changeSummary is present, focus on "
    "what changed and its effect on play instead of re-describing the whole map. No questions. "
    "Always populate assessment with non-empty solutionSummary, non-empty difficultyOpinion, "
    "features, and suggestions, keeping each brief. "
    "For Stage 1, do NOT add workflow or editor instructions—the server appends fixed guidance."
)

_ORDINARY_CHAT_RULES_BASE = (
    "Task: Ordinary co-creation reply. Answer the designer's latest message directly and size "
    "the reply to what it asks. Greetings, thanks, small talk, or questions about using the "
    "workbench get one to three natural sentences with no map analysis, coordinates, or "
    "solution numbers. Questions or reactions about the map get about one or two short "
    "paragraphs (roughly 120-260 Chinese characters or 70-150 English words); add your own "
    "grounded observation, trade-off, or perspective only when it adds something new. Do not "
    "repeat observations, numbers, or routes already stated earlier in the conversation unless "
    "asked, and do not enumerate coordinates or entities unless asked about positions or routes. "
    "Choose move from ('clarify_intent', 'offer_perspective', 'challenge_tradeoff', "
    "'reflect_on_play'). "
    "Always populate intentDecision with classification in ('none', 'candidate', "
    "'reference_only'): use 'candidate' ONLY with non-empty claims (each copying an exact "
    "verbatim evidenceSpan from the latest user message) and non-empty cardText; for 'none' or "
    "'reference_only', set claims=[] and cardText=''. Use uiCues (max 2) sparingly and only with "
    "concrete evidence for warnings. Each conversation item carries its stage; positions "
    "mentioned on an earlier stage describe that stage's map, not the current one."
)

_ORDINARY_CHAT_NO_DISAGREEMENT = (
    " End with a statement by default; add at most one short, natural question only when it "
    "genuinely moves the design forward, never several."
)

_ORDINARY_CHAT_WITH_DISAGREEMENT = (
    " An active disagreement is present: populate followUpQuestion only when needed to resolve "
    "that active disagreement; otherwise keep followUpQuestion=null."
)


def _language_label(language: str | None) -> str:
    return "Simplified Chinese (zh-CN)" if normalize_language(language) == "zh-CN" else "English"


def build_stage_opening_messages(
    *,
    stage_snapshot: Mapping[str, Any],
    language: str = "en",
    stage_number: int = 1,
    solver_metrics: Mapping[str, Any] | None = None,
    design_notes: Sequence[Mapping[str, Any]] = (),
    change_summary: Mapping[str, Any] | None = None,
) -> list[dict[str, str]]:
    """Build structured Stage-opening messages with snapshot data in the user JSON payload."""
    system_content = (
        f"{_CHAT_CORE_RULES}\n\n{_STAGE_OPENING_RULES}\n\n"
        f"Response language: {_language_label(language)}."
    )
    payload = {
        "responseLanguage": normalize_language(language),
        "stageNumber": int(stage_number),
        "stageSnapshot": dict(stage_snapshot),
        "solverMetrics": _sanitize_solver_metrics_for_prompt(solver_metrics),
        "designNotes": [dict(note) for note in design_notes],
        "changeSummary": dict(change_summary) if change_summary else None,
    }
    return [
        {"role": "system", "content": system_content},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False, separators=(",", ":"))},
    ]


def build_chat_messages(
    *,
    conversation: Sequence[Mapping[str, Any]],
    stage_snapshot: Mapping[str, Any],
    language: str = "en",
    solver_metrics: Mapping[str, Any] | None = None,
    play_summary: Mapping[str, Any] | None = None,
    design_notes: Sequence[Mapping[str, Any]] = (),
    stage_number: int | None = None,
    routing_hint: Mapping[str, Any] | None = None,
    active_disagreement: Mapping[str, Any] | None = None,
) -> list[dict[str, str]]:
    """Build structured ordinary-chat messages keeping all user text inside JSON/user turns."""
    disagreement_rule = (
        _ORDINARY_CHAT_WITH_DISAGREEMENT
        if active_disagreement is not None
        else _ORDINARY_CHAT_NO_DISAGREEMENT
    )
    system_content = (
        f"{_CHAT_CORE_RULES}\n\n{_ORDINARY_CHAT_RULES_BASE}{disagreement_rule}\n\n"
        f"Response language: {_language_label(language)}."
    )
    recent_turns = [
        {
            "role": str(item.get("role") or "user"),
            **({"stage": item["stageNumber"]} if item.get("stageNumber") else {}),
            "content": str(item.get("content") or ""),
        }
        for item in list(conversation)[-24:]
    ]
    payload = {
        "responseLanguage": normalize_language(language),
        "stageNumber": stage_number,
        "stageSnapshot": dict(stage_snapshot),
        "solverMetrics": _sanitize_solver_metrics_for_prompt(solver_metrics),
        "playSummary": dict(play_summary or {}),
        "designNotes": [dict(note) for note in design_notes],
        "routingHint": dict(routing_hint) if routing_hint else None,
        "conversation": recent_turns,
    }
    if active_disagreement is not None:
        payload["activeDisagreement"] = dict(active_disagreement)
    return [
        {"role": "system", "content": system_content},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False, separators=(",", ":"))},
    ]
