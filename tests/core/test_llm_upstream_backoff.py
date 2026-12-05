"""Upstream retry pacing, quota handling and overload fast-fail in call_structured."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

import httpx
import pytest
from openai import APIStatusError, APITimeoutError, RateLimitError
from pydantic import BaseModel
from server.core.clock import FakeClock
from server.core.llm_client import (
    DEGRADED_ATTEMPT_TIMEOUT_SECONDS,
    RETRY_AFTER_CAP_SECONDS,
    AsyncOpenAITransport,
    TransportResponse,
    UpstreamHealth,
    UpstreamLLMError,
    call_structured,
    upstream_retry_delay,
)

_REQ = httpx.Request("POST", "https://api.example.com/v1/chat/completions")


class SampleSchema(BaseModel):
    move_hint: str
    score: int


class FakeTransport:
    """Scripted transport; `clock` advances by each outcome's simulated latency."""

    def __init__(
        self,
        outcomes: Sequence[TransportResponse | Exception],
        *,
        clock: FakeClock,
        latency: float = 0.0,
        health: UpstreamHealth | None = None,
    ) -> None:
        self._outcomes = list(outcomes)
        self._clock = clock
        self._latency = latency
        self.timeouts: list[float | None] = []
        if health is not None:
            self.upstream_health = health

    async def complete(
        self,
        *,
        model: str,
        messages: Sequence[Mapping[str, Any]],
        response_format: Mapping[str, Any] | None = None,
        temperature: float = 0.0,
        max_tokens: int = 2048,
        timeout_seconds: float | None = None,
        extra_body: Mapping[str, Any] | None = None,
    ) -> TransportResponse:
        self.timeouts.append(timeout_seconds)
        self._clock.advance(self._latency)
        outcome = self._outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def _ok() -> TransportResponse:
    return TransportResponse(content=json.dumps({"move_hint": "ok", "score": 1}))


def _rate_limited(
    error_type: str = "engine_overloaded_error", retry_after: str | None = None
) -> RateLimitError:
    headers = {"retry-after": retry_after} if retry_after is not None else {}
    response = httpx.Response(429, headers=headers, request=_REQ)
    return RateLimitError(
        "rate limited", response=response, body={"type": error_type, "message": "busy"}
    )


def _server_error() -> APIStatusError:
    return APIStatusError(
        "overloaded", response=httpx.Response(503, request=_REQ), body={"type": "server_error"}
    )


async def _call(transport: FakeTransport, clock: FakeClock, **kwargs: Any) -> Any:
    params: dict[str, Any] = {
        "task": "ordinary_chat",
        "model": "m",
        "messages": [{"role": "user", "content": "hi"}],
        "response_model": SampleSchema,
        "max_attempts": 3,
        "clock": clock,
        "request_id": "req-backoff",
    }
    params.update(kwargs)
    return await call_structured(transport, **params)


async def test_rate_limit_waits_with_exponential_backoff_before_retrying() -> None:
    clock = FakeClock()
    transport = FakeTransport([_rate_limited(), _server_error(), _ok()], clock=clock)
    result = await _call(transport, clock, deadline=100.0)
    assert result.attempts_used == 3
    expected = [
        upstream_retry_delay(UpstreamLLMError("UPSTREAM_RATE_LIMIT", "x", retryable=True), i,
                             "req-backoff")
        for i in (0, 1)
    ]
    assert clock.sleep_calls == expected
    assert 1.0 <= expected[0] <= 1.25 and 2.0 <= expected[1] <= 2.5
    assert [f.as_record() for f in result.attempt_failures] == [
        {
            "task": "ordinary_chat",
            "attempt": 1,
            "code": "UPSTREAM_RATE_LIMIT",
            "providerErrorType": "engine_overloaded_error",
        },
        {
            "task": "ordinary_chat",
            "attempt": 2,
            "code": "UPSTREAM_SERVER_ERROR",
            "providerErrorType": "server_error",
        },
    ]


async def test_retry_after_header_is_honored_and_capped(
    caplog: pytest.LogCaptureFixture,
) -> None:
    clock = FakeClock()
    transport = FakeTransport(
        [_rate_limited(retry_after="3"), _rate_limited(retry_after="120"), _ok()], clock=clock
    )
    with caplog.at_level("WARNING", logger="server.core.llm_client"):
        await _call(transport, clock, deadline=100.0)
    assert clock.sleep_calls == [3.0, RETRY_AFTER_CAP_SECONDS]
    logged = " ".join(r.getMessage() for r in caplog.records)
    assert "provider_error_type=engine_overloaded_error" in logged
    assert "retry_after=3" in logged and "backoff=3s" in logged


async def test_no_retry_when_backoff_would_leave_too_little_budget() -> None:
    clock = FakeClock()
    transport = FakeTransport([_rate_limited(retry_after="6"), _ok()], clock=clock)
    with pytest.raises(UpstreamLLMError) as excinfo:
        await _call(transport, clock, deadline=10.0)
    assert excinfo.value.code == "UPSTREAM_RATE_LIMIT"
    assert clock.sleep_calls == []
    assert len(transport.timeouts) == 1


async def test_quota_exhausted_429_is_not_retried() -> None:
    clock = FakeClock()
    transport = FakeTransport(
        [_rate_limited(error_type="exceeded_current_quota_error"), _ok()], clock=clock
    )
    with pytest.raises(UpstreamLLMError) as excinfo:
        await _call(transport, clock, deadline=100.0)
    assert excinfo.value.code == "UPSTREAM_QUOTA_EXHAUSTED"
    assert excinfo.value.retryable is False
    assert len(transport.timeouts) == 1
    assert clock.sleep_calls == []


