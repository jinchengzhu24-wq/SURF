"""Shared async OpenAI-compatible transport and strict structured LLM caller."""

from __future__ import annotations

import hashlib
import inspect
import json
import logging
import re
import uuid
from collections import deque
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol, runtime_checkable

import httpx
from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AsyncOpenAI,
    RateLimitError,
)
from pydantic import BaseModel, ValidationError

from .clock import SYSTEM_CLOCK, Clock, remaining_seconds
from .settings import redact_secrets

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class AttemptFailure:
    """Error code of one failed structured-call attempt (no model text, safe to audit)."""

    task: str
    attempt: int
    code: str
    # Provider error `type` (e.g. Moonshot `engine_overloaded_error`) when the provider sent one.
    provider_error_type: str = ""

    def as_record(self) -> dict[str, Any]:
        record: dict[str, Any] = {"task": self.task, "attempt": self.attempt, "code": self.code}
        if self.provider_error_type:
            record["providerErrorType"] = self.provider_error_type
        return record


def attempt_failure_records(failures: Iterable[AttemptFailure]) -> list[dict[str, Any]]:
    """JSON-ready list for audit payloads."""
    return [failure.as_record() for failure in failures]


def attempt_failures_field(failures: Iterable[AttemptFailure]) -> dict[str, Any]:
    """`{"attemptFailures": [...]}` for audit payloads.

    Always present (empty list on a first-attempt success) so reports can tell records
    written with per-attempt tracking from older ones.
    """
    return {"attemptFailures": attempt_failure_records(failures)}


class LLMError(Exception):
    """Base structured LLM error carrying code and retryability."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        retryable: bool,
        request_id: str = "",
        attempts_used: int = 0,
        provider_status: int | None = None,
    ) -> None:
        super().__init__(message)
        self.code = str(code)
        self.retryable = bool(retryable)
        self.request_id = str(request_id)
        self.attempts_used = int(attempts_used)
        self.provider_status = provider_status
        # Every failed attempt of the structured call, including the final one when raised
        # by call_structured. Pipelines that make several calls concatenate these.
        self.attempt_failures: tuple[AttemptFailure, ...] = ()


_FIELD_TOKEN = re.compile(r"[^A-Za-z0-9_]")
_MAX_FIELD_ERRORS = 5
_RULE_QUOTED = re.compile(r"'([^']*)'|\"([^\"]*)\"")
_RULE_TOKEN = re.compile(r"[A-Za-z0-9_.#@-]{0,32}")
_RULE_NON_ASCII = re.compile(r"[^\x20-\x7e]+")
_RULE_MESSAGE_LIMIT = 120


def _rule_message(error: Mapping[str, Any], limit: int = _RULE_MESSAGE_LIMIT) -> str:
    """The broken rule of a custom validator (`value_error`), e.g. "unit cannot be 'none'
    when value=2 is set". The rules quote only enum values, tiles and coordinates; any quoted
    text that is not a short identifier and every non-ASCII run is masked, so a rule that
    ever echoes free text still cannot carry model or player words into the log."""
    if error.get("type") != "value_error":
        return ""
    message = str(error.get("msg") or "").removeprefix("Value error, ")
    message = _RULE_QUOTED.sub(
        lambda m: m.group(0)
        if _RULE_TOKEN.fullmatch(m.group(1) if m.group(1) is not None else m.group(2))
        else "'…'",
        message,
    )
    message = _RULE_NON_ASCII.sub("…", message)
    message = " ".join(message.replace(";", ",").replace("(", "[").replace(")", "]").split())
    return message[:limit]


def schema_error_text(exc: ValidationError) -> str:
    """`loc: message` for every error, never the input values pydantic prints by default.

    This is the MODEL_SCHEMA_INVALID message: it reaches the repair prompt, server.log and
    error bodies, so it must not carry model output (the repair prompt already quotes the
    model's own output separately). Custom-rule messages are masked like in
    `schema_error_fields`.
    """
    parts: list[str] = []
    for error in exc.errors(include_url=False, include_input=False):
        loc = ".".join(_FIELD_TOKEN.sub("", str(part))[:40] or "?" for part in error["loc"])
        message = _rule_message(error, limit=300) or str(error.get("msg") or "")
        parts.append(f"{loc or '<root>'}: {message}")
    return "; ".join(parts)


def schema_error_fields(exc: ValidationError) -> str:
    """`branches.0.promise:literal_error;…` from a pydantic error: locations and error
    types, never the offending values, so a log line cannot carry model or player text.
    Each location part is reduced to identifier characters and capped, because an
    `extra_forbidden` location is a key the model chose. A `value_error` (a custom rule)
    also names the rule: `requirements.0:value_error(delta 'decrease' requirement …)`."""
    parts: list[str] = []
    for error in exc.errors()[:_MAX_FIELD_ERRORS]:
        loc = ".".join(_FIELD_TOKEN.sub("", str(part))[:40] or "?" for part in error.get("loc", ()))
        part = f"{loc or '<root>'}:{_FIELD_TOKEN.sub('', str(error.get('type', '')))[:40]}"
        rule = _rule_message(error)
        parts.append(f"{part}({rule})" if rule else part)
    extra = len(exc.errors()) - _MAX_FIELD_ERRORS
    if extra > 0:
        parts.append(f"+{extra}")
    return ";".join(parts)


class LLMValidationError(LLMError):
    """Raised when model output is empty, truncated, malformed JSON, or invalid.

    `repair_hint` is extra guidance for the model's retry only (e.g. verified feasible
    options). It is appended to the repair prompt untruncated (up to its own cap) and is
    never part of the error message shown in logs or API responses.
    """

    def __init__(
        self,
        code: str,
        message: str,
        *,
        request_id: str = "",
        attempts_used: int = 0,
        repair_hint: str = "",
    ) -> None:
        super().__init__(
            code,
            message,
            retryable=True,
            request_id=request_id,
            attempts_used=attempts_used,
        )
        self.repair_hint = str(repair_hint or "")
        # Locations and error types only (never input values), for the retry log line.
        self.field_errors = ""


class UpstreamLLMError(LLMError):
    """Raised when the upstream OpenAI-compatible provider rejects or fails."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        retryable: bool,
        request_id: str = "",
        attempts_used: int = 0,
        provider_status: int | None = None,
        provider_error_type: str = "",
        retry_after_seconds: float | None = None,
    ) -> None:
        super().__init__(
            code,
            message,
            retryable=retryable,
            request_id=request_id,
            attempts_used=attempts_used,
            provider_status=provider_status,
        )
        self.provider_error_type = str(provider_error_type or "")
        self.retry_after_seconds = retry_after_seconds


