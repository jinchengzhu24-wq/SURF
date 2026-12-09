"""Manual-edit review compares edits only against positions the designer took themselves."""

from __future__ import annotations

from server.application.sessions.design_notes import (
    challenge_review_notes,
    confirmed_directions,
)
from server.persistence.models import DesignNoteRecord


def _note(
    note_id: str, kind: str, text: str, status: str = "active", origin: str = "v1"
) -> DesignNoteRecord:
    return DesignNoteRecord(
        note_id=note_id,
        session_id="s1",
        kind=kind,
        text=text,
        origin_version_id=origin,
        origin_stage_number=1,
        status=status,
        source_ref=f"ref-{note_id}",
        created_at="2026-12-09T00:00:00Z",
        updated_at="2026-12-09T00:00:00Z",
    )


def test_accepted_ai_proposal_is_not_a_designer_direction() -> None:
    notes = [
        _note("n1", "accepted", "已核对实际改动（共 1 格）：水 → 地面。"),
        _note("n2", "confirmed_intent", "Keep the lower corridor open"),
        _note("n3", "confirmed_intent", "Old wording", status="superseded"),
        _note("n4", "rejected", "Fill the right pool"),
    ]

    directions = confirmed_directions(notes, lineage={"v1"})

    assert [d["fact"] for d in directions] == ["Keep the lower corridor open"]
    assert directions[0]["id"] == "n2"


def test_reply_about_a_manual_edit_is_not_a_direction() -> None:
    """A reply to the AI's edit question may be a reconsideration, so it is never a stance."""
    notes = [
        _note("n1", "confirmed_intent", "Keep the lower corridor open"),
        _note("n2", "edit_response", "You are right, let me rethink that wall"),
        _note("n3", "challenge_reason", "The pool should stay"),
    ]

    directions = confirmed_directions(notes, lineage={"v1"})
    review = [
        n.text for n in challenge_review_notes(notes, lineage={"v1"}, exclude_source_ref="none")
    ]

    assert [d["id"] for d in directions] == ["n1"]
    assert review == ["Keep the lower corridor open", "The pool should stay"]
