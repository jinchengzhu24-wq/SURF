"""Design notes in model prompts: compact notes, optional `usedNotes`, badges, AI questions."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from server.application.sessions.design_notes import (
    build_prompt_notes,
    proposal_prompt_notes,
    resolve_used_notes,
)
from server.llm._schemas_tasks import ChallengeReasonReviewPayload
from server.llm.grounding import sanitize_visible_text
from server.llm.schemas import OrdinaryChatReplyPayload, StageOpeningPayload
from server.persistence.models import DesignNoteRecord
from server.persistence.repositories.design_notes_ops import upsert_design_note_tx
from tests.server.test_cocreation_services import (
    ALT_ROWS,
    BASE_ROWS,
    _build_env,
    _extract_hash_param,
    _opening_json,
    _routing_json,
    _seed_human_edit_disagreement,
)
from tests.server.test_design_notes import _insert_pending_proposal


def _note(
    note_id: str,
    kind: str,
    text: str,
    *,
    origin: str = "v1",
    stage: int = 1,
    status: str = "active",
) -> DesignNoteRecord:
    return DesignNoteRecord(
        note_id=note_id,
        session_id="s",
        kind=kind,
        text=text,
        origin_version_id=origin,
        origin_stage_number=stage,
        status=status,
        source_ref=f"src-{note_id}",
        created_at="2026-12-09T00:00:00Z",
        updated_at="2026-12-09T00:00:00Z",
    )


def _payload(call: dict[str, Any]) -> dict[str, Any]:
    payload: dict[str, Any] = json.loads(call["messages"][-1]["content"])
    return payload


def _chat_reply(msg: str, **extra: Any) -> str:
    return json.dumps(
        {
            "assistantMessage": msg,
            "move": "offer_perspective",
            "intentDecision": {"classification": "none", "claims": [], "cardText": ""},
            "uiCues": [],
            **extra,
        }
    )


def _audits(env: dict[str, Any], sid: str, event_type: str) -> list[dict[str, Any]]:
    with env["db"].read_conn() as conn:
        rows = conn.execute(
            "SELECT payload_json FROM audit_events WHERE session_id = ? AND event_type = ? "
            "ORDER BY rowid",
            (sid, event_type),
        ).fetchall()
    return [json.loads(r["payload_json"]) for r in rows]


async def _formal_session(env: dict[str, Any]) -> tuple[str, str, str]:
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


def _seed_note(env: dict[str, Any], sid: str, vid: str, kind: str, ref: str, text: str) -> None:
    with env["db"].write_tx() as conn:
        upsert_design_note_tx(
            conn,
            session_id=sid,
            kind=kind,
            source_ref=ref,
            text=text,
            origin_version_id=vid,
            origin_stage_number=1,
            now_iso=env["clock"].utc_now(),
        )


def test_prompt_notes_are_compact_bounded_and_branch_aware() -> None:
    notes = [
        *(_note(f"g{i}", "confirmed_intent", f"Goal {i}") for i in range(1, 8)),
        *(_note(f"q{i}", "open_question", f"Question {i}?") for i in range(1, 5)),
        _note("e1", "edit_response", "I opened it on purpose"),
        _note("old", "confirmed_intent", "Replaced goal", status="superseded"),
        _note("r1", "rejected", "removed wall ×1", origin="v-other"),
        _note("a1", "accepted", "added water ×1"),
    ]

    chat = build_prompt_notes(notes, lineage={"v1"}, with_ids=True, include_questions=True)

    # Eight at most: the newest three questions first, then the newest other notes.
    assert [e["text"] for e in chat.entries] == [
        "Goal 4",
        "Goal 5",
        "Goal 6",
        "Goal 7",
        "Question 2?",
        "Question 3?",
        "Question 4?",
        "added water ×1",
    ]
    assert chat.entries[0] == {"id": "n1", "stage": 1, "kind": "player_goal", "text": "Goal 4"}
    assert [e["id"] for e in chat.entries] == [f"n{i}" for i in range(1, 9)]
    assert {e["kind"] for e in chat.entries} == {
        "player_goal",
        "your_open_question",
        "accepted_ai_change",
    }
    # A reply about a manual edit is a fact, not a position: never sent to a model.
    assert all("on purpose" not in e["text"] for e in chat.entries)

    proposal = proposal_prompt_notes(
        notes,
        [type("V", (), {"version_id": "v1", "parent_version_id": None})()],
        "v1",
    )
    assert all(set(e) == {"stage", "kind", "text"} for e in proposal)
    assert "your_open_question" not in {e["kind"] for e in proposal}
    assert "removed wall ×1" not in {e["text"] for e in proposal}  # other branch


def test_used_notes_keep_valid_ids_and_only_count_the_rest() -> None:
    notes = [_note(f"g{i}", "confirmed_intent", f"Goal {i}") for i in range(1, 5)]
    prompt = build_prompt_notes(notes, lineage={"v1"}, with_ids=True, include_questions=True)

    used = resolve_used_notes(["n2", "n9", "2", "3", "n4"], prompt)

    assert [b["text"] for b in used.badges] == ["Goal 2", "Goal 3"]
    assert used.badges[0] == {
        "noteId": "g2",
        "kind": "confirmed_intent",
        "stage": 1,
        "text": "Goal 2",
        "relation": "used",
    }
    # n9 is unknown and n4 is over the limit of two; "2" repeats n2 and is skipped.
    assert used.audit() == {"offered": 4, "valid": 2, "ignored": 2}

    restated = resolve_used_notes(["n1", "n2"], prompt, skip_note_ids={"g1"})
    assert [b["noteId"] for b in restated.badges] == ["g2"]
    assert restated.audit() == {"offered": 4, "valid": 2, "ignored": 0}


def test_optional_note_fields_never_fail_validation() -> None:
    base = json.loads(_chat_reply("Sounds good."))
    for used in ({"n1": True}, ["n1", 2, {"id": "n3"}, True, None], "n1"):
        parsed = OrdinaryChatReplyPayload.model_validate({**base, "usedNotes": used})
        assert all(isinstance(ref, str | int) for ref in parsed.used_notes)
    # A habitual model-inferred memory patch is dropped, not rejected.
    patched = OrdinaryChatReplyPayload.model_validate(
        {**base, "designContextPatch": {"goals": [{"text": "x"}]}}
    )
    assert patched.used_notes == []
    opening = StageOpeningPayload.model_validate(
        {**json.loads(_opening_json("Ready.")), "usedNotes": [["n1"]]}
    )
    assert opening.used_notes == []

    review = {"relation": "primary", "merit": "reasonable", "comparison": "c", "reply": "r"}
    for raw, expected in (("n2", 2), (3, 3), ("abc", None), ([1], None), (True, None)):
        parsed_review = ChallengeReasonReviewPayload.model_validate({**review, "relatedNote": raw})
        assert parsed_review.related_note == expected
    # A leaked key is rewritten in the visible text instead of costing a retry.
    assert "designNotes" not in sanitize_visible_text("As your designNotes say.", "en")


async def test_ordinary_chat_cites_notes_with_a_source_badge(tmp_path: Path) -> None:
    env = _build_env(
        tmp_path,
        responses=[
            _routing_json("ordinary", evidence_span="lane"),
            _chat_reply(
                "Keeping the lane open fits what you asked for earlier.",
                usedNotes=["n1", "n7"],
                designContextPatch={"goals": [{"text": "Model guessed goal"}]},
            ),
        ],
    )
    sid, access, v1 = await _formal_session(env)
    _seed_note(env, sid, v1, "confirmed_intent", "hyp-1", "Keep the lane open")
    calls_before = len(env["transport"].calls)

    sent = await env["orchestrator"].send_message(
        sid, access, base_version_id=v1, idempotency_key="m1", content="What about the lane?"
    )

    # One routing call and one reply call: the bad id and leftover patch cost no retry.
    assert len(env["transport"].calls) - calls_before == 2
    prompt = _payload(env["transport"].calls[-1])
    assert "designContext" not in prompt
    assert prompt["stageNumber"] == 1
    assert prompt["designNotes"] == [
        {"id": "n1", "stage": 1, "kind": "player_goal", "text": "Keep the lane open"}
    ]
    assert prompt["conversation"][-1] == {
        "role": "user",
        "stage": 1,
        "content": "What about the lane?",
    }
    note_id = env["sessions_repo"].list_design_notes(sid)[0].note_id
    assert sent["turns"][-1]["guidance"]["sourceNotes"] == [
        {
            "noteId": note_id,
            "kind": "confirmed_intent",
            "stage": 1,
            "text": "Keep the lane open",
            "relation": "used",
        }
    ]
    outcome = _audits(env, sid, "reply_delivery_outcome")[-1]
    assert outcome["usedNotes"] == {"offered": 1, "valid": 1, "ignored": 1}
    ctx = env["sessions_repo"].get_version(sid, v1).design_context or {}
    assert not ctx.get("userGoals")  # model-inferred goals are no longer stored


async def test_stage_opening_badges_skip_notes_already_carried_over(tmp_path: Path) -> None:
    env = _build_env(
        tmp_path,
        responses=[
            json.dumps(
                {
                    **json.loads(_opening_json("Stage 2 widens the lane.")),
                    "usedNotes": ["n1", "n2"],
                }
            )
        ],
    )
    sid, access, v1 = await _formal_session(env)
    _seed_note(env, sid, v1, "confirmed_intent", "hyp-1", "Keep the lane open")
    _seed_note(env, sid, v1, "challenge_reason", "chg-1", "The pool slows the start")
    _insert_pending_proposal(env, sid, v1, "p-1", "Widen lane", list(ALT_ROWS))
    accepted = await env["proposal"].decide_proposal(
        sid, "p-1", access, decision="accept", base_version_id=v1, idempotency_key="acc"
    )
    v2 = accepted["currentVersionId"]

    assessed = await env["stage"].assess_version(sid, v2, access, idempotency_key="as-2")

    prompt = _payload(env["transport"].calls[-1])
    assert [(n["id"], n["kind"]) for n in prompt["designNotes"]] == [
        ("n1", "player_goal"),
        ("n2", "player_objection"),
        ("n3", "accepted_ai_change"),
    ]
    opening = next(t for t in assessed["turns"] if t["versionId"] == v2)
    assert opening["content"].endswith("Carried over from Stage 1: Keep the lane open")
    # The confirmed intent is already restated by the carry-over line: no second badge.
    assert [b["text"] for b in opening["guidance"]["sourceNotes"]] == ["The pool slows the start"]
    outcome = _audits(env, sid, "reply_delivery_outcome")[-1]
    assert outcome["usedNotes"] == {"offered": 3, "valid": 2, "ignored": 0}


async def test_ai_questions_become_notes_answered_by_engagement(tmp_path: Path) -> None:
    routing_unchanged = json.dumps(
        {
            **json.loads(_routing_json("ordinary", evidence_span="Hmm")),
            "humanEditEngagement": {"decision": "unchanged", "evidenceSpan": ""},
        }
    )
    routing_engage = json.dumps(
        {
            **json.loads(_routing_json("ordinary", evidence_span="I want a shorter route")),
            "humanEditEngagement": {
                "decision": "engage",
                "evidenceSpan": "I want a shorter route",
            },
        }
    )
    env = _build_env(
        tmp_path,
        responses=[
            routing_unchanged,
            _chat_reply(
                "The wall used to guard the push line.",
                followUpQuestion="What did you want the opened gap to do?",
            ),
            routing_engage,
            _chat_reply("A shorter route makes sense."),
        ],
    )
    sid, access, v1 = await _formal_session(env)
    _seed_human_edit_disagreement(
        env,
        sid,
        v1,
        {
            "disagreementId": "dis-1",
            "userPosition": "Removed a wall",
            "aiPosition": "Wall protected push line",
            "coreDisagreement": "Wall removal changes route",
            "nextQuestion": "Why remove it?",
        },
        "review-turn",
    )

    def _questions(payload: dict[str, Any]) -> list[tuple[str, str]]:
        ctx = next(pc for pc in payload["progressContexts"] if pc["versionId"] == v1)
        return [(q["question"], q["status"]) for q in ctx["questionRecords"]]

    asked = await env["orchestrator"].send_message(
        sid, access, base_version_id=v1, idempotency_key="m1", content="Hmm"
    )
    assert _questions(asked) == [("What did you want the opened gap to do?", "unanswered")]
    ctx = next(pc for pc in asked["progressContexts"] if pc["versionId"] == v1)
    assert all(n["kind"] != "open_question" for n in ctx["designNotes"])
    qid = ctx["questionRecords"][0]["questionId"]

    ignored = await env["intent"].submit_question_feedback(
        sid, qid, access, action="ignore", base_version_id=v1, idempotency_key="qf-1"
    )
    assert _questions(ignored) == [("What did you want the opened gap to do?", "ignored")]
    restored = await env["intent"].submit_question_feedback(
        sid, qid, access, action="restore", base_version_id=v1, idempotency_key="qf-2"
    )
    assert _questions(restored) == [("What did you want the opened gap to do?", "unanswered")]

    answered = await env["orchestrator"].send_message(
        sid,
        access,
        base_version_id=v1,
        idempotency_key="m2",
        content="I want a shorter route",
    )
    assert _questions(answered) == [("What did you want the opened gap to do?", "answered")]
    # The still-open question was offered to the reply that answered it.
    assert {"stage": 1, "kind": "your_open_question"}.items() <= _payload(
        env["transport"].calls[-1]
    )["designNotes"][0].items()


def test_reliability_report_counts_note_citations() -> None:
    from server.tools.reliability_report import render_text, summarize

    def _outcome(key: str, task: str, used: dict[str, int] | None) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "messageKey": key,
            "task": task,
            "reliableBodyDelivered": True,
            "attemptsUsed": 1,
            "attemptFailures": [],
        }
        if used is not None:
            payload["usedNotes"] = used
        return {
            "sessionId": "s1",
            "eventType": "reply_delivery_outcome",
            "createdAt": "2026-12-09T00:00:00Z",
            "payload": payload,
        }

    report = summarize(
        [
            _outcome("m1", "ordinary_chat", {"offered": 3, "valid": 1, "ignored": 1}),
            _outcome("m2", "ordinary_chat", {"offered": 2, "valid": 0, "ignored": 0}),
            _outcome("m3", "ordinary_chat", {"offered": 0, "valid": 0, "ignored": 0}),
            _outcome("m4", "stage_opening", {"offered": 1, "valid": 1, "ignored": 0}),
            _outcome("m5", "binary_discovery", None),
        ]
    )
    notes = report["usedNotes"]
    assert {k: notes[k] for k in ("repliesWithNotes", "repliesCiting", "validIds")} == {
        "repliesWithNotes": 3,
        "repliesCiting": 2,
        "validIds": 2,
    }
    assert notes["ignoredIds"] == 1
    assert notes["byTask"]["ordinary_chat"]["repliesWithNotes"] == 2
    assert "设计笔记引用：2/3 条带笔记的回复引用了笔记，有效 2 个，忽略 1 个" in render_text(report)
