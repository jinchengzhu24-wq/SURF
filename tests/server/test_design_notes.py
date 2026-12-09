"""Session-level design notes: schema upgrade, deterministic writers, carry-over and restore."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from server.application.sessions.design_notes import record_intent_feedback_tx
from server.domain.notes import clean_note_text
from server.i18n import format_note_change_summary
from server.persistence import SQLiteDatabase
from server.persistence.database import dump_json
from server.persistence.schema import SCHEMA_VERSION
from tests.server.test_cocreation_services import (
    ALT_ROWS,
    _build_env,
    _extract_hash_param,
    _opening_json,
    _routing_json,
)

# The demo Stage 1 map against ALT_ROWS, tallied without coordinates.
ALT_NOTE_TEXT = "removed wall ×1"


def _card_chat(card: str) -> str:
    return json.dumps(
        {
            "assistantMessage": "That direction makes sense to me.",
            "move": "clarify_intent",
            "intentDecision": {
                "classification": "candidate",
                "claims": [
                    {
                        "normalizedMeaning": card,
                        "subjectType": "space",
                        "subjectText": "center",
                        "attributeType": "clarity",
                        "attributeText": "openness",
                        "direction": "increase",
                        "degree": "neutral",
                        "aspect": "gameplay",
                        "scopeType": "region",
                        "scopeText": "center",
                        "evidenceSpan": card,
                    }
                ],
                "cardText": card,
            },
            "intentConfidence": "medium",
            "uiCues": [],
        }
    )


def test_version_one_database_gains_design_notes_table(tmp_path: Path) -> None:
    path = tmp_path / "old.sqlite3"
    SQLiteDatabase(path).initialize()
    raw = sqlite3.connect(path)
    raw.execute("DROP TABLE design_notes")
    raw.execute("PRAGMA user_version = 1")
    raw.commit()
    raw.close()

    SQLiteDatabase(path).initialize()

    raw = sqlite3.connect(path)
    tables = {r[0] for r in raw.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    version = raw.execute("PRAGMA user_version").fetchone()[0]
    raw.close()
    assert "design_notes" in tables
    assert version == SCHEMA_VERSION == 2


def test_note_text_drops_coordinates_and_is_bounded() -> None:
    assert clean_note_text("把 (4, 6) 的墙移走，让中间开阔") == "把 的墙移走，让中间开阔"
    assert clean_note_text("移除第4行第6列的墙") == "移除的墙"
    assert clean_note_text("Open the wall at row 4, column 6 please") == "Open the wall please"
    assert len(clean_note_text("x" * 500)) == 240


async def _confirm_card(
    env: dict[str, Any],
    sid: str,
    access: str,
    vid: str,
    key: str,
    text: str,
    *,
    action: str = "confirm",
    supersedes: tuple[str, ...] = (),
) -> str:
    sent = await env["orchestrator"].send_message(
        sid, access, base_version_id=vid, idempotency_key=f"msg-{key}", content=text
    )
    turn = next(t for t in reversed(sent["turns"]) if t["guidance"].get("intentState"))
    hyp_id = turn["guidance"]["intentState"]["hypothesisId"]
    await env["intent"].submit_intent_feedback(
        sid,
        hyp_id,
        access,
        action=action,  # type: ignore[arg-type]
        base_version_id=vid,
        source_turn_id=turn["turnId"],
        supersedes_ids=supersedes,
        idempotency_key=f"int-{key}",
    )
    return hyp_id


def _insert_pending_proposal(
    env: dict[str, Any], sid: str, vid: str, pid: str, summary: str, rows: list[str]
) -> None:
    with env["db"].write_tx() as conn:
        conn.execute(
            "INSERT INTO change_proposals(proposal_id, session_id, assistant_turn_id, "
            "base_version_id, status, proposal_json, created_at) "
            "VALUES (?, ?, ?, ?, 'pending', ?, ?)",
            (
                pid,
                sid,
                f"turn-{pid}",
                vid,
                dump_json({"summary": summary, "proposedRows": rows}),
                env["clock"].utc_now(),
            ),
        )


def _notes(payload: dict[str, Any], vid: str) -> list[tuple[str, str, int, bool]]:
    ctx = next(pc for pc in payload["progressContexts"] if pc["versionId"] == vid)
    return [
        (n["kind"], n["text"], n["originStageNumber"], n["carried"]) for n in ctx["designNotes"]
    ]


async def test_player_actions_write_notes_that_survive_restore(tmp_path: Path) -> None:
    env = _build_env(
        tmp_path,
        responses=[
            _routing_json("ordinary", evidence_span="Keep the center open"),
            _card_chat("Keep the center open"),
            _routing_json("ordinary", evidence_span="Keep the center open and quick"),
            _card_chat("Keep the center open and quick"),
            _routing_json("ordinary", evidence_span="Fill the corners"),
            _card_chat("Fill the corners"),
            _opening_json("Stage 2 has a wider lane."),
            _opening_json("Stage 3 is the first map again."),
        ],
    )
    created = await env["lifecycle"].create_demo_session(language="en", idempotency_key="demo")
    sid = created["sessionId"]
    access = (
        await env["lifecycle"].authorize_browser_access(
            sid, _extract_hash_param(created["launchUrl"], "bootstrap")
        )
    )["accessToken"]
    v1 = (await env["lifecycle"].update_language(sid, access, language="en"))["currentVersionId"]

    # Orange cards: confirm, then confirm a rewording that supersedes it, then reject a third.
    first = await _confirm_card(env, sid, access, v1, "a", "Keep the center open")
    await _confirm_card(
        env, sid, access, v1, "b", "Keep the center open and quick", supersedes=(first,)
    )
    await _confirm_card(env, sid, access, v1, "c", "Fill the corners", action="reject")

    # Rejecting a proposal is noted on its base Stage; accepting it on the new Stage.
    _insert_pending_proposal(env, sid, v1, "p-rej", "Fill the right pool", list(ALT_ROWS))
    await env["proposal"].decide_proposal(
        sid, "p-rej", access, decision="reject", base_version_id=v1, idempotency_key="d-rej"
    )
    _insert_pending_proposal(env, sid, v1, "p-acc", "Widen the middle lane", list(ALT_ROWS))
    accepted = await env["proposal"].decide_proposal(
        sid, "p-acc", access, decision="accept", base_version_id=v1, idempotency_key="d-acc"
    )
    v2 = accepted["currentVersionId"]
    assert _notes(accepted, v2) == [
        ("confirmed_intent", "Keep the center open and quick", 1, True),
        ("rejected", ALT_NOTE_TEXT, 1, True),
        ("accepted", ALT_NOTE_TEXT, 2, True),
    ]

    # The new Stage's opening restates the confirmed intent after the model's text.
    assessed = await env["stage"].assess_version(sid, v2, access, idempotency_key="as-2")
    opening = next(t for t in assessed["turns"] if t["versionId"] == v2)
    assert opening["content"] == (
        "Stage 2 has a wider lane.\n\nCarried over from Stage 1: Keep the center open and quick"
    )

    # Restoring Stage 1 keeps the intent; the Stage 2 acceptance is not carried over.
    restored = await env["stage"].restore_version(
        sid, v1, access, base_version_id=v2, idempotency_key="restore"
    )
    v3 = restored["currentVersionId"]
    assert _notes(restored, v3) == [
        ("confirmed_intent", "Keep the center open and quick", 1, True),
        ("rejected", ALT_NOTE_TEXT, 1, True),
        ("accepted", ALT_NOTE_TEXT, 2, False),
    ]
    reopened = await env["stage"].assess_version(sid, v3, access, idempotency_key="as-3")
    opening3 = next(t for t in reopened["turns"] if t["versionId"] == v3)
    assert opening3["content"].endswith("Carried over from Stage 1: Keep the center open and quick")

    with env["db"].read_conn() as conn:
        statuses = {
            (r["kind"], r["text"]): r["status"]
            for r in conn.execute(
                "SELECT kind, text, status FROM design_notes WHERE session_id = ?", (sid,)
            )
        }
    assert statuses == {
        ("confirmed_intent", "Keep the center open"): "superseded",
        ("confirmed_intent", "Keep the center open and quick"): "active",
        ("rejected", ALT_NOTE_TEXT): "active",
        ("accepted", ALT_NOTE_TEXT): "active",
    }


async def test_stage_one_opening_has_no_carry_over_line(tmp_path: Path) -> None:
    env = _build_env(tmp_path, responses=[_opening_json("Stage 1 ready.")])
    created = await env["lifecycle"].create_demo_session(language="en", idempotency_key="demo")
    sid = created["sessionId"]
    access = (
        await env["lifecycle"].authorize_browser_access(
            sid, _extract_hash_param(created["launchUrl"], "bootstrap")
        )
    )["accessToken"]
    v1 = (await env["lifecycle"].update_language(sid, access, language="en"))["currentVersionId"]
    assessed = await env["stage"].assess_version(sid, v1, access, idempotency_key="as-1")
    opening = next(t for t in assessed["turns"] if t["versionId"] == v1)
    assert "Carried over" not in opening["content"]


def test_note_change_summary_has_no_coordinates() -> None:
    changes = [
        {"x": 3, "y": 2, "before": "#", "after": "."},
        {"x": 4, "y": 2, "before": "@", "after": "."},
        {"x": 5, "y": 2, "before": ".", "after": "#"},
        {"x": 6, "y": 2, "before": ".", "after": "#"},
    ]
    assert format_note_change_summary(changes, "zh-CN") == (
        "移除 1 格墙、移除 1 格水面、新增 2 格墙"
    )
    assert format_note_change_summary(changes, "en") == (
        "removed wall ×1, removed water ×1, added wall ×2"
    )
    many = [{"x": x, "y": 1, "before": ".", "after": "@"} for x in range(10)]
    assert format_note_change_summary(many, "zh-CN") == "新增 10 格水面"
    assert format_note_change_summary([], "en") == ""


async def test_unwritable_note_is_skipped_and_audited(tmp_path: Path) -> None:
    """A note with no text never fails the player's action; it is skipped and audited."""
    env = _build_env(tmp_path, responses=[])
    created = await env["lifecycle"].create_demo_session(language="en", idempotency_key="demo")
    sid = created["sessionId"]
    access = (
        await env["lifecycle"].authorize_browser_access(
            sid, _extract_hash_param(created["launchUrl"], "bootstrap")
        )
    )["accessToken"]
    v1 = (await env["lifecycle"].update_language(sid, access, language="en"))["currentVersionId"]
    _insert_pending_proposal(env, sid, v1, "p-bad", "Broken proposal", [])
    rejected = await env["proposal"].decide_proposal(
        sid, "p-bad", access, decision="reject", base_version_id=v1, idempotency_key="d-bad"
    )
    assert next(p for p in rejected["proposals"] if p["proposalId"] == "p-bad")["status"] == (
        "rejected"
    )
    assert _notes(rejected, v1) == []
    with env["db"].read_conn() as conn:
        rows = conn.execute(
            "SELECT payload_json FROM audit_events "
            "WHERE session_id = ? AND event_type = 'design_note_skipped'",
            (sid,),
        ).fetchall()
    assert [json.loads(r["payload_json"]) for r in rows] == [
        {"kind": "rejected", "sourceRef": "p-bad", "reason": "empty_text"}
    ]

    with env["db"].write_tx() as conn:
        record_intent_feedback_tx(
            conn,
            session_id=sid,
            version_id=v1,
            stage_number=1,
            action="confirm",
            hypothesis_id="h-empty",
            resolved_id="h-empty",
            resolved_text="  ",
            superseded_ids=[],
            now_iso=env["clock"].utc_now(),
        )
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM design_notes WHERE session_id = ?", (sid,)
            ).fetchone()[0]
            == 0
        )
