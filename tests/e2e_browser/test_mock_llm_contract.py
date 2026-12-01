"""Contract tests: the E2E mock LLM must satisfy the real server on the first attempt.

The responders are wired into the real FastAPI app (fake transport, temp SQLite) and
driven through DG, the full co-creation flow, and translation on several generated
Stages in both languages. Every structured call must succeed with attempts_used == 1,
so schema or prompt drift in the server breaks this test instead of a browser run.
"""

from __future__ import annotations

import importlib
import json
import pkgutil
from collections import Counter
from pathlib import Path
from typing import Any

import pytest
import server.llm.pipelines as pipelines_pkg
from server.core import llm_client
from server.core.generator import generate_demo_level
from server.core.llm_client import TransportResponse

from tests.conftest import build_test_app_bundle, extract_hash_param
from tests.e2e_browser.harness import llm_responders as responders


class ResponderTransport:
    """LLMTransport that answers every request with the E2E responders."""

    def __init__(self, response_format_mode: str) -> None:
        # Mirror production: Kimi uses json_object, DeepSeek prompt_only (server/container.py).
        self.response_format_mode = response_format_mode
        self.tasks: list[str] = []

    async def complete(
        self, *, messages: Any, response_format: Any = None, **_kwargs: Any
    ) -> TransportResponse:
        task, reply = responders.respond_to_messages(messages, response_format)
        self.tasks.append(task)
        return TransportResponse(
            content=json.dumps(reply, ensure_ascii=False),
            finish_reason="stop",
            prompt_tokens=1,
            completion_tokens=1,
            total_tokens=2,
        )

    async def close(self) -> None:
        return None


@pytest.fixture
def first_attempt_guard(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, int]]:
    """Record (task, attempts_used) for every structured call; fail on any error."""
    original = llm_client.call_structured
    record: list[tuple[str, int]] = []

    async def guarded(*args: Any, task: str, **kwargs: Any) -> Any:
        try:
            result = await original(*args, task=task, **kwargs)
        except Exception as exc:  # surfaced with the task name for fast diagnosis
            raise AssertionError(f"mock reply rejected for task={task}: {exc!r}") from exc
        record.append((task, result.attempts_used))
        return result

    for info in pkgutil.iter_modules(pipelines_pkg.__path__):
        module = importlib.import_module(f"{pipelines_pkg.__name__}.{info.name}")
        if getattr(module, "call_structured", None) is original:
            monkeypatch.setattr(module, "call_structured", guarded)
    return record


def _bundle(
    tmp_path: Path, demo_level_generator: Any = None
) -> tuple[Any, ResponderTransport, ResponderTransport]:
    deepseek, kimi = ResponderTransport("prompt_only"), ResponderTransport("json_object")
    bundle = build_test_app_bundle(
        tmp_path,
        deepseek_transport=deepseek,
        cocreation_transport=kimi,
        demo_level_generator=demo_level_generator,
    )
    return bundle, deepseek, kimi


def test_classifier_covers_every_task_rule() -> None:
    assert len(responders.TASKS) == len(set(responders.TASKS)) == 15


@pytest.mark.asyncio
@pytest.mark.parametrize("language", ["en", "zh-CN"])
async def test_dg_tasks_pass_first_attempt(tmp_path: Path, language: str, first_attempt_guard):
    bundle, deepseek, kimi = _bundle(tmp_path)
    async with bundle.client() as client:
        dg = await client.post(
            "/dg/guide/summary",
            json={
                "firstMovePreference": "observe_then_decide",
                "pushPlanningPreference": "consider_order",
                "spacePreference": "connected_areas",
                "routeRhythmPreference": "occasional_detours",
                "language": language,
            },
        )
        assert dg.status_code == 200 and dg.headers["X-DG-Guide-Source"] == "llm"
        plan = await client.post(
            "/generate-level-plan", json={"ideaText": "Balanced corridor", "sessionId": "c1"}
        )
        assert plan.status_code == 200, plan.text
    assert set(deepseek.tasks) == {"dg_guide_summary", "level_plan"}
    assert kimi.tasks == []
    assert all(attempts == 1 for _, attempts in first_attempt_guard)


async def _open_demo(client: Any, language: str, key: str) -> tuple[str, str]:
    created = (
        await client.post("/api/demo-sessions", json={"language": language, "idempotencyKey": key})
    ).json()
    sid = created["sessionId"]
    boot = extract_hash_param(created["launchUrl"], "bootstrap")
    assert (
        await client.post(f"/api/sessions/{sid}/browser-access", json={"bootstrapToken": boot})
    ).status_code == 200
    locked = await client.patch(f"/api/sessions/{sid}/language", json={"language": language})
    assert locked.status_code == 200, locked.text
    return sid, locked.json()["currentVersionId"]


