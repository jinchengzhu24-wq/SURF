"""Phase 3 (2026-12-04): roomier / cramped directions, their tactics and map-space metrics.

- space_features: floorCells, openBlocks (fully walkable 2x2 windows), corridorCells and
  deadEnds (analysis only); walls and water both block, like the solver.
- roomier tactic: removed walls/water create >= 2 more open 2x2 areas; cramped tactic: added
  walls/water remove >= 2 open 2x2 areas; narrow_corridor: a corridor cross-section loses
  >= 1 cell. None of them carries a step constraint.
- The beam search takes candidate tiles from the order the tactic declares.
- Route-feature box labels are sorted, so the map-ops prompt no longer depends on the
  per-process hash seed.

Maps are synthetic; no model is called. Every test fails on a58c26b.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from server.core.clock import FakeClock
from server.core.generator import generate_demo_level
from server.core.grid import parse_grid
from server.core.solver import solve_min_steps
from server.core.space_features import space_features
from server.domain.proposals import (
    ProposalSearchExhausted,
    build_tradeoff_notice,
    check_promises,
    compile_choice_requirements_deterministic,
    parse_revision_plan,
    search_revision_plan,
)
from server.domain.proposals.binary_discovery import BinaryError
from server.llm.pipelines.binary import BinaryDiscoveryPipeline
from tests.server.test_binary_proposal_schemas import FakeAsyncTransport

REPO = Path(__file__).resolve().parents[2]

OPEN_ROOM = (
    "############",
    "#..........#",
    "#.p........#",
    "#...s......#",
    "#..........#",
    "#......t...#",
    "#..........#",
    "#..........#",
    "#..........#",
    "############",
)


def test_space_features_follow_the_agreed_definitions() -> None:
    rows = (
        "#######",
        "#.....#",
        "###.###",
        "#.@.#.#",
        "#######",
    )
    features = space_features(rows)
    # Walkable: row 1 x1..5 (5), (3,2), row 3 x1, x3, x5 -> 9; '@' blocks like '#'.
    assert features["floorCells"] == 9
    assert features["openBlocks"] == 0
    # Passage cells: (2,1),(3,1)? (3,1) has down too -> not; (2,1),(4,1) left+right only.
    # (3,2): up+down only.
    assert features["corridorCells"] == 3
    # Dead ends: (1,1),(5,1) and (3,3) touch exactly one walkable cell; (1,3),(5,3) none.
    assert features["deadEnds"] == 3
    assert space_features(OPEN_ROOM)["openBlocks"] == 9 * 7


def _promise(kind: str, component: str = "obstacles") -> dict[str, Any]:
    return {"kind": kind, "component": component, "focus": None}


def test_roomier_and_cramped_promises_check_open_blocks_and_passages() -> None:
    walled = list(OPEN_ROOM)
    walled[4] = "#....#.....#"
    walled[5] = "#....#.t...#"
    before = tuple(walled)
    # Removing both inner walls restores 6 open 2x2 areas (>= the threshold): roomier passes.
    assert check_promises(before, OPEN_ROOM, [_promise("roomier")])[0]["passed"]
    # One open 2x2 area more is not enough: a wall in the inner corner touches only one.
    corner = list(OPEN_ROOM)
    corner[1] = "##.........#"
    assert space_features(OPEN_ROOM)["openBlocks"] - space_features(corner)["openBlocks"] == 1
    with pytest.raises(BinaryError):
        check_promises(tuple(corner), OPEN_ROOM, [_promise("roomier")])
    # The reverse edit removes open 2x2 areas: cramped passes.
    assert check_promises(OPEN_ROOM, before, [_promise("cramped")])[0]["passed"]
    with pytest.raises(BinaryError):
        check_promises(OPEN_ROOM, OPEN_ROOM, [_promise("cramped")])


@pytest.mark.parametrize(
    ("kind", "effect", "operators", "goal"),
    [
        ("roomier", "open_route", ["remove_wall", "remove_water"], "increase"),
        ("cramped", "narrow_route", ["add_wall", "add_water"], None),
    ],
)
def test_search_realizes_space_directions_on_generated_maps(
    kind: str, effect: str, operators: list[str], goal: str | None
) -> None:
    from server.domain.proposals.strategies import candidate_order_for

    promise = _promise(kind)
    plan = parse_revision_plan(
        {
            "strategies": [
                {
                    "effect": effect,
                    "focus": None,
                    "operators": operators,
                    "preserve": [],
                    "editBudget": 2,
                    "metricGoals": (
                        [{"metric": "openBlocks", "direction": goal, "minimumDelta": 2}]
                        if goal
                        else []
                    ),
                }
            ]
        }
    )
    realized = 0
    for seed in range(8):
        level = generate_demo_level(seed=seed)

        def _validate(rows: list[str], base: Any = level.rows) -> Any:
            solved = solve_min_steps(rows, deadline_seconds=2.0)
            check_promises(base, rows, [promise])
            return solved

        try:
            search_revision_plan(
                level.rows,
                plan,
                _validate,
                baseline_metrics=level.validation.as_dict(),
                maximum_valid_candidates=1,
                candidate_order=candidate_order_for([promise]),
            )
        except ProposalSearchExhausted:
            continue
        realized += 1
    assert realized >= 7


def _space_ask(record_text: str, kind: str, rows: tuple[str, ...]) -> Any:
    return {
        "action": "ask",
        "question": "你想怎么调整空间？",
        "note": "",
        "branches": [
            {
                "label": "拆墙",
                "strategy": {
                    "effect": "open_route" if kind == "roomier" else "narrow_route",
                    "focus": None,
                    "operators": ["remove_wall" if kind == "roomier" else "add_wall"],
                    "preserve": ["water"],
                    "editBudget": 2,
                },
                "promise": _promise(kind, "internal_walls"),
            },
            {
                "label": "改水",
                "strategy": {
                    "effect": "open_route" if kind == "roomier" else "narrow_route",
                    "focus": None,
                    "operators": ["remove_water" if kind == "roomier" else "add_water"],
                    "preserve": ["walls"],
                    "editBudget": 2,
                },
                "promise": _promise(kind, "water"),
            },
        ],
        "planStrategies": [],
        "protectedEntities": [],
        "initialRequirements": {
            "difficultyDirection": "none",
            "requirements": [
                {
                    "component": "gameplay",
                    "property": "experience",
                    "relation": "seek",
                    "strength": "goal",
                    "entities": [],
                    "value": None,
                    "unit": "none",
                    "priorityEvidenceSpan": "",
                    "focused": False,
                    "sourceTurnId": "t1",
                    "evidenceSpan": record_text,
                    "statement": record_text,
                    "scope": "all",
                }
            ],
            "automaticBindings": [],
            "exactTransitions": [],
        },
    }


@pytest.mark.asyncio
async def test_menu_offers_space_directions_with_measured_space_effect() -> None:
    rows = generate_demo_level(seed=4).rows
    text = "让空间更开阔一些"
    # With the +4 threshold one roomier branch may miss on this map: allow the retry.
    transport = FakeAsyncTransport(
        [_space_ask(text, "roomier", rows), _space_ask(text, "roomier", rows)]
    )
    pipeline = BinaryDiscoveryPipeline(transport, model="kimi-k2.6", clock=FakeClock())
    result = await pipeline.run_step(
        grid_or_rows=parse_grid(rows),
        initial_request=text,
        initial_designer_turns=[{"id": "t1", "content": text}],
        language="zh-CN",
    )
    options = json.loads(transport.calls[0]["messages"][-1]["content"])["verifiedFeasibleOptions"]
    kinds = [option["promise"]["kind"] for option in options]
    from server.domain.proposals.directions import SPACE_MIN_DELTA

    assert "roomier" in kinds or "cramped" in kinds
    assert kinds.count("longer_solution") >= 1  # harder slots are not squeezed out
    for option in options:
        effect = option["measuredEffect"]
        assert {"openBlocks", "opensSpace", "tightensSpace"} <= set(effect)
        if option["promise"]["kind"] == "roomier":
            gained = effect["openBlocks"]["after"] - effect["openBlocks"]["before"]
            assert gained >= SPACE_MIN_DELTA
            assert effect["opensSpace"] is True
    base = space_features(rows)["openBlocks"]
    # The record's direction is "none": a filled-in branch may be any verified tactic, but a
    # roomier branch must keep its own promise.
    for candidate, branch in zip(
        result.branch_candidates, result.step.get("branches") or [], strict=False
    ):
        if branch["promise"]["kind"] == "roomier":
            assert space_features(candidate.rows)["openBlocks"] - base >= SPACE_MIN_DELTA


def test_choices_compile_to_space_requirements_and_cards_show_them() -> None:
    turns = [{"id": "t1", "content": "改一下"}]
    compiled = compile_choice_requirements_deterministic(
        [
            {"label": "更开阔", "promise": _promise("roomier"), "sourceTurnId": "t1"},
            {"label": "更紧凑", "promise": _promise("cramped"), "sourceTurnId": "t1"},
        ],
        turns,
    )
    assert [(r["property"], r["relation"], r["strength"]) for r in compiled] == [
        ("openBlocks", "increase", "goal"),
        ("openBlocks", "decrease", "goal"),
    ]
    record = {"requirements": [{**compiled[0], "requirementId": "r1"}]}
    outcome = {
        "requirementId": "r1",
        "statement": "更开阔",
        "strength": "goal",
        "property": "openBlocks",
        "status": "fulfilled",
        "before": 3,
        "after": 6,
        "passed": True,
    }
    assert "2×2 空地 3 → 6（目标：增加）" in build_tradeoff_notice(record, [outcome], "zh-CN")


_LABEL_ORDER_SCRIPT = """
import json, sys
sys.path.insert(0, {repo!r})
from server.core.clock import FakeClock
from server.core.grid import parse_grid
from server.core.solver import solve_min_steps
from server.llm.pipelines._proposal_eval import compute_route_features
rows = {rows!r}
grid = parse_grid(rows)
features = compute_route_features(
    grid, solve_min_steps(grid), need_min_pushes=False, deadline_seconds=None, clock=FakeClock()
)
runs, stops = features.get("firstRuns", {{}}), features.get("interruptions", {{}})
print(json.dumps([list(runs), list(stops)]))
"""


def test_route_feature_box_labels_do_not_depend_on_the_hash_seed() -> None:
    rows = generate_demo_level(seed=0).rows
    script = _LABEL_ORDER_SCRIPT.format(repo=str(REPO), rows=tuple(rows))
    orders = set()
    for seed in range(6):
        env = {**os.environ, "PYTHONHASHSEED": str(seed)}
        out = subprocess.run(
            [sys.executable, "-c", script], capture_output=True, text=True, env=env, check=True
        ).stdout.strip()
        orders.add(out)
    assert len(orders) == 1
    first_runs, interruptions = json.loads(orders.pop())
    assert first_runs == sorted(first_runs) and len(first_runs) == 2
    assert interruptions == sorted(interruptions)