class DeadlineExceededError(TimeoutError, LLMError):
    """Raised when the caller's monotonic deadline is exhausted."""

    def __init__(
        self,
        message: str = "LLM deadline exceeded.",
        *,
        request_id: str = "",
        attempts_used: int = 0,
    ) -> None:
        TimeoutError.__init__(self, message)
        LLMError.__init__(
            self,
            "DEADLINE_EXCEEDED",
            message,
            retryable=False,
            request_id=request_id,
            attempts_used=attempts_used,
        )


# Upstream retry pacing (REPLY_RELIABILITY.md "结构化重试"). Rate limits, 5xx and connection
# errors wait before the next attempt; timeouts already spent their time and validation
# failures retry at once with a repair prompt.
UPSTREAM_BACKOFF_SECONDS: tuple[float, ...] = (1.0, 2.0, 4.0)
UPSTREAM_BACKOFF_JITTER = 0.25
RETRY_AFTER_CAP_SECONDS = 8.0
# A retry is only worth making when this much budget is left after the wait.
UPSTREAM_RETRY_MIN_BUDGET_SECONDS = 5.0
_BACKOFF_CODES = frozenset(
    {"UPSTREAM_RATE_LIMIT", "UPSTREAM_SERVER_ERROR", "UPSTREAM_CONNECTION_ERROR"}
)
# Failures that count as provider overload for the fast-fail tracker.
_OVERLOAD_CODES = frozenset(
    {"UPSTREAM_RATE_LIMIT", "UPSTREAM_TIMEOUT", "UPSTREAM_SERVER_ERROR"}
)
# 429 bodies that mean "account out of credit", which waiting does not fix.
_QUOTA_ERROR_TYPES = frozenset({"exceeded_current_quota_error", "insufficient_quota"})

# Overload fast-fail: once overload failures from this many different requests fall within
# the window (and no success since), each attempt is capped and upstream failures are not
# retried inside the call, so a request answers within tens of seconds; the browser retries
# on its own schedule. A timeout hit at the degraded cap is not a new overload signal (a
# merely slow provider must not keep itself degraded), so the state ends when the window
# passes without fresh overloads or on any provider response.
OVERLOAD_WINDOW_SECONDS = 60.0
OVERLOAD_THRESHOLD = 2
DEGRADED_ATTEMPT_TIMEOUT_SECONDS = 30.0


class UpstreamHealth:
    """Recent overload failures of one provider transport (shared by all its calls).

    Only distinct request ids count toward the threshold, so one request's own retries
    cannot trip it. Timestamps come from the calling `Clock`, so tests drive it with
    `FakeClock`. Any completed provider response counts as recovery and clears the record.
    """

    def __init__(
        self,
        *,
        window_seconds: float = OVERLOAD_WINDOW_SECONDS,
        threshold: int = OVERLOAD_THRESHOLD,
    ) -> None:
        self.window_seconds = float(window_seconds)
        self.threshold = max(1, int(threshold))
        self._events: deque[tuple[float, str]] = deque()

    def _prune(self, now: float) -> None:
        while self._events and now - self._events[0][0] > self.window_seconds:
            self._events.popleft()

    def is_degraded(self, now: float) -> bool:
        self._prune(now)
        return len({request_id for _, request_id in self._events}) >= self.threshold

    def record_overload(self, now: float, request_id: str) -> bool:
        """Record one overload failure; True when this switches the provider to degraded."""
        was_degraded = self.is_degraded(now)
        self._events.append((now, str(request_id)))
        return not was_degraded and self.is_degraded(now)

    def record_success(self) -> None:
        self._events.clear()


