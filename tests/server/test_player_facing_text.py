"""Player-facing text rules (tracker L1–L3).

- L1: challenge-reason review splits internal `comparison` from the player `reply`.
- L2: offer summaries come from the verified diff, never the user's own request text.
- L3: manual-edit review text must not use internal analysis vocabulary.
"""

from __future__ import annotations

from typing import Any

import pytest
from server.application.dialogue._shared import (
    build_proposal_offer_and_binding,
    proposal_display_reason,
)
from server.core.clock import FakeClock
from server.core.grid import parse_grid
from server.llm.grounding import find_internal_player_terms
from server.llm.pipelines.understanding import ManualEditConflictResult, UnderstandingPipeline
from server.persistence.models import LevelVersionRecord
from tests.server.test_llm_pipelines import SAMPLE_ROWS, FakeAsyncTransport

# ---------------------------------------------------------------------------
# Shared vocabulary check
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("用户理由与主要假设完全一致", {"用户", "假设"}),
        ("The designer's reason matches the primary hypothesis", {"The designer", "hypothesis"}),
        ("No confirmed directions exist in the lineage", {"confirmed directions", "lineage"}),
        ("该位置不属于方向指引或谱系比较所涉及的单元格", {"方向指引", "谱系"}),
        ("The solver reports the verified diff", {"solver", "verified diff"}),
    ],
)
def test_internal_terms_are_detected(text: str, expected: set[str]) -> None:
    assert set(find_internal_player_terms(text)) == expected


@pytest.mark.parametrize(
    "text",
    [
        "明白，你觉得目标旁边的障碍才是这关有意思的地方。",
        "This makes the route different and the difficulty higher.",
        "You removed the wall at row 4, column 6; minimum moves went from 32 to 26.",
    ],
)
def test_natural_player_text_is_allowed(text: str) -> None:
    assert find_internal_player_terms(text) == []


# ---------------------------------------------------------------------------
# L1: challenge reason review
# ---------------------------------------------------------------------------


def _challenge(reply: str, comparison: str = "The reason matches the primary hypothesis.") -> dict:
    return {"relation": "primary", "merit": "reasonable", "comparison": comparison, "reply": reply}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bad_reply",
    [
        "用户理由与主要假设完全一致。",
        "The designer's reason matches the primary hypothesis.",
        "Do you still want to keep it?",
    ],
)
async def test_challenge_reply_with_internal_terms_or_question_is_retried(bad_reply: str) -> None:
    good = "You feel the obstacle near the targets is what makes this level interesting."
    transport = FakeAsyncTransport([_challenge(bad_reply), _challenge(good)])
    pipeline = UnderstandingPipeline(transport, model="kimi-k2.6", clock=FakeClock())

    result = await pipeline.review_challenge_reason(
        user_reason="The obstacle near the targets is what makes it interesting",
        proposal_summary="Verified tile changes (1 total): row 4, column 6: wall → floor.",
        primary_hypothesis="Keep the obstacle",
        secondary_hypothesis="Open the center",
        language="en",
    )

    assert result.attempts_used == 2
    assert result.reply == good
    # The internal comparison is kept for audit/dashboard but is not the player reply.
    assert result.comparison == "The reason matches the primary hypothesis."


# ---------------------------------------------------------------------------
# L2: offer summary and reason
# ---------------------------------------------------------------------------


def _version(rows: tuple[str, ...]) -> LevelVersionRecord:
    return LevelVersionRecord(
        version_id="v1",
        session_id="s1",
        version_number=1,
        source="initial",
        summary="",
        rows=list(rows),
        diff=[],
        design_context=None,
        solver={},
        entity_bindings=None,
        assessment=None,
        parent_version_id=None,
        idempotency_key=None,
        created_at="2026-11-30T00:00:00Z",
    )


def _remove_wall(rows: tuple[str, ...], row: int, column: int) -> list[str]:
    edited = list(rows)
    line = edited[row - 1]
    edited[row - 1] = line[: column - 1] + "." + line[column:]
    return edited


