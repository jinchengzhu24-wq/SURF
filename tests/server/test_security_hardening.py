"""Security hardening regression tests for P2-3, B3, C9, and B2."""

from __future__ import annotations

import httpx
import pytest
from server.api.rate_limit import (
    TokenBucketRateLimiter,
    parse_trusted_proxies,
    resolve_client_ip,
)
from server.core.clock import FakeClock


def test_p2_3_resolve_client_ip_trusted_proxy_chain() -> None:
    trusted = parse_trusted_proxies(None)

    # Cloudflare + Nginx chain with spoofed left-most XFF header
    assert (
        resolve_client_ip("127.0.0.1", "9.9.9.9, 198.51.100.7, 104.16.0.5", trusted)
        == "198.51.100.7"
    )
    # Uvicorn --proxy-headers already peeled Nginx 127.0.0.1, so peer is Cloudflare
    assert (
        resolve_client_ip("104.16.0.5", "9.9.9.9, 198.51.100.7, 104.16.0.5", trusted)
        == "198.51.100.7"
    )
    # Untrusted direct peer -> ignore X-Forwarded-For completely
    assert resolve_client_ip("203.0.113.50", "1.2.3.4", trusted) == "203.0.113.50"
    # IPv6 canonicalization
    assert (
        resolve_client_ip("::1", "2001:0db8::0001", trusted)
        == resolve_client_ip("::1", "2001:db8::1", trusted)
        == "2001:db8::1"
    )
    # Malformed XFF prefix safely ignored, falling back to last valid trusted IP
    assert (
        resolve_client_ip("127.0.0.1", "not-an-ip, 104.16.0.5", trusted) == "104.16.0.5"
    )
    assert resolve_client_ip("127.0.0.1", "not-an-ip", trusted) == "127.0.0.1"
    # Non-IP peer (e.g. testclient) never trusts XFF
    assert resolve_client_ip("testclient", "198.51.100.99", trusted) == "testclient"


def test_p2_3_token_bucket_refill_and_bucket_eviction() -> None:
    clock = FakeClock(monotonic_time=100.0)
    limiter = TokenBucketRateLimiter(rate_per_minute=5.0, burst=2, clock=clock, max_buckets=3)

    assert limiter.consume("198.51.100.1")[0] is True
    assert limiter.consume("198.51.100.1")[0] is True
    allowed, wait = limiter.consume("198.51.100.1")
    assert allowed is False
    assert wait == pytest.approx(12.0)

    clock.advance(12.0)
    assert limiter.consume("198.51.100.1")[0] is True

    # Eviction caps bucket dictionary at max_buckets
    for idx in range(10):
        limiter.consume(f"198.51.100.{idx + 10}")
    assert len(limiter._buckets) <= 3


@pytest.mark.asyncio
async def test_p2_3_dashboard_password_endpoints_rate_limited_and_refilled(
    app_bundle_factory,
) -> None:
    bundle = app_bundle_factory()
    async with bundle.client() as client:
        for _ in range(5):
            resp = await client.post(
                "/verify-dashboard-password",
                headers={"X-Delete-Password": "wrong-password"},
            )
            assert resp.status_code == 401

        blocked = await client.post(
            "/verify-dashboard-password",
            headers={"X-Delete-Password": "wrong-password"},
        )
        assert blocked.status_code == 429
        assert blocked.json()["error"]["code"] == "RATE_LIMIT_EXCEEDED"
        assert blocked.json()["error"]["retryable"] is True
        assert int(blocked.headers["Retry-After"]) >= 1

        # Shared bucket across delete endpoints
        del_blocked = await client.post(
            "/delete-online-match",
            json={"matchId": "missing"},
            headers={"X-Delete-Password": "delete-pass-123"},
        )
        assert del_blocked.status_code == 429

        clear_blocked = await client.post(
            "/clear-matchmaking-records",
            headers={"X-Delete-Password": "delete-pass-123"},
        )
        assert clear_blocked.status_code == 429

        # Advancing FakeClock by 12s refills 1 token (5 tokens / 60s)
        bundle.clock.advance(12.0)
        recovered = await client.post(
            "/verify-dashboard-password",
            headers={"X-Delete-Password": "delete-pass-123"},
        )
        assert recovered.status_code == 200
        assert recovered.json() == {"ok": True}


