"""Final planning reuses maps the A/B step already verified (2026-12-04).

A real map came back "not found" after the A/B step had verified a 31 -> 29 option: the
verified-list search happened to reach that map (it excluded an earlier entry's map, which
changes the width-limited beam), while final planning searched again from scratch and missed
it. Final planning now re-validates the step's verified maps (chosen option, or the option a
plan copied) before a new beam search. Maps are synthetic; no model is called.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from server.core.clock import FakeClock
from server.core.generator import generate_demo_level
from server.core.grid import parse_grid
from server.core.solver import SolverError, solve_min_steps
from server.domain.proposals import ProposalSearchExhausted, connected_outer_shell
from server.llm.pipelines import proposal as proposal_mod
from server.llm.pipelines.binary import BinaryDiscoveryPipeline
from server.llm.pipelines.proposal import ProposalPipeline
from tests.server.test_binary_proposal_schemas import FakeAsyncTransport

TURN = {"id": "t1", "content": "我想让这关简单一些"}


def _shorter_by_one_wall(rows: tuple[str, ...]) -> tuple[str, ...] | None:
    base = solve_min_steps(rows).solution_steps
    shell = connected_outer_shell(rows)
    for y, row in enumerate(rows):
        for x, tile in enumerate(row):
            if tile != "#" or (x, y) in shell:
                continue
            cand = [list(r) for r in rows]
            cand[y][x] = "."
            cand_rows = tuple("".join(r) for r in cand)
            try:
                if base - solve_min_steps(cand_rows).solution_steps >= 2:
                    return cand_rows
            except SolverError:
                continue
    return None


def _easier_record() -> dict[str, Any]:
    return {
        "requirements": [
            {
                "component": "gameplay",
                "property": "solutionSteps",
                "relation": "decrease",
                "strength": "goal",
                "entities": [],
                "value": None,
                "unit": "none",
                "priorityEvidenceSpan": "",
                "focused": False,
                "sourceTurnId": "t1",
                "evidenceSpan": TURN["content"],
                "statement": "让关卡更简单",
                "scope": "all",
                "requirementId": "r1",
            }
        ],
        "automaticBindings": [],
        "exactTransitions": [],
    }


def _level_with_shortcut() -> tuple[tuple[str, ...], tuple[str, ...]]:
    for seed in range(40):
        rows = generate_demo_level(seed=seed).rows
        seed_rows = _shorter_by_one_wall(rows)
        if seed_rows is not None:
            return rows, seed_rows
    raise AssertionError("no generated level with a one-wall shortcut")


@pytest.mark.asyncio
async def test_final_planning_delivers_a_verified_seed_when_the_search_misses_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rows, seed_rows = _level_with_shortcut()

    def _miss(*args: Any, **kwargs: Any) -> Any:
        raise ProposalSearchExhausted({"failureReasons": {"metric_goal_not_met": 52}})

    monkeypatch.setattr(proposal_mod, "search_revision_plan", _miss)
    strategy = {
        "effect": "open_route",
        "focus": None,
        "operators": ["remove_wall"],
        "preserve": ["water"],
        "editBudget": 2,
        "metricGoals": [],
    }

    async def _generate(seeds: list[tuple[str, ...]]) -> Any:
        pipeline = ProposalPipeline(
            FakeAsyncTransport(["not json"] * 4), model="kimi-k2.6", clock=FakeClock()
        )
        return await pipeline.generate_proposal(
            grid_or_rows=parse_grid(rows),
            authorized_brief=TURN["content"],
            designer_turns=[TURN],
            requirement_record=_easier_record(),
            precompiled_strategies=[strategy],
            language="zh-CN",
            direction="easier",
            seed_candidates=seeds,
        )

    result = await _generate([seed_rows])
    assert result.source == "verified_choice_candidate"
    assert tuple(result.candidate_grid.rows) == parse_grid(seed_rows).rows
    # A seed that misses the direction (the unchanged map) is never delivered.
    with pytest.raises(ProposalSearchExhausted):
        await _generate([rows])


@pytest.mark.asyncio
async def test_a_plan_copied_from_a_verified_option_carries_its_map() -> None:
    rows, _ = _level_with_shortcut()
    probe = FakeAsyncTransport([{"action": "blocked", "note": "x", "initialRequirements": None}])
    await BinaryDiscoveryPipeline(probe, model="kimi-k2.6", clock=FakeClock()).run_step(
        grid_or_rows=parse_grid(rows),
        initial_request=TURN["content"],
        initial_designer_turns=[TURN],
        language="zh-CN",
    )
    options = json.loads(probe.calls[0]["messages"][-1]["content"])["verifiedFeasibleOptions"]
    shortening = [o for o in options if o["measuredEffect"]["shortensSolution"]]
    assert shortening
    record = _easier_record()
    record["requirements"][0].pop("requirementId")
    plan = {
        "action": "plan",
        "question": "",
        "note": "",
        "branches": [],
        "planStrategies": [dict(shortening[0]["strategy"])],
        "protectedEntities": [],
        "initialRequirements": {**record, "direction": "easier"},
    }
    result = await BinaryDiscoveryPipeline(
        FakeAsyncTransport([plan]), model="kimi-k2.6", clock=FakeClock()
    ).run_step(
        grid_or_rows=parse_grid(rows),
        initial_request=TURN["content"],
        initial_designer_turns=[TURN],
        language="zh-CN",
    )
    assert result.step["action"] == "plan"
    assert result.seed_rows
    # The copied option's promise travels with the plan (final proposal promises).
    assert [p["kind"] for p in result.plan_promises] == [shortening[0]["promise"]["kind"]]
    base = solve_min_steps(rows).solution_steps
    assert any(base - solve_min_steps(seed).solution_steps >= 2 for seed in result.seed_rows)


@pytest.mark.asyncio
async def test_chosen_option_map_is_delivered_before_any_model_map_operations() -> None:
    # 2026-12-05 decision: a verified A/B map that passes final checks is delivered as is
    # (live run: 5/11 offers were a different model-made map than the option the player
    # picked, and model map operations passed only 11/18 first time).
    rows, seed_rows = _level_with_shortcut()
    strategy = {
        "effect": "open_route",
        "focus": None,
        "operators": ["remove_wall"],
        "preserve": ["water"],
        "editBudget": 2,
        "metricGoals": [],
    }
    transport = FakeAsyncTransport(["not json"] * 4)
    pipeline = ProposalPipeline(transport, model="kimi-k2.6", clock=FakeClock())
    result = await pipeline.generate_proposal(
        grid_or_rows=parse_grid(rows),
        authorized_brief=TURN["content"],
        designer_turns=[TURN],
        requirement_record=_easier_record(),
        precompiled_strategies=[strategy],
        language="zh-CN",
        direction="easier",
        seed_candidates=[seed_rows],
    )
    assert result.source == "verified_choice_candidate"
    assert tuple(result.candidate_grid.rows) == parse_grid(seed_rows).rows
    assert transport.calls == []
    assert result.attempt_failures == ()
