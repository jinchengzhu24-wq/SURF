"""Policy-2 strategy table: one record per A/B direction.

Phase 2 (a58c26b) moved the existing five directions into the table without changing
behaviour; the template hashes below were captured on 137d611. Phase 3 (2026-12-04) appends
roomier/cramped and generates the direction guidance from the table, so the prompt changes on
purpose, but the five original directions keep their templates (content and order) and their
prompt sentences verbatim.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, get_args

import pytest
from server.core.generator import generate_demo_level
from server.domain.proposals import (
    BinaryDiscoveryState,
    BinaryPromise,
    check_promises,
    compile_choice_requirements_deterministic,
    fallback_branch_templates,
)
from server.domain.proposals import strategies as strategies_mod
from server.domain.proposals.strategies import (
    MENU_SLOT_CAPS,
    STRATEGIES,
    STRATEGY_KINDS,
    StrategySpec,
)
from server.i18n.messages import MESSAGES
from server.llm._schemas_proposals import PROMISE_PAYLOAD_BY_KIND, BinaryBranchPayload
from server.llm.prompts.binary import _build_binary_discovery_system


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]


# Prompt sentences of the five pre-table directions (137d611), kept verbatim.
_ORIGINAL_RULES = (
    "reduce_obstacles (component in water/internal_walls/obstacles; requires matching "
    "remove_wall/remove_water in usable operators; optional focus containing matching "
    "editable tiles on the current Stage or null)",
    "shorter_solution (component='obstacles')",
    "longer_solution (harder: component in water/internal_walls/obstacles; requires "
    "matching add_water/add_wall in usable operators, effect='narrow_route'; focus null)",
)


def test_prompt_keeps_original_rules_and_adds_table_guidance() -> None:
    system = _build_binary_discovery_system(
        needs_initial_requirements=True, can_ask=True, has_verified_options=True
    )
    for rule in _ORIGINAL_RULES:
        assert rule in system
    for spec in STRATEGIES:
        assert spec.prompt_rule in system
    assert (
        "for a harder or longer level use ONLY longer_solution or narrow_corridor branches"
        in system
    )
    assert "for more open space use widen_corridor or roomier branches" in system
    assert "for a tighter, more cramped layout use cramped or narrow_corridor branches" in system
    # The old hard-coded guidance that named longer_solution is gone.
    assert "Prefer removing obstacles when compatible, EXCEPT" not in system


# Hashes refreshed 2026-12-06 after relaxing generator water-below-wall and adjacent-water rules.
@pytest.mark.parametrize(
    ("seed", "language", "expected"),
    [
        (0, "zh-CN", "37162cb37b8f1f05"),
        (0, "en", "b5a876714fd71025"),
        (7, "zh-CN", "e6387f7aca3932bc"),
        (7, "en", "fe7423687ca104ce"),
    ],
)
def test_fallback_templates_keep_content_and_go_round_robin_by_tactic(
    seed: int, language: str, expected: str
) -> None:
    templates = fallback_branch_templates(generate_demo_level(seed=seed).rows, language)
    new_kinds = {"roomier", "cramped", "narrow_corridor"}
    original = [t for t in templates if t["promise"]["kind"] not in new_kinds]
    # Same original templates as 137d611 (content), now ordered round-robin by tactic.
    rank = {
        spec.kind: spec.template_rank for spec in STRATEGIES if spec.kind not in new_kinds
    }
    by_old_order = sorted(
        original,
        key=lambda t: (rank[t["promise"]["kind"]], original.index(t)),
    )
    assert _sha(json.dumps(by_old_order, ensure_ascii=False, sort_keys=True)) == expected
    # 2026-12-04: every tactic's first template comes before any tactic's second variant.
    kinds = [t["promise"]["kind"] for t in templates]
    first_round = list(dict.fromkeys(kinds))
    assert kinds[: len(first_round)] == first_round
    assert first_round == [
        spec.kind
        for spec in sorted(STRATEGIES, key=lambda spec: spec.template_rank)
        if spec.kind in first_round
    ]


def test_literal_kinds_and_payload_classes_match_the_table() -> None:
    assert set(get_args(BinaryPromise.model_fields["kind"].annotation)) == STRATEGY_KINDS
    assert set(PROMISE_PAYLOAD_BY_KIND) == STRATEGY_KINDS
    for spec in STRATEGIES:
        for key in spec.label_keys:
            assert MESSAGES[key]["en"] and MESSAGES[key]["zh-CN"]
        assert spec.menu_slot in MENU_SLOT_CAPS


def _broken(**changes: Any) -> tuple[StrategySpec, ...]:
    first = STRATEGIES[0]
    fields = {name: getattr(first, name) for name in first.__dataclass_fields__}
    return (*STRATEGIES, StrategySpec(**{**fields, **changes}))


@pytest.mark.parametrize(
    "changes",
    [
        {},  # duplicate kind (and template rank)
        {"kind": "new_kind", "template_rank": 99, "label_keys": ("binary.fallback.missing",)},
        {"kind": "new_kind", "template_rank": 99, "menu_slot": "nowhere"},
        {"kind": "new_kind", "template_rank": 99, "check": None},
        {"kind": "new_kind", "template_rank": 99, "prompt_rule": "other text"},
    ],
)
def test_self_check_rejects_an_incomplete_table(
    monkeypatch: pytest.MonkeyPatch, changes: dict[str, Any]
) -> None:
    monkeypatch.setattr(strategies_mod, "STRATEGIES", _broken(**changes))
    with pytest.raises(RuntimeError, match="Invalid Policy-2 strategy table"):
        strategies_mod._self_check()


# Topic choices as stored by earlier releases (one per kind, including legacy null fields).
_STORED_CHOICES: list[dict[str, Any]] = [
    {"kind": "reduce_obstacles", "component": "internal_walls", "focus": None, "corridor": None},
    {
        "kind": "reduce_obstacles",
        "component": "water",
        "focus": {"row": 5, "column": 6, "radius": 2},
    },
    {
        "kind": "widen_corridor",
        "component": "obstacles",
        "focus": None,
        "corridor": {"row": 6, "column": 9, "axis": "vertical"},
    },
    {"kind": "reshape_water", "component": "water", "focus": None, "corridor": None},
    {"kind": "shorter_solution", "component": "obstacles", "focus": None, "corridor": None},
    {"kind": "longer_solution", "component": "internal_walls", "focus": None, "corridor": None},
]


def test_stored_topic_choices_of_every_kind_still_parse_and_compile() -> None:
    state = BinaryDiscoveryState.model_validate(
        {
            "topicId": "top_1",
            "sessionId": "s1",
            "versionId": "v1",
            "binding": "v1:fp",
            "language": "zh-CN",
            "status": "proposal_ready",
            "questionCount": 1,
            "choices": [
                {
                    "questionId": f"q{i}",
                    "choiceId": f"c{i}",
                    "label": "方向",
                    "promise": promise,
                    "sourceTurnId": "t1",
                }
                for i, promise in enumerate(_STORED_CHOICES)
            ],
        }
    )
    assert [choice.promise.kind for choice in state.choices] == [
        p["kind"] for p in _STORED_CHOICES
    ]
    compiled = compile_choice_requirements_deterministic(
        [{**c.model_dump(by_alias=True), "promise": c.promise.model_dump()} for c in state.choices],
        [{"id": "t1", "content": "改一下"}],
    )
    assert [(r["component"], r["property"], r["relation"]) for r in compiled] == [
        ("wall", "count", "decrease"),
        ("water", "count", "decrease"),
        # widen_corridor on "obstacles" (walls or water) is judged by its promise check only.
        ("water", "positions", "relocate"),
        ("gameplay", "solutionSteps", "decrease"),
        ("gameplay", "solutionSteps", "increase"),
    ]


def test_metric_and_map_checks_keep_their_before_after_semantics() -> None:
    rows = list(generate_demo_level(seed=0).rows)
    outcomes = check_promises(
        rows,
        rows,
        [{"kind": "longer_solution", "component": "water", "focus": None}],
        {"solutionSteps": 27},
        {"solutionSteps": 31},
    )
    assert outcomes == [{"kind": "longer_solution", "passed": True, "before": 27, "after": 31}]


def test_branch_operator_messages_come_from_the_table() -> None:
    branch = {
        "label": "加墙",
        "strategy": {
            "effect": "open_route",
            "focus": None,
            "operators": ["remove_water"],
            "preserve": ["walls"],
            "editBudget": 2,
        },
        "promise": {"kind": "reduce_obstacles", "component": "internal_walls", "focus": None},
    }
    with pytest.raises(ValueError, match="promise reduce_obstacles/internal_walls requires"):
        BinaryBranchPayload.model_validate(branch)


def test_obstacles_promise_adds_no_wall_count_goal() -> None:
    # Live run 2026-12-05: a verified water-only corridor widening showed
    # "以下目标暂未核实实现：拓宽走廊通道" because "obstacles" compiled to a wall-count goal.
    compiled = compile_choice_requirements_deterministic(
        [
            {
                "label": "拓宽走廊通道",
                "sourceTurnId": "t1",
                "promise": {
                    "kind": "widen_corridor",
                    "component": "obstacles",
                    "focus": None,
                    "corridor": {"row": 2, "column": 3, "axis": "vertical"},
                },
            },
            {
                "label": "移除水域",
                "sourceTurnId": "t1",
                "promise": {"kind": "reduce_obstacles", "component": "water", "focus": None},
            },
        ],
        [{"id": "t1", "content": "让地图更开阔一点"}],
    )
    assert [(r["component"], r["property"]) for r in compiled] == [("water", "count")]