def _parse_retry_after(value: str | None) -> float | None:
    """Seconds from a Retry-After header (HTTP-date form is ignored)."""
    if not value:
        return None
    try:
        seconds = float(str(value).strip())
    except ValueError:
        return None
    if seconds != seconds or seconds <= 0:  # NaN or non-positive
        return None
    return seconds


def upstream_retry_delay(err: UpstreamLLMError, retry_index: int, request_id: str) -> float:
    """Wait before upstream retry number `retry_index` (0-based); 0 for timeouts.

    Honors a provider Retry-After (capped); otherwise exponential steps with a jitter
    derived from the request id, so concurrent requests spread out but tests stay exact.
    """
    if err.code not in _BACKOFF_CODES:
        return 0.0
    if err.retry_after_seconds is not None:
        return min(RETRY_AFTER_CAP_SECONDS, float(err.retry_after_seconds))
    base = UPSTREAM_BACKOFF_SECONDS[min(retry_index, len(UPSTREAM_BACKOFF_SECONDS) - 1)]
    digest = hashlib.sha256(f"{request_id}:{retry_index}".encode()).digest()
    fraction = int.from_bytes(digest[:2], "big") / 0xFFFF
    return round(base * (1.0 + UPSTREAM_BACKOFF_JITTER * fraction), 3)


@dataclass(frozen=True, slots=True)
class TransportResponse:
    """Normalized completion payload returned by an LLMTransport."""

    content: str
    finish_reason: str = ""
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None


@runtime_checkable
class LLMTransport(Protocol):
    """Async completion transport protocol for production and fake test clients."""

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
    ) -> TransportResponse: ...


@dataclass(frozen=True, slots=True)
class StructuredCallResult[T: BaseModel]:
    """Validated result of a structured LLM call."""

    parsed: T
    raw_text: str
    model: str
    task: str
    attempts_used: int
    request_id: str
    latency_ms: int
    usage: dict[str, int | None] = field(default_factory=dict)
    # Attempts that failed before the successful one (empty on a first-attempt success).
    attempt_failures: tuple[AttemptFailure, ...] = ()


def _reject_non_finite_json_constant(constant: str) -> Any:
    raise ValueError(f"Non-finite JSON constant is not allowed: {constant}")


def _unwrap_single_json_fence(raw: str) -> str:
    """Strip a single outer Markdown ``` or ```json fence without regex scraping."""
    text = str(raw or "").strip()
    if not text:
        return text
    lines = text.splitlines()
    if (
        len(lines) >= 2
        and lines[0].strip().lower() in {"```", "```json"}
        and lines[-1].strip() == "```"
    ):
        return "\n".join(lines[1:-1]).strip()
    return text


def _sanitize_schema_name(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_-]", "_", str(name or "structured_output"))
    return cleaned[:64] or "structured_output"


def _provider_error_type(exc: APIStatusError) -> str:
    """Provider error `type` (falling back to `code`), clipped; never message text."""
    for value in (getattr(exc, "type", None), getattr(exc, "code", None)):
        if isinstance(value, str) and value.strip():
            return re.sub(r"[^A-Za-z0-9_.-]", "_", value.strip())[:64]
    return ""


def _classify_provider_exception(
    exc: Exception,
    *,
    request_id: str,
    attempts_used: int,
    secrets_to_redact: tuple[str, ...],
) -> UpstreamLLMError:
    if isinstance(exc, APITimeoutError):
        return UpstreamLLMError(
            "UPSTREAM_TIMEOUT",
            "LLM provider timed out.",
            retryable=True,
            request_id=request_id,
            attempts_used=attempts_used,
            provider_status=504,
        )
    if isinstance(exc, RateLimitError):
        error_type = _provider_error_type(exc)
        retry_after = _parse_retry_after(exc.response.headers.get("retry-after"))
        if error_type in _QUOTA_ERROR_TYPES:
            return UpstreamLLMError(
                "UPSTREAM_QUOTA_EXHAUSTED",
                "LLM provider account quota is exhausted.",
                retryable=False,
                request_id=request_id,
                attempts_used=attempts_used,
                provider_status=429,
                provider_error_type=error_type,
            )
        return UpstreamLLMError(
            "UPSTREAM_RATE_LIMIT",
            "LLM provider rate limited the request.",
            retryable=True,
            request_id=request_id,
            attempts_used=attempts_used,
            provider_status=429,
            provider_error_type=error_type,
            retry_after_seconds=retry_after,
        )
    if isinstance(exc, APIConnectionError):
        detail = redact_secrets(str(exc), secrets_to_redact)[:240]
        return UpstreamLLMError(
            "UPSTREAM_CONNECTION_ERROR",
            f"Could not connect to LLM provider: {detail}" if detail else "Connection error.",
            retryable=True,
            request_id=request_id,
            attempts_used=attempts_used,
        )
    if isinstance(exc, APIStatusError):
        status = int(getattr(exc, "status_code", 0) or 0) or None
        if status in {401, 403}:
            return UpstreamLLMError(
                "UPSTREAM_AUTHENTICATION_FAILED",
                f"LLM provider rejected credentials (HTTP {status}).",
                retryable=False,
                request_id=request_id,
                attempts_used=attempts_used,
                provider_status=status,
            )
        retryable = status == 429 or (status is not None and status >= 500)
        code = "UPSTREAM_SERVER_ERROR" if retryable else "UPSTREAM_REQUEST_REJECTED"
        detail = redact_secrets(str(exc), secrets_to_redact)[:240]
        msg = f"LLM provider returned HTTP {status or 'error'}: {detail}".strip()
        return UpstreamLLMError(
            code,
            msg,
            retryable=retryable,
            request_id=request_id,
            attempts_used=attempts_used,
            provider_status=status,
            provider_error_type=_provider_error_type(exc),
            retry_after_seconds=(
                _parse_retry_after(exc.response.headers.get("retry-after"))
                if retryable
                else None
            ),
        )
    if isinstance(exc, httpx.TimeoutException):
        return UpstreamLLMError(
            "UPSTREAM_TIMEOUT",
            "HTTP transport timed out.",
            retryable=True,
            request_id=request_id,
            attempts_used=attempts_used,
            provider_status=504,
        )
    if isinstance(exc, httpx.TransportError):
        detail = redact_secrets(str(exc), secrets_to_redact)[:240]
        return UpstreamLLMError(
            "UPSTREAM_CONNECTION_ERROR",
            f"HTTP transport error: {detail}" if detail else "HTTP transport error.",
            retryable=True,
            request_id=request_id,
            attempts_used=attempts_used,
        )
    raise exc