async def test_validation_retry_does_not_wait() -> None:
    clock = FakeClock()
    transport = FakeTransport([TransportResponse(content="not json"), _ok()], clock=clock)
    await _call(transport, clock, deadline=100.0)
    assert clock.sleep_calls == []


async def test_overload_switches_to_fast_fail_and_recovers() -> None:
    clock = FakeClock()
    health = UpstreamHealth()

    # One request's own repeated 429s do not trip the tracker.
    alone = FakeTransport(
        [_rate_limited(), _rate_limited(), _ok()], clock=clock, latency=30.0, health=health
    )
    result = await _call(alone, clock, deadline=116.0, attempt_timeout_seconds=55.0,
                         request_id="req-a")
    assert result.attempts_used == 3
    assert not health.is_degraded(clock.monotonic())

    # Slow 429s from two different requests (the 12/04 pattern) trip it: the second
    # request stops after its first failure instead of retrying.
    first = FakeTransport([_rate_limited(), _ok()], clock=clock, latency=30.0, health=health)
    await _call(first, clock, deadline=clock.monotonic() + 116.0,
                attempt_timeout_seconds=55.0, request_id="req-b")
    assert not health.is_degraded(clock.monotonic())  # the success cleared the record
    failing_b = FakeTransport(
        [_rate_limited(), _rate_limited()], clock=clock, latency=30.0, health=health
    )
    with pytest.raises(UpstreamLLMError):
        await _call(failing_b, clock, deadline=clock.monotonic() + 40.0,
                    attempt_timeout_seconds=55.0, request_id="req-c")
    failing_c = FakeTransport([_rate_limited(), _ok()], clock=clock, latency=5.0, health=health)
    with pytest.raises(UpstreamLLMError):
        await _call(failing_c, clock, deadline=clock.monotonic() + 116.0,
                    attempt_timeout_seconds=55.0, request_id="req-d")
    assert len(failing_c.timeouts) == 1
    assert health.is_degraded(clock.monotonic())

    # While degraded: attempts are capped and upstream failures are not retried.
    degraded = FakeTransport([APITimeoutError(request=_REQ), _ok()], clock=clock, health=health)
    with pytest.raises(UpstreamLLMError) as excinfo:
        await _call(degraded, clock, deadline=clock.monotonic() + 116.0,
                    attempt_timeout_seconds=55.0, request_id="req-e")
    assert excinfo.value.code == "UPSTREAM_TIMEOUT"
    assert degraded.timeouts == [DEGRADED_ATTEMPT_TIMEOUT_SECONDS]

    # Validation failures still get their repair retry while degraded, and a provider
    # response clears the overload record.
    repaired = FakeTransport(
        [TransportResponse(content="not json"), _ok()], clock=clock, health=health
    )
    result = await _call(repaired, clock, deadline=clock.monotonic() + 116.0,
                         attempt_timeout_seconds=55.0, request_id="req-f")
    assert result.attempts_used == 2
    assert not health.is_degraded(clock.monotonic())

    # After recovery the normal budget is back.
    normal = FakeTransport([_ok()], clock=clock, health=health)
    await _call(normal, clock, deadline=clock.monotonic() + 116.0, attempt_timeout_seconds=55.0)
    assert normal.timeouts == [55.0]


async def test_timeouts_at_the_degraded_cap_do_not_prolong_fast_fail() -> None:
    """A provider that is merely slow (~35 s) must not keep itself degraded."""
    clock = FakeClock()
    health = UpstreamHealth()
    health.record_overload(0.0, "req-x")
    health.record_overload(1.0, "req-y")
    assert health.is_degraded(1.0)

    # Two different requests time out at the 30 s cap; neither counts as a new overload.
    for index in range(2):
        capped = FakeTransport(
            [APITimeoutError(request=_REQ)], clock=clock, latency=30.0, health=health
        )
        with pytest.raises(UpstreamLLMError):
            await _call(capped, clock, deadline=clock.monotonic() + 116.0,
                        attempt_timeout_seconds=55.0, request_id=f"slow-{index}")
        assert capped.timeouts == [DEGRADED_ATTEMPT_TIMEOUT_SECONDS]
    # The window passed without fresh overloads: the full time limit is back.
    clock.advance(2.0)
    assert not health.is_degraded(clock.monotonic())
    slow_ok = FakeTransport([_ok()], clock=clock, latency=35.0, health=health)
    await _call(slow_ok, clock, deadline=clock.monotonic() + 116.0, attempt_timeout_seconds=55.0)
    assert slow_ok.timeouts == [55.0]


async def test_timeout_is_not_retried_with_less_time_than_it_had() -> None:
    """Routing-like budget: a 15 s timeout inside a 20 s slice is not retried."""
    clock = FakeClock()
    transport = FakeTransport([APITimeoutError(request=_REQ), _ok()], clock=clock, latency=15.0)
    with pytest.raises(UpstreamLLMError) as excinfo:
        await _call(transport, clock, deadline=20.0, attempt_timeout_seconds=15.0,
                    max_attempts=2, task="turn_routing")
    assert excinfo.value.code == "UPSTREAM_TIMEOUT"
    assert len(transport.timeouts) == 1


def test_upstream_health_window_expires_and_counts_distinct_requests() -> None:
    health = UpstreamHealth(window_seconds=60.0, threshold=2)
    assert health.record_overload(0.0, "a") is False
    assert health.record_overload(5.0, "a") is False  # same request again
    assert health.record_overload(10.0, "b") is True
    assert health.is_degraded(50.0)
    assert not health.is_degraded(75.0)  # request "a" fell out of the window


def test_production_transport_carries_upstream_health() -> None:
    transport = AsyncOpenAITransport(api_key="sk-test-12345678901234")
    assert isinstance(transport.upstream_health, UpstreamHealth)
