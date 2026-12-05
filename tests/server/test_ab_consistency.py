"""A/B consistency fixes (phase 3, 2026-12-04).

1. A difficulty direction from an earlier topic never conflicts with a new topic: requirement
   evidence comes only from the current topic's designer turns.
2. The two A/B options never show the same map.
3. The verified list and a filled-in A/B prefer two different tactics.
4. The verified-list cost is measured (templates, verified, skipped by budget, time).

Maps are synthetic; no model is called.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from server.core.clock import FakeClock
from server.core.generator import generate_demo_level
from server.core.grid import parse_grid
from server.llm.pipelines.binary import BinaryDiscoveryPipeline
from tests.server.test_binary_proposal_schemas import FakeAsyncTransport


def _record(text: str, relation: str, direction: str) -> dict[str, Any]:
    return {
        "direction": direction,
        "requirements": [
            {
                "component": "gameplay",
                "property": "solutionSteps",
                "relation": relation,
                "strength": "goal",
                "entities": [],
                "value": None,
                "unit": "none",
                "priorityEvidenceSpan": "",
                "focused": False,
                "sourceTurnId": "t1",
                "evidenceSpan": text,
                "statement": text,
                "scope": "all",
            }
        ],
        "automaticBindings": [],
        "exactTransitions": [],
    }


def _doomed(label: str, column: int) -> dict[str, Any]:
    """widen_corridor on an outer-shell cell: fails the fast precondition on every map."""
    return {
        "label": label,
        "strategy": {
            "effect": "open_route",
            "focus": None,
            "operators": ["remove_wall"],
            "preserve": ["water"],
            "editBudget": 2,
        },
        "promise": {
            "kind": "widen_corridor",
            "component": "internal_walls",
            "corridor": {"row": 2, "column": column, "axis": "horizontal"},
        },
    }


def _ask(branches: list[dict[str, Any]], record: dict[str, Any]) -> dict[str, Any]:
    return {
        "action": "ask",
        "question": "先试哪个？",
        "note": "",
        "branches": branches,
        "planStrategies": [],
        "protectedEntities": [],
        "initialRequirements": record,
    }


async def _run(rows: Any, text: str, responses: list[Any], **kwargs: Any) -> Any:
    transport = FakeAsyncTransport(responses)
    pipeline = BinaryDiscoveryPipeline(transport, model="kimi-k2.6", clock=FakeClock())
    return await pipeline.run_step(
        grid_or_rows=parse_grid(rows),
        initial_request=text,
        initial_designer_turns=[{"id": "t1", "content": text}],
        language="zh-CN",
        **kwargs,
    ), transport


@pytest.mark.asyncio
async def test_earlier_harder_topic_does_not_conflict_with_an_easier_request() -> None:
    rows = generate_demo_level(seed=3).rows
    text = "这次想让这关简单一点"
    # The design context remembers a confirmed harder decision from the previous topic.
    context = {
        "confirmedDirections": [{"statement": "设计的更难一点", "kind": "harder"}],
        "summary": "上一轮把关卡改难了",
    }
    step = _ask([_doomed("A", 3), _doomed("B", 5)], _record(text, "decrease", "easier"))
    result, _ = await _run(rows, text, [step, json.loads(json.dumps(step))], design_context=context)
    codes = [failure.code for failure in result.attempt_failures]
    assert "REQUIREMENT_DIRECTION_CONFLICT" not in codes
    goals = {
        (item["property"], item["relation"])
        for item in result.initial_requirements["requirements"]
    }
    assert ("solutionSteps", "decrease") in goals
    assert result.direction == "easier"


@pytest.mark.parametrize("seed", range(6))
@pytest.mark.asyncio
async def test_filled_in_ab_uses_two_maps_and_prefers_two_tactics(seed: int) -> None:
    rows = generate_demo_level(seed=seed).rows
    text = "让中间开阔一点"
    record = _record(text, "seek", "none")
    record["requirements"][0]["property"] = "experience"
    step = _ask([_doomed("A", 3), _doomed("B", 5)], record)
    result, _ = await _run(rows, text, [step, json.loads(json.dumps(step))])
    if result.step["action"] != "ask":
        return  # one verified option only: planned directly (singleDirectionPlan)
    maps = [candidate.rows for candidate in result.branch_candidates]
    assert len(maps) == 2 and maps[0] != maps[1]
    kinds = [branch["promise"]["kind"] for branch in result.step["branches"]]
    assert kinds[0] != kinds[1]


@pytest.mark.asyncio
async def test_menu_cost_is_reported() -> None:
    rows = generate_demo_level(seed=1).rows
    text = "让中间开阔一点"
    record = _record(text, "seek", "none")
    record["requirements"][0]["property"] = "experience"
    step = _ask([_doomed("A", 3), _doomed("B", 5)], record)
    result, _ = await _run(rows, text, [step, json.loads(json.dumps(step))])
    stats = result.menu_stats
    assert {"templates", "verified", "skippedByBudget", "elapsedMs"} <= set(stats)
    assert stats["templates"] >= 8 and stats["verified"] >= 2
