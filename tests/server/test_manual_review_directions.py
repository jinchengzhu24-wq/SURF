"""Manual-edit review only compares edits against directions the designer stated."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, cast

from server.application.sessions.stage._manual_review import extract_confirmed_directions
from server.domain.memory import add_confirmed_decision
from server.persistence.models import LevelVersionRecord


def test_accepted_ai_proposal_is_not_a_designer_direction() -> None:
    context = add_confirmed_decision(
        None,
        "已核对实际改动（共 1 格）：第 8 行第 5 列：水 → 地面。",
        "accepted",
        "stage-2",
        "turn-1",
        proposal_id="prop-1",
    )
    context = add_confirmed_decision(
        context, "Keep the lower corridor open", "designer said so", "stage-2", "turn-2"
    )
    version = cast(LevelVersionRecord, SimpleNamespace(design_context=context.model_dump()))

    directions: list[dict[str, Any]] = extract_confirmed_directions(version)

    assert [d["fact"] for d in directions] == ["Keep the lower corridor open"]
