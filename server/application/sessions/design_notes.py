"""Application helpers that write and project session-level design notes.

Every writer runs inside the caller's write transaction, next to the player action it records,
and never calls a model. Notes are an auxiliary record: a note whose text comes out empty is
skipped and a `design_note_skipped` audit event (metadata only, no text) is appended, while the
player's action itself completes normally.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

from server.domain.notes import (
    MAX_REVIEW_NOTES,
    MAX_USED_NOTES,
    PROMPT_NOTE_KINDS,
    carry_over_notes,
    clean_note_text,
    is_note_carried,
    player_position_notes,
    select_prompt_notes,
    version_lineage,
)
from server.i18n.messages import format_note_change_summary, get_message
from server.persistence.models import DesignNoteRecord
from server.persistence.repositories.design_notes_ops import (
    set_design_note_status_tx,
    upsert_design_note_tx,
)

from .config import append_audit_event_tx


def _audit_skipped_note_tx(
    conn: sqlite3.Connection,
    *,
    session_id: str,
    kind: str,
    source_ref: str,
    reason: str,
    now_iso: str,
) -> None:
    append_audit_event_tx(
        conn,
        session_id,
        "design_note_skipped",
        {"kind": kind, "sourceRef": source_ref, "reason": reason},
        now_iso,
    )


def record_intent_feedback_tx(
    conn: sqlite3.Connection,
    *,
    session_id: str,
    version_id: str,
    stage_number: int,
    action: str,
    hypothesis_id: str,
    resolved_id: str,
    resolved_text: str,
    superseded_ids: Sequence[str],
    now_iso: str,
) -> None:
    """Mirror an orange-card confirm/revise/reject onto the confirmed-intent notes.

    Confirming or revising may supersede earlier confirmed intents the player chose to replace;
    their notes are marked superseded before the new wording is recorded. Rejecting a card
    withdraws any note made from it.
    """
    retired = [hypothesis_id, *superseded_ids]
    if action == "reject":
        set_design_note_status_tx(
            conn,
            session_id=session_id,
            kind="confirmed_intent",
            source_refs=retired,
            status="superseded",
            now_iso=now_iso,
        )
        return
    set_design_note_status_tx(
        conn,
        session_id=session_id,
        kind="confirmed_intent",
        source_refs=[ref for ref in retired if ref != resolved_id],
        status="superseded",
        now_iso=now_iso,
    )
    text = clean_note_text(resolved_text)
    if not text:
        _audit_skipped_note_tx(
            conn,
            session_id=session_id,
            kind="confirmed_intent",
            source_ref=resolved_id,
            reason="empty_text",
            now_iso=now_iso,
        )
        return
    upsert_design_note_tx(
        conn,
        session_id=session_id,
        kind="confirmed_intent",
        source_ref=resolved_id,
        text=text,
        origin_version_id=version_id,
        origin_stage_number=stage_number,
        now_iso=now_iso,
    )


def record_proposal_decision_tx(
    conn: sqlite3.Connection,
    *,
    session_id: str,
    proposal_id: str,
    decision: str,
    changes: Sequence[dict[str, Any]],
    language: str,
    origin_version_id: str,
    origin_stage_number: int,
    now_iso: str,
) -> None:
    """Record an accepted proposal on the new Stage, or a rejected one on its base Stage.

    The text is a coordinate-free tally built from the structured tile diff, never the
    player-facing verified-diff prose.
    """
    kind = "accepted" if decision == "accept" else "rejected"
    text = clean_note_text(format_note_change_summary(changes, language))
    if not text:
        _audit_skipped_note_tx(
            conn,
            session_id=session_id,
            kind=kind,
            source_ref=proposal_id,
            reason="empty_text",
            now_iso=now_iso,
        )
        return
    upsert_design_note_tx(
        conn,
        session_id=session_id,
        kind=kind,
        source_ref=proposal_id,
        text=text,
        origin_version_id=origin_version_id,
        origin_stage_number=origin_stage_number,
        now_iso=now_iso,
    )


def _upsert_or_skip_tx(
    conn: sqlite3.Connection,
    *,
    session_id: str,
    kind: str,
    source_ref: str,
    raw_text: object,
    origin_version_id: str,
    origin_stage_number: int,
    now_iso: str,
) -> None:
    text = clean_note_text(raw_text)
    if not text or not source_ref:
        _audit_skipped_note_tx(
            conn,
            session_id=session_id,
            kind=kind,
            source_ref=source_ref,
            reason="empty_text" if not text else "missing_source",
            now_iso=now_iso,
        )
        return
    upsert_design_note_tx(
        conn,
        session_id=session_id,
        kind=kind,
        source_ref=source_ref,
        text=text,
        origin_version_id=origin_version_id,
        origin_stage_number=origin_stage_number,
        now_iso=now_iso,
    )


def record_challenge_reason_tx(
    conn: sqlite3.Connection,
    *,
    session_id: str,
    challenge_id: str,
    reason: str,
    origin_version_id: str,
    origin_stage_number: int,
    now_iso: str,
) -> None:
    """Record the reason the player gave for challenging an AI proposal (latest wording wins)."""
    _upsert_or_skip_tx(
        conn,
        session_id=session_id,
        kind="challenge_reason",
        source_ref=challenge_id,
        raw_text=reason,
        origin_version_id=origin_version_id,
        origin_stage_number=origin_stage_number,
        now_iso=now_iso,
    )


def record_edit_response_tx(
    conn: sqlite3.Connection,
    *,
    session_id: str,
    disagreement_id: str,
    response_span: str,
    origin_version_id: str,
    origin_stage_number: int,
    now_iso: str,
) -> None:
    """Record, as a fact, that the player answered the AI's question about their manual edit.

    Engaging covers explaining, defending and reconsidering alike, so the note records no
    stance: its text is the player's own words (the verbatim evidence span the engagement was
    judged on), never the card's AI-written summary. It is bound to that map and is not a
    player position for conflict checks or challenge reviews.
    """
    _upsert_or_skip_tx(
        conn,
        session_id=session_id,
        kind="edit_response",
        source_ref=disagreement_id,
        raw_text=response_span,
        origin_version_id=origin_version_id,
        origin_stage_number=origin_stage_number,
        now_iso=now_iso,
    )


def record_open_question_tx(
    conn: sqlite3.Connection,
    *,
    session_id: str,
    turn_id: str,
    question: str,
    origin_version_id: str,
    origin_stage_number: int,
    now_iso: str,
) -> None:
    """Record a question the AI showed the player (keyed by the reply turn that asked it)."""
    _upsert_or_skip_tx(
        conn,
        session_id=session_id,
        kind="open_question",
        source_ref=turn_id,
        raw_text=question,
        origin_version_id=origin_version_id,
        origin_stage_number=origin_stage_number,
        now_iso=now_iso,
    )


def answer_open_questions_tx(
    conn: sqlite3.Connection, *, session_id: str, version_id: str, now_iso: str
) -> int:
    """Mark the AI's open questions on a Stage answered once the player engages its discussion.

    The AI only asks a follow-up question while a manual-edit discussion is open on that Stage,
    so the player's engaging reply answers them.
    """
    cur = conn.execute(
        "UPDATE design_notes SET status = 'answered', updated_at = ? "
        "WHERE session_id = ? AND kind = 'open_question' AND status = 'active' "
        "AND origin_version_id = ?",
        (now_iso, session_id, version_id),
    )
    return int(cur.rowcount or 0)


def set_open_question_status_tx(
    conn: sqlite3.Connection,
    *,
    session_id: str,
    note_id: str,
    action: str,
    now_iso: str,
) -> bool:
    """Ignore an unanswered question or restore an ignored one; False when already changed."""
    before, after = ("active", "ignored") if action == "ignore" else ("ignored", "active")
    cur = conn.execute(
        "UPDATE design_notes SET status = ?, updated_at = ? "
        "WHERE session_id = ? AND note_id = ? AND kind = 'open_question' AND status = ?",
        (after, now_iso, session_id, note_id, before),
    )
    return bool(cur.rowcount)


def carry_over_text(notes: Iterable[DesignNoteRecord], *, stage_number: int, language: str) -> str:
    """Deterministic "Carried over from Stage N: …" lines for a new Stage's opening."""
    return "\n".join(
        get_message(
            "notes.carry_over",
            language,
            stage=note.origin_stage_number,
            text=note.text,
        )
        for note in carry_over_notes(notes, stage_number=stage_number)
    )