class AsyncOpenAITransport:
    """AsyncOpenAI transport sharing one httpx.AsyncClient per (base_url, api_key).

    Designed for FastAPI async lifespans: never calls asyncio.run() and spawns no
    daemon threads. Call `await transport.close()` on shutdown.
    """

    def __init__(
        self,
        *,
        api_key: str = "",
        base_url: str = "https://api.openai.com/v1",
        default_timeout_seconds: float = 60.0,
        max_connections: int = 40,
        max_keepalive_connections: int = 20,
        keepalive_expiry: float = 60.0,
        response_format_mode: Literal["json_schema", "json_object", "prompt_only"] = "json_schema",
        default_extra_body: Mapping[str, Any] | None = None,
        fixed_temperature: float | None = None,
        use_max_completion_tokens: bool = False,
    ) -> None:
        self.default_api_key = str(api_key or "").strip()
        self.default_base_url = str(base_url or "").strip()
        self.default_timeout_seconds = max(0.1, float(default_timeout_seconds))
        self.response_format_mode: Literal["json_schema", "json_object", "prompt_only"] = (
            response_format_mode
        )
        self.default_extra_body: dict[str, Any] | None = (
            dict(default_extra_body) if default_extra_body is not None else None
        )
        self.fixed_temperature: float | None = (
            float(fixed_temperature) if fixed_temperature is not None else None
        )
        self.use_max_completion_tokens = bool(use_max_completion_tokens)
        self._limits = httpx.Limits(
            max_connections=max_connections,
            max_keepalive_connections=max_keepalive_connections,
            keepalive_expiry=keepalive_expiry,
        )
        self._clients: dict[tuple[str, str], tuple[AsyncOpenAI, httpx.AsyncClient]] = {}
        # Overload tracker shared by every call_structured on this provider.
        self.upstream_health = UpstreamHealth()

    @property
    def cached_client_count(self) -> int:
        return len(self._clients)

    def get_client(
        self,
        *,
        base_url: str | None = None,
        api_key: str | None = None,
    ) -> AsyncOpenAI:
        resolved_base_url = str(base_url if base_url is not None else self.default_base_url).strip()
        resolved_api_key = str(api_key if api_key is not None else self.default_api_key).strip()
        if not resolved_api_key:
            raise UpstreamLLMError(
                "CONFIGURATION_ERROR",
                "LLM API key is missing.",
                retryable=False,
            )
        key = (resolved_base_url, resolved_api_key)
        cached = self._clients.get(key)
        if cached is not None:
            return cached[0]

        http_client = httpx.AsyncClient(limits=self._limits)
        client = AsyncOpenAI(
            api_key=resolved_api_key,
            base_url=resolved_base_url,
            timeout=self.default_timeout_seconds,
            max_retries=0,
            http_client=http_client,
        )
        self._clients[key] = (client, http_client)
        return client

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
        base_url: str | None = None,
        api_key: str | None = None,
    ) -> TransportResponse:
        client = self.get_client(base_url=base_url, api_key=api_key)
        if timeout_seconds is not None:
            secs = max(0.001, float(timeout_seconds))
            scoped = client.with_options(
                timeout=httpx.Timeout(secs, connect=min(10.0, secs))
            )
        else:
            scoped = client

        effective_temperature = (
            self.fixed_temperature if self.fixed_temperature is not None else float(temperature)
        )
        token_limit = max(1, int(max_tokens))
        token_param = "max_completion_tokens" if self.use_max_completion_tokens else "max_tokens"
        kwargs: dict[str, Any] = {
            "model": model,
            "messages": [dict(m) for m in messages],
            "temperature": effective_temperature,
            token_param: token_limit,
            "stream": False,
        }
        if response_format is not None:
            kwargs["response_format"] = dict(response_format)
        merged_extra_body: dict[str, Any] = (
            dict(self.default_extra_body) if self.default_extra_body is not None else {}
        )
        if extra_body is not None:
            merged_extra_body.update(extra_body)
        if merged_extra_body:
            kwargs["extra_body"] = merged_extra_body

        response = await scoped.chat.completions.create(**kwargs)
        choices = getattr(response, "choices", None)
        if not choices:
            raise LLMValidationError(
                "MODEL_EMPTY_RESPONSE",
                "The model returned no completion choices.",
            )
        choice = choices[0]
        message = getattr(choice, "message", None)
        content = getattr(message, "content", None)
        usage = getattr(response, "usage", None)
        return TransportResponse(
            content=str(content or ""),
            finish_reason=str(getattr(choice, "finish_reason", "") or ""),
            prompt_tokens=getattr(usage, "prompt_tokens", None),
            completion_tokens=getattr(usage, "completion_tokens", None),
            total_tokens=getattr(usage, "total_tokens", None),
        )

    async def close(self) -> None:
        clients = list(self._clients.values())
        self._clients.clear()
        for client, http_client in clients:
            try:
                await client.close()
            finally:
                if not http_client.is_closed:
                    await http_client.aclose()


