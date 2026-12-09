"""Disagreement state on `revision_challenges` rows, for both disagreement kinds.

* `ai_revision_challenge`: the player challenged an AI proposal. Active while the row's status is
  one of `ACTIVE_CHALLENGE_STATUSES`; the reason/choice flow lives in the challenge handler.
* `human_edit`: the AI questioned the player's saved manual edit (LET'S DISCUSS card). The row is
  `active` until the player engages it (`acknowledged`) or the Stage moves on (`resolved`).

An active disagreement of either kind blocks proposals on its base version. The latest card
payload is kept on the row (`disagreement_json`); turn guidance and audit events still carry
their own copies for the transcript and the research dashboard.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable, Mapping
from typing import Any

from server.persistence.database import dump_json
from server.persistence.models import RevisionChallengeRecord
from server.persistence.repositories._mappers import row_to_challenge

AI_CHALLENGE = "ai_revision_challenge"
HUMAN_EDIT = "human_edit"

ACTIVE_CHALLENGE_STATUSES: frozenset[str] = frozenset(
    {
        "awaiting_reason",
        "awaiting_choice",
        "review_pending",
        "reason_review",
        "choice_pending",
    }
)
HUMAN_EDIT_ACTIVE = "active"


def is_active_disagreement(record: RevisionChallengeRecord) -> bool:
    if record.subject == HUMAN_EDIT:
        return record.status == HUMAN_EDIT_ACTIVE
    return record.status in ACTIVE_CHALLENGE_STATUSES


def find_active_disagreement(
    challenges: Iterable[RevisionChallengeRecord], version_id: str
) -> RevisionChallengeRecord | None:
    """Latest active disagreement (either kind) on `version_id`, if any."""
    found: RevisionChallengeRecord | None = None
    for record in challenges:
        if record.base_version_id == version_id and is_active_disagreement(record):
            found = record
    return found


def active_disagreement_payload(record: RevisionChallengeRecord | None) -> dict[str, Any] | None:
    """The active card payload of a disagreement row, with its status forced to `active`."""
    if record is None:
        return None
    return {**(record.disagreement or {}), "subject": record.subject, "status": "active"}


def find_active_disagreement_tx(
    conn: sqlite3.Connection, session_id: str, version_id: str
) -> RevisionChallengeRecord | None:
    rows = conn.execute(
        "SELECT * FROM revision_challenges WHERE session_id = ? AND base_version_id = ? "
        "ORDER BY created_at ASC, rowid ASC",
        (session_id, version_id),
    ).fetchall()
    return find_active_disagreement((row_to_challenge(r) for r in rows), version_id)


def record_human_edit_disagreement_tx(
    conn: sqlite3.Connection,
    *,
    session_id: str,
    version_id: str,
    review_turn_id: str,
    disagreement: Mapping[str, Any],
    now_iso: str,
) -> None:
    """Open a human-edit disagreement row keyed by its `disagreementId`.

    A human-edit disagreement has no proposal: both turn columns hold the review turn that
    raised the LET'S DISCUSS card, and `reviews_json` / `current_reason_turn_id` stay empty.
    """
    conn.execute(
        "INSERT INTO revision_challenges("
        "challenge_id, session_id, base_version_id, source_proposal_turn_id, "
        "challenge_turn_id, status, current_reason_turn_id, reviews_json, created_at, "
        "updated_at, subject, disagreement_json"
        ") VALUES (?, ?, ?, ?, ?, ?, NULL, '[]', ?, ?, ?, ?)",
        (
            str(disagreement["disagreementId"]),
            session_id,
            version_id,
            review_turn_id,
            review_turn_id,
            HUMAN_EDIT_ACTIVE,
            now_iso,
            now_iso,
            HUMAN_EDIT,
            dump_json(dict(disagreement)),
        ),
    )


def close_human_edit_disagreement_tx(
    conn: sqlite3.Connection,
    *,
    session_id: str,
    disagreement_id: str,
    status: str,
    disagreement: Mapping[str, Any],
    now_iso: str,
) -> bool:
    """Move an active human-edit disagreement to `acknowledged` or `resolved`.

    Returns False when the row is no longer active (already closed, or never opened).
    """
    cur = conn.execute(
        "UPDATE revision_challenges SET status = ?, disagreement_json = ?, updated_at = ? "
        "WHERE session_id = ? AND challenge_id = ? AND subject = ? AND status = ?",
        (
            status,
            dump_json(dict(disagreement)),
            now_iso,
            session_id,
            disagreement_id,
            HUMAN_EDIT,
            HUMAN_EDIT_ACTIVE,
        ),
    )
    return cur.rowcount > 0
