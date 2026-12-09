"""Session-level design notes: schema upgrade, deterministic writers, carry-over and restore."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from server.application.sessions.design_notes import record_intent_feedback_tx
from server.application.sessions.disagreements import record_human_edit_disagreement_tx
from server.domain.errors import ConflictError
from server.domain.notes import clean_note_text
from server.i18n import format_note_change_summary
from server.persistence import SQLiteDatabase
from server.persistence.database import dump_json
from server.persistence.repositories.design_notes_ops import upsert_design_note_tx
from server.persistence.schema import SCHEMA_VERSION
from tests.server.test_cocreation_services import (
    ALT_ROWS,
    BASE_ROWS,
    _build_env,
    _extract_hash_param,
    _extract_turn_id,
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


def test_older_database_gains_notes_table_and_challenge_columns(tmp_path: Path) -> None:
    """A v1 database (no design_notes, no challenge subject columns) upgrades in place."""
    path = tmp_path / "old.sqlite3"
    SQLiteDatabase(path).initialize()
    raw = sqlite3.connect(path)
    raw.execute("DROP TABLE design_notes")
    raw.execute("ALTER TABLE revision_challenges DROP COLUMN subject")
    raw.execute("ALTER TABLE revision_challenges DROP COLUMN disagreement_json")
    raw.execute("PRAGMA user_version = 1")
    raw.commit()
    raw.close()

    SQLiteDatabase(path).initialize()

    raw = sqlite3.connect(path)
    tables = {r[0] for r in raw.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    columns = {r[1] for r in raw.execute("PRAGMA table_info(revision_challenges)")}
    version = raw.execute("PRAGMA user_version").fetchone()[0]
    raw.close()
    assert "design_notes" in tables
    assert {"subject", "disagreement_json"} <= columns
    assert version == SCHEMA_VERSION == 3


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


_REVIEW_OK = json.dumps(
    {
        "relation": "different",
        "merit": "reasonable",
        "reply": "You want to keep that wall because it shapes the route.",
        "comparison": "The reason protects central blocking.",
    }
)


def _review(relation: str, related_note: int | None) -> str:
    return json.dumps(
        {**json.loads(_REVIEW_OK), "relation": relation, "relatedNote": related_note}
    )


_REVISE_REQ = json.dumps(
    {
        "requirements": [
            {
                "component": "water",
                "property": "count",
                "relation": "decrease",
                "strength": "goal",
                "entities": [],
                "value": None,
                "unit": "none",
                "priorityEvidenceSpan": "",
                "focused": False,
                "sourceTurnId": "t",
                "evidenceSpan": "Try removing water instead",
                "statement": "Remove the water tile instead",
                "scope": "all",
            }
        ],
        "automaticBindings": [],
        "exactTransitions": [],
    }
)
_REVISE_PLAN = json.dumps(
    {
        "strategies": [
            {
                "effect": "reshape_water",
                "focus": {"row": 5, "column": 6, "radius": 1},
                "operators": ["remove_water"],
                "preserve": ["boxes", "targets", "player"],
                "editBudget": 1,
            }
        ]
    }
)
_REVISE_OPS = json.dumps(
    {
        "candidates": [
            {
                "strategyIndex": 1,
                "rationale": "Remove water",
                "operations": [
                    {"row": 5, "column": 6, "op": "remove_water", "from": "@", "to": "."}
                ],
            }
        ]
    }
)


async def _formal_stage_one(env: dict[str, Any]) -> tuple[str, str, str]:
    created = await env["lifecycle"].create_formal_session(
        rows=BASE_ROWS,
        initial_draft_method="partial_completion",
        language="en",
        idempotency_key="sess",
    )
    sid = created["sessionId"]
    access = (
        await env["lifecycle"].authorize_browser_access(
            sid, _extract_hash_param(created["launchUrl"], "bootstrap")
        )
    )["accessToken"]
    v1 = (await env["lifecycle"].update_language(sid, access, language="en"))["currentVersionId"]
    return sid, access, v1


def _review_payload(call: dict[str, Any]) -> dict[str, Any]:
    payload: dict[str, Any] = json.loads(call["messages"][-1]["content"])
    return payload


def _challenge_rows(env: dict[str, Any], sid: str) -> list[tuple[str, str, str | None]]:
    with env["db"].read_conn() as conn:
        rows = conn.execute(
            "SELECT subject, status, disagreement_json FROM revision_challenges "
            "WHERE session_id = ? ORDER BY created_at, rowid",
            (sid,),
        ).fetchall()
    return [
        (
            r["subject"],
            r["status"],
            (json.loads(r["disagreement_json"] or "null") or {}).get("status"),
        )
        for r in rows
    ]


async def test_challenge_branches_note_reasons_and_rejections(tmp_path: Path) -> None:
    """Reason → challenge_reason note; Yes keeps, exit cancels, No rejects the proposal."""
    env = _build_env(
        tmp_path,
        responses=[
            _REVIEW_OK,
            _review("primary", 2),
            _review("secondary", 9),
            lambda kw: _REVISE_REQ.replace('"t"', json.dumps(_extract_turn_id(kw, index=-1))),
            _REVISE_PLAN,
            _REVISE_OPS,
        ],
    )
    sid, access, v1 = await _formal_stage_one(env)
    with env["db"].write_tx() as conn:
        upsert_design_note_tx(
            conn,
            session_id=sid,
            kind="confirmed_intent",
            source_ref="hyp-1",
            text="Keep the center open",
            origin_version_id=v1,
            origin_stage_number=1,
            now_iso=env["clock"].utc_now(),
        )

    async def _challenge(proposal_id: str, key: str) -> dict[str, Any]:
        await env["orchestrator"].send_message(
            sid,
            access,
            base_version_id=v1,
            idempotency_key=f"{key}-start",
            action="challenge_revision",
            proposal_id=proposal_id,
            content="Wait",
        )
        sent = await env["orchestrator"].send_message(
            sid,
            access,
            base_version_id=v1,
            idempotency_key=f"{key}-reason",
            content=f"Reason {key}: the wall shapes the route",
        )
        reply: dict[str, Any] = sent["turns"][-1]
        return reply

    # A: reason, then "Yes" keeps the proposal (re-issued as a new pending proposal).
    _insert_pending_proposal(env, sid, v1, "p-a", "Remove wall", list(ALT_ROWS))
    reply_a = await _challenge("p-a", "a")
    assert "sourceNotes" not in reply_a["guidance"]  # 'different' relates to no note
    review_a = _review_payload(env["transport"].calls[-1])
    assert review_a["designNotes"] == ["Keep the center open"]
    assert "primaryHypothesis" not in review_a
    assert _challenge_rows(env, sid) == [("ai_revision_challenge", "awaiting_choice", "active")]
    with pytest.raises(ConflictError) as blocked:
        await env["proposal"].decide_proposal(
            sid, "p-a", access, decision="accept", base_version_id=v1, idempotency_key="acc-a"
        )
    assert blocked.value.code == "DISAGREEMENT_ACTIVE"
    chg_a = env["sessions_repo"].load_session_read_model(sid).challenges[0].challenge_id
    kept = await env["orchestrator"].send_message(
        sid,
        access,
        base_version_id=v1,
        idempotency_key="a-keep",
        action="continue_challenge",
        challenge_id=chg_a,
        challenge_choice="keep_proposal",
    )
    reissued = next(p["proposalId"] for p in kept["proposals"] if p["status"] == "pending")

    # B: reason, then exit; earlier reasons are compared, this challenge's own is not. The
    # note a 'primary' relation restates is shown as a badge under the review reply.
    reply_b = await _challenge(reissued, "b")
    assert reply_b["guidance"]["sourceNotes"] == [
        {
            "noteId": env["sessions_repo"].list_design_notes(sid)[1].note_id,
            "kind": "challenge_reason",
            "stage": 1,
            "text": "Reason a: the wall shapes the route",
            "relation": "related",
        }
    ]
    review_b = _review_payload(env["transport"].calls[-1])
    assert review_b["designNotes"] == [
        "Keep the center open",
        "Reason a: the wall shapes the route",
    ]
    await env["orchestrator"].send_message(
        sid, access, base_version_id=v1, idempotency_key="b-exit", exit_challenge=True
    )

    # C: reason, then "No" asks for a different proposal and rejects the challenged one.
    _insert_pending_proposal(env, sid, v1, "p-c", "Remove wall", list(ALT_ROWS))
    reply_c = await _challenge("p-c", "c")
    assert "sourceNotes" not in reply_c["guidance"]  # an out-of-range index only drops it
    await env["orchestrator"].send_message(
        sid,
        access,
        base_version_id=v1,
        idempotency_key="c-revise",
        action="continue_challenge",
        challenge_id=env["sessions_repo"].load_session_read_model(sid).challenges[-1].challenge_id,
        challenge_choice="revise_proposal",
        content="Try removing water instead",
    )

    # The proposal generated for "No" reads the recorded challenge reasons as player notes.
    requirement_call = next(
        call
        for call in reversed(env["transport"].calls)
        if "designerTurns" in json.loads(call["messages"][-1]["content"])
    )
    assert json.loads(requirement_call["messages"][-1]["content"])["designNotes"] == [
        {"stage": 1, "kind": "player_goal", "text": "Keep the center open"},
        {"stage": 1, "kind": "player_objection", "text": "Reason a: the wall shapes the route"},
        {"stage": 1, "kind": "player_objection", "text": "Reason b: the wall shapes the route"},
        {"stage": 1, "kind": "player_objection", "text": "Reason c: the wall shapes the route"},
    ]
    with env["db"].read_conn() as conn:
        reviews = [
            json.loads(r["reviews_json"])[-1]
            for r in conn.execute(
                "SELECT reviews_json FROM revision_challenges WHERE session_id = ? "
                "ORDER BY created_at, rowid",
                (sid,),
            )
        ]
    assert [(r["notesCompared"], r["relatedNoteId"] is not None) for r in reviews] == [
        (1, False),
        (2, True),
        (3, False),
    ]

    notes = [
        (n.kind, n.text, n.source_ref, n.origin_stage_number)
        for n in env["sessions_repo"].list_design_notes(sid)
    ]
    reason_refs = [
        c.challenge_id for c in env["sessions_repo"].load_session_read_model(sid).challenges
    ]
    assert notes == [
        ("confirmed_intent", "Keep the center open", "hyp-1", 1),
        ("challenge_reason", "Reason a: the wall shapes the route", reason_refs[0], 1),
        ("challenge_reason", "Reason b: the wall shapes the route", reason_refs[1], 1),
        ("challenge_reason", "Reason c: the wall shapes the route", reason_refs[2], 1),
        ("rejected", ALT_NOTE_TEXT, "p-c", 1),
    ]
    assert _challenge_rows(env, sid) == [("ai_revision_challenge", "resolved", "resolved")] * 3
    v1_ctx = env["sessions_repo"].get_version(sid, v1).design_context or {}
    assert "activeDisagreement" not in v1_ctx


async def test_review_without_notes_sends_no_notes_and_prompt_is_not_longer() -> None:
    from server.llm.prompts.understanding import (
        _CHALLENGE_REASON_SYSTEM,
        build_challenge_reason_messages,
    )

    messages = build_challenge_reason_messages(
        user_reason="The wall matters", proposal_summary="Remove wall", language="en"
    )
    payload = json.loads(messages[-1]["content"])
    assert set(payload) == {"responseLanguage", "userReason", "proposalSummary"}
    # The system prompt that compared against hypotheses was 838 characters long.
    assert len(_CHALLENGE_REASON_SYSTEM) <= 838


async def test_manual_save_resolves_open_human_edit_disagreement(tmp_path: Path) -> None:
    env = _build_env(tmp_path, responses=[])
    sid, access, v1 = await _formal_stage_one(env)
    with env["db"].write_tx() as conn:
        record_human_edit_disagreement_tx(
            conn,
            session_id=sid,
            version_id=v1,
            review_turn_id="review-1",
            disagreement={
                "status": "active",
                "subject": "human_edit",
                "disagreementId": "dis-1",
                "userPosition": "You opened the left wall",
                "aiPosition": "It shortens the route",
                "coreDisagreement": "Route length",
                "nextQuestion": "Why open it?",
            },
            now_iso=env["clock"].utc_now(),
        )
    payload = await env["read_model"].get_session_payload(sid)
    assert payload["interactionState"]["proposalBlocked"] is True
    assert payload["interactionState"]["disagreementId"] == "dis-1"

    await env["stage"].save_version(
        sid, access, base_version_id=v1, rows=list(ALT_ROWS), idempotency_key="save-2"
    )

    assert _challenge_rows(env, sid) == [("human_edit", "resolved", "resolved")]
    with env["db"].read_conn() as conn:
        resolved = [
            json.loads(r["payload_json"])
            for r in conn.execute(
                "SELECT payload_json FROM audit_events "
                "WHERE session_id = ? AND event_type = 'disagreement_resolved'",
                (sid,),
            )
        ]
    assert [r["disagreement"]["disagreementId"] for r in resolved] == ["dis-1"]
    assert env["sessions_repo"].list_design_notes(sid) == []
