"""Transaction-scoped reads and writes for session-level design notes.

Notes are written only inside the caller's short `BEGIN IMMEDIATE` transaction, in the same
transaction as the player action that produced them, so a note never exists without its action.
"""

from __future__ import annotations

import sqlite3
import uuid
from collections.abc import Iterable

from ..models import DesignNoteRecord
from ._mappers import row_to_design_note


def list_design_notes_tx(conn: sqlite3.Connection, session_id: str) -> list[DesignNoteRecord]:
    rows = conn.execute(
        "SELECT * FROM design_notes WHERE session_id = ? ORDER BY created_at ASC, rowid ASC",
        (session_id,),
    ).fetchall()
    return [row_to_design_note(row) for row in rows]


def upsert_design_note_tx(
    conn: sqlite3.Connection,
    *,
    session_id: str,
    kind: str,
    source_ref: str,
    text: str,
    origin_version_id: str,
    origin_stage_number: int,
    now_iso: str,
    status: str = "active",
) -> DesignNoteRecord:
    """Insert a note, or refresh text and status of the note for the same action source.

    The origin Stage of an existing note never changes: it records where the note was made.
    """
    conn.execute(
        "INSERT INTO design_notes("
        "note_id, session_id, kind, text, origin_version_id, origin_stage_number, status, "
        "source_ref, created_at, updated_at"
        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(session_id, kind, source_ref) DO UPDATE SET "
        "text = excluded.text, status = excluded.status, updated_at = excluded.updated_at",
        (
            uuid.uuid4().hex,
            session_id,
            kind,
            text,
            origin_version_id,
            int(origin_stage_number),
            status,
            source_ref,
            now_iso,
            now_iso,
        ),
    )
    row = conn.execute(
        "SELECT * FROM design_notes WHERE session_id = ? AND kind = ? AND source_ref = ?",
        (session_id, kind, source_ref),
    ).fetchone()
    assert row is not None
    return row_to_design_note(row)


def set_design_note_status_tx(
    conn: sqlite3.Connection,
    *,
    session_id: str,
    kind: str,
    source_refs: Iterable[str],
    status: str,
    now_iso: str,
) -> int:
    """Set the status of the notes made from `source_refs`; returns the rows changed."""
    refs = [ref for ref in dict.fromkeys(source_refs) if ref]
    if not refs:
        return 0
    placeholders = ", ".join("?" for _ in refs)
    cur = conn.execute(
        "UPDATE design_notes SET status = ?, updated_at = ? "
        f"WHERE session_id = ? AND kind = ? AND status != ? AND source_ref IN ({placeholders})",
        (status, now_iso, session_id, kind, status, *refs),
    )
    return int(cur.rowcount or 0)
