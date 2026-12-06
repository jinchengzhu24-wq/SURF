"""Exhausted-search explanations must not expose search internals to the player."""

from __future__ import annotations

import json

import pytest
from server.application.dialogue._shared import (
    deterministic_proposal_failure_text,
    generate_safe_failure_analysis,
)
from server.core.clock import FakeClock
from server.llm.pipelines.proposal import ProposalPipeline
from tests.conftest import FakeLLMTransport

ROWS = [
    "############",
    "#p.........#",
    "#..s.......#",
    "#......#...#",
    "#......#...#",
    "#..........#",
    "#.......t..#",
    "#..........#",
    "#..........#",
    "############",
]

# Observed in the 2026-12-05 live run (English free-text request, search exhausted).
LEAKED = (
    "The search explored the available space of changes but couldn't find any valid candidate "
    "that satisfied all checks. The main blocker was that 72 candidates failed because a binary "
    "promise wasn't realized. A next direction would be to expand the editable region."
)
CLEAN = (
    "I couldn't find a change to the walls and water that opens up the target area while "
    "keeping the level solvable. You could try describing a different spot to change."
)


async def _explain(body: str) -> tuple[str, FakeLLMTransport]:
    transport = FakeLLMTransport([json.dumps({"body": body})])
    pipeline = ProposalPipeline(transport, model="kimi-k2.6", clock=FakeClock())
    text = await generate_safe_failure_analysis(
        pipeline,
        rows=ROWS,
        designer_turns=[{"id": "t1", "text": "Open up the area around the targets"}],
        failure_code="PROPOSAL_SEARCH_EXHAUSTED",
        failure_summary="{'binary_promise_not_realized': 72, 'metric_goal_not_met': 40}",
        language="en",
    )
    return text, transport


@pytest.mark.asyncio
async def test_leaked_search_internals_fall_back_to_deterministic_text() -> None:
    text, transport = await _explain(LEAKED)
    assert text == deterministic_proposal_failure_text("en")
    assert len(transport.calls) == 1  # single attempt, no paid retry


@pytest.mark.asyncio
async def test_plain_explanation_is_kept() -> None:
    text, _ = await _explain(CLEAN)
    assert text == CLEAN


@pytest.mark.asyncio
async def test_prompt_forbids_internal_details() -> None:
    _, transport = await _explain(CLEAN)
    system = transport.calls[0]["messages"][0]["content"]
    assert "never suggest making more of the map editable" in system
