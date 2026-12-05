"""Phase-4 direction buttons: `presetDirection` starts a topic without model understanding.

The button decides the direction; the initial requirement is derived in code from the
direction layer, only tactics declared for that direction are preflighted, the model only
writes the A/B question and labels, and the entry (preset / free_text) is kept on the topic
and audited.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from server.core.clock import FakeClock
from server.core.grid import parse_grid
from server.domain.proposals.directions import preset_requirement_envelope
from server.domain.proposals.strategies import STRATEGY_BY_KIND
from server.llm.pipelines.binary import BinaryDiscoveryPipeline
from server.persistence.database import load_json
from tests.conftest import FakeLLMTransport, make_map_ops_json
from tests.server.test_policy2_lifecycle_regressions import _bootstrap_formal_stage1

PRESET_TEXT = "Make this level harder"

# No internal wall, no water: nothing can be removed, so no roomier option exists.
OPEN_ROWS: list[str] = [
    "############",
    "#..........#",
    "#..p..s..t.#",
    "#..........#",
    "#..........#",
    "#..........#",
    "#..........#",
    "#..........#",
    "#..........#",
    "############",
]


def _ask_from_menu(kwargs: dict[str, Any]) -> str:
    """Model reply that copies two verified options and writes its own labels."""
    payload = json.loads(kwargs["messages"][-1]["content"])
    options = payload["verifiedFeasibleOptions"]
    return json.dumps(
        {
            "action": "ask",
            "question": "Which way should it get harder?",
            "note": "",
            "branches": [
                {
                    "label": label,
                    "strategy": option["strategy"],
                    "promise": option["promise"],
                }
                for label, option in zip(
                    ("Block the current route", "Squeeze a corridor"), options[:2], strict=True
                )
            ],
            "planStrategies": [],
            "protectedEntities": [],
        }
    )


def _audit(bundle: Any, sid: str, event_type: str) -> list[dict[str, Any]]:
    with bundle.container.db.read_conn() as conn:
        rows = conn.execute(
            "SELECT payload_json FROM audit_events WHERE session_id = ? AND event_type = ? "
            "ORDER BY id",
            (sid, event_type),
        ).fetchall()
    return [load_json(row["payload_json"], {}) for row in rows]


def _topic_state(bundle: Any, sid: str) -> dict[str, Any]:
    topic = bundle.container.operational_repo.get_latest_topic(sid)
    assert topic is not None
    return dict(topic.state)


def test_preset_envelope_is_the_direction_requirement_bound_to_the_turn() -> None:
    turn = {"id": "t1", "content": "让这关变难一点"}
    envelope = preset_requirement_envelope("harder", turn, "zh-CN")
    (item,) = envelope["requirements"]
    assert (item["property"], item["relation"], item["strength"]) == (
        "solutionSteps",
        "increase",
        "goal",
    )
    assert item["sourceTurnId"] == "t1" and item["evidenceSpan"] == turn["content"]
    assert item["statement"] == "让关卡更难"
    roomier = preset_requirement_envelope("roomier", turn, "en")["requirements"][0]
    assert (roomier["property"], roomier["relation"]) == ("openBlocks", "increase")
    with pytest.raises(ValueError):
        preset_requirement_envelope("other", turn, "en")


@pytest.mark.asyncio
async def test_preset_direction_starts_topic_from_code_derived_requirement(
    app_bundle_factory,
) -> None:
    bundle = app_bundle_factory()
    async with bundle.client() as client:
        sid, v1 = await _bootstrap_formal_stage1(client)
        bundle.cocreation_transport.queue(_ask_from_menu)
        calls_before = len(bundle.cocreation_transport.calls)
        res = await client.post(
            f"/api/sessions/{sid}/messages",
            json={
                "content": PRESET_TEXT,
                "baseVersionId": v1,
                "idempotencyKey": "preset-harder-1",
                "requestProposal": True,
                "presetDirection": "harder",
                "action": "send",
            },
        )
        assert res.status_code == 200, res.text
        body = res.json()

        # One model call: no requirement understanding, only the A/B wording.
        calls = bundle.cocreation_transport.calls[calls_before:]
        assert len(calls) == 1
        prompt = json.loads(calls[0]["messages"][-1]["content"])
        assert prompt["topic"]["presetDirection"] == "harder"
        record = prompt["verifiedInitialRequirements"]
        assert [(r["property"], r["relation"]) for r in record["requirements"]] == [
            ("solutionSteps", "increase")
        ]
        assert "topic.presetDirection is set" in calls[0]["messages"][0]["content"]
        kinds = {option["promise"]["kind"] for option in prompt["verifiedFeasibleOptions"]}
        assert kinds and all("harder" in STRATEGY_BY_KIND[kind].serves for kind in kinds)

        user_turn = next(t for t in body["turns"] if t["role"] == "user")
        assert user_turn["content"] == PRESET_TEXT and user_turn["requestProposal"] is True
        question = body["turns"][-1]["guidance"]["proposalQuestion"]
        assert [c["label"] for c in question["choices"]] == [
            "Block the current route",
            "Squeeze a corridor",
        ]

        state = _topic_state(bundle, sid)
        assert state["entry"] == "preset" and state["direction"] == "harder"
        assert state["initialRequirements"]["requirements"][0]["relation"] == "increase"
        (requested,) = _audit(bundle, sid, "proposal_request_requested")
        assert requested["entry"] == "preset" and requested["direction"] == "harder"
        delivery = _audit(bundle, sid, "reply_delivery_outcome")[-1]
        assert delivery["entry"] == "preset" and delivery["direction"] == "harder"

        # The choice keeps the entry on the topic (state is rebuilt on every step).
        bundle.cocreation_transport.queue(
            json.dumps(
                {
                    "action": "plan",
                    "note": "",
                    "planStrategies": [],
                    "protectedEntities": [],
                }
            ),
            make_map_ops_json(),
            make_map_ops_json(),
        )
        chosen = await client.post(
            f"/api/sessions/{sid}/proposal-discovery/choices",
            json={
                "topicId": question["topicId"],
                "questionId": question["questionId"],
                "choiceId": question["choices"][0]["choiceId"],
                "baseVersionId": v1,
                "idempotencyKey": "preset-harder-choose",
            },
        )
        assert chosen.status_code == 200, chosen.text
        assert _topic_state(bundle, sid)["entry"] == "preset"
        assert _audit(bundle, sid, "reply_delivery_outcome")[-1]["entry"] == "preset"


@pytest.mark.asyncio
async def test_free_text_topic_is_audited_as_free_text(app_bundle_factory) -> None:
    from tests.conftest import make_binary_ask_json

    bundle = app_bundle_factory()
    async with bundle.client() as client:
        sid, v1 = await _bootstrap_formal_stage1(client)
        bundle.cocreation_transport.queue(make_binary_ask_json)
        res = await client.post(
            f"/api/sessions/{sid}/messages",
            json={
                "content": "Make center simpler",
                "baseVersionId": v1,
                "idempotencyKey": "free-1",
                "requestProposal": True,
                "action": "send",
            },
        )
        assert res.status_code == 200, res.text
        assert _topic_state(bundle, sid)["entry"] == "free_text"
        assert _audit(bundle, sid, "proposal_request_requested")[-1]["entry"] == "free_text"
        assert _audit(bundle, sid, "reply_delivery_outcome")[-1]["entry"] == "free_text"


@pytest.mark.asyncio
async def test_preset_direction_rejects_misuse_and_counts_in_idempotency(
    app_bundle_factory,
) -> None:
    bundle = app_bundle_factory()
    async with bundle.client() as client:
        sid, v1 = await _bootstrap_formal_stage1(client)
        base = {"content": PRESET_TEXT, "baseVersionId": v1, "action": "send"}
        no_toggle = await client.post(
            f"/api/sessions/{sid}/messages",
            json={**base, "idempotencyKey": "bad-1", "presetDirection": "harder"},
        )
        assert no_toggle.status_code == 400
        assert no_toggle.json()["code"] == "INVALID_PRESET_DIRECTION"
        unknown = await client.post(
            f"/api/sessions/{sid}/messages",
            json={
                **base,
                "idempotencyKey": "bad-2",
                "requestProposal": True,
                "presetDirection": "other",
            },
        )
        assert unknown.status_code == 400  # rejected by the request schema

        bundle.cocreation_transport.queue(_ask_from_menu)
        first = await client.post(
            f"/api/sessions/{sid}/messages",
            json={
                **base,
                "idempotencyKey": "preset-key",
                "requestProposal": True,
                "presetDirection": "harder",
            },
        )
        assert first.status_code == 200, first.text
        replay = await client.post(
            f"/api/sessions/{sid}/messages",
            json={
                **base,
                "idempotencyKey": "preset-key",
                "requestProposal": True,
                "presetDirection": "easier",
            },
        )
        assert replay.status_code == 409
        assert replay.json()["code"] == "IDEMPOTENCY_CONFLICT"


@pytest.mark.asyncio
async def test_preset_direction_without_verified_option_replies_without_model(
    app_bundle_factory,
) -> None:
    bundle = app_bundle_factory()
    async with bundle.client() as client:
        created = await client.post(
            "/api/sessions",
            json={
                "rows": OPEN_ROWS,
                "initialDraftMethod": "partial_completion",
                "language": "en",
                "idempotencyKey": "open-sess",
            },
        )
        assert created.status_code in (200, 201), created.text
        sid = created.json()["sessionId"]
        from tests.conftest import extract_hash_param

        await client.post(
            f"/api/sessions/{sid}/browser-access",
            json={
                "bootstrapToken": extract_hash_param(created.json()["launchUrl"], "bootstrap")
            },
        )
        vid = (
            await client.patch(f"/api/sessions/{sid}/language", json={"language": "en"})
        ).json()["currentVersionId"]
        calls_before = len(bundle.cocreation_transport.calls)
        res = await client.post(
            f"/api/sessions/{sid}/messages",
            json={
                "content": "Give it more open space",
                "baseVersionId": vid,
                "idempotencyKey": "preset-roomier",
                "requestProposal": True,
                "presetDirection": "roomier",
                "action": "send",
            },
        )
        assert res.status_code == 200, res.text
        assert len(bundle.cocreation_transport.calls) == calls_before
        reply = res.json()["turns"][-1]
        assert reply["guidance"]["replyType"] == "proposal_search_exhausted"
        state = _topic_state(bundle, sid)
        assert state["status"] == "retry_pending" and state["entry"] == "preset"
        assert state["retryAction"]["presetDirection"] == "roomier"
        delivery = _audit(bundle, sid, "reply_delivery_outcome")[-1]
        assert delivery["failureCode"] == "PROPOSAL_SEARCH_EXHAUSTED"
        assert delivery["direction"] == "roomier"


@pytest.mark.asyncio
async def test_known_direction_preflights_only_its_declared_tactics() -> None:
    turn = {"id": "t1", "content": "Give it more open space"}
    from server.application.dialogue.handlers.binary_discovery import _preset_requirements

    class _Version:
        rows = [
            "############",
            "#..........#",
            "#..p..s..t.#",
            "#....#.....#",
            "#....#@....#",
            "#..........#",
            "#.##.......#",
            "#..........#",
            "#..........#",
            "############",
        ]
        entity_bindings: dict[str, Any] = {}
        design_context: dict[str, Any] = {}

    record = _preset_requirements(_Version(), "cramped", [turn], "en")
    transport = FakeLLMTransport([_ask_from_menu, _ask_from_menu])
    pipeline = BinaryDiscoveryPipeline(transport, model="kimi-k2.6", clock=FakeClock())
    result = await pipeline.run_step(
        grid_or_rows=parse_grid(_Version.rows),
        initial_request=turn["content"],
        initial_designer_turns=[turn],
        verified_initial_requirements=record,
        direction="cramped",
        preset=True,
        language="en",
    )
    assert result.menu_stats["direction"] == "cramped"
    prompt = json.loads(transport.calls[0]["messages"][-1]["content"])
    kinds = {option["promise"]["kind"] for option in prompt["verifiedFeasibleOptions"]}
    assert kinds and kinds <= {"cramped", "narrow_corridor"}
    assert result.direction == "cramped"
