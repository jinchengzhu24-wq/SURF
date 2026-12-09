"""Application helpers that write and project session-level design notes.

Every writer runs inside the caller's write transaction, next to the player action it records,
and never calls a model. Notes are an auxiliary record: a note whose text comes out empty is
skipped and a `design_note_skipped` audit event (metadata only, no text) is appended, while the
player's action itself completes normally.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable, Sequence
from typing import Any

from server.domain.notes import (
    MAX_REVIEW_NOTES,
    carry_over_notes,
    clean_note_text,
    is_note_carried,
    player_position_notes,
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
) -> list[str]:
    """Texts of the player's earlier positions for a challenge-reason review (newest last).

    Confirmed intents and earlier challenge reasons on this lineage; the challenge under
    review is excluded so the reason is not compared with itself.
    """
    return [
        note.text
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
        if note.status != "superseded"
    ]
