"""Free-text routing failure falls back to ordinary chat (REPLY_RELIABILITY.md 回合理解).

Routing runs on its own slice of the request budget; when it fails with enough budget left,
the turn is answered by ordinary chat without a routing hint, audited as not full quality
and with the routing failures. Too little budget left, or chat itself failing, still ends in
a retryable error without an assistant turn.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from openai import APITimeoutError
from server.application.dialogue.orchestrator import (
    ROUTING_BUDGET_SECONDS,
    ROUTING_FALLBACK_MIN_REMAINING_SECONDS,
)
from server.persistence.database import load_json
from tests.conftest import make_chat_json
from tests.server.test_policy2_lifecycle_regressions import _bootstrap_formal_stage1

_REQ = httpx.Request("POST", "https://api.example.com/v1/chat/completions")
USER_TEXT = "I like the center of this level"


def _audit(bundle: Any, sid: str, event_type: str) -> list[dict[str, Any]]:
    with bundle.container.db.read_conn() as conn:
        rows = conn.execute(
            "SELECT payload_json FROM audit_events WHERE session_id = ? AND event_type = ? "
            "ORDER BY id",
            (sid, event_type),
        ).fetchall()
    return [load_json(row["payload_json"], {}) for row in rows]


def _send(sid: str, v1: str, key: str) -> dict[str, Any]:
    return {
        "content": USER_TEXT,
        "baseVersionId": v1,
        "idempotencyKey": key,
        "action": "send",
    }


@pytest.mark.asyncio
async def test_routing_failure_falls_back_to_ordinary_chat(app_bundle_factory) -> None:
    bundle = app_bundle_factory()
    async with bundle.client() as client:
        sid, v1 = await _bootstrap_formal_stage1(client)
        seen_timeouts: list[float | None] = []

        def _routing_timeout(kwargs: dict[str, Any]) -> str:
            seen_timeouts.append(kwargs.get("timeout_seconds"))
            raise APITimeoutError(request=_REQ)

        bundle.cocreation_transport.queue(
            _routing_timeout,
            _routing_timeout,
            make_chat_json("The center is nicely open.", evidence_span="the center"),
        )
        res = await client.post(f"/api/sessions/{sid}/messages", json=_send(sid, v1, "msg-fb-1"))
        assert res.status_code == 200, res.text
        turns = res.json()["turns"]
        assert turns[-1]["role"] == "assistant"
        assert turns[-1]["content"] == "The center is nicely open."
        assert turns[-2]["content"] == USER_TEXT
        # Routing stayed inside its own slice of the request budget.
        assert all(t is not None and t <= ROUTING_BUDGET_SECONDS for t in seen_timeouts)

        (outcome,) = [
            o for o in _audit(bundle, sid, "reply_delivery_outcome")
            if o.get("messageKey") == "msg-fb-1"
        ]
        assert outcome["task"] == "ordinary_chat"
        assert outcome["routingFallback"] == {"code": "UPSTREAM_TIMEOUT"}
        assert outcome["fullQualityPassed"] is False
        assert outcome["reliableBodyDelivered"] is True
        assert [(f["task"], f["code"]) for f in outcome["attemptFailures"]] == [
            ("turn_routing", "UPSTREAM_TIMEOUT"),
            ("turn_routing", "UPSTREAM_TIMEOUT"),
        ]

        # Idempotent replay returns the stored reply without another model call.
        calls = len(bundle.cocreation_transport.calls)
        again = await client.post(
            f"/api/sessions/{sid}/messages", json=_send(sid, v1, "msg-fb-1")
        )
        assert again.status_code == 200
        assert len(bundle.cocreation_transport.calls) == calls
        assert [t["turnId"] for t in again.json()["turns"]] == [t["turnId"] for t in turns]


@pytest.mark.asyncio
async def test_routing_failure_without_budget_for_chat_still_errors(app_bundle_factory) -> None:
    bundle = app_bundle_factory()
    async with bundle.client() as client:
        sid, v1 = await _bootstrap_formal_stage1(client)
        internal = bundle.settings.cocreation_llm_internal_deadline_seconds

        def _slow_routing_timeout(kwargs: dict[str, Any]) -> str:
            # Leave less than the fallback minimum of the request budget.
            bundle.clock.advance(internal - ROUTING_FALLBACK_MIN_REMAINING_SECONDS + 1)
            raise APITimeoutError(request=_REQ)

        bundle.cocreation_transport.queue(_slow_routing_timeout)
        res = await client.post(f"/api/sessions/{sid}/messages", json=_send(sid, v1, "msg-fb-2"))
        assert res.status_code in {503, 504}, res.text
        session = (await client.get(f"/api/sessions/{sid}")).json()
        assert not any(t.get("requestId") == "msg-fb-2" for t in session["turns"])
        assert not bundle.cocreation_transport.responses  # chat was never attempted


@pytest.mark.asyncio
async def test_chat_failure_after_routing_fallback_is_retryable_with_both_failures(
    app_bundle_factory,
) -> None:
    bundle = app_bundle_factory()
    async with bundle.client() as client:
        sid, v1 = await _bootstrap_formal_stage1(client)
        timeout = APITimeoutError(request=_REQ)
        bundle.cocreation_transport.queue(timeout, timeout, timeout, timeout, timeout)
        res = await client.post(f"/api/sessions/{sid}/messages", json=_send(sid, v1, "msg-fb-3"))
        assert res.status_code in {503, 504}, res.text
        assert res.json()["retryable"] is True
        session = (await client.get(f"/api/sessions/{sid}")).json()
        assert not any(t.get("requestId") == "msg-fb-3" for t in session["turns"])
        (failed,) = _audit(bundle, sid, "message_generation_failed")
        tasks = [f["task"] for f in failed["details"]["attemptFailures"]]
        assert tasks == ["turn_routing"] * 2 + ["ordinary_chat"] * 3