_MAX_REPAIR_HINT_CHARS = 4000


def _build_repair_messages(
    original_messages: Sequence[Mapping[str, Any]],
    raw_content: str,
    validation_error: str,
    *,
    error_code: str = "",
    repair_hint: str = "",
) -> list[dict[str, Any]]:
    hint = f"\n{repair_hint[:_MAX_REPAIR_HINT_CHARS]}" if repair_hint else ""
    repaired = [dict(message) for message in original_messages]
    if error_code == "MODEL_OUTPUT_TRUNCATED":
        if raw_content:
            snippet = f"{raw_content[:200]}..." if len(raw_content) > 200 else raw_content
            repaired.append(
                {
                    "role": "assistant",
                    "content": f"[truncated output ({len(raw_content)} chars): {snippet}]",
                }
            )
        repaired.append(
            {
                "role": "user",
                "content": (
                    "Your previous JSON response was truncated at max_tokens "
                    f"({len(raw_content)} chars). Keep every text field concise and compact, "
                    "avoid verbose explanations, and output one complete, closed, valid JSON "
                    "object matching the required schema only. "
                    f"Validation error: {validation_error[:400]}{hint}"
                ),
            }
        )
        return repaired
    if raw_content:
        repaired.append({"role": "assistant", "content": raw_content})
    repaired.append(
        {
            "role": "user",
            "content": (
                "Your previous JSON response failed schema or domain validation. "
                "Return valid JSON matching the required schema only. "
                f"Validation error: {validation_error[:800]}{hint}"
            ),
        }
    )
    return repaired


def _strip_schema_titles(node: Any) -> Any:
    """Recursively strip noisy JSON Schema 'title' metadata while preserving property names."""
    if isinstance(node, list):
        return [_strip_schema_titles(item) for item in node]
    if not isinstance(node, dict):
        return node
    out: dict[str, Any] = {}
    for key, value in node.items():
        if key == "title":
            continue
        if key in {"properties", "$defs", "definitions"} and isinstance(value, dict):
            out[key] = {
                child_name: _strip_schema_titles(child_schema)
                for child_name, child_schema in value.items()
            }
        else:
            out[key] = _strip_schema_titles(value)
    return out


def _normalize_strict_json_schema(node: Any) -> Any:
    """Ensure every object node satisfies OpenAI strict json_schema rules."""
    if isinstance(node, list):
        return [_normalize_strict_json_schema(item) for item in node]
    if not isinstance(node, dict):
        return node
    out: dict[str, Any] = {}
    for key, value in node.items():
        if key == "discriminator":
            continue
        target_key = "anyOf" if key == "oneOf" else key
        if key in {"properties", "$defs", "definitions"} and isinstance(value, dict):
            out[target_key] = {
                child_name: _normalize_strict_json_schema(child_schema)
                for child_name, child_schema in value.items()
            }
        elif target_key == "anyOf" and target_key in out and isinstance(out[target_key], list):
            normalized = _normalize_strict_json_schema(value)
            if isinstance(normalized, list):
                out[target_key] = [*out[target_key], *normalized]
            else:
                out[target_key].append(normalized)
        else:
            out[target_key] = _normalize_strict_json_schema(value)
    if isinstance(out.get("properties"), dict):
        out["additionalProperties"] = False
        existing_req = list(out.get("required") or [])
        req_set = set(existing_req)
        for prop_name in out["properties"]:
            if prop_name not in req_set:
                existing_req.append(prop_name)
                req_set.add(prop_name)
        out["required"] = existing_req
    return out