async def _send(client: Any, sid: str, base: str, key: str, content: str, **extra: Any) -> Any:
    response = await client.post(
        f"/api/sessions/{sid}/messages",
        json={"content": content, "baseVersionId": base, "idempotencyKey": key, **extra},
    )
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.asyncio
@pytest.mark.parametrize("seed", [3, 17, 42])
@pytest.mark.parametrize("language", ["en", "zh-CN"])
async def test_cocreation_flow_passes_first_attempt(
    tmp_path: Path, language: str, seed: int, first_attempt_guard
) -> None:
    level = generate_demo_level(seed=seed)
    bundle, deepseek, kimi = _bundle(tmp_path, demo_level_generator=lambda: level)
    async with bundle.client() as client:
        sid, v1 = await _open_demo(client, language, f"demo-{seed}-{language}")

        assessed = await client.post(
            f"/api/sessions/{sid}/versions/{v1}/assessments", json={"idempotencyKey": "a1"}
        )
        assert assessed.status_code == 200, assessed.text

        await _send(client, sid, v1, "m-chat", "What do you think about this layout?")

        asked = await _send(client, sid, v1, "m-change", "Please simplify the middle area")
        question = next(
            t["guidance"]["proposalQuestion"]
            for t in reversed(asked["turns"])
            if t["guidance"].get("proposalQuestion")
        )
        planned = await client.post(
            f"/api/sessions/{sid}/proposal-discovery/choices",
            json={
                "topicId": question["topicId"],
                "questionId": question["questionId"],
                "choiceId": question["choices"][0]["choiceId"],
                "baseVersionId": v1,
                "idempotencyKey": "m-choice",
            },
        )
        assert planned.status_code == 200, planned.text
        offer_turn = planned.json()["turns"][-1]
        assert isinstance(offer_turn["guidance"].get("proposalOffer"), dict)

        executed = await _send(
            client,
            sid,
            v1,
            "m-exec",
            "Draft it",
            action="execute_revision",
            sourceTurnId=offer_turn["turnId"],
        )
        proposal = executed["proposals"][0]
        accepted = await client.post(
            f"/api/sessions/{sid}/proposals/{proposal['proposalId']}/decision",
            json={"decision": "accept", "baseVersionId": v1, "idempotencyKey": "m-accept"},
        )
        assert accepted.status_code == 200, accepted.text
        v2 = accepted.json()["currentVersionId"]

        turn_ids = [turn["turnId"] for turn in accepted.json()["turns"]]
        translated = await client.post(
            f"/api/sessions/{sid}/translations/{'en' if language == 'zh-CN' else 'zh-CN'}",
            json={"turnIds": turn_ids},
        )
        assert translated.status_code == 200, translated.text

    assert deepseek.tasks == []
    hit = Counter(kimi.tasks)
    for task in ("stage_opening", "turn_routing", "ordinary_chat", "binary_discovery"):
        assert hit[task] >= 1, (task, hit)
    assert v2 != v1
    bad = [(task, n) for task, n in first_attempt_guard if n != 1]
    assert bad == [], bad


def _flip_far_floor_to_wall(rows: list[str]) -> list[str]:
    """Add one wall on a floor cell far from entities, keeping the Stage solvable."""
    from server.core.solver import solve_min_steps

    for r in range(len(rows) - 2, 0, -1):
        for c in range(len(rows[r]) - 2, 0, -1):
            if rows[r][c] != ".":
                continue
            candidate = list(rows)
            candidate[r] = rows[r][:c] + "#" + rows[r][c + 1 :]
            try:
                solve_min_steps(candidate, deadline_seconds=2.0)
            except Exception:
                continue
            return candidate
    raise AssertionError("no solvable single-wall edit found")


