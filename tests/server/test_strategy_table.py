"""Policy-2 strategy table (phase 2): one record per A/B direction, behaviour unchanged.

The expected hashes below were captured on 137d611, before the table existed: the binary
system prompt for every parameter combination and the fallback templates (content and order)
must stay byte-identical, because both shape the verified menu and the model's input.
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


def test_prompt_is_byte_identical_to_pre_table_version() -> None:
    hashes = [
        _sha(
            _build_binary_discovery_system(
                needs_initial_requirements=needs,
                can_ask=ask,
                has_verified_options=options,
                question_limit=limit,
            )
        )
        for needs in (True, False)
        for ask in (True, False)
        for options in (True, False)
        for limit in (1, 3)
    ]
    assert _sha("".join(hashes)) == "236667faf8e9c054"


@pytest.mark.parametrize(
    ("seed", "language", "expected"),
    [
        (0, "zh-CN", "ea6bd0f018391c53"),
        (0, "en", "1701ffa44457262f"),
        (7, "zh-CN", "3657ef500ade3631"),
        (7, "en", "13c6e9e301dd2b62"),
    ],
)
def test_fallback_templates_keep_content_and_order(
    seed: int, language: str, expected: str
) -> None:
    templates = fallback_branch_templates(generate_demo_level(seed=seed).rows, language)
    assert _sha(json.dumps(templates, ensure_ascii=False, sort_keys=True)) == expected
    assert [(t["promise"]["kind"], t["promise"]["component"]) for t in templates][:5] == [
        ("reduce_obstacles", "internal_walls"),
        ("reduce_obstacles", "water"),
        ("shorter_solution", "obstacles"),
        ("longer_solution", "internal_walls"),
        ("longer_solution", "water"),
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
        ("wall", "count", "decrease"),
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
