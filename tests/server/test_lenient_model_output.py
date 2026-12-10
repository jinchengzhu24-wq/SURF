"""Harmless slips in structured model output are corrected instead of failing the turn.

Each case used to fail the whole output (MODEL_SCHEMA_INVALID or a pipeline code) and cost
a full retry; real errors next to each slip still fail.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Mapping, Sequence
from typing import Any

import pytest
from pydantic import ValidationError
from server.core.clock import FakeClock
from server.core.grid import parse_grid
from server.core.llm_client import (
    LLMValidationError,
    TransportResponse,
    call_structured,
    schema_error_fields,
)
from server.core.text_spans import align_span
from server.domain.proposals import normalize_requirement_record, validate_requirement_record
from server.llm import RequirementRecordPayload
from server.llm._schemas_proposals import (
    BinaryDiscoveryInitialPayload,
    RevisionStrategyPayload,
)
from server.llm.grounding import build_stage_facts
from server.llm.pipelines.translation import _validate_disagreement, _validate_proposal_question
from server.llm.pipelines.understanding import UnderstandingPipeline
from server.llm.schemas import OrdinaryChatReplyPayload, TurnRoutingPayload

ROWS: tuple[str, ...] = (
    "############",
    "#..........#",
    "#.p.s..t...#",
    "#....#.....#",
    "#....@.....#",
    "#..........#",
    "#..s...t...#",
    "#..........#",
    "#..........#",
    "############",
)


class _Transport:
    def __init__(self, responses: Sequence[Mapping[str, Any]]) -> None:
        self._queue = list(responses)
        self.calls = 0

    async def complete(self, **_: Any) -> TransportResponse:
        self.calls += 1
        return TransportResponse(
            content=json.dumps(self._queue.pop(0), ensure_ascii=False),
            finish_reason="stop",
            prompt_tokens=1,
            completion_tokens=1,
            total_tokens=2,
        )


def _requirement(**patch: Any) -> dict[str, Any]:
    return {
        "component": "water",
        "property": "count",
        "relation": "decrease",
        "strength": "goal",
        "entities": [],
        "value": None,
        "unit": "none",
        "priorityEvidenceSpan": "",
        "focused": False,
        "sourceTurnId": "t1",
        "evidenceSpan": "减少一些水",
        "statement": "减少水域",
        "scope": "all",
        **patch,
    }


def test_unknown_keys_are_dropped_and_logged_by_name_only(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING)
    record = RequirementRecordPayload.model_validate(
        {"requirements": [_requirement(unit_="delta", **{"秘密 key!": "玩家原话"})]}
    )
    assert record.requirements[0].unit == "none"
    logged = " ".join(r.getMessage() for r in caplog.records)
    assert "schema=RequirementItemPayload" in logged and "unit_" in logged
    assert "玩家原话" not in logged and "秘密" not in logged and "!" not in logged
    # The schema sent to the model still forbids extra keys.
    assert '"additionalProperties": false' in json.dumps(
        RequirementRecordPayload.model_json_schema()
    )

    caplog.clear()
    chat = OrdinaryChatReplyPayload.model_validate(
        {
            "assistantMessage": "Hi.",
            "intentDecision": {},
            "coordinateLinks": [],
            "uiCues": [{"type": "warning", "text": f"cue {i}"} for i in range(4)],
        }
    )
    assert [cue.text for cue in chat.ui_cues] == ["cue 0", "cue 1"]
    # Retired keys (no longer asked for) are dropped without a log line.
    assert "coordinateLinks" not in " ".join(r.getMessage() for r in caplog.records)


def test_value_error_log_names_the_rule_but_masks_free_text() -> None:
    with pytest.raises(ValidationError) as excinfo:
        RequirementRecordPayload.model_validate(
            {"requirements": [_requirement(component="box", strength="invariant")]}
        )
    fields = schema_error_fields(excinfo.value)
    assert fields.startswith("requirements.0:value_error(strength='invariant' is invalid")

    with pytest.raises(ValidationError) as excinfo:
        RevisionStrategyPayload.model_validate(
            {
                "effect": "reshape_water",
                "operators": ["remove_wall"],
                "editBudget": 2,
            }
        )
    assert "cannot realize effect 'reshape_water'" in schema_error_fields(excinfo.value)


def test_requirement_amountless_values_become_qualitative() -> None:
    zero = RequirementRecordPayload.model_validate(
        {"requirements": [_requirement(value=0, unit="delta")]}
    )
    assert (zero.requirements[0].value, zero.requirements[0].unit) == (None, "none")

    snapshot = build_stage_facts(parse_grid(ROWS), None).to_prompt_dict()
    turns = [{"id": "t1", "content": "水面好看一点，加 2 格水，减少 0 格墙"}]
    raw = {
        "requirements": [
            _requirement(
                property="appearance",
                relation="seek",
                value=2,
                unit="absolute",
                evidenceSpan="水面好看一点，加 2 格水",
            ),
            _requirement(
                component="wall", value=0, unit="delta", evidenceSpan="减少 0 格墙"
            ),
        ],
        "automaticBindings": [],
        "exactTransitions": [],
    }
    normalized, notes = normalize_requirement_record(raw, turns, snapshot)
    assert "downgraded_amountless_value" in notes
    record = validate_requirement_record(normalized, turns, snapshot)
    assert [(r["value"], r["unit"]) for r in record["requirements"]] == [
        (None, "none"),
        (None, "none"),
    ]


def test_requirement_evidence_span_is_snapped_to_the_players_characters() -> None:
    snapshot = build_stage_facts(parse_grid(ROWS), None).to_prompt_dict()
    turns = [{"id": "t1", "content": "请在右下角，加两格墙"}]
    raw = {
        "requirements": [
            _requirement(
                component="wall",
                relation="increase",
                value=2,
                unit="delta",
                evidenceSpan="右下角,加两格墙",
            )
        ],
        "automaticBindings": [],
        "exactTransitions": [],
    }
    with pytest.raises(ValueError, match="verbatim"):
        validate_requirement_record(raw, turns, snapshot)
    normalized, notes = normalize_requirement_record(raw, turns, snapshot)
    assert "aligned_evidence_span" in notes
    record = validate_requirement_record(normalized, turns, snapshot)
    assert record["requirements"][0]["evidenceSpan"] == "右下角，加两格墙"


def test_align_span_only_forgives_spacing_width_and_case() -> None:
    assert align_span("Move  b1 RIGHT", "Please move B1 right.") == "move B1 right"
    assert align_span("（右下角）", "在(右下角)加墙") == "(右下角)"
    assert align_span("move B2 right", "Please move B1 right.") is None
    assert align_span("   ", "anything") is None


async def test_routing_accepts_a_span_that_only_differs_in_spacing_and_case() -> None:
    transport = _Transport(
        [
            {
                "acts": ["intent", "intent", "evaluation"],
                "elements": ["water", "water"],
                "mapRelated": True,
                "directionSufficient": False,
                "routeTarget": "ordinary",
                "evidenceSpan": "Less  WATER",
                "changes": [],
            }
        ]
    )
    pipeline = UnderstandingPipeline(transport, model="kimi-k2.6", clock=FakeClock())
    routing = await pipeline.route_turn("I want less water here.")
    assert transport.calls == 1
    assert routing.payload.evidence_span == "less water"
    assert routing.payload.acts == ["intent", "evaluation"]
    assert routing.payload.elements == ["water"]
    # Distinct acts beyond the limit are a real classification problem and still fail.
    with pytest.raises(ValidationError):
        TurnRoutingPayload.model_validate(
            {
                "acts": [
                    "evaluation",
                    "intent",
                    "explanation_request",
                    "idea_request",
                    "revision_request",
                    "challenge",
                ],
                "mapRelated": False,
                "directionSufficient": False,
                "routeTarget": "ordinary",
            }
        )


def test_binary_step_clears_fields_its_action_does_not_use() -> None:
    plan = BinaryDiscoveryInitialPayload.model_validate(
        {
            "action": "plan",
            "question": "Which one?",
            "note": "",
            "branches": [],
            "planStrategies": [
                {
                    "effect": "reshape_water",
                    "operators": ["remove_water", "remove_water", "add_water"],
                    "preserve": ["walls", "walls"],
                    "editBudget": 2,
                }
            ],
            "protectedEntities": [],
            "initialRequirements": {"requirements": [_requirement()]},
        }
    )
    assert plan.question == ""
    assert plan.plan_strategies[0].operators == ["remove_water", "add_water"]
    assert plan.plan_strategies[0].preserve == ["walls"]

    blocked = BinaryDiscoveryInitialPayload.model_validate(
        {
            "action": "blocked",
            "question": "Which one?",
            "note": "No safe change fits here.",
            "branches": [],
            "planStrategies": [],
            "protectedEntities": [],
            "initialRequirements": None,
        }
    )
    assert blocked.question == ""


def test_translation_keeps_server_ids_and_nulls() -> None:
    source = {
        "question": "选哪个？",
        "note": "",
        "choices": [
            {"choiceId": "ch_a", "label": "拆墙"},
            {"choiceId": "ch_b", "label": "去水"},
        ],
    }
    translated = _validate_proposal_question(
        {
            "question": "Which one?",
            "note": "",
            "choices": [
                {"choiceId": "A", "label": "Remove the wall"},
                {"choiceId": "B", "label": "Remove the water"},
            ],
        },
        source,
        "t1",
        "en",
    )
    assert [c["choiceId"] for c in translated["choices"]] == ["ch_a", "ch_b"]
    assert [c["label"] for c in translated["choices"]] == ["Remove the wall", "Remove the water"]
    assert _validate_disagreement({"userPosition": "x"}, None, "t1", "en") is None


def test_stated_number_without_unit_gets_the_obvious_unit() -> None:
    def unit(relation: str, span: str) -> str:
        record = RequirementRecordPayload.model_validate(
            {"requirements": [_requirement(relation=relation, value=3, evidenceSpan=span)]}
        )
        return record.requirements[0].unit

    assert unit("decrease", "去掉3格水") == "delta"
    assert unit("increase", "I want to add 3 water tiles") == "delta"
    # A total after the change ("到 3 格", "down to 3") is absolute, but "看到" is not.
    assert unit("decrease", "水减少到3格") == "absolute"
    assert unit("decrease", "reduce the water down to 3 tiles") == "absolute"
    assert unit("decrease", "我看到水太多，去掉3格") == "delta"
    assert unit("equal", "保持3格水") == "absolute"
    # No obvious reading: still a retryable error.
    with pytest.raises(ValidationError, match="unit cannot be 'none'"):
        RequirementRecordPayload.model_validate(
            {
                "requirements": [
                    _requirement(
                        component="box",
                        property="distance",
                        relation="nearer",
                        value=3,
                        entities=["B1"],
                        evidenceSpan="B1 近 3 格",
                    )
                ]
            }
        )


def test_directional_invariant_on_editable_component_becomes_a_goal() -> None:
    record = RequirementRecordPayload.model_validate(
        {"requirements": [_requirement(strength="invariant")]}
    )
    assert record.requirements[0].strength == "goal"
    kept = RequirementRecordPayload.model_validate(
        {"requirements": [_requirement(strength="invariant", relation="preserve")]}
    )
    assert kept.requirements[0].strength == "invariant"
    # On player, boxes or targets it may be a protected-edit request: still fails.
    with pytest.raises(ValidationError, match="strength='invariant'"):
        RequirementRecordPayload.model_validate(
            {"requirements": [_requirement(component="box", strength="invariant")]}
        )


async def test_schema_invalid_message_never_quotes_model_output() -> None:
    secret = "玩家原话不该进日志"
    bad = {"requirements": [_requirement(statement=secret * 60)]}
    transport = _Transport([bad])
    with pytest.raises(LLMValidationError) as excinfo:
        await call_structured(
            transport,
            task="probe",
            model="m",
            messages=[{"role": "user", "content": "x"}],
            response_model=RequirementRecordPayload,
            max_attempts=1,
        )
    message = str(excinfo.value)
    assert excinfo.value.code == "MODEL_SCHEMA_INVALID"
    assert "requirements.0.statement: String should have at most 400 characters" in message
    assert secret not in message and "input_value" not in message
