"""Session-level design notes: kinds, carry-over across Stages, and prompt-safe text.

A design note records something the player did through a deterministic action: confirming or
revising a tentative intent card, accepting or rejecting an AI proposal, giving a reason when
challenging a proposal, or answering the AI's question about a manual edit (recorded as a fact,
in the player's own words, not as a stance). Notes belong to the session, not to one Stage, so
restoring an earlier Stage keeps the player's intents. Notes about one particular map (an
accepted or rejected proposal, a reply about a manual edit) only apply to Stages descended from
that map; on other branches they are shown as "not carried over".
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Literal, Protocol

NoteKind = Literal[
    "confirmed_intent",
    "challenge_reason",
    "accepted",
    "rejected",
    "edit_response",
    "open_question",
]
NoteStatus = Literal["active", "superseded", "answered", "ignored"]

NOTE_KINDS: frozenset[str] = frozenset(
    {
        "confirmed_intent",
        "challenge_reason",
        "accepted",
        "rejected",
        "edit_response",
        "open_question",
    }
)
# Notes that describe one concrete map and only hold on that map's descendants.
MAP_BOUND_KINDS: frozenset[str] = frozenset({"accepted", "rejected", "edit_response"})
# Notes that state the player's own position, which later reviews compare against.
PLAYER_POSITION_KINDS: frozenset[str] = frozenset({"confirmed_intent", "challenge_reason"})
MAX_REVIEW_NOTES = 5
# Compact notes sent to a model: at most this many, of which at most `MAX_PROMPT_QUESTIONS`
# are the AI's own still-open questions; a reply may cite at most `MAX_USED_NOTES` of them.
MAX_PROMPT_NOTES = 8
MAX_PROMPT_QUESTIONS = 3
MAX_USED_NOTES = 2
# Prompt-facing names: self-explanatory, so prompts need no glossary. A reply about a manual
# edit is a fact in the player's words, not a position, and is never sent to a model.
PROMPT_NOTE_KINDS: Mapping[str, str] = {
    "confirmed_intent": "player_goal",
    "challenge_reason": "player_objection",
    "accepted": "accepted_ai_change",
    "rejected": "rejected_ai_change",
    "open_question": "your_open_question",
}
MAX_NOTE_TEXT = 240
MAX_CARRY_OVER_LINES = 3

_COORD_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"[（(]\s*(?:第\s*)?\d{1,2}\s*(?:行)?\s*[,，、]\s*(?:第\s*)?\d{1,2}\s*(?:列)?\s*[)）]"),
    re.compile(r"[（(]\s*(?:row|r)\s*\d{1,2}\s*[,，]\s*(?:column|col|c)\s*\d{1,2}\s*[)）]", re.I),
    re.compile(r"第\s*\d{1,2}\s*行\s*(?:、|和|与)?\s*第\s*\d{1,2}\s*列"),
    re.compile(r"第\s*\d{1,2}\s*[行列]"),
    re.compile(r"\b(?:at\s+)?row\s*\d{1,2}\s*,?\s*(?:column|col)\s*\d{1,2}\b", re.I),
    re.compile(r"\b(?:at\s+)?(?:row|column|col)\s*\d{1,2}\b", re.I),
)
_SPACE_RE = re.compile(r"[ \t]{2,}")
_SPACE_BEFORE_PUNCT_RE = re.compile(r"\s+([,，.。;；:：!！?？])")
_EMPTY_PAREN_RE = re.compile(r"[（(]\s*[)）]")


class NoteLike(Protocol):
    kind: str
    status: str
    origin_version_id: str
    origin_stage_number: int
    text: str


def clean_note_text(value: object) -> str:
    """Collapse whitespace, drop map coordinates, and bound the length of note text.

    Coordinates are dropped because a note outlives the map it was written on: a later Stage
    may have different tiles at the same position.
    """
    text = " ".join(str(value or "").split())
    for pattern in _COORD_PATTERNS:
        text = pattern.sub("", text)
    text = _EMPTY_PAREN_RE.sub("", text)
    text = _SPACE_BEFORE_PUNCT_RE.sub(r"\1", _SPACE_RE.sub(" ", text)).strip(" ,，;；:：")
    if len(text) > MAX_NOTE_TEXT:
        text = text[: MAX_NOTE_TEXT - 1].rstrip() + "…"
    return text


def version_lineage(version_id: str, parent_by_version: Mapping[str, str | None]) -> set[str]:
    """The version itself plus every ancestor reachable through parent links."""
    lineage: set[str] = set()
    cursor: str | None = version_id
    while cursor and cursor not in lineage:
        lineage.add(cursor)
        cursor = parent_by_version.get(cursor)
    return lineage


def is_note_carried(note: NoteLike, lineage: set[str]) -> bool:
    """Whether a note still applies to the Stage whose lineage is given."""
    if note.kind in MAP_BOUND_KINDS:
        return note.origin_version_id in lineage
    return True


def active_confirmed_intents[N: NoteLike](notes: Iterable[N]) -> list[N]:
    """Confirmed player intents still in force (they hold on every branch)."""
    return [n for n in notes if n.kind == "confirmed_intent" and n.status == "active"]


def carry_over_notes[N: NoteLike](
    notes: Iterable[N], *, stage_number: int, limit: int = MAX_CARRY_OVER_LINES
) -> list[N]:
    """Confirmed intents from earlier Stages to restate when a new Stage opens (newest last)."""
    earlier = [
        n for n in active_confirmed_intents(notes) if n.origin_stage_number < int(stage_number)
    ]
    return earlier[-limit:] if limit > 0 else []


def player_position_notes[N: NoteLike](
    notes: Iterable[N], *, lineage: set[str], kinds: frozenset[str] = PLAYER_POSITION_KINDS
) -> list[N]:
    """Active notes stating the player's own position that still hold on this lineage."""
    return [
        n
        for n in notes
        if n.kind in kinds and n.status == "active" and is_note_carried(n, lineage)
    ]


def select_prompt_notes[N: NoteLike](
    notes: Iterable[N],
    *,
    lineage: set[str],
    include_questions: bool,
    limit: int = MAX_PROMPT_NOTES,
    question_limit: int = MAX_PROMPT_QUESTIONS,
) -> list[N]:
    """Notes still in force on this lineage that a model may see (oldest first).

    The newest open questions (when included) are kept first, then the newest other notes up
    to `limit`; the original order is preserved.
    """
    eligible = [
        n
        for n in notes
        if n.kind in PROMPT_NOTE_KINDS and n.status == "active" and is_note_carried(n, lineage)
    ]
    questions = [n for n in eligible if n.kind == "open_question"] if include_questions else []
    questions = questions[-question_limit:] if question_limit > 0 else []
    others = [n for n in eligible if n.kind != "open_question"]
    room = max(limit - len(questions), 0)
    keep = {id(n) for n in [*questions, *(others[-room:] if room else [])]}
    return [n for n in eligible if id(n) in keep]


def prompt_note_texts(entries: Iterable[Mapping[str, object]]) -> list[str]:
    """Texts of compact prompt notes (for filtering requirement evidence that echoes them)."""
    return [str(entry.get("text") or "") for entry in entries if entry.get("text")]