@pytest.mark.asyncio
async def test_p2_3_shared_bucket_across_routes_and_independent_client_ips(
    app_bundle_factory,
) -> None:
    bundle = app_bundle_factory()
    transport = httpx.ASGITransport(app=bundle.app, client=("127.0.0.1", 54321))
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        # Exhaust ip A across all 3 protected routes (2 + 2 + 1 = 5)
        for _ in range(2):
            r = await client.post(
                "/verify-dashboard-password",
                headers={"X-Delete-Password": "wrong", "X-Forwarded-For": "198.51.100.10"},
            )
            assert r.status_code == 401
        for _ in range(2):
            r = await client.post(
                "/delete-online-match",
                json={"matchId": "nonexistent"},
                headers={"X-Delete-Password": "wrong", "X-Forwarded-For": "198.51.100.10"},
            )
            assert r.status_code == 401
        r = await client.post(
            "/clear-matchmaking-records",
            headers={"X-Delete-Password": "wrong", "X-Forwarded-For": "198.51.100.10"},
        )
        assert r.status_code == 401

        # 6th attempt from ip A is blocked
        blocked = await client.post(
            "/clear-matchmaking-records",
            headers={
                "X-Delete-Password": "delete-pass-123",
                "X-Forwarded-For": "198.51.100.10",
            },
        )
        assert blocked.status_code == 429

        # Read/export routes remain unaffected for ip A
        reads = await client.get(
            "/matchmaking-records-data",
            headers={"X-Forwarded-For": "198.51.100.10"},
        )
        assert reads.status_code == 200

        # ip B has an independent bucket
        other_ip = await client.post(
            "/verify-dashboard-password",
            headers={
                "X-Delete-Password": "delete-pass-123",
                "X-Forwarded-For": "198.51.100.11",
            },
        )
        assert other_ip.status_code == 200
        assert other_ip.json() == {"ok": True}


def test_b3_token_matches_rejects_unkeyed_sha256_and_empty_secret() -> None:
    import hashlib

    from server.application.sessions.lifecycle.tokens import hash_token, token_matches

    secret = b"unit-test-hmac-secret"
    raw_token = "tok_demo_secret_123"
    keyed_hash = hash_token(raw_token, secret_bytes=secret)
    unkeyed_sha256 = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()

    assert token_matches(raw_token, keyed_hash, secret_bytes=secret) is True
    assert token_matches(raw_token, unkeyed_sha256, secret_bytes=secret) is False

    with pytest.raises(ValueError, match="secret_bytes"):
        hash_token(raw_token, secret_bytes=b"")
    with pytest.raises(ValueError, match="secret_bytes"):
        token_matches(raw_token, keyed_hash, secret_bytes=b"")


@pytest.mark.asyncio
async def test_b3_session_lifecycle_rejects_unkeyed_sha256_access_hash(tmp_path) -> None:
    import hashlib
    from types import SimpleNamespace

    from server.application.sessions import (
        CoCreationAppSettings,
        SessionLifecycleService,
        SessionReadModelService,
    )
    from server.core.clock import FakeClock
    from server.domain.errors import AuthError
    from server.persistence.database import SQLiteDatabase
    from server.persistence.repositories import (
        DialogueRepository,
        OperationalRepository,
        SessionsRepository,
    )
    from tests.conftest import BASE_ROWS, extract_hash_param

    clock = FakeClock()
    db = SQLiteDatabase(tmp_path / "b3_test.sqlite3")
    db.initialize()
    sessions_repo = SessionsRepository(db)
    dialogue_repo = DialogueRepository(db)
    op_repo = OperationalRepository(db)
    settings = CoCreationAppSettings(token_secret="unit-test-strong-secret")
    read_model = SessionReadModelService(
        sessions_repo, dialogue_repo, op_repo, clock=clock, settings=settings
    )
    lifecycle = SessionLifecycleService(
        db,
        sessions_repo,
        op_repo,
        read_model,
        clock=clock,
        settings=settings,
        demo_level_generator=lambda: SimpleNamespace(rows=tuple(BASE_ROWS), seed=1),
    )

    created = await lifecycle.create_demo_session(language="en", idempotency_key="b3-demo-1")
    sid = created["sessionId"]
    bootstrap = extract_hash_param(created["launchUrl"], "bootstrap")
    auth = await lifecycle.authorize_browser_access(sid, bootstrap)
    access_token = auth["accessToken"]

    assert lifecycle.require_browser_session(sid, access_token).session_id == sid

    # Downgrade stored access_token_hash to legacy unkeyed SHA-256 and confirm rejection
    legacy_hash = hashlib.sha256(access_token.encode("utf-8")).hexdigest()
    with db.write_tx() as conn:
        conn.execute(
            "UPDATE design_sessions SET access_token_hash = ? WHERE session_id = ?",
            (legacy_hash, sid),
        )

    with pytest.raises(AuthError):
        lifecycle.require_browser_session(sid, access_token)
    db.close()


