"""Policy-2 two-tier tables (phase 3, 2026-12-04): directions judge, tactics edit.

Directions (easier, harder, roomier, cramped, other) define their pass/fail check once;
tactics declare which directions they serve. Thresholds: easier/harder +-2 minimum moves,
roomier/cramped +-2 open 2x2 areas OR the promised corridor cross-section +-1 cell. All maps
are synthetic; no model is called.
"""

from __future__ import annotations

from typing import Any

import pytest
from server.core.clock import FakeClock
from server.core.grid import parse_grid
from server.core.solver import SolveResult
from server.domain.proposals import BinaryDiscoveryState, check_promises
from server.domain.proposals import strategies as strategies_mod
from server.domain.proposals._binary_geometry import (
    _corridor_span,
    corridor_candidates,
    narrowable_corridor_candidates,
)
from server.domain.proposals.binary_discovery import BinaryError
from server.domain.proposals.difficulty import DifficultyDirectionError, apply_direction
from server.domain.proposals.directions import (
    DIRECTION_IDS,
    DirectionContext,
    direction_from_record,
    meets_direction,
)
from server.domain.proposals.strategies import STRATEGIES, StrategySpec, tactics_serving
from server.llm._schemas_proposals import RequirementRecordPayload
from server.llm.pipelines.binary import BinaryDiscoveryPipeline
from tests.server.test_binary_proposal_schemas import FakeAsyncTransport

# A 2-wide horizontal corridor (rows 4-5, columns 2-9) between two walled blocks.
CORRIDOR_MAP = (
    "############",
    "#p.........#",
    "##########.#",
    "#........#.#",
    "#..s.....#.#",
    "#........#t#",
    "##########.#",
    "#..........#",
    "#..........#",
    "############",
)


def _solve(steps: int) -> SolveResult:
    return SolveResult(True, (), 0, steps, 10, "")


def _ctx(base: Any, cand: Any, steps: tuple[int, int] = (20, 20), promises: Any = ()) -> Any:
    return DirectionContext(
        base_rows=base,
        candidate_rows=cand,
        base_solve=_solve(steps[0]),
        candidate_solve=_solve(steps[1]),
        promises=tuple(promises),
    )


def _set(rows: tuple[str, ...], x: int, y: int, tile: str) -> tuple[str, ...]:
    out = [list(row) for row in rows]
    out[y][x] = tile
    return tuple("".join(row) for row in out)


def test_difficulty_directions_need_two_moves() -> None:
    rows = CORRIDOR_MAP
    assert not meets_direction("harder", _ctx(rows, rows, (20, 21)))
    assert meets_direction("harder", _ctx(rows, rows, (20, 22)))
    assert not meets_direction("easier", _ctx(rows, rows, (20, 19)))
    assert meets_direction("easier", _ctx(rows, rows, (20, 18)))
    assert meets_direction("other", _ctx(rows, rows, (20, 30)))


def test_space_gate_defaults_are_option_b() -> None:
    """User decision 2026-12-04: corridor change on 2 consecutive cross-sections, open areas +-2."""
    from server.domain.proposals import directions as directions_mod

    assert directions_mod.SPACE_MIN_DELTA == 2
    assert directions_mod.CORRIDOR_MIN_SECTIONS == 2
    assert strategies_mod.SPACE_MIN_DELTA == 2
    assert strategies_mod.CORRIDOR_MIN_SECTIONS == 2


def _space_gate(monkeypatch: pytest.MonkeyPatch, space: int, sections: int) -> None:
    """Thresholds for one test: open 2x2 areas +-space, or `sections` consecutive corridor
    cross-sections (approved 2/2 = option "B"; also the former 2/1 and the rejected "A+B" 4/2)."""
    from server.domain.proposals import directions as directions_mod

    for module in (directions_mod, strategies_mod):
        monkeypatch.setattr(module, "SPACE_MIN_DELTA", space)
        monkeypatch.setattr(module, "CORRIDOR_MIN_SECTIONS", sections)