def test_offer_summary_is_the_verified_diff_not_the_request_text() -> None:
    base = _version(tuple(SAMPLE_ROWS))
    candidate = _remove_wall(base.rows, 4, 6)
    offer, binding = build_proposal_offer_and_binding(
        base_version=base,
        candidate_rows=candidate,
        language="en",
        reason="Open the central lane so pushes flow better",
        rationale="Verified solvable candidate.",
        solve_result={"solutionSteps": 5, "solutionPushes": 3},
        request_text="Show me a different option",
    )

    assert offer["summary"] == offer["verifiedDiff"]
    assert "row 4, column 6" in offer["summary"]
    assert "Show me a different option" not in offer["summary"]
    assert binding["executionBrief"]["summary"] == offer["summary"]
    presentation = offer["proposalPresentation"]
    assert presentation["reason"] == "Open the central lane so pushes flow better"
    assert presentation["requestText"] == "Show me a different option"


def test_offer_reason_falls_back_to_rationale_when_no_safe_reason() -> None:
    base = _version(tuple(SAMPLE_ROWS))
    offer, _ = build_proposal_offer_and_binding(
        base_version=base,
        candidate_rows=_remove_wall(base.rows, 4, 6),
        language="en",
        reason="",
        rationale="Verified solvable candidate.",
        solve_result={"solutionSteps": 5, "solutionPushes": 3},
    )
    assert offer["proposalPresentation"]["reason"] == "Verified solvable candidate."


def _plan(*reasons: str | None, objective: str | None = None) -> dict[str, Any]:
    return {
        "strategies": [
            {"effect": "adjust_internal_walls", "displayReason": reason, "playObjective": objective}
            for reason in reasons
        ]
    }


@pytest.mark.parametrize(
    ("plan", "diagnostics", "expected"),
    [
        (_plan("Open the lane", "Clear water"), {"selectedStrategyIndex": 2}, "Clear water"),
        (_plan("Open the lane"), {}, "Open the lane"),
        (_plan("Open the lane", "Clear water"), {}, ""),
        (_plan("Remove the wall at row 4, column 6"), {"selectedStrategyIndex": 1}, ""),
        (_plan("Keeps the confirmed direction"), {"selectedStrategyIndex": 1}, ""),
        (_plan(None), {"selectedStrategyIndex": 1}, ""),
        # Live 2026-12-01: displayReason cited "rows 4-5, columns 4-6"; use playObjective.
        (
            _plan("Removing walls at rows 4-5 opens the corridor", objective="Ease navigation"),
            {"selectedStrategyIndex": 1},
            "Ease navigation",
        ),
        # Over-long reasons are skipped rather than cut mid-sentence.
        (
            _plan("x " * 200, objective="Ease navigation"),
            {"selectedStrategyIndex": 1},
            "Ease navigation",
        ),
        (None, None, ""),
    ],
)
def test_proposal_display_reason_only_returns_player_safe_text(
    plan: dict[str, Any] | None, diagnostics: dict[str, Any] | None, expected: str
) -> None:
    assert proposal_display_reason(plan, diagnostics, "en") == expected


# ---------------------------------------------------------------------------
# L3: manual edit review
# ---------------------------------------------------------------------------


def _review(review_message: str) -> dict:
    return {
        "openingMessage": "Your saved Stage keeps both boxes solvable.",
        "assessment": {"solutionSummary": "Solvable.", "difficultyOpinion": "Fair."},
        "reviewMessage": review_message,
    }


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bad_review",
    [
        "The verified diff shows one changed cell. No confirmed directions exist in the lineage.",
        "该位置不属于已确认的方向指引或谱系比较所涉及的单元格。",
        "The solver reports unchanged metrics.",
    ],
)
async def test_manual_edit_review_with_internal_terms_is_retried(bad_review: str) -> None:
    good = "You turned one floor cell into a wall; minimum moves and pushes did not change."
    transport = FakeAsyncTransport([_review(bad_review), _review(good)])
    pipeline = UnderstandingPipeline(transport, model="kimi-k2.6", clock=FakeClock())

    result = await pipeline.generate_manual_edit_review(
        grid_or_rows=parse_grid(SAMPLE_ROWS),
        conflict_decision=ManualEditConflictResult("no_conflict", "llm", (), ("diff-1",), ()),
        review_context={"changeSummary": {"changedCellCount": 1}},
        language="en",
    )

    assert result.attempts_used == 2
    assert result.review_message == good
    repair = transport.calls[1]["messages"][-1]["content"]
    assert "internal analysis terms" in repair