def test_c9_all_eight_cocreation_services_require_explicit_settings(tmp_path) -> None:
    from server.application.dialogue.handlers import (
        BinaryDiscoveryHandler,
        ChallengeHandler,
        OrdinaryChatHandler,
        RevisionCardHandler,
    )
    from server.application.dialogue.intent_service import IntentService
    from server.application.dialogue.orchestrator import MessageOrchestrator
    from server.application.dialogue.proposal_service import ProposalService
    from server.application.dialogue.recovery_service import RecoveryService
    from server.application.dialogue.translation_service import TranslationService
    from server.application.sessions import (
        CoCreationAppSettings,
        SessionLifecycleService,
        SessionReadModelService,
        StageService,
    )
    from server.core.clock import FakeClock
    from server.persistence.database import SQLiteDatabase
    from server.persistence.repositories import (
        DialogueRepository,
        OperationalRepository,
        SessionsRepository,
    )

    clock = FakeClock()
    db = SQLiteDatabase(tmp_path / "c9_test.sqlite3")
    db.initialize()
    sessions_repo = SessionsRepository(db)
    dialogue_repo = DialogueRepository(db)
    op_repo = OperationalRepository(db)
    valid_settings = CoCreationAppSettings(token_secret="unit-test-strong-secret")
    read_model = SessionReadModelService(
        sessions_repo, dialogue_repo, op_repo, settings=valid_settings
    )
    ordinary = OrdinaryChatHandler(db, None, clock=clock)
    binary = BinaryDiscoveryHandler(db, op_repo, None, None, clock=clock)
    revision = RevisionCardHandler(db, None, clock=clock)
    challenge = ChallengeHandler(db, None, clock=clock)

    factories = [
        ("IntentService", lambda **kw: IntentService(db, sessions_repo, read_model, **kw)),
        (
            "MessageOrchestrator",
            lambda **kw: MessageOrchestrator(
                db,
                sessions_repo,
                op_repo,
                read_model,
                ordinary_handler=ordinary,
                binary_handler=binary,
                revision_handler=revision,
                challenge_handler=challenge,
                **kw,
            ),
        ),
        (
            "ProposalService",
            lambda **kw: ProposalService(db, sessions_repo, op_repo, read_model, binary, **kw),
        ),
        (
            "RecoveryService",
            lambda **kw: RecoveryService(db, sessions_repo, op_repo, read_model, **kw),
        ),
        (
            "TranslationService",
            lambda **kw: TranslationService(sessions_repo, dialogue_repo, read_model, None, **kw),
        ),
        (
            "SessionLifecycleService",
            lambda **kw: SessionLifecycleService(db, sessions_repo, op_repo, read_model, **kw),
        ),
        (
            "SessionReadModelService",
            lambda **kw: SessionReadModelService(sessions_repo, dialogue_repo, op_repo, **kw),
        ),
        (
            "StageService",
            lambda **kw: StageService(db, sessions_repo, op_repo, read_model, **kw),
        ),
    ]

    for name, build in factories:
        with pytest.raises(TypeError, match="settings"):
            build()
        with pytest.raises(ValueError, match="settings"):
            build(settings=None)
        instance = build(settings=valid_settings)
        assert instance._settings is valid_settings, name

    db.close()


