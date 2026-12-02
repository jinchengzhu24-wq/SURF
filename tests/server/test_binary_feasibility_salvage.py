"""L7: binary discovery recovers from model branches that fail deterministic preflight.

1. After a branch fails, the retry prompt lists branches verified feasible on this Stage.
2. If the final attempt still fails, verified model branches are kept and the remaining
   slots are filled from the verified menu (labels from i18n templates).
3. With no verified menu entry, the step reports `directions_exhausted` so the caller replies
   with the readable proposal_search_exhausted outcome instead of a retryable 422 (L9).
4. Schema-invalid, duplicate, or already selected branches are rejected one by one and
   recovered the same way instead of discarding the whole step (L8/L9).
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from server.core.clock import FakeClock
from server.core.grid import parse_grid
from server.domain.proposals import corridor_candidates, fallback_branch_templates
from server.domain.proposals.binary_discovery import _corridor_span
from server.i18n.messages import get_message
from server.llm.pipelines import binary as binary_pipeline_mod
from server.llm.pipelines.binary import BinaryDiscoveryPipeline
from tests.server.test_binary_proposal_schemas import (
    SAMPLE_ROWS,
    FakeAsyncTransport,
    _valid_initial_req,
    _wall_branch,
    _water_branch,
)


def _doomed_branch(label: str = "Widen the wall cell") -> dict[str, Any]:
    """widen_corridor on the internal wall at (4, 6): fails the fast precondition."""
    return {
        "label": label,
        "strategy": _wall_branch()["strategy"],
        "promise": {
            "kind": "widen_corridor",
            "component": "internal_walls",
            "corridor": {"row": 4, "column": 6, "axis": "horizontal"},
        },
    }


def _ask(*branches: dict[str, Any]) -> dict[str, Any]:
    return {
        "action": "ask",
        "question": "Which center adjustment first?",
        "note": "",
        "branches": list(branches),
        "planStrategies": [],
        "protectedEntities": [],
        "initialRequirements": _valid_initial_req(),
    }


async def _run(transport: FakeAsyncTransport, language: str = "en") -> Any:
    pipeline = BinaryDiscoveryPipeline(transport, model="kimi-k2.6", clock=FakeClock())
    return await pipeline.run_step(
        grid_or_rows=parse_grid(SAMPLE_ROWS),
        initial_request="open up the center",
        initial_designer_turns=[{"id": "t1", "content": "open up the center"}],
        language=language,
    )


def _menu_from_repair(transport: FakeAsyncTransport) -> list[dict[str, Any]]:
    repair = transport.calls[1]["messages"][-1]["content"]
    marker = "write your own labels and question): "
    assert marker in repair, repair
    options, _ = json.JSONDecoder().raw_decode(repair.split(marker, 1)[1])
    return options


@pytest.mark.asyncio
async def test_retry_prompt_lists_verified_feasible_branches() -> None:
    transport = FakeAsyncTransport(
        [_ask(_doomed_branch(), _water_branch()), _ask(_wall_branch(), _water_branch())]
    )
    result = await _run(transport)

    assert result.attempts_used == 2
    assert result.deterministic_branch_indices == ()
    options = _menu_from_repair(transport)
    kinds = {(o["promise"]["kind"], o["promise"]["component"]) for o in options}
    assert ("reduce_obstacles", "internal_walls") in kinds
    assert ("reduce_obstacles", "water") in kinds
    assert all({"strategy", "promise"} <= set(o) for o in options)
    # The menu is not part of the error message (which can reach logs and API responses).
    assert "verifiedFeasibleOptions" not in transport.calls[1]["messages"][-1]["content"].split(
        "Validation error:", 1
    )[1].split("\n", 1)[0]


@pytest.mark.asyncio
async def test_salvage_keeps_verified_model_branch_and_fills_from_menu() -> None:
    transport = FakeAsyncTransport(
        [_ask(_doomed_branch(), _water_branch()), _ask(_doomed_branch(), _water_branch())]
    )
    result = await _run(transport)

    assert result.attempts_used == 2
    assert result.deterministic_branch_indices == (2,)
    step = result.step
    assert step["action"] == "ask"
    assert step["question"] == get_message("binary.fallback.question", "en")
    labels = [b["label"] for b in step["branches"]]
    assert labels[0] == "Clear center water"
    assert labels[1] != labels[0]
    assert step["branches"][1]["promise"] != step["branches"][0]["promise"]
    # Both branches are backed by verified, solvable candidates in the same order.
    assert [c.label for c in result.branch_candidates] == labels
    assert [c.branch_index for c in result.branch_candidates] == [1, 2]
    for candidate in result.branch_candidates:
        assert candidate.solve_result.solvable
        assert all(outcome["passed"] for outcome in candidate.promise_outcomes)


@pytest.mark.asyncio
async def test_salvage_uses_two_menu_branches_when_no_model_branch_survives() -> None:
    doomed_pair = _ask(_doomed_branch("Widen A"), _doomed_branch("Widen B"))
    doomed_pair["branches"][1]["promise"]["corridor"]["axis"] = "vertical"
    transport = FakeAsyncTransport([doomed_pair, json.loads(json.dumps(doomed_pair))])
    result = await _run(transport, language="zh-CN")

    assert result.deterministic_branch_indices == (1, 2)
    template_labels = {t["label"] for t in fallback_branch_templates(SAMPLE_ROWS, "zh-CN")}
    assert {b["label"] for b in result.step["branches"]} <= template_labels
    assert result.step["question"] == get_message("binary.fallback.question", "zh-CN")


@pytest.mark.asyncio
async def test_no_verified_menu_reports_directions_exhausted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(binary_pipeline_mod, "fallback_branch_templates", lambda rows, lang: [])
    transport = FakeAsyncTransport(
        [_ask(_doomed_branch(), _water_branch()), _ask(_doomed_branch(), _water_branch())]
    )
    result = await _run(transport)

    assert result.directions_exhausted is True
    assert result.branch_candidates == ()
    assert result.deterministic_branch_indices == ()
    # Verified requirements survive so the retry_pending topic can be retried later.
    assert result.initial_requirements is not None
    # The hint goes to the model's retry prompt only.
    assert "No deterministic branch was verified feasible" in transport.calls[1]["messages"][-1][
        "content"
    ]


def _shorter_branch_with_wrong_component() -> dict[str, Any]:
    """The L8 live failure shape: a shorter_solution promise that breaks its own schema."""
    return {
        "label": "Make the route shorter",
        "strategy": _wall_branch()["strategy"],
        "promise": {"kind": "shorter_solution", "component": "internal_walls", "focus": None},
    }


@pytest.mark.asyncio
async def test_schema_invalid_branch_is_reported_precisely_and_salvaged() -> None:
    bad = _ask(_shorter_branch_with_wrong_component(), _water_branch())
    transport = FakeAsyncTransport([bad, json.loads(json.dumps(bad))])
    result = await _run(transport)

    repair = transport.calls[1]["messages"][-1]["content"]
    assert "Branch 1 failed schema validation (promise.shorter_solution.component" in repair
    # The discriminated union reports only the shorter_solution variant's error.
    assert "ReduceObstaclesPromisePayload" not in repair
    assert "WidenCorridorPromisePayload" not in repair
    labels = [b["label"] for b in result.step["branches"]]
    assert labels[0] == _water_branch()["label"]
    assert result.deterministic_branch_indices == (2,)
    assert [c.branch_index for c in result.branch_candidates] == [1, 2]


@pytest.mark.asyncio
async def test_duplicate_branch_labels_are_salvaged_instead_of_failing() -> None:
    twin = {**_wall_branch(), "label": _water_branch()["label"]}
    duplicated = _ask(_water_branch(), twin)
    transport = FakeAsyncTransport([duplicated, json.loads(json.dumps(duplicated))])
    result = await _run(transport)

    repair = transport.calls[1]["messages"][-1]["content"]
    assert "Branch 2" in repair and "duplicates branch 1" in repair
    labels = [b["label"] for b in result.step["branches"]]
    assert labels[0] == _water_branch()["label"]
    assert len(set(labels)) == 2
    assert result.deterministic_branch_indices == (2,)


@pytest.mark.asyncio
async def test_repaired_branch_on_retry_needs_no_salvage() -> None:
    bad = _ask(_shorter_branch_with_wrong_component(), _water_branch())
    transport = FakeAsyncTransport([bad, _ask(_wall_branch(), _water_branch())])
    result = await _run(transport)

    assert result.attempts_used == 2
    assert result.deterministic_branch_indices == ()
    assert result.directions_exhausted is False


def test_corridor_candidates_satisfy_widen_geometry() -> None:
    rows = (
        "############",
        "#..........#",
        "#.p.s..t...#",
        "#.#######..#",
        "#..........#",
        "#.#######..#",
        "#..s...t...#",
        "#..........#",
        "#..........#",
        "############",
    )
    picked = corridor_candidates(rows, limit=3)
    assert picked
    for row, col, axis in picked:
        width = _corridor_span(rows, row, col, axis)
        along = _corridor_span(rows, row, col, "horizontal" if axis == "vertical" else "vertical")
        assert 0 < width < along and along >= 3


def test_fallback_templates_are_localized() -> None:
    en = [t["label"] for t in fallback_branch_templates(SAMPLE_ROWS, "en")]
    zh = [t["label"] for t in fallback_branch_templates(SAMPLE_ROWS, "zh-CN")]
    assert en[0] == "Remove some internal walls"
    assert zh[0] == "移除部分内墙"
    assert len(en) == len(zh)


@pytest.mark.asyncio
async def test_api_change_request_salvages_and_audits_deterministic_branch(
    tmp_path: Any,
) -> None:
    """End to end: two failed attempts still publish an A/B question, and the audit says so."""
    from types import SimpleNamespace

    from tests.conftest import build_test_app_bundle, extract_hash_param

    bad = json.dumps(_ask(_doomed_branch(), _water_branch()))
    bundle = build_test_app_bundle(
        tmp_path,
        cocreation_responses=[bad, bad],
        demo_level_generator=lambda: SimpleNamespace(rows=SAMPLE_ROWS, seed=1),
    )
    async with bundle.client() as client:
        created = (
            await client.post(
                "/api/demo-sessions", json={"language": "en", "idempotencyKey": "salvage-1"}
            )
        ).json()
        sid = created["sessionId"]
        await client.post(
            f"/api/sessions/{sid}/browser-access",
            json={"bootstrapToken": extract_hash_param(created["launchUrl"], "bootstrap")},
        )
        v1 = (
            await client.patch(f"/api/sessions/{sid}/language", json={"language": "en"})
        ).json()["currentVersionId"]
        response = await client.post(
            f"/api/sessions/{sid}/messages",
            json={
                "content": "open up the center",
                "baseVersionId": v1,
                "idempotencyKey": "salvage-msg",
                "requestProposal": True,
            },
        )
    assert response.status_code == 200, response.text
    question = next(
        t["guidance"]["proposalQuestion"]
        for t in reversed(response.json()["turns"])
        if t["guidance"].get("proposalQuestion")
    )
    assert [c["label"] for c in question["choices"]][0] == "Clear center water"
    assert len(question["choices"]) == 2

    with bundle.container.db.read_conn() as conn:
        payloads = [
            json.loads(row["payload_json"])
            for row in conn.execute(
                "SELECT payload_json FROM audit_events WHERE event_type = 'reply_delivery_outcome'"
            ).fetchall()
        ]
    binary = [p for p in payloads if p.get("task") == "binary_discovery"]
    assert binary and binary[-1]["deterministicBranchIndices"] == [2]
    assert binary[-1]["fullQualityPassed"] is False


@pytest.mark.asyncio
async def test_api_change_request_without_verified_directions_replies_readably(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """L9 end to end: no verified A/B pair gives a 200 readable reply and a retryable topic."""
    from types import SimpleNamespace

    from tests.conftest import build_test_app_bundle, extract_hash_param

    monkeypatch.setattr(binary_pipeline_mod, "fallback_branch_templates", lambda rows, lang: [])
    twin = {**_wall_branch(), "label": _water_branch()["label"]}
    duplicated = json.dumps(_ask(_water_branch(), twin))
    bundle = build_test_app_bundle(
        tmp_path,
        cocreation_responses=[duplicated, duplicated],
        demo_level_generator=lambda: SimpleNamespace(rows=SAMPLE_ROWS, seed=1),
    )
    async with bundle.client() as client:
        created = (
            await client.post(
                "/api/demo-sessions", json={"language": "en", "idempotencyKey": "exhaust-1"}
            )
        ).json()
        sid = created["sessionId"]
        await client.post(
            f"/api/sessions/{sid}/browser-access",
            json={"bootstrapToken": extract_hash_param(created["launchUrl"], "bootstrap")},
        )
        v1 = (
            await client.patch(f"/api/sessions/{sid}/language", json={"language": "en"})
        ).json()["currentVersionId"]
        response = await client.post(
            f"/api/sessions/{sid}/messages",
            json={
                "content": "open up the center",
                "baseVersionId": v1,
                "idempotencyKey": "exhaust-msg",
                "requestProposal": True,
            },
        )
    assert response.status_code == 200, response.text
    assistant = response.json()["turns"][-1]
    assert assistant["role"] == "assistant"
    assert assistant["content"] == get_message("binary.directions_exhausted", "en")
    assert assistant["guidance"]["replyType"] == "proposal_search_exhausted"
    assert response.json()["proposalFlowState"]["status"] == "retry_pending"

    with bundle.container.db.read_conn() as conn:
        topic_state = json.loads(
            conn.execute(
                "SELECT state_json FROM binary_discovery_topics WHERE session_id = ?", (sid,)
            ).fetchone()["state_json"]
        )
        payloads = [
            json.loads(row["payload_json"])
            for row in conn.execute(
                "SELECT payload_json FROM audit_events WHERE event_type = 'reply_delivery_outcome'"
            ).fetchall()
        ]
    assert topic_state["status"] == "retry_pending"
    assert topic_state["failureCode"] == "PROPOSAL_SEARCH_EXHAUSTED"
    assert topic_state["retryAction"]["kind"] == "start"
    assert topic_state["initialRequirements"] is not None
    binary = [p for p in payloads if p.get("task") == "binary_discovery"]
    assert binary[-1]["failureCode"] == "PROPOSAL_SEARCH_EXHAUSTED"
    assert binary[-1]["fullQualityPassed"] is False
    # L13: both rejected attempts are audited with their codes, not just attemptsUsed=2.
    assert binary[-1]["attemptsUsed"] == 2
    assert binary[-1]["attemptFailures"] == [
        {"task": "binary_discovery", "attempt": 1, "code": "BINARY_BRANCH_INVALID"},
        {"task": "binary_discovery", "attempt": 2, "code": "BINARY_BRANCH_INVALID"},
    ]


def _first_prompt_payload(transport: FakeAsyncTransport) -> tuple[str, dict[str, Any]]:
    messages = transport.calls[0]["messages"]
    return messages[0]["content"], json.loads(messages[-1]["content"])


@pytest.mark.asyncio
async def test_first_prompt_offers_verified_options_computed_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """L11: the verified menu is offered on attempt 1 and reused for the repair hint."""
    calls: list[int] = []
    real_templates = binary_pipeline_mod.fallback_branch_templates

    def _spy(rows: Any, lang: Any) -> list[dict[str, Any]]:
        calls.append(1)
        return real_templates(rows, lang)

    monkeypatch.setattr(binary_pipeline_mod, "fallback_branch_templates", _spy)
    transport = FakeAsyncTransport(
        [_ask(_doomed_branch(), _water_branch()), _ask(_wall_branch(), _water_branch())]
    )
    result = await _run(transport)

    system, payload = _first_prompt_payload(transport)
    options = payload["verifiedFeasibleOptions"]
    kinds = {(o["promise"]["kind"], o["promise"]["component"]) for o in options}
    assert {("reduce_obstacles", "internal_walls"), ("reduce_obstacles", "water")} <= kinds
    assert "verifiedFeasibleOptions lists strategy+promise pairs" in system
    # Same menu in the repair hint, searched only once for the whole request.
    assert _menu_from_repair(transport) == options
    assert calls == [1]
    assert result.attempts_used == 2


@pytest.mark.asyncio
async def test_branches_copied_from_first_prompt_options_pass_first_attempt() -> None:
    probe = FakeAsyncTransport([_ask(_wall_branch(), _water_branch())])
    await _run(probe)
    options = _first_prompt_payload(probe)[1]["verifiedFeasibleOptions"]
    copied = [
        {"label": f"Option {i}", "strategy": o["strategy"], "promise": o["promise"]}
        for i, o in enumerate(options[:2], start=1)
    ]
    transport = FakeAsyncTransport([_ask(*copied)])
    result = await _run(transport)
    assert result.attempts_used == 1
    assert result.attempt_failures == ()
    assert len(result.branch_candidates) == 2


@pytest.mark.asyncio
async def test_no_upfront_menu_when_asking_disabled_short_on_time_or_solver_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plan_step = {
        "action": "plan",
        "question": "",
        "note": "",
        "branches": [],
        "planStrategies": [_wall_branch()["strategy"]],
        "protectedEntities": [],
        "initialRequirements": _valid_initial_req(),
    }
    clock = FakeClock(monotonic_time=0.0)

    async def _step(transport: FakeAsyncTransport, **kwargs: Any) -> None:
        pipeline = BinaryDiscoveryPipeline(transport, model="kimi-k2.6", clock=clock)
        await pipeline.run_step(
            grid_or_rows=parse_grid(SAMPLE_ROWS),
            initial_request="open up the center",
            initial_designer_turns=[{"id": "t1", "content": "open up the center"}],
            **kwargs,
        )

    short = FakeAsyncTransport([_ask(_wall_branch(), _water_branch())])
    await _step(short, deadline=30.0)  # under the 45 s up-front threshold
    assert "verifiedFeasibleOptions" not in _first_prompt_payload(short)[1]

    def _broken_solver(*args: Any, **kwargs: Any) -> Any:
        raise binary_pipeline_mod.SolverError("SOLVER_UNAVAILABLE", "solver unavailable")

    monkeypatch.setattr(binary_pipeline_mod, "solve_min_steps", _broken_solver)
    broken = FakeAsyncTransport([plan_step])
    await _step(broken)
    assert "verifiedFeasibleOptions" not in _first_prompt_payload(broken)[1]
