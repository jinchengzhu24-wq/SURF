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
    doomed_pair = _ask(_doomed_branch("Widen A"), _doomed_branch("Widen B"))
    doomed_pair["branches"][1]["promise"]["corridor"]["axis"] = "vertical"
    transport = FakeAsyncTransport([doomed_pair, json.loads(json.dumps(doomed_pair))])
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
    doomed_pair = _ask(_doomed_branch("Widen A"), _doomed_branch("Widen B"))
    doomed_pair["branches"][1]["promise"]["corridor"]["axis"] = "vertical"
    doomed = json.dumps(doomed_pair)
    bundle = build_test_app_bundle(
        tmp_path,
        cocreation_responses=[doomed, doomed],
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
        {"task": "binary_discovery", "attempt": 1, "code": "BINARY_PREFLIGHT_NOT_FOUND"},
        {"task": "binary_discovery", "attempt": 2, "code": "BINARY_PREFLIGHT_NOT_FOUND"},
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
    # Same menu in the repair hint, searched only once for the whole request. The hint keeps
    # the leading entries (same order) so it stays valid JSON within the 4000-character cap.
    repair_options = _menu_from_repair(transport)
    assert len(repair_options) >= 2
    assert repair_options == options[: len(repair_options)]
    assert len(transport.calls[1]["messages"][-1]["content"].split("\n", 1)[-1]) <= 4000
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


@pytest.mark.asyncio
async def test_shorter_goal_rejects_branches_that_do_not_shorten_the_solution() -> None:
    """An 'easier/shorter' goal never yields an A/B choice whose candidate keeps the same
    solution length: on this open Stage no single obstacle sits on the route, so the
    step reports directions_exhausted instead of offering no-op cards."""
    shorter = _ask(_wall_branch(), _water_branch())
    shorter["initialRequirements"] = _valid_initial_req(
        prop="solutionSteps", relation="decrease"
    )
    transport = FakeAsyncTransport([shorter, json.loads(json.dumps(shorter))])
    result = await _run(transport)

    assert result.directions_exhausted
    assert result.branch_candidates == ()
    repair = transport.calls[1]["messages"][-1]["content"]
    assert "does not shorten the solution" in repair


def test_difficulty_goals_compare_requested_metric_and_direction() -> None:
    from server.core.solver import SolveResult

    def _solve(steps: int, pushes: int) -> SolveResult:
        return SolveResult(True, (), 0, steps, pushes, "")

    meets = binary_pipeline_mod._meets_difficulty_goals
    shorter = frozenset({("solutionSteps", "decrease")})
    fewer_pushes = frozenset({("minimumPushes", "decrease")})
    longer = frozenset({("solutionSteps", "increase")})
    assert meets(_solve(26, 10), _solve(26, 10), frozenset())
    assert not meets(_solve(26, 10), _solve(26, 10), shorter)
    assert meets(_solve(22, 10), _solve(26, 10), shorter)
    assert not meets(_solve(22, 10), _solve(26, 10), fewer_pushes)
    assert meets(_solve(26, 9), _solve(26, 10), fewer_pushes)
    # Harder: only a longer verified solution counts; a shorter one is the opposite.
    assert meets(_solve(30, 10), _solve(26, 10), longer)
    assert not meets(_solve(22, 10), _solve(26, 10), longer)
    record = {"requirements": [_valid_initial_req(prop="solutionSteps", relation="decrease")[
        "requirements"
    ][0]]}
    assert binary_pipeline_mod._difficulty_goals(record) == shorter
    assert binary_pipeline_mod._difficulty_goals(_valid_initial_req()) == frozenset()
    assert binary_pipeline_mod._question_limit(record) == 1


@pytest.mark.asyncio
async def test_internal_wording_in_question_or_note_is_replaced_not_retried() -> None:
    step = _ask(_wall_branch(), _water_branch())
    step["question"] = "Does the designer want walls or water removed?"
    step["note"] = "The designer wants the puzzle easier."
    transport = FakeAsyncTransport([step])
    result = await _run(transport)

    assert result.attempts_used == 1
    assert result.step["question"] == get_message("binary.fallback.question", "en")
    assert result.step["note"] == ""


def test_player_text_guard_covers_designer_and_platform_wording() -> None:
    from server.llm.grounding import find_internal_player_terms

    assert find_internal_player_terms("设计师希望关卡更有趣")
    assert find_internal_player_terms("平台发现两种额外可行方向")
    assert find_internal_player_terms("The platform found two options")
    assert not find_internal_player_terms("你想先试哪个方向？")


@pytest.mark.asyncio
async def test_blocked_note_with_analysis_wording_becomes_readable_message() -> None:
    """Live run: the blocked note leaked '经过确定性搜索验证…设计师…二元分支' verbatim."""
    blocked = {
        "action": "blocked",
        "question": "",
        "note": "唯一经过确定性搜索验证的策略已被平台确认，无法构建满足设计师目标的二元分支。",
        "branches": [],
        "planStrategies": [],
        "protectedEntities": [],
        "initialRequirements": None,
    }
    transport = FakeAsyncTransport([blocked])
    result = await _run(transport, language="zh-CN")

    assert result.step["action"] == "blocked"
    assert result.step["note"] == get_message("binary.directions_exhausted", "zh-CN")


# generate_demo_level(seed=1): exactly one verified menu direction shortens the solution.
SINGLE_SHORTENING_SEED = 1


@pytest.mark.asyncio
async def test_single_verified_direction_becomes_a_plan_instead_of_exhausted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With only one verified direction there is nothing to choose between: plan with it
    rather than replying that no two directions exist (200 generated maps: 84 of the 121
    'no two shortening directions' cases had exactly one)."""
    monkeypatch.setattr(binary_pipeline_mod, "fallback_branch_templates", lambda rows, lang: [])
    transport = FakeAsyncTransport(
        [_ask(_doomed_branch(), _water_branch()), _ask(_doomed_branch(), _water_branch())]
    )
    result = await _run(transport)

    assert result.single_direction_plan is True
    assert result.directions_exhausted is False
    assert result.step["action"] == "plan"
    (planned,) = result.step["planStrategies"]
    assert {k: v for k, v in planned.items() if k != "metricGoals"} == _water_branch()["strategy"]
    assert result.step["branches"] == []
    # The surviving branch came from the model, not the deterministic menu.
    assert result.deterministic_branch_indices == ()
    assert result.initial_requirements is not None


@pytest.mark.asyncio
async def test_single_menu_direction_for_shorter_goal_is_planned() -> None:
    """A real generated map where exactly one verified direction shortens the solution."""
    from server.core.generator import generate_demo_level

    rows = list(generate_demo_level(seed=SINGLE_SHORTENING_SEED).rows)
    doomed_pair = _ask(_doomed_branch("Widen A"), _doomed_branch("Widen B"))
    doomed_pair["branches"][1]["promise"]["corridor"]["row"] = 1
    doomed_pair["branches"][0]["promise"]["corridor"]["row"] = 1
    doomed_pair["branches"][1]["promise"]["corridor"]["axis"] = "vertical"
    doomed_pair["initialRequirements"] = _valid_initial_req(
        evidence_span="make it easier", prop="solutionSteps", relation="decrease"
    )
    transport = FakeAsyncTransport([doomed_pair, json.loads(json.dumps(doomed_pair))])
    pipeline = BinaryDiscoveryPipeline(transport, model="kimi-k2.6", clock=FakeClock())
    result = await pipeline.run_step(
        grid_or_rows=parse_grid(rows),
        initial_request="make it easier",
        initial_designer_turns=[{"id": "t1", "content": "make it easier"}],
        language="zh-CN",
    )

    assert result.single_direction_plan is True
    assert result.step["action"] == "plan"
    assert result.deterministic_branch_indices == (1,)
    # The planned strategy must be reusable by the proposal search without a model call.
    from server.domain.proposals import parse_revision_plan
    from server.llm.pipelines.proposal import validate_revision_plan_against_map

    plan = parse_revision_plan({"strategies": result.step["planStrategies"]})
    validate_revision_plan_against_map(tuple(rows), plan)


def test_requirement_metric_goals_are_carried_into_precompiled_strategies() -> None:
    from server.llm.pipelines.proposal import _with_requirement_metric_goals

    record = _valid_initial_req(prop="solutionSteps", relation="decrease")
    strategies = [{**_water_branch()["strategy"], "metricGoals": []}]
    merged = _with_requirement_metric_goals(strategies, record)
    assert merged is not None
    # 2026-12-04: easier means at least 2 fewer minimum moves.
    assert merged[0]["metricGoals"] == [
        {"metric": "solutionSteps", "direction": "decrease", "minimumDelta": 2}
    ]
    assert strategies[0]["metricGoals"] == []  # input untouched
    # Qualitative goals add nothing; no strategies stays None/empty.
    assert _with_requirement_metric_goals(strategies, _valid_initial_req())[0]["metricGoals"] == []
    assert _with_requirement_metric_goals(None, record) is None


@pytest.mark.asyncio
async def test_planned_shorter_goal_yields_a_shorter_candidate_without_model_help() -> None:
    """Final proposal search (model map edits failing -> beam search) must honour the
    'fewer steps' goal; before, 83/84 single-direction plans kept the same length."""
    from server.core.generator import generate_demo_level
    from server.core.llm_client import UpstreamLLMError
    from server.core.solver import solve_min_steps
    from server.domain.proposals import validate_requirement_record
    from server.llm.grounding import build_stage_facts
    from server.llm.pipelines.proposal import ProposalPipeline

    rows = list(generate_demo_level(seed=SINGLE_SHORTENING_SEED).rows)
    grid = parse_grid(rows)
    turns = [{"id": "t1", "content": "make it easier"}]
    record = validate_requirement_record(
        _valid_initial_req(
            evidence_span="make it easier", prop="solutionSteps", relation="decrease"
        ),
        turns,
        build_stage_facts(grid, None).to_prompt_dict(),
    )
    strategy = {
        "effect": "open_route",
        "focus": None,
        "operators": ["remove_wall", "remove_water"],
        "preserve": [],
        "editBudget": 3,
        "metricGoals": [],
    }
    failing = FakeAsyncTransport(
        [UpstreamLLMError("UPSTREAM_ERROR", "down", retryable=True)] * 8
    )
    pipeline = ProposalPipeline(failing, model="kimi-k2.6", clock=FakeClock())
    result = await pipeline.generate_proposal(
        grid_or_rows=rows,
        authorized_brief="make it easier",
        designer_turns=turns,
        requirement_record=record,
        precompiled_strategies=[strategy],
        language="zh-CN",
    )
    assert result.solve_result.solution_steps < solve_min_steps(grid).solution_steps
    assert "最少步数" in result.tradeoff_notice


@pytest.mark.asyncio
async def test_model_candidate_that_keeps_length_is_not_delivered_for_shorter_goal() -> None:
    """Live run: the model's own map edit passed validation with the steps goal only
    'deferred' (18 -> 18) and was delivered. It must be skipped for the beam search."""
    from server.core.generator import generate_demo_level
    from server.core.grid import outer_shell
    from server.core.solver import solve_min_steps
    from server.domain.proposals import validate_requirement_record
    from server.llm.grounding import build_stage_facts
    from server.llm.pipelines.proposal import ProposalPipeline

    rows = list(generate_demo_level(seed=SINGLE_SHORTENING_SEED).rows)
    grid = parse_grid(rows)
    base_steps = solve_min_steps(grid).solution_steps
    shell = outer_shell(grid.rows)
    same_length_op = None
    for r, line in enumerate(rows):
        for c, ch in enumerate(line):
            if ch not in "#@" or (r, c) in shell:
                continue
            edited = list(rows)
            edited[r] = line[:c] + "." + line[c + 1 :]
            try:
                if solve_min_steps(parse_grid(edited)).solution_steps == base_steps:
                    same_length_op = {
                        "row": r + 1,
                        "column": c + 1,
                        "op": "remove_wall" if ch == "#" else "remove_water",
                        "from": ch,
                        "to": ".",
                    }
                    break
            except Exception:  # noqa: BLE001 - unsolvable edits are skipped
                continue
        if same_length_op:
            break
    assert same_length_op is not None
    map_ops = {
        "candidates": [
            {"strategyIndex": 1, "rationale": "Open a cell", "operations": [same_length_op]}
        ]
    }
    turns = [{"id": "t1", "content": "make it easier"}]
    record = validate_requirement_record(
        _valid_initial_req(
            evidence_span="make it easier", prop="solutionSteps", relation="decrease"
        ),
        turns,
        build_stage_facts(grid, None).to_prompt_dict(),
    )
    strategy = {
        "effect": "open_route",
        "focus": None,
        "operators": ["remove_wall", "remove_water"],
        "preserve": [],
        "editBudget": 3,
        "metricGoals": [],
    }
    pipeline = ProposalPipeline(
        FakeAsyncTransport([map_ops]), model="kimi-k2.6", clock=FakeClock()
    )
    result = await pipeline.generate_proposal(
        grid_or_rows=rows,
        authorized_brief="make it easier",
        designer_turns=turns,
        requirement_record=record,
        precompiled_strategies=[strategy],
        language="en",
    )
    assert result.solve_result.solution_steps < base_steps
    assert result.source == "deterministic_beam_search"


def _prior_wall_choice() -> dict[str, Any]:
    return {
        "questionId": "q1",
        "choiceId": "c1",
        "label": "Clear center wall",
        "promise": {
            "kind": "reduce_obstacles",
            "component": "internal_walls",
            "focus": {"row": 4, "column": 6, "radius": 1},
            "corridor": None,
        },
        "strategy": {**_wall_branch()["strategy"], "metricGoals": []},
    }


async def _followup(transport: FakeAsyncTransport, requirements: dict[str, Any]) -> Any:
    pipeline = BinaryDiscoveryPipeline(transport, model="kimi-k2.6", clock=FakeClock())
    return await pipeline.run_step(
        grid_or_rows=parse_grid(SAMPLE_ROWS),
        initial_request="open up the center",
        initial_designer_turns=[{"id": "t1", "content": "open up the center"}],
        question_count=1,
        selected_choices=[_prior_wall_choice()],
        verified_initial_requirements=requirements,
        language="en",
        max_attempts=1,
    )


@pytest.mark.asyncio
async def test_easier_goal_plans_after_one_answer_instead_of_asking_again() -> None:
    """Live run: an 'easier' topic went through three A/B rounds (~60 s). Once the player
    picked a verified shortening direction, the next step must plan (user decision 2A)."""
    plan = {"action": "plan", "note": "", "planStrategies": [], "protectedEntities": []}
    transport = FakeAsyncTransport([plan])
    result = await _followup(
        transport, _valid_initial_req(prop="solutionSteps", relation="decrease")
    )

    assert result.step["action"] == "plan"
    system, payload = _first_prompt_payload(transport)
    assert "Asking is disabled: the player wants an easier or harder level" in system
    assert "- 'ask':" not in system
    assert "verifiedFeasibleOptions" not in payload

    # Other goals keep the three-question cap: asking is still offered after one answer.
    followup_ask = _ask(_water_branch(), _wall_branch("Clear left wall"))
    followup_ask.pop("initialRequirements")
    other = FakeAsyncTransport([followup_ask])
    await _followup(other, _valid_initial_req())
    assert "- 'ask':" in _first_prompt_payload(other)[0]


def test_question_limit_is_enforced_by_the_step_parser() -> None:
    from server.domain.proposals import BinaryError, parse_binary_step

    ask = _ask(_wall_branch(), _water_branch())
    assert parse_binary_step(ask, 1)["action"] == "ask"
    with pytest.raises(BinaryError) as exc:
        parse_binary_step(ask, 1, question_limit=1)
    assert exc.value.code == "BINARY_QUESTION_LIMIT"
    easier = _valid_initial_req(prop="solutionSteps", relation="decrease")
    assert binary_pipeline_mod._question_limit(easier) == 1
    assert binary_pipeline_mod._question_limit(_valid_initial_req()) == 3
    assert binary_pipeline_mod._question_limit(None) == 3


@pytest.mark.asyncio
async def test_question_claiming_an_applied_edit_is_replaced() -> None:
    """Live run: an A/B question said '已经移除了部分墙壁和水域' before anything was applied."""
    step = _ask(_wall_branch(), _water_branch())
    step["question"] = "I've removed some walls already. Which should go next?"
    step["note"] = "Some water has been cleared."
    transport = FakeAsyncTransport([step])
    result = await _run(transport)

    assert result.attempts_used == 1
    assert result.step["question"] == get_message("binary.fallback.question", "en")
    assert result.step["note"] == ""
    system = transport.calls[0]["messages"][0]["content"]
    assert "nothing has been applied to the map yet" in system


def test_applied_edit_claim_detector() -> None:
    from server.llm.grounding import find_applied_edit_claims

    assert find_applied_edit_claims("我已经移除了部分墙壁和水域，你还想怎么改？")
    assert find_applied_edit_claims("已经把左边的水去掉了")
    assert find_applied_edit_claims("I have widened the corridor.")
    assert not find_applied_edit_claims("你希望移除左边的水，还是打通中间？")
    assert not find_applied_edit_claims("你想保留已经存在的水吗？")
    assert not find_applied_edit_claims("Should we remove the water or widen the corridor?")


@pytest.mark.asyncio
async def test_first_prompt_options_carry_measured_route_effect() -> None:
    """First-attempt branches were often non-shortening (+8-10 s retry): each verified
    option now states its measured minimum moves before -> after."""
    from server.core.solver import solve_min_steps

    transport = FakeAsyncTransport([_ask(_wall_branch(), _water_branch())])
    await _run(transport)
    system, payload = _first_prompt_payload(transport)
    base = solve_min_steps(parse_grid(SAMPLE_ROWS))
    options = payload["verifiedFeasibleOptions"]
    assert options
    for option in options:
        effect = option["measuredEffect"]
        assert effect["solutionSteps"]["before"] == base.solution_steps
        assert effect["solutionPushes"]["before"] == base.solution_pushes
        assert effect["shortensSolution"] == (
            effect["solutionSteps"]["after"] < effect["solutionSteps"]["before"]
        )
    assert "measuredEffect.shortensSolution=true" in system
    # The same annotated menu backs the repair hint.
    retry = FakeAsyncTransport(
        [_ask(_doomed_branch(), _water_branch()), _ask(_wall_branch(), _water_branch())]
    )
    await _run(retry)
    assert all("measuredEffect" in option for option in _menu_from_repair(retry))
