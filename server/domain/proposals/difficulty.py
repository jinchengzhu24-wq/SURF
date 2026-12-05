"""Difficulty direction: the model judges easier/harder, the code owns the metric goal.

The 2026-12-04 incident recorded "make it harder" as `solutionSteps decrease`: the model wrote
both the statement and the relation and inverted the relation. Since then the model only
classifies the wish (`difficultyDirection`), and `apply_difficulty_direction` derives the
measurable goal (easier -> decrease, harder -> increase) and rejects records whose own wording
or the designer's words point the other way, so the call is retried instead of searched.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

from server.i18n.messages import get_message

DIFFICULTY_DIRECTIONS: frozenset[str] = frozenset({"easier", "harder", "none"})
DIFFICULTY_METRICS: frozenset[str] = frozenset({"solutionSteps", "solutionPushes", "minimumPushes"})
DIRECTION_RELATION: dict[str, str] = {"easier": "decrease", "harder": "increase"}
RELATION_DIRECTION: dict[str, str] = {"decrease": "easier", "increase": "harder"}
# A difficulty change must move the minimum moves by at least this much (user decision
# 2026-12-04: "变简单起码减 2，变难则是加 2"). On a grid, minimum move counts almost always
# change by even numbers, so >= 2 is the smallest real change (>= 1 is equivalent, >= 3 would
# behave like >= 4).
HARDER_MIN_STEP_DELTA = 2
EASIER_MIN_STEP_DELTA = 2

# Deliberately narrow, unambiguous phrases. A clause containing a negation ("不要让关卡更难",
# "别太简单", "don't make it harder") gives no signal, and mixed signals give none either, so
# the check only fires when the words clearly point one way.
_HARDER_MARKERS: tuple[str, ...] = (
    "更难",
    "难一点",
    "难一些",
    "难点儿",
    "加难",
    "变难",
    "增加难度",
    "提高难度",
    "加大难度",
    "难度提高",
    "难度增加",
    "更有挑战",
    "更具挑战",
    "更复杂",
    "复杂一点",
    "复杂一些",
    "更长",
    "长一点",
    "长一些",
    "绕远",
    "太简单",
    "太容易",
    "harder",
    "more difficult",
    "more challenging",
    "tougher",
    "more complex",
    "longer",
    "too easy",
    "too simple",
)
_EASIER_MARKERS: tuple[str, ...] = (
    "更简单",
    "简单一点",
    "简单一些",
    "简单些",
    "简单点",
    "变简单",
    "更容易",
    "容易一点",
    "容易一些",
    "容易些",
    "容易点",
    "降低难度",
    "减少难度",
    "减小难度",
    "难度降低",
    "简化",
    "更短",
    "短一点",
    "短一些",
    "新手也能",
    "太难",
    "太复杂",
    "太长",
    "easier",
    "simpler",
    "less difficult",
    "less hard",
    "shorter",
    "too hard",
    "too difficult",
    "too long",
    "for beginners",
)
_ZH_NEGATIONS: tuple[str, ...] = ("不", "别", "没", "勿", "莫", "无需", "无须")
# Words that contain 不 but do not negate the wish ("这关不错，可以更难一点").
_ZH_NON_NEGATING: tuple[str, ...] = ("不错", "不少", "不过", "不同", "不仅", "不但", "不断")
_EN_NEGATION_RE = re.compile(
    r"\b(?:not|no|never|dont|don't|doesnt|doesn't|didnt|didn't|wont|won't|without|stop)\b"
    r"|n't\b"
)
_CLAUSE_SPLIT_RE = re.compile(r"[，,。.;；！!？?、\n]+")


def _clause_is_negated(clause: str) -> bool:
    """A clause with any negation gives no signal ("不要让关卡更难", "don't make it harder")."""
    stripped = clause
    for word in _ZH_NON_NEGATING:
        stripped = stripped.replace(word, "")
    return any(neg in stripped for neg in _ZH_NEGATIONS) or bool(
        _EN_NEGATION_RE.search(stripped)
    )


def _marker_hits(text: str, markers: Sequence[str]) -> int:
    hits = 0
    for clause in _CLAUSE_SPLIT_RE.split(text.casefold()):
        if not clause.strip() or _clause_is_negated(clause):
            continue
        for marker in markers:
            hits += clause.count(marker)
    return hits


_ROOMIER_MARKERS: tuple[str, ...] = (
    "更开阔",
    "开阔一点",
    "开阔一些",
    "开阔些",
    "宽敞",
    "更宽",
    "宽一点",
    "空旷一点",
    "太挤",
    "太拥挤",
    "太窄",
    "太局促",
    "roomier",
    "more open",
    "more space",
    "spacious",
    "too cramped",
    "too crowded",
    "too tight",
    "too narrow",
)
_CRAMPED_MARKERS: tuple[str, ...] = (
    "逼仄",
    "更紧凑",
    "紧凑一点",
    "紧凑一些",
    "更挤",
    "挤一点",
    "更窄",
    "窄一点",
    "狭窄一点",
    "太空旷",
    "太开阔",
    "cramped",
    "tighter",
    "narrower",
    "more crowded",
    "too open",
    "too empty",
    "too spacious",
)


def detect_space_direction(text: str) -> str | None:
    """'roomier' / 'cramped' when the text clearly asks for one; None when unclear or mixed."""
    if not isinstance(text, str) or not text.strip():
        return None
    roomier = _marker_hits(text, _ROOMIER_MARKERS)
    cramped = _marker_hits(text, _CRAMPED_MARKERS)
    if roomier and not cramped:
        return "roomier"
    if cramped and not roomier:
        return "cramped"
    return None


def detect_difficulty_direction(text: str) -> str | None:
    """'easier' / 'harder' when the text clearly asks for one; None when unclear or mixed."""
    if not isinstance(text, str) or not text.strip():
        return None
    harder = _marker_hits(text, _HARDER_MARKERS)
    easier = _marker_hits(text, _EASIER_MARKERS)
    if harder and not easier:
        return "harder"
    if easier and not harder:
        return "easier"
    return None


class DifficultyDirectionError(ValueError):
    """The requirement record contradicts itself or the designer's words on difficulty."""