def append_carry_over(body: str, carry_over: str) -> str:
    if not carry_over:
        return body
    return f"{body.rstrip()}\n\n{carry_over}" if body.strip() else carry_over


_DIRECTION_KINDS = frozenset({"confirmed_intent"})


def confirmed_directions(
    notes: Iterable[DesignNoteRecord], *, lineage: set[str]
) -> list[dict[str, Any]]:
    """Player positions that a manual edit is reviewed against.

    Only confirmed intents: accepted AI proposals are the applied AI diff, and a reply to an
    edit question records what the player said, not a direction.
    """
    return [
        {
            "id": note.note_id,
            "kind": "goal",
            "authority": "confirmed",
            "fact": note.text,
        }
        for note in player_position_notes(notes, lineage=lineage, kinds=_DIRECTION_KINDS)
    ]


def challenge_review_notes(
    notes: Iterable[DesignNoteRecord], *, lineage: set[str], exclude_source_ref: str
) -> list[DesignNoteRecord]:
    """The player's earlier positions for a challenge-reason review (newest last).

    Confirmed intents and earlier challenge reasons on this lineage; the challenge under
    review is excluded so the reason is not compared with itself.
    """
    return [
        note
        for note in player_position_notes(notes, lineage=lineage)
        if note.source_ref != exclude_source_ref
    ][-MAX_REVIEW_NOTES:]