def _strip_discriminators(node: Any) -> Any:
    """Show discriminated unions as plain anyOf in prompt-injected schemas.

    Validation still uses the discriminator (precise per-variant errors); the model only needs
    each variant's `kind` const, so the prompt stays free of mapping noise.
    """
    if isinstance(node, list):
        return [_strip_discriminators(item) for item in node]
    if not isinstance(node, dict):
        return node
    out: dict[str, Any] = {}
    for key, value in node.items():
        if key == "discriminator":
            continue
        if key in {"properties", "$defs", "definitions"} and isinstance(value, dict):
            out[key] = {name: _strip_discriminators(child) for name, child in value.items()}
        else:
            out["anyOf" if key == "oneOf" else key] = _strip_discriminators(value)
    return out


def _prepare_schema_for_mode(schema: dict[str, Any], mode: str) -> dict[str, Any]:
    """Normalize a Pydantic JSON schema for the active response_format_mode."""
    if mode in {"json_object", "prompt_only"}:
        return dict(_strip_discriminators(_strip_schema_titles(schema)))
    return dict(_normalize_strict_json_schema(schema))


def _append_schema_to_messages(
    messages: Sequence[Mapping[str, Any]],
    schema: Mapping[str, Any],
) -> list[dict[str, Any]]:
    compact_schema = json.dumps(schema, ensure_ascii=False, separators=(",", ":"))
    instruction = (
        "\n\nReturn a single valid JSON object matching this exact JSON Schema "
        "(use the exact property names, types, and enums; include all required fields "
        "and add no extra keys):\n"
        f"{compact_schema}"
    )
    updated = [dict(message) for message in messages]
    for message in updated:
        if str(message.get("role") or "") == "system":
            existing = str(message.get("content") or "")
            message["content"] = f"{existing}{instruction}" if existing else instruction.lstrip()
            return updated
    updated.insert(0, {"role": "system", "content": instruction.lstrip()})
    return updated