@pytest.mark.asyncio
@pytest.mark.parametrize("language", ["en", "zh-CN"])
async def test_alternative_challenge_and_manual_edit_pass_first_attempt(
    tmp_path: Path, language: str, first_attempt_guard
) -> None:
    # Alternatives must differ from the first proposal, so use a map with >= 2 removable walls.
    level = next(
        lvl
        for lvl in (generate_demo_level(seed=seed) for seed in range(1, 200))
        if len(responders.cells(lvl.rows, responders.WALL)) >= 2
    )
    bundle, _deepseek, kimi = _bundle(tmp_path, demo_level_generator=lambda: level)
    async with bundle.client() as client:
        sid, v1 = await _open_demo(client, language, f"demo-alt-{language}")

        asked = await _send(client, sid, v1, "a-change", "Please simplify the middle area")
        question = next(
            t["guidance"]["proposalQuestion"]
            for t in reversed(asked["turns"])
            if t["guidance"].get("proposalQuestion")
        )
        planned = await client.post(
            f"/api/sessions/{sid}/proposal-discovery/choices",
            json={
                "topicId": question["topicId"],
                "questionId": question["questionId"],
                "choiceId": question["choices"][0]["choiceId"],
                "baseVersionId": v1,
                "idempotencyKey": "a-choice",
            },
        )
        assert planned.status_code == 200, planned.text

        alternative = await _send(
            client,
            sid,
            v1,
            "a-alt",
            "Show me a different option",
            action="alternative_revision",
        )
        alt_turn = alternative["turns"][-1]
        assert isinstance(alt_turn["guidance"].get("proposalOffer"), dict)

        executed = await _send(
            client,
            sid,
            v1,
            "a-exec",
            "Draft it",
            action="execute_revision",
            sourceTurnId=alt_turn["turnId"],
        )
        proposal_id = executed["proposals"][-1]["proposalId"]
        challenged = await _send(
            client,
            sid,
            v1,
            "a-chal",
            "I disagree with this proposal",
            action="challenge_revision",
            proposalId=proposal_id,
        )
        challenge_id = challenged["turns"][-1]["guidance"]["challengeState"]["challengeId"]
        await _send(
            client,
            sid,
            v1,
            "a-reason",
            "The water near the targets is what makes the route interesting",
            action="continue_challenge",
            challengeId=challenge_id,
        )

        session = (await client.get(f"/api/sessions/{sid}")).json()
        current = session["currentVersionId"]
        rows = next(v["rows"] for v in session["versions"] if v["versionId"] == current)
        saved = await client.post(
            f"/api/sessions/{sid}/versions",
            json={
                "rows": _flip_far_floor_to_wall(rows),
                "baseVersionId": current,
                "idempotencyKey": "a-save",
                "summary": "Manual wall",
            },
        )
        assert saved.status_code == 200, saved.text
        edited = saved.json()["currentVersionId"]
        reviewed = await client.post(
            f"/api/sessions/{sid}/versions/{edited}/assessments", json={"idempotencyKey": "a-rev"}
        )
        assert reviewed.status_code == 200, reviewed.text

    hit = Counter(kimi.tasks)
    assert hit["manual_edit_review"] >= 1, hit
    bad = [(task, n) for task, n in first_attempt_guard if n != 1]
    assert bad == [], bad
    print("tasks hit:", dict(hit))


def _schema_request(model: Any, payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Messages shaped like a json_object-mode request for `model` (schema in system)."""
    schema = model.model_json_schema()
    return [
        {"role": "system", "content": f"Rules.{responders.SCHEMA_MARKER}{json.dumps(schema)}"},
        {"role": "user", "content": json.dumps(payload)},
    ]


@pytest.mark.parametrize("language", ["en", "zh-CN"])
def test_rare_task_replies_validate_against_server_models(language: str) -> None:
    """Tasks that need special session state are checked directly against their models."""
    from server.llm._schemas_proposals import ProposalFailureAnalysisPayload
    from server.llm._schemas_tasks import build_manual_edit_conflict_classification_model
    from server.llm.schemas import TranslationVerificationPayload

    classification = build_manual_edit_conflict_classification_model(["dc_goal_a", "dc_goal_b"])
    cases = [
        (
            classification,
            {
                "responseLanguage": language,
                "directions": [{"id": "dc_goal_a"}, {"id": "dc_goal_b"}],
                "effectEvidence": [],
            },
            "manual_edit_conflict_classification",
        ),
        (
            ProposalFailureAnalysisPayload,
            {"responseLanguage": language, "failureCode": "PROPOSAL_SEARCH_EXHAUSTED"},
            "proposal_failure_analysis",
        ),
        (
            TranslationVerificationPayload,
            {"targetLanguage": language, "sources": [], "translations": []},
            "translation_verification",
        ),
    ]
    for model, payload, expected_task in cases:
        task, reply = responders.respond_to_messages(_schema_request(model, payload))
        assert task == expected_task
        model.model_validate(reply)