def _metric_items(requirements: Sequence[Any]) -> list[Mapping[str, Any]]:
    return [
        item
        for item in requirements
        if isinstance(item, Mapping)
        and item.get("property") in DIFFICULTY_METRICS
        and item.get("relation") in RELATION_DIRECTION
        and item.get("strength") != "invariant"
    ]


def record_difficulty_direction(record: Mapping[str, Any] | None) -> str:
    """Direction implied by a record's qualitative step/push goals ('none' if absent/mixed)."""
    found = {
        RELATION_DIRECTION[str(item["relation"])]
        for item in _metric_items((record or {}).get("requirements") or ())
    }
    return found.pop() if len(found) == 1 else "none"


def apply_difficulty_direction(
    payload: Mapping[str, Any],
    direction: str,
    user_turns: Sequence[Mapping[str, Any]],
    *,
    language: str | None = None,
) -> dict[str, Any]:
    """Derive the step/push goals of a raw requirement envelope from `direction`.

    `direction='none'` keeps the record's own metric goals (records written before the field
    existed). Raises `DifficultyDirectionError` when the direction contradicts an explicit
    numeric metric goal, a metric goal's own statement, or the designer's words.
    """
    if direction not in DIFFICULTY_DIRECTIONS:
        raise DifficultyDirectionError(
            f"difficultyDirection={direction!r} is invalid; use 'easier', 'harder' or 'none'."
        )
    requirements = [
        dict(item) if isinstance(item, Mapping) else item
        for item in payload.get("requirements") or []
    ]
    metric_items = _metric_items(requirements)
    effective = direction
    if effective == "none":
        effective = record_difficulty_direction({"requirements": requirements})

    conflicts: list[str] = []
    for item in metric_items:
        item_direction = RELATION_DIRECTION[str(item["relation"])]
        stated = detect_difficulty_direction(str(item.get("statement") or ""))
        # With an explicit direction the qualitative relation is rewritten below, so only the
        # wording has to agree with it; without one the relation itself must agree.
        target = direction if direction != "none" else item_direction
        if stated is not None and stated != target and item.get("value") is None:
            conflicts.append(
                f"the {item['property']} goal states {item.get('statement')!r} but points "
                f"{'down' if target == 'easier' else 'up'} ({target})"
            )
        if (
            direction != "none"
            and item.get("value") is not None
            and item_direction != direction
        ):
            conflicts.append(
                f"the explicit {item['property']} {item['relation']} goal contradicts "
                f"difficultyDirection={direction!r}"
            )
    words = " ".join(str(turn.get("content") or "") for turn in user_turns or ())
    said = detect_difficulty_direction(words)
    # Words alone never force a direction ("make the center simpler" may be about layout);
    # they only veto a direction the record actually takes the other way.
    if said is not None and effective != "none" and said != effective:
        conflicts.append(
            f"the designer's words ask for a {said} level but the record's difficulty "
            f"direction is {effective!r}"
        )
    if conflicts:
        raise DifficultyDirectionError(
            "Difficulty direction is inconsistent: "
            + "; ".join(conflicts)
            + ". Set difficultyDirection to 'harder' for a harder/longer level, 'easier' for an "
            "easier/shorter level, or 'none'; the platform derives the step goal from it."
        )

    if direction == "none":
        return {**dict(payload), "requirements": requirements}

    relation = DIRECTION_RELATION[direction]
    has_steps = False
    for item in requirements:
        if (
            isinstance(item, dict)
            and item.get("property") in DIFFICULTY_METRICS
            and item.get("relation") in RELATION_DIRECTION
            and item.get("strength") != "invariant"
            and item.get("value") is None
        ):
            item["relation"] = relation
            item["strength"] = "goal"
        if isinstance(item, Mapping) and item.get("property") == "solutionSteps":
            has_steps = True
    if not has_steps and user_turns:
        turn = user_turns[0]
        content = str(turn.get("content") or "")
        anchor = next(
            (
                item
                for item in requirements
                if isinstance(item, Mapping)
                and str(item.get("sourceTurnId") or "") == str(turn.get("id") or "")
                and isinstance(item.get("evidenceSpan"), str)
                and item["evidenceSpan"].strip()
                and item["evidenceSpan"] in content
            ),
            None,
        )
        requirements.append(
            {
                "component": "gameplay",
                "property": "solutionSteps",
                "relation": relation,
                "strength": "goal",
                "entities": [],
                "value": None,
                "unit": "none",
                "priorityEvidenceSpan": "",
                "focused": False,
                "sourceTurnId": str(turn.get("id") or ""),
                "evidenceSpan": anchor["evidenceSpan"] if anchor else content[:400],
                "statement": get_message(f"requirements.difficulty.{direction}", language),
                "scope": "all",
            }
        )
    return {**dict(payload), "requirements": requirements}