def project_design_notes(
    notes: Iterable[DesignNoteRecord], *, lineage: set[str]
) -> list[dict[str, Any]]:
    """Public progress-drawer view of the session's notes for one Stage (oldest first)."""
    return [
        {
            "noteId": note.note_id,
            "kind": note.kind,
            "text": note.text,
            "originStageNumber": note.origin_stage_number,
            "status": note.status,
            "carried": is_note_carried(note, lineage),
            "createdAt": note.created_at,
            "updatedAt": note.updated_at,
        }
        for note in notes
        if note.status != "superseded" and note.kind != "open_question"
    ]


_QUESTION_STATUS = {"active": "unanswered", "answered": "answered", "ignored": "ignored"}


def project_question_records(notes: Iterable[DesignNoteRecord]) -> list[dict[str, Any]]:
    """Progress-drawer list of the questions the AI asked the player (oldest first)."""
    return [
        {
            "questionId": note.note_id,
            "question": note.text,
            "status": _QUESTION_STATUS.get(note.status, note.status),
            "askedAtStageNumber": note.origin_stage_number,
            "updatedAt": note.updated_at,
        }
        for note in notes
        if note.kind == "open_question"
    ]


@dataclass(frozen=True, slots=True)
class PromptNotes:
    """Compact notes for one model call, plus the prompt ids that map back to the notes."""

    entries: list[dict[str, Any]] = field(default_factory=list)
    by_ref: dict[str, DesignNoteRecord] = field(default_factory=dict)


def build_prompt_notes(
    notes: Iterable[DesignNoteRecord],
    *,
    lineage: set[str],
    with_ids: bool,
    include_questions: bool,
) -> PromptNotes:
    """Compact `{id?, stage, kind, text}` notes for a prompt (no bookkeeping fields).

    Replies that may cite notes get short ids (`n1`, `n2`, …); proposal prompts get none.
    """
    selected = select_prompt_notes(notes, lineage=lineage, include_questions=include_questions)
    entries: list[dict[str, Any]] = []
    by_ref: dict[str, DesignNoteRecord] = {}
    for index, note in enumerate(selected, start=1):
        entry: dict[str, Any] = {
            "stage": note.origin_stage_number,
            "kind": PROMPT_NOTE_KINDS[note.kind],
            "text": note.text,
        }
        if with_ids:
            ref = f"n{index}"
            entry = {"id": ref, **entry}
            by_ref[ref] = note
        entries.append(entry)
    return PromptNotes(entries, by_ref)


def proposal_prompt_notes(
    notes: Iterable[DesignNoteRecord], versions: Iterable[Any], version_id: str
) -> list[dict[str, Any]]:
    """Compact notes (no ids, no open questions) for proposal and binary-choice prompts."""
    lineage = version_lineage(version_id, {v.version_id: v.parent_version_id for v in versions})
    return build_prompt_notes(
        notes, lineage=lineage, with_ids=False, include_questions=False
    ).entries


def source_badge(note: DesignNoteRecord, *, relation: str) -> dict[str, Any]:
    """Public badge shown under a reply: where an earlier note it relied on came from."""
    return {
        "noteId": note.note_id,
        "kind": note.kind,
        "stage": note.origin_stage_number,
        "text": note.text,
        "relation": relation,
    }


@dataclass(frozen=True, slots=True)
class UsedNotes:
    """Server-validated `usedNotes`: badges for valid ids, plus counts for the audit."""

    badges: list[dict[str, Any]]
    offered: int
    valid: int
    ignored: int

    def audit(self) -> dict[str, int]:
        return {"offered": self.offered, "valid": self.valid, "ignored": self.ignored}


def resolve_used_notes(
    raw_refs: Sequence[str],
    prompt_notes: PromptNotes,
    *,
    skip_note_ids: Iterable[str] = (),
) -> UsedNotes:
    """Map a reply's optional `usedNotes` to badges; unknown or excess ids are only counted.

    An invalid id never fails the reply. `skip_note_ids` are notes the reply already restates
    deterministically (a new Stage's carry-over lines), so they get no second badge.
    """
    skip = set(skip_note_ids)
    badges: list[dict[str, Any]] = []
    seen: set[str] = set()
    valid = ignored = 0
    for raw in raw_refs:
        ref = str(raw).strip()
        if ref.isdigit():
            ref = f"n{ref}"
        if ref in seen:
            continue
        seen.add(ref)
        note = prompt_notes.by_ref.get(ref)
        if note is None or valid >= MAX_USED_NOTES:
            ignored += 1
            continue
        valid += 1
        if note.note_id not in skip:
            badges.append(source_badge(note, relation="used"))
    return UsedNotes(badges, len(prompt_notes.entries), valid, ignored)


def related_note_badge(
    related_index: int | None, review_notes: Sequence[DesignNoteRecord], relation: str
) -> dict[str, Any] | None:
    """Badge for the earlier note a challenge reason restates or relates to, if valid."""
    if relation not in {"primary", "secondary"} or related_index is None:
        return None
    if not 1 <= related_index <= len(review_notes):
        return None
    return source_badge(review_notes[related_index - 1], relation="related")
