"""Offline checks for the turn-understanding semantic evaluation suite (zero model calls)."""

from __future__ import annotations

import copy
import json

import pytest
from server.llm.prompts.understanding import build_turn_routing_messages
from server.tools.semantic_eval import check_result, load_suite, score, suite_hash


def _routing(acts: list[str], route: str, text: str) -> dict[str, object]:
    return {
        "acts": acts,
        "elements": ["gameplay"],
        "mapRelated": True,
        "directionSufficient": False,
        "routeTarget": route,
        "evidenceSpan": text,
        "changes": [],
    }


def text_of(case: dict) -> str:
    return case["input"]["conversation"][-1]["content"]


def _case(suite: dict, case_id: str) -> dict:
    return next(c for c in suite["cases"] if c["id"] == case_id)


def test_suite_validates_and_includes_difficulty_wish_routing_cases() -> None:
    # 2026-12-04: the 12-03 exception is withdrawn; difficulty/space wishes stay ordinary.
    suite = load_suite()
    ids = {c["id"] for c in suite["cases"]}
    assert {
        "zh_easier_wish",
        "zh_shorter_route_wish",
        "en_easier_wish",
        "zh_difficulty_reaction",
        "en_difficulty_question",
        "zh_harder_wish",
        "en_harder_wish",
        "zh_roomier_wish",
        "en_cramped_wish",
        "zh_negated_harder",
        "zh_combined_wish",
    } <= ids
    for case_id in ("zh_easier_wish", "zh_shorter_route_wish", "en_easier_wish", "zh_harder_wish"):
        expected = _case(suite, case_id)["expected"]
        assert expected["routeTarget"] == "ordinary"
        assert "revision_request" in expected["actsForbidden"]
    assert _case(suite, "zh_difficulty_reaction")["expected"]["routeTarget"] == "ordinary"
    # Earlier approved boundary is unchanged: non-difficulty wishes stay intent.
    assert "revision_request" in _case(suite, "zh_open_intent")["expected"]["actsForbidden"]


def test_route_target_expectation_is_scored() -> None:
    suite = load_suite()
    wish = _case(suite, "zh_easier_wish")
    text = wish["input"]["conversation"][-1]["content"]
    assert check_result(wish, _routing(["intent"], "ordinary", text)) == []
    assert "unexpected_route_target" in check_result(
        wish, _routing(["intent"], "binary_discovery", text)
    )
    reaction = _case(suite, "zh_difficulty_reaction")
    text = reaction["input"]["conversation"][-1]["content"]
    failures = check_result(reaction, _routing(["revision_request"], "binary_discovery", text))
    assert {"unexpected_act", "unexpected_route_target"} <= set(failures)

    captures = {
        "suiteHash": suite_hash(suite),
        "repeats": 1,
        "runs": [
            {
                "caseId": "zh_easier_wish",
                "repeat": 1,
                "result": _routing(["intent"], "binary_discovery", text_of(wish)),
            }
        ],
    }
    report = score(suite, captures)
    assert report["failureReasons"]["unexpected_route_target"] == 1


def test_unknown_or_invalid_expectations_are_rejected(tmp_path) -> None:
    suite = load_suite()
    bad = copy.deepcopy(suite)
    _case(bad, "zh_easier_wish")["expected"]["routeTarget"] = "proposal"
    path = tmp_path / "suite.json"
    path.write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ValueError, match="routeTarget"):
        load_suite(path)


def test_routing_prompt_keeps_difficulty_and_space_wishes_ordinary() -> None:
    system = build_turn_routing_messages(latest_user_message="我想让这关简单一些")[0]["content"]
    assert "Exception (difficulty wishes)" not in system
    assert "only when the designer presses the proposal button" in system
    assert "Never promote evaluation, intent, or explanation_request" in system