SPACE_DIRECTIONS: dict[str, str] = {"roomier": "increase", "cramped": "decrease"}
ALL_DIRECTIONS: frozenset[str] = DIFFICULTY_DIRECTIONS | frozenset(SPACE_DIRECTIONS)


def apply_direction(
    payload: Mapping[str, Any],
    direction: str,
    user_turns: Sequence[Mapping[str, Any]],
    *,
    language: str | None = None,
) -> dict[str, Any]:
    """Derive the record's direction requirement from the model's `direction` classification.

    easier/harder/none: step goals as in `apply_difficulty_direction`. roomier/cramped: the
    record keeps its own step goals (checked the same way) and gets one code-derived
    `gameplay/openBlocks` preference (increase/decrease); the designer's words veto the
    opposite space direction. Candidates are judged by the direction layer
    (`directions.py`), not by this preference.
    """
    if direction not in ALL_DIRECTIONS:
        raise DifficultyDirectionError(
            f"direction={direction!r} is invalid; use 'easier', 'harder', 'roomier', "
            "'cramped' or 'none'."
        )
    if direction not in SPACE_DIRECTIONS:
        return apply_difficulty_direction(payload, direction, user_turns, language=language)
    record = apply_difficulty_direction(payload, "none", user_turns, language=language)
    words = " ".join(str(turn.get("content") or "") for turn in user_turns or ())
    said = detect_space_direction(words)
    if said is not None and said != direction:
        raise DifficultyDirectionError(
            f"Space direction is inconsistent: the designer's words ask for a {said} layout "
            f"but direction={direction!r}. Set direction to 'roomier' for more open space, "
            "'cramped' for a tighter layout, or 'none'; the platform derives the space goal "
            "from it."
        )
    relation = SPACE_DIRECTIONS[direction]
    requirements = [
        item
        for item in record["requirements"]
        if not (isinstance(item, Mapping) and item.get("property") == "openBlocks")
    ]
    if user_turns:
        turn = user_turns[0]
        content = str(turn.get("content") or "")
        requirements.append(
            {
                "component": "gameplay",
                "property": "openBlocks",
                "relation": relation,
                "strength": "preference",
                "entities": [],
                "value": None,
                "unit": "none",
                "priorityEvidenceSpan": "",
                "focused": False,
                "sourceTurnId": str(turn.get("id") or ""),
                "evidenceSpan": content[:400],
                "statement": get_message(f"requirements.space.{direction}", language),
                "scope": "all",
            }
        )
    return {**record, "requirements": requirements}


__all__ = [
    "DIFFICULTY_DIRECTIONS",
    "DIFFICULTY_METRICS",
    "DIRECTION_RELATION",
    "EASIER_MIN_STEP_DELTA",
    "HARDER_MIN_STEP_DELTA",
    "DifficultyDirectionError",
    "ALL_DIRECTIONS",
    "SPACE_DIRECTIONS",
    "apply_difficulty_direction",
    "apply_direction",
    "detect_space_direction",
    "detect_difficulty_direction",
    "record_difficulty_direction",
]