def test_b2_authenticate_room_record_rejects_plaintext_token_fallback() -> None:
    from server.application.rooms._helpers import authenticate_room_record, hash_room_token
    from server.domain.errors import AuthError
    from server.persistence.models import OnlineRoomRecord

    hashed_token = "room_tok_hashed_123"
    plaintext_token = "room_tok_plain_456"
    record = OnlineRoomRecord(
        id="match-b2",
        room_code="ABC234",
        status="waiting",
        players=[
            {"playerNumber": 1, "tokenHash": hash_room_token(hashed_token)},
            {"playerNumber": 2, "token": plaintext_token},
        ],
        created_at="2026-12-01T00:00:00Z",
        expires_at="2026-12-01T00:30:00Z",
        updated_at="2026-12-01T00:00:00Z",
    )

    player1 = authenticate_room_record(record, hashed_token)
    assert player1["playerNumber"] == 1

    with pytest.raises(AuthError) as exc_info:
        authenticate_room_record(record, plaintext_token)
    assert exc_info.value.code == "INVALID_PLAYER_TOKEN"


def test_p3_1_parse_allowed_origins_defaults_to_same_origin_empty_tuple() -> None:
    from server.core.settings import BaseSokobanSettings, parse_allowed_origins
    from server.settings import SokobanSettings

    assert parse_allowed_origins(None) == ()
    assert parse_allowed_origins("") == ()
    assert parse_allowed_origins(" , ") == ()
    assert parse_allowed_origins([]) == ()

    class BareSettings(BaseSokobanSettings):
        pass

    assert BareSettings().allowed_origins == ()
    assert SokobanSettings.from_env(env={}).allowed_origins == ()


@pytest.mark.asyncio
async def test_p3_1_unconfigured_cors_rejects_cross_origin_and_wildcard_fails_startup(
    tmp_path,
) -> None:
    from server.main import create_app
    from server.settings import SokobanSettings
    from tests.conftest import build_test_app_bundle

    # Unconfigured bundle defaults to () -> same-origin only
    bundle = build_test_app_bundle(tmp_path / "default_cors")
    assert bundle.settings.allowed_origins == ()

    async with bundle.client() as client:
        for origin in ("https://evil.example", "https://sokobanaidemo.top"):
            preflight = await client.options(
                "/health",
                headers={
                    "Origin": origin,
                    "Access-Control-Request-Method": "POST",
                },
            )
            assert preflight.status_code == 400
            assert "access-control-allow-origin" not in preflight.headers

        get_cross = await client.get(
            "/health",
            headers={"Origin": "https://evil.example"},
        )
        assert get_cross.status_code == 200
        assert "access-control-allow-origin" not in get_cross.headers

    # Explicitly configured origin is allowed while other origins remain rejected
    explicit_settings = SokobanSettings(
        data_dir=tmp_path / "explicit" / "data",
        db_path=tmp_path / "explicit" / "data" / "test.sqlite3",
        allowed_origins="https://sokobanaidemo.top",
        reaper_enabled=False,
    )
    explicit_app = create_app(settings=explicit_settings)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=explicit_app),
        base_url="http://testserver",
    ) as client:
        allowed_resp = await client.get(
            "/health",
            headers={"Origin": "https://sokobanaidemo.top"},
        )
        assert allowed_resp.headers.get("access-control-allow-origin") == "https://sokobanaidemo.top"
        assert allowed_resp.headers.get("access-control-allow-credentials") == "true"

        rejected_resp = await client.get(
            "/health",
            headers={"Origin": "https://evil.example"},
        )
        assert "access-control-allow-origin" not in rejected_resp.headers

    # Wildcard '*' combined with allow_credentials=True must fail at startup
    for bad_origins in ("*", "https://sokobanaidemo.top, *"):
        bad_settings = SokobanSettings(
            data_dir=tmp_path / "bad" / "data",
            db_path=tmp_path / "bad" / "data" / "test.sqlite3",
            allowed_origins=bad_origins,
            reaper_enabled=False,
        )
        with pytest.raises(ValueError, match="ALLOWED_ORIGINS"):
            create_app(settings=bad_settings)
