"""Harder/easier difficulty direction (2026-12-04 live incident).

A participant asked to make the level harder; the requirement model recorded
"make it harder" as `solutionSteps decrease`, the A/B question offered only easing directions
and the accepted card went from 27 to 19 minimum moves. Each test below fails on the code
before the fix:

1. The model classifies easier/harder (`difficultyDirection`) and the code derives the goal; a
   record whose wording or the designer's words contradict it is retried.
2. A/B discovery has a harder branch type (`longer_solution`) and filters branches by the
   requested direction.
3. The beam search tries tiles on the current solution route first when it must lengthen it.
4. Final planning never delivers a candidate that misses the verified direction, and the card
   states each step goal next to its result.

Maps are synthetic (`generate_demo_level` seeds); no model is called.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from server.core.clock import FakeClock
from server.core.generator import generate_demo_level
from server.core.grid import parse_grid
from server.core.solver import solve_min_steps
from server.domain.proposals import (
    ProposalSearchExhausted,
    build_tradeoff_notice,
    parse_revision_plan,
    search_revision_plan,
)
from server.domain.proposals.difficulty import (
    DifficultyDirectionError,
    apply_difficulty_direction,
    detect_difficulty_direction,
)
from server.llm.pipelines.binary import BinaryDiscoveryPipeline
from server.llm.pipelines.proposal import _with_requirement_metric_goals
from tests.server.test_binary_proposal_schemas import FakeAsyncTransport

HARDER_TURN = {"id": "t1", "content": "设计的更难一点"}


def _steps_item(relation: str, statement: str, span: str = "设计的更难一点") -> dict[str, Any]:
    return {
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
        "evidenceSpan": span,
        "statement": statement,
        "scope": "all",
    }


def _record(*items: dict[str, Any], direction: str | None = None) -> dict[str, Any]:
    record: dict[str, Any] = {
        "requirements": list(items),
        "automaticBindings": [],
        "exactTransitions": [],
    }
    if direction is not None:
        record["difficultyDirection"] = direction
    return record


def _branch(label: str, kind: str, component: str, operators: list[str]) -> dict[str, Any]:
    effect = "narrow_route" if kind == "longer_solution" else "open_route"
    preserve = ["water"] if operators == ["add_wall"] or operators == ["remove_wall"] else []
    if operators in (["add_water"], ["remove_water"]):
        preserve = ["walls"]
    return {
        "label": label,
        "strategy": {
            "effect": effect,
            "focus": None,
            "operators": operators,
            "preserve": preserve,
            "editBudget": 2,
        },
        "promise": {"kind": kind, "component": component, "focus": None},
    }


def _ask(branches: list[dict[str, Any]], record: dict[str, Any]) -> dict[str, Any]:
    return {
        "action": "ask",
        "question": "你想怎么加难度？",
        "note": "",
        "branches": branches,
        "planStrategies": [],
        "protectedEntities": [],
        "initialRequirements": record,
    }


def _demo_rows(seed: int) -> tuple[str, ...]:
    return generate_demo_level(seed=seed).rows


async def _run_step(transport: FakeAsyncTransport, rows: tuple[str, ...]) -> Any:
    pipeline = BinaryDiscoveryPipeline(transport, model="kimi-k2.6", clock=FakeClock())
    return await pipeline.run_step(
        grid_or_rows=parse_grid(rows),
        initial_request=HARDER_TURN["content"],
        initial_designer_turns=[HARDER_TURN],
        language="zh-CN",
    )


# 1. Direction is derived in code; contradictions are retried ---------------------------------


def test_detects_clear_difficulty_wishes_and_ignores_negated_or_mixed_ones() -> None:
    assert detect_difficulty_direction("设计的更难一点") == "harder"
    assert detect_difficulty_direction("这关太简单了") == "harder"
    assert detect_difficulty_direction("Make it more challenging") == "harder"
    assert detect_difficulty_direction("我想让这关简单一些，新手也能过") == "easier"
    assert detect_difficulty_direction("太难了，帮我改容易点") == "easier"
    assert detect_difficulty_direction("不要太难") is None
    assert detect_difficulty_direction("别太简单") is None
    assert detect_difficulty_direction("不想变难") is None
    # Review 2026-12-04: a negation anywhere in the clause removes its signal.
    assert detect_difficulty_direction("不要让关卡更难") is None
    assert detect_difficulty_direction("别让这关变得更难") is None
    assert detect_difficulty_direction("dont make it harder") is None
    assert detect_difficulty_direction("don't make it harder") is None
    # ...but only that clause, and words like 不错 are not negations.
    assert detect_difficulty_direction("这关不错，可以更难一点") == "harder"
    assert detect_difficulty_direction("no longer too hard, make it harder") == "harder"
    assert detect_difficulty_direction("把水改到右边") is None
    assert detect_difficulty_direction("前面太难，后面更长一点") is None


def test_incident_record_harder_written_as_decrease_is_rejected() -> None:
    incident = _record(_steps_item("decrease", "让关卡更难"))
    with pytest.raises(DifficultyDirectionError):
        apply_difficulty_direction(incident, "none", [HARDER_TURN], language="zh-CN")


def test_harder_direction_overrides_relation_and_adds_missing_step_goal() -> None:
    rewritten = apply_difficulty_direction(
        _record(_steps_item("decrease", "让关卡更难")), "harder", [HARDER_TURN]
    )
    assert [item["relation"] for item in rewritten["requirements"]] == ["increase"]

    water_only = _record(
        {
            **_steps_item("increase", "多加点水", span="设计的更难一点"),
            "component": "water",
            "property": "count",
        }
    )
    derived = apply_difficulty_direction(water_only, "harder", [HARDER_TURN], language="zh-CN")
    steps = [item for item in derived["requirements"] if item["property"] == "solutionSteps"]
    assert len(steps) == 1
    assert steps[0]["relation"] == "increase"
    assert steps[0]["evidenceSpan"] in HARDER_TURN["content"]


def test_layout_words_without_a_direction_are_not_a_conflict() -> None:
    turn = {"id": "t1", "content": "Make center simpler"}
    water = {
        **_steps_item("decrease", "Remove a water tile", span="Make center simpler"),
        "component": "water",
        "property": "count",
    }
    kept = apply_difficulty_direction(_record(water), "none", [turn])
    assert kept["requirements"] == [water]


@pytest.mark.asyncio
async def test_binary_step_retries_inverted_harder_record_and_keeps_increase_goal() -> None:
    rows = _demo_rows(1)
    branches = [
        _branch("加墙挡路", "longer_solution", "internal_walls", ["add_wall"]),
        _branch("加水挡路", "longer_solution", "water", ["add_water"]),
    ]
    incident = _ask(branches, _record(_steps_item("decrease", "让关卡更难")))
    fixed = _ask(
        json.loads(json.dumps(branches)),
        _record(_steps_item("decrease", "让关卡更难"), direction="harder"),
    )
    transport = FakeAsyncTransport([incident, fixed])
    result = await _run_step(transport, rows)

    assert [f.code for f in result.attempt_failures] == ["REQUIREMENT_DIRECTION_CONFLICT"]
    goals = {
        (item["property"], item["relation"])
        for item in result.initial_requirements["requirements"]
    }
    assert ("solutionSteps", "increase") in goals
    base = solve_min_steps(rows).solution_steps
    assert result.step["action"] == "ask"
    assert len(result.branch_candidates) == 2
    assert all(c.solve_result.solution_steps - base >= 2 for c in result.branch_candidates)


# 2. A/B discovery filters by direction and can offer harder branches ------------------------


@pytest.mark.asyncio
async def test_harder_request_never_offers_easing_branches() -> None:
    rows = _demo_rows(2)
    easing = [
        _branch("移除部分内墙", "reduce_obstacles", "internal_walls", ["remove_wall"]),
        _branch("移除部分水域", "reduce_obstacles", "water", ["remove_water"]),
    ]
    harder_record = _record(_steps_item("increase", "让关卡更难"), direction="harder")
    step = _ask(easing, harder_record)
    transport = FakeAsyncTransport([step, json.loads(json.dumps(step))])
    result = await _run_step(transport, rows)

    base = solve_min_steps(rows).solution_steps
    assert "does not lengthen the solution" in transport.calls[1]["messages"][-1]["content"]
    assert result.step["action"] in {"ask", "plan"}
    for candidate in result.branch_candidates:
        assert candidate.solve_result.solution_steps - base >= 2
    kinds = {branch["promise"]["kind"] for branch in result.step.get("branches") or ()}
    # Harder tactics only (2026-12-04: narrow_corridor also serves harder, judged by +2 steps).
    assert kinds <= {"longer_solution", "narrow_corridor"}


@pytest.mark.asyncio
async def test_upfront_menu_marks_lengthening_options() -> None:
    rows = _demo_rows(3)
    branches = [
        _branch("加墙挡路", "longer_solution", "internal_walls", ["add_wall"]),
        _branch("加水挡路", "longer_solution", "water", ["add_water"]),
    ]
    transport = FakeAsyncTransport(
        [_ask(branches, _record(_steps_item("increase", "让关卡更难"), direction="harder"))]
    )
    await _run_step(transport, rows)
    payload = json.loads(transport.calls[0]["messages"][-1]["content"])
    options = payload["verifiedFeasibleOptions"]
    lengthening = [o for o in options if o["measuredEffect"]["lengthensSolution"]]
    assert {o["promise"]["kind"] for o in lengthening} == {"longer_solution"}
    assert {o["promise"]["component"] for o in lengthening} == {"internal_walls", "water"}
    assert "lengthensSolution=true" in transport.calls[0]["messages"][0]["content"]


# 3. Beam search lengthens by blocking the current route --------------------------------------


@pytest.mark.parametrize("operators", [["add_wall"], ["add_water"], ["add_wall", "add_water"]])
def test_search_finds_a_longer_solution_on_generated_maps(operators: list[str]) -> None:
    plan = parse_revision_plan(
        {
            "strategies": [
                {
                    "effect": "narrow_route",
                    "focus": None,
                    "operators": operators,
                    "preserve": [],
                    "editBudget": 3 if len(operators) == 2 else 2,
                    "metricGoals": [
                        {"metric": "solutionSteps", "direction": "increase", "minimumDelta": 2}
                    ],
                }
            ]
        }
    )
    lengthened = 0
    for seed in range(8):
        level = generate_demo_level(seed=seed)
        try:
            result = search_revision_plan(
                level.rows,
                plan,
                lambda rows: solve_min_steps(rows, deadline_seconds=2.0),
                baseline_metrics=level.validation.as_dict(),
                maximum_valid_candidates=1,
            )
        except ProposalSearchExhausted:
            continue
        assert result.validation.solution_steps - level.validation.solution_steps >= 2
        lengthened += 1
    # With the +2 floor (2026-12-04): every one of these 8 maps lengthens; before the fix
    # (off-route tiles first) 3/3/0 did.
    assert lengthened == 8


# 4. Delivery guard and per-goal card text ---------------------------------------------------


def test_requirement_direction_overrides_a_conflicting_strategy_goal() -> None:
    record = {"requirements": [{**_steps_item("increase", "让关卡更难"), "requirementId": "r1"}]}
    merged = _with_requirement_metric_goals(
        [
            {
                "effect": "open_route",
                "operators": ["remove_wall"],
                "metricGoals": [{"metric": "solutionSteps", "direction": "decrease"}],
            }
        ],
        record,
    )
    assert merged[0]["metricGoals"] == [
        {"metric": "solutionSteps", "direction": "increase", "minimumDelta": 2}
    ]


def test_card_states_step_goal_next_to_the_verified_result() -> None:
    record = {"requirements": [{**_steps_item("increase", "让关卡更难"), "requirementId": "r1"}]}
    outcomes = [
        {
            "requirementId": "r1",
            "statement": "让关卡更难",
            "strength": "goal",
            "property": "solutionSteps",
            "status": "fulfilled",
            "before": 27,
            "after": 31,
            "passed": True,
        }
    ]
    notice = build_tradeoff_notice(record, outcomes, "zh-CN")
    assert "最少步数 27 → 31（目标：增加）" in notice
    assert "(goal: more)" in build_tradeoff_notice(record, outcomes, "en")



def test_card_states_a_metric_once_when_two_requirements_measure_it() -> None:
    # Live run 2026-12-05: "2×2 空地 14 → 22（目标：增加）" was printed twice on one card.
    record = {
        "requirements": [
            {**_steps_item("increase", "让关卡更难"), "requirementId": "r1"},
            {**_steps_item("increase", "路线更长"), "requirementId": "r2"},
        ]
    }
    outcomes = [
        {
            "requirementId": rid,
            "statement": text,
            "strength": "goal",
            "property": "solutionSteps",
            "status": "fulfilled",
            "before": 27,
            "after": 31,
            "passed": True,
        }
        for rid, text in (("r1", "让关卡更难"), ("r2", "路线更长"))
    ]
    notice = build_tradeoff_notice(record, outcomes, "zh-CN")
    assert notice.count("最少步数 27 → 31（目标：增加）") == 1

def test_harder_and_easier_both_need_at_least_two_moves() -> None:
    from server.core.solver import SolveResult
    from server.domain.proposals import check_promises
    from server.domain.proposals.binary_discovery import BinaryError
    from server.llm.pipelines import binary as binary_mod

    def _solve(steps: int) -> SolveResult:
        return SolveResult(True, (), 0, steps, 10, "")

    rows = _demo_rows(0)
    longer = {"kind": "longer_solution", "component": "internal_walls", "focus": None}
    shorter = {"kind": "shorter_solution", "component": "obstacles", "focus": None}
    with pytest.raises(BinaryError):
        check_promises(rows, rows, [longer], {"solutionSteps": 27}, {"solutionSteps": 28})
    assert check_promises(rows, rows, [longer], {"solutionSteps": 27}, {"solutionSteps": 29})
    with pytest.raises(BinaryError):
        check_promises(rows, rows, [shorter], {"solutionSteps": 27}, {"solutionSteps": 26})
    assert check_promises(rows, rows, [shorter], {"solutionSteps": 27}, {"solutionSteps": 25})

    harder = frozenset({("solutionSteps", "increase")})
    easier = frozenset({("solutionSteps", "decrease")})
    assert not binary_mod._meets_difficulty_goals(_solve(28), _solve(27), harder)
    assert binary_mod._meets_difficulty_goals(_solve(29), _solve(27), harder)
    assert not binary_mod._meets_difficulty_goals(_solve(26), _solve(27), easier)
    assert binary_mod._meets_difficulty_goals(_solve(25), _solve(27), easier)