@pytest.mark.parametrize(("space", "sections"), [(2, 2), (2, 1), (4, 2)])
def test_space_directions_are_symmetric_on_open_areas_and_corridor_width(
    monkeypatch: pytest.MonkeyPatch, space: int, sections: int
) -> None:
    _space_gate(monkeypatch, space, sections)
    corridor = {"row": 5, "column": 5, "axis": "vertical"}
    assert _corridor_span(CORRIDOR_MAP, 5, 5, "vertical") == 3
    one_section = _set(CORRIDOR_MAP, 4, 5, "#")  # row 6, column 5: width 3 -> 2 there only
    narrowed = _set(one_section, 5, 5, "#")  # and column 6: two consecutive sections
    widened = _set(_set(CORRIDOR_MAP, 4, 6, "."), 5, 6, ".")
    narrow = {"kind": "narrow_corridor", "component": "obstacles", "corridor": corridor}
    widen = {"kind": "widen_corridor", "component": "obstacles", "corridor": corridor}
    open_blocks = __import__("server.core.space_features", fromlist=["x"]).open_block_count
    one_ok = meets_direction("cramped", _ctx(CORRIDOR_MAP, one_section, promises=[narrow]))
    if open_blocks(CORRIDOR_MAP) - open_blocks(one_section) < space:
        # One narrower cross-section counts only when a single section is enough.
        assert one_ok == (sections == 1)
    assert meets_direction("cramped", _ctx(CORRIDOR_MAP, narrowed, promises=[narrow]))
    assert meets_direction("roomier", _ctx(CORRIDOR_MAP, widened, promises=[widen]))
    assert not meets_direction("roomier", _ctx(CORRIDOR_MAP, narrowed, promises=[widen]))


@pytest.mark.parametrize(("space", "sections"), [(2, 2), (2, 1), (4, 2)])
def test_narrow_corridor_promise_and_candidates(
    monkeypatch: pytest.MonkeyPatch, space: int, sections: int
) -> None:
    _space_gate(monkeypatch, space, sections)
    corridor = {"row": 5, "column": 5, "axis": "vertical"}
    promise = {"kind": "narrow_corridor", "component": "obstacles", "corridor": corridor}
    one_section = _set(CORRIDOR_MAP, 4, 5, "@")
    if sections == 1:
        assert check_promises(CORRIDOR_MAP, one_section, [promise])[0]["passed"]
    else:
        with pytest.raises(BinaryError):  # a single narrower cross-section does not count
            check_promises(CORRIDOR_MAP, one_section, [promise])
    narrowed = _set(one_section, 5, 5, "@")
    outcome = check_promises(CORRIDOR_MAP, narrowed, [promise])[0]
    assert outcome == {"kind": "narrow_corridor", "passed": True, "before": 3, "after": 2}
    with pytest.raises(BinaryError):
        check_promises(CORRIDOR_MAP, CORRIDOR_MAP, [promise])
    blocked = _set(CORRIDOR_MAP, 4, 4, "#")  # the promised cell itself: no longer walkable
    with pytest.raises(BinaryError):
        check_promises(CORRIDOR_MAP, blocked, [promise])
    for row, col, axis in narrowable_corridor_candidates(CORRIDOR_MAP, limit=3):
        assert _corridor_span(CORRIDOR_MAP, row, col, axis) >= 2
    # The widen candidates are unchanged (widest-allowed width 1 first).
    assert all(
        _corridor_span(CORRIDOR_MAP, row, col, axis) >= 1
        for row, col, axis in corridor_candidates(CORRIDOR_MAP)
    )


