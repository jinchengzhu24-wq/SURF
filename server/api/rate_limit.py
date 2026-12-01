"""In-memory per-IP token-bucket rate limiter with trusted proxy XFF resolution."""

from __future__ import annotations

import ipaddress
import math
import threading
from collections.abc import Sequence
from ipaddress import IPv4Address, IPv4Network, IPv6Address, IPv6Network

from server.core.clock import SYSTEM_CLOCK, Clock
from server.domain.errors import RateLimitError

IPAddress = IPv4Address | IPv6Address
IPNetwork = IPv4Network | IPv6Network

# Must match deploy/nginx-sokoban.conf trusted proxy CIDRs (loopback + Cloudflare ranges).
DEFAULT_TRUSTED_PROXIES: tuple[str, ...] = (
    "127.0.0.1/32",
    "::1/128",
    # Cloudflare IPv4 ranges:
    "173.245.48.0/20",
    "103.21.244.0/22",
    "103.22.200.0/22",
    "103.31.4.0/22",
    "141.101.64.0/18",
    "108.162.192.0/18",
    "190.93.240.0/20",
    "188.114.96.0/20",
    "197.234.240.0/22",
    "198.41.128.0/17",
    "162.158.0.0/15",
    "104.16.0.0/13",
    "104.24.0.0/14",
    "172.64.0.0/13",
    "131.0.72.0/22",
    # Cloudflare IPv6 ranges:
    "2400:cb00::/32",
    "2606:4700::/32",
    "2803:f800::/32",
    "2405:b500::/32",
    "2405:8100::/32",
    "2a06:98c0::/29",
    "2c0f:f248::/32",
)


def parse_trusted_proxies(raw: Sequence[str] | str | None) -> tuple[IPNetwork, ...]:
    """Parse trusted proxy CIDRs or IPs, defaulting to loopback + Cloudflare ranges."""
    if raw is None:
        items: Sequence[str] = DEFAULT_TRUSTED_PROXIES
    elif isinstance(raw, str):
        parsed = tuple(part.strip() for part in raw.split(",") if part.strip())
        items = parsed if parsed else DEFAULT_TRUSTED_PROXIES
    else:
        parsed = tuple(str(part).strip() for part in raw if str(part).strip())
        items = parsed if parsed else DEFAULT_TRUSTED_PROXIES
    return tuple(ipaddress.ip_network(entry, strict=False) for entry in items)


def _parse_ip(raw: str) -> IPAddress | None:
    text = raw.strip()
    if len(text) >= 2 and text.startswith("[") and text.endswith("]"):
        text = text[1:-1].strip()
    if not text:
        return None
    try:
        parsed = ipaddress.ip_address(text)
    except ValueError:
        return None
    if isinstance(parsed, IPv6Address) and parsed.ipv4_mapped is not None:
        return parsed.ipv4_mapped
    return parsed


def _is_trusted(ip: IPAddress, trusted_proxies: Sequence[IPNetwork]) -> bool:
    return any(ip.version == net.version and ip in net for net in trusted_proxies)


def resolve_client_ip(
    peer_host: str | None,
    x_forwarded_for: str | None,
    trusted_proxies: Sequence[IPNetwork],
) -> str:
    """Resolve canonical client IP, walking X-Forwarded-For right-to-left for trusted peers."""
    peer_clean = str(peer_host or "").strip()
    peer_ip = _parse_ip(peer_clean)
    if peer_ip is None:
        return peer_clean or "unknown"
    if not _is_trusted(peer_ip, trusted_proxies):
        return str(peer_ip)

    if x_forwarded_for:
        parts = [part.strip() for part in str(x_forwarded_for).split(",") if part.strip()]
        last_valid: str | None = None
        for part in reversed(parts):
            cand = _parse_ip(part)
            if cand is None:
                break
            if not _is_trusted(cand, trusted_proxies):
                return str(cand)
            last_valid = str(cand)
        if last_valid is not None:
            return last_valid

    return str(peer_ip)


class TokenBucketRateLimiter:
    """Thread-safe in-memory per-IP token-bucket rate limiter driven by injected Clock."""

    def __init__(
        self,
        *,
        rate_per_minute: float = 5.0,
        burst: int = 5,
        clock: Clock = SYSTEM_CLOCK,
        trusted_proxies: Sequence[str] | str | None = None,
        max_buckets: int = 4096,
    ) -> None:
        if rate_per_minute <= 0:
            raise ValueError("rate_per_minute must be positive")
        if burst < 1:
            raise ValueError("burst must be at least 1")
        if max_buckets < 1:
            raise ValueError("max_buckets must be at least 1")
        self._rate_per_sec = float(rate_per_minute) / 60.0
        self._capacity = float(burst)
        self._clock = clock
        self._trusted_networks = parse_trusted_proxies(trusted_proxies)
        self._max_buckets = int(max_buckets)
        self._lock = threading.Lock()
        self._buckets: dict[str, tuple[float, float]] = {}

    def resolve_ip(self, peer_host: str | None, x_forwarded_for: str | None) -> str:
        """Resolve the canonical client IP for a request."""
        return resolve_client_ip(peer_host, x_forwarded_for, self._trusted_networks)

    def _prune_buckets_locked(self, now: float) -> None:
        if len(self._buckets) <= self._max_buckets:
            return
        # Drop buckets that have already refilled to full capacity first.
        full_keys = [
            key
            for key, (tokens, last_ts) in self._buckets.items()
            if min(self._capacity, tokens + max(0.0, now - last_ts) * self._rate_per_sec)
            >= self._capacity
        ]
        for key in full_keys:
            if len(self._buckets) <= self._max_buckets:
                return
            del self._buckets[key]
        if len(self._buckets) <= self._max_buckets:
            return
        by_oldest = sorted(self._buckets.items(), key=lambda item: item[1][1])
        excess = len(self._buckets) - self._max_buckets
        for key, _ in by_oldest[:excess]:
            del self._buckets[key]

    def consume(self, key: str, *, cost: float = 1.0) -> tuple[bool, float]:
        """Attempt to consume tokens for ``key``; returns ``(allowed, retry_after_seconds)``."""
        now = self._clock.monotonic()
        with self._lock:
            prev = self._buckets.get(key)
            if prev is None:
                tokens = self._capacity
            else:
                prev_tokens, last_ts = prev
                elapsed = max(0.0, now - last_ts)
                tokens = min(self._capacity, prev_tokens + elapsed * self._rate_per_sec)
            if tokens >= cost:
                self._buckets[key] = (tokens - cost, now)
                self._prune_buckets_locked(now)
                return True, 0.0
            self._buckets[key] = (tokens, now)
            self._prune_buckets_locked(now)
            wait_seconds = (cost - tokens) / self._rate_per_sec
            return False, wait_seconds

    def check_request(self, *, peer_host: str | None, x_forwarded_for: str | None) -> str:
        """Enforce rate limit for the request's resolved IP or raise RateLimitError."""
        client_ip = self.resolve_ip(peer_host, x_forwarded_for)
        allowed, wait_seconds = self.consume(client_ip)
        if not allowed:
            retry_after = max(1, math.ceil(wait_seconds))
            raise RateLimitError(
                "RATE_LIMIT_EXCEEDED",
                "error.dashboard_rate_limit",
                details={"retryAfterSeconds": retry_after},
                message=f"Too many password attempts. Please retry in {retry_after} seconds.",
            )
        return client_ip


__all__ = [
    "DEFAULT_TRUSTED_PROXIES",
    "TokenBucketRateLimiter",
    "parse_trusted_proxies",
    "resolve_client_ip",
]