async def call_structured[T: BaseModel](
    transport: LLMTransport,
    *,
    task: str,
    model: str,
    messages: Sequence[Mapping[str, Any]],
    response_model: type[T],
    validator: Callable[[T], T | None | Awaitable[T | None]] | None = None,
    deadline: float | None = None,
    max_attempts: int = 2,
    temperature: float = 0.0,
    max_tokens: int = 2048,
    attempt_timeout_seconds: float | None = None,
    min_retry_budget_seconds: float = 1.0,
    extra_body: Mapping[str, Any] | None = None,
    clock: Clock | None = None,
    request_id: str = "",
    extra_secrets: Iterable[str] = (),
) -> StructuredCallResult[T]:
    """Execute a strictly schema-enforced structured LLM call with bounded retries.

    Never silently downgrades `json_schema` to `json_object` on HTTP 400/422,
    and never swallows internal Python bugs (`TypeError`, `KeyError`,
    `IndexError`, `AttributeError`) as retryable validation failures.

    Retryable upstream failures wait `upstream_retry_delay` before the next attempt. When
    the transport carries an `UpstreamHealth` (`transport.upstream_health`) that reports
    overload, attempts are capped at `DEGRADED_ATTEMPT_TIMEOUT_SECONDS` and upstream
    failures are not retried inside this call.
    """
    active_clock = clock if clock is not None else SYSTEM_CLOCK
    resolved_request_id = request_id or uuid.uuid4().hex
    attempts_limit = max(1, int(max_attempts))
    secret_tuple = tuple(extra_secrets)
    default_key = getattr(transport, "default_api_key", "")
    if isinstance(default_key, str) and default_key.strip():
        secret_tuple = (*secret_tuple, default_key.strip())

    response_format_mode = str(
        getattr(transport, "response_format_mode", "json_schema") or "json_schema"
    )
    schema = _prepare_schema_for_mode(response_model.model_json_schema(), response_format_mode)
    if response_format_mode == "json_object":
        response_format: dict[str, Any] | None = {"type": "json_object"}
        base_messages = _append_schema_to_messages(messages, schema)
    elif response_format_mode == "prompt_only":
        response_format = None
        base_messages = _append_schema_to_messages(messages, schema)
    else:
        response_format = {
            "type": "json_schema",
            "json_schema": {
                "name": _sanitize_schema_name(task or response_model.__name__),
                "strict": True,
                "schema": schema,
            },
        }
        base_messages = [dict(message) for message in messages]

    started_at = active_clock.perf_counter()
    current_messages = [dict(message) for message in base_messages]
    last_error: LLMError | None = None
    failures: list[AttemptFailure] = []

    health = getattr(transport, "upstream_health", None)
    if not isinstance(health, UpstreamHealth):
        health = None
    upstream_retries = 0

    def _record_failure(
        err: LLMError,
        attempt: int,
        *,
        will_retry: bool,
        detail: str = "",
    ) -> LLMError:
        provider_type = err.provider_error_type if isinstance(err, UpstreamLLMError) else ""
        failures.append(
            AttemptFailure(
                task=task, attempt=attempt, code=err.code, provider_error_type=provider_type
            )
        )
        err.attempt_failures = tuple(failures)
        if will_retry:
            # WARNING so it reaches server.log, like the final-failure line in main.py.
            logger.warning(
                "Structured LLM attempt failed task=%s request_id=%s attempt=%d/%d code=%s "
                "will_retry=true%s",
                task,
                resolved_request_id,
                attempt,
                attempts_limit,
                err.code,
                detail,
            )
        return err

    async def _handle_upstream_failure(
        err: UpstreamLLMError,
        attempt: int,
        *,
        attempt_timeout: float | None,
        capped: bool,
    ) -> bool:
        """Record an upstream failure; wait and return True when another attempt follows.

        `attempt_timeout` is the time limit the failed attempt ran with; `capped` says the
        degraded cap set it.
        """
        nonlocal last_error, upstream_retries
        last_error = err
        now = active_clock.monotonic()
        counts_as_overload = err.code in _OVERLOAD_CODES and not (
            capped and err.code == "UPSTREAM_TIMEOUT"
        )
        if (
            health is not None
            and counts_as_overload
            and health.record_overload(now, resolved_request_id)
        ):
            logger.warning(
                "Upstream LLM overload detected task=%s request_id=%s: fast-fail budget "
                "(attempt cap %.0fs, no in-call upstream retries) until a success or %.0fs "
                "without overload",
                task,
                resolved_request_id,
                DEGRADED_ATTEMPT_TIMEOUT_SECONDS,
                health.window_seconds,
            )
        degraded = health is not None and health.is_degraded(now)
        will_retry = err.retryable and attempt < attempts_limit and not degraded
        if (
            will_retry
            and err.code == "UPSTREAM_TIMEOUT"
            and deadline is not None
            and attempt_timeout is not None
            and remaining_seconds(deadline, clock=active_clock) < attempt_timeout
        ):
            # A retry would get less time than the attempt that just timed out.
            will_retry = False
        delay = upstream_retry_delay(err, upstream_retries, resolved_request_id)
        if will_retry and deadline is not None:
            budget_after_wait = remaining_seconds(deadline, clock=active_clock) - delay
            if budget_after_wait < max(min_retry_budget_seconds, UPSTREAM_RETRY_MIN_BUDGET_SECONDS):
                will_retry = False
        detail = ""
        if err.provider_error_type:
            detail += f" provider_error_type={err.provider_error_type}"
        if err.retry_after_seconds is not None:
            detail += f" retry_after={err.retry_after_seconds:g}"
        if will_retry and delay > 0:
            detail += f" backoff={delay:g}s"
        if degraded:
            detail += " upstream_degraded=true"
        _record_failure(err, attempt, will_retry=will_retry, detail=detail)
        if not will_retry:
            if degraded and err.retryable:
                logger.warning(
                    "Structured LLM attempt failed task=%s request_id=%s attempt=%d/%d "
                    "code=%s will_retry=false%s",
                    task,
                    resolved_request_id,
                    attempt,
                    attempts_limit,
                    err.code,
                    detail,
                )
            return False
        upstream_retries += 1
        if delay > 0:
            await active_clock.async_sleep(delay)
        return True

    for attempt in range(1, attempts_limit + 1):
        remaining = remaining_seconds(deadline, clock=active_clock)
        if deadline is not None and remaining <= 0.0:
            deadline_err = DeadlineExceededError(
                f"LLM deadline exceeded before attempt {attempt}.",
                request_id=resolved_request_id,
                attempts_used=attempt - 1,
            )
            deadline_err.attempt_failures = tuple(failures)
            raise deadline_err
        if attempt > 1 and deadline is not None and remaining < min_retry_budget_seconds:
            if last_error is not None:
                raise last_error
            budget_err = DeadlineExceededError(
                "Insufficient remaining budget for retry.",
                request_id=resolved_request_id,
                attempts_used=attempt - 1,
            )
            budget_err.attempt_failures = tuple(failures)
            raise budget_err

        effective_timeout = attempt_timeout_seconds
        if deadline is not None:
            effective_timeout = (
                remaining
                if effective_timeout is None
                else min(float(effective_timeout), remaining)
            )
        capped = False
        if health is not None and health.is_degraded(active_clock.monotonic()):
            if effective_timeout is None or effective_timeout > DEGRADED_ATTEMPT_TIMEOUT_SECONDS:
                effective_timeout = DEGRADED_ATTEMPT_TIMEOUT_SECONDS
                capped = True

        raw_content = ""
        try:
            response = await transport.complete(
                model=model,
                messages=current_messages,
                response_format=response_format,
                temperature=temperature,
                max_tokens=max_tokens,
                timeout_seconds=effective_timeout,
                extra_body=extra_body,
            )
        except (
            APITimeoutError,
            RateLimitError,
            APIConnectionError,
            APIStatusError,
            httpx.TimeoutException,
            httpx.TransportError,
        ) as exc:
            err = _classify_provider_exception(
                exc,
                request_id=resolved_request_id,
                attempts_used=attempt,
                secrets_to_redact=secret_tuple,
            )
            if not await _handle_upstream_failure(
                err, attempt, attempt_timeout=effective_timeout, capped=capped
            ):
                raise err from exc
            continue
        except LLMValidationError as exc:
            # The provider answered (the transport rejected an empty completion).
            if health is not None:
                health.record_success()
            err = LLMValidationError(
                exc.code,
                redact_secrets(str(exc), secret_tuple),
                request_id=resolved_request_id,
                attempts_used=attempt,
            )
            last_error = err
            _record_failure(err, attempt, will_retry=attempt < attempts_limit)
            if attempt >= attempts_limit:
                raise err from exc
            current_messages = _build_repair_messages(
                base_messages,
                raw_content,
                str(err),
                error_code=err.code,
            )
            continue
        except UpstreamLLMError as exc:
            err = UpstreamLLMError(
                exc.code,
                redact_secrets(str(exc), secret_tuple),
                retryable=exc.retryable,
                request_id=resolved_request_id,
                attempts_used=attempt,
                provider_status=exc.provider_status,
                provider_error_type=exc.provider_error_type,
                retry_after_seconds=exc.retry_after_seconds,
            )
            if not await _handle_upstream_failure(
                err, attempt, attempt_timeout=effective_timeout, capped=capped
            ):
                raise err from exc
            continue

        if health is not None:
            health.record_success()

        raw_content = str(response.content or "")
        try:
            if response.finish_reason == "length":
                raise LLMValidationError(
                    "MODEL_OUTPUT_TRUNCATED",
                    "Model output was truncated at max_tokens.",
                    request_id=resolved_request_id,
                    attempts_used=attempt,
                )
            if not raw_content.strip():
                raise LLMValidationError(
                    "MODEL_EMPTY_RESPONSE",
                    "The model returned an empty response.",
                    request_id=resolved_request_id,
                    attempts_used=attempt,
                )
            unwrapped = _unwrap_single_json_fence(raw_content)
            try:
                decoded = json.loads(
                    unwrapped,
                    parse_constant=_reject_non_finite_json_constant,
                )
            except (json.JSONDecodeError, ValueError) as exc:
                raise LLMValidationError(
                    "MODEL_JSON_INVALID",
                    redact_secrets(f"Invalid JSON from model: {exc}", secret_tuple),
                    request_id=resolved_request_id,
                    attempts_used=attempt,
                ) from exc
            if not isinstance(decoded, dict):
                raise LLMValidationError(
                    "MODEL_JSON_INVALID",
                    "Model output JSON root must be an object.",
                    request_id=resolved_request_id,
                    attempts_used=attempt,
                )

            try:
                parsed_model = response_model.model_validate(decoded)
            except ValidationError as exc:
                schema_err = LLMValidationError(
                    "MODEL_SCHEMA_INVALID",
                    redact_secrets(
                        f"Model output failed schema validation: {schema_error_text(exc)}",
                        secret_tuple,
                    ),
                    request_id=resolved_request_id,
                    attempts_used=attempt,
                )
                schema_err.field_errors = schema_error_fields(exc)
                raise schema_err from exc

            if validator is not None:
                try:
                    maybe_refined = validator(parsed_model)
                    if inspect.isawaitable(maybe_refined):
                        maybe_refined = await maybe_refined
                except LLMValidationError as exc:
                    raise LLMValidationError(
                        exc.code,
                        redact_secrets(str(exc), secret_tuple),
                        request_id=resolved_request_id,
                        attempts_used=attempt,
                        repair_hint=redact_secrets(exc.repair_hint, secret_tuple),
                    ) from exc
                except ValueError as exc:
                    raise LLMValidationError(
                        "MODEL_VALIDATION_FAILED",
                        redact_secrets(str(exc), secret_tuple),
                        request_id=resolved_request_id,
                        attempts_used=attempt,
                    ) from exc
                if maybe_refined is not None:
                    parsed_model = maybe_refined
        except LLMValidationError as err:
            last_error = err
            fields = getattr(err, "field_errors", "")
            _record_failure(
                err,
                attempt,
                will_retry=attempt < attempts_limit,
                detail=f" fields={fields}" if fields else "",
            )
            if attempt >= attempts_limit:
                raise
            current_messages = _build_repair_messages(
                base_messages,
                redact_secrets(raw_content, secret_tuple),
                str(err),
                error_code=err.code,
                repair_hint=err.repair_hint,
            )
            continue

        elapsed_ms = round((active_clock.perf_counter() - started_at) * 1000)
        return StructuredCallResult(
            parsed=parsed_model,
            raw_text=raw_content,
            model=model,
            task=task,
            attempts_used=attempt,
            request_id=resolved_request_id,
            latency_ms=elapsed_ms,
            usage={
                "prompt_tokens": response.prompt_tokens,
                "completion_tokens": response.completion_tokens,
                "total_tokens": response.total_tokens,
            },
            attempt_failures=tuple(failures),
        )

    assert last_error is not None
    raise last_error