def test_direction_table_and_tactic_table_cross_check(monkeypatch: pytest.MonkeyPatch) -> None:
    assert DIRECTION_IDS == {"easier", "harder", "roomier", "cramped", "other"}
    for direction in DIRECTION_IDS:
        assert tactics_serving(direction)
    assert [s.kind for s in tactics_serving("cramped")] == ["cramped", "narrow_corridor"]
    assert [s.kind for s in tactics_serving("harder")] == ["longer_solution", "narrow_corridor"]
    assert [s.kind for s in tactics_serving("roomier")] == ["widen_corridor", "roomier"]
    assert "widen_corridor" in [s.kind for s in tactics_serving("easier")]

    def _without(*kinds: str) -> tuple[StrategySpec, ...]:
        return tuple(spec for spec in STRATEGIES if spec.kind not in kinds)

    monkeypatch.setattr(strategies_mod, "STRATEGIES", _without("cramped", "narrow_corridor"))
    with pytest.raises(RuntimeError, match="direction 'cramped' has no tactic"):
        strategies_mod._self_check()
    bad = STRATEGIES[0]
    fields = {name: getattr(bad, name) for name in bad.__dataclass_fields__}
    monkeypatch.setattr(
        strategies_mod,
        "STRATEGIES",
        (
            *STRATEGIES,
            StrategySpec(**{**fields, "kind": "x", "template_rank": 99, "serves": ("up",)}),
        ),
    )
    with pytest.raises(RuntimeError, match="must name known directions"):
        strategies_mod._self_check()


_TURN = [{"id": "t1", "content": "让空间更开阔一些"}]


def test_space_direction_derives_requirement_and_words_veto_the_opposite() -> None:
    record = apply_direction({"requirements": []}, "roomier", _TURN, language="zh-CN")
    assert [(r["property"], r["relation"], r["strength"]) for r in record["requirements"]] == [
        ("openBlocks", "increase", "preference")
    ]
    assert direction_from_record(record) == "roomier"
    with pytest.raises(DifficultyDirectionError, match="roomier layout"):
        apply_direction({"requirements": []}, "cramped", _TURN)
    crowded = [{"id": "t1", "content": "这里太挤了"}]
    assert direction_from_record(apply_direction({"requirements": []}, "roomier", crowded)) == (
        "roomier"
    )
    # The phase-1 field name still parses.
    payload = RequirementRecordPayload.model_validate(
        {"difficultyDirection": "harder", "requirements": []}
    )
    assert payload.model_dump(by_alias=True)["direction"] == "harder"


def test_topic_state_with_or_without_direction_parses() -> None:
    base = {
        "topicId": "t",
        "sessionId": "s",
        "versionId": "v",
        "binding": "v:fp",
        "status": "proposal_ready",
    }
    assert BinaryDiscoveryState.model_validate(base).direction is None
    assert BinaryDiscoveryState.model_validate({**base, "direction": "cramped"}).direction == (
        "cramped"
    )


@pytest.mark.asyncio
async def test_cramped_topic_rejects_branches_that_open_space() -> None:
    from server.core.generator import generate_demo_level
    from tests.server.test_space_directions import _space_ask

    rows = generate_demo_level(seed=4).rows
    step = _space_ask("让空间更紧凑一些", "roomier", rows)
    step["initialRequirements"]["direction"] = "cramped"
    step["initialRequirements"].pop("difficultyDirection", None)
    transport = FakeAsyncTransport([step, step])
    pipeline = BinaryDiscoveryPipeline(transport, model="kimi-k2.6", clock=FakeClock())
    result = await pipeline.run_step(
        grid_or_rows=parse_grid(rows),
        initial_request="让空间更紧凑一些",
        initial_designer_turns=[{"id": "t1", "content": "让空间更紧凑一些"}],
        language="zh-CN",
    )
    assert result.direction == "cramped"
    repair = transport.calls[1]["messages"][-1]["content"]
    # roomier branches are not cramped tactics: rejected before any search.
    assert "is not a cramped tactic" in repair
    branches = result.step.get("branches") or []
    for candidate, branch in zip(result.branch_candidates, branches, strict=True):
        assert branch["promise"]["kind"] in {"cramped", "narrow_corridor", "reduce_obstacles"}
        ctx = DirectionContext(
            base_rows=rows,
            candidate_rows=candidate.rows,
            base_solve=candidate.solve_result,
            candidate_solve=candidate.solve_result,
            promises=(branch["promise"],),
        )
        assert meets_direction("cramped", ctx)
