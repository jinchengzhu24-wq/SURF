"""Policy-2 directions: what the designer wants, and when a candidate counts as achieving it.

Two layers:
- a direction (this module) is one of the front-end choices: easier, harder, roomier, cramped,
  or `other` (free description, judged only by its requirement record). Each direction defines
  ONCE how a verified candidate is judged against it;
- a tactic (`strategies.py`) is a concrete way to edit the map (remove walls, block the route,
  widen a corridor, ...). A tactic declares which directions it `serves`; an A/B question offers
  two tactics (or one tactic at two places) of the same direction, each verified to achieve it.

Thresholds (user decisions 2026-12-04): easier = at least 2 fewer minimum moves, harder = at
least 2 more; roomier = at least 2 more open 2x2 floor areas or the promised corridor at least
1 cell wider; cramped = at least 2 fewer open 2x2 areas or the promised corridor at least 1
cell narrower. Space directions carry no step constraint.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from server.core.space_features import open_block_count
from server.i18n.messages import MESSAGES, get_message

from ._binary_geometry import corridor_section_run
from .difficulty import EASIER_MIN_STEP_DELTA, HARDER_MIN_STEP_DELTA

# Space thresholds: at least SPACE_MIN_DELTA more/fewer open 2x2 floor areas, or the promised
# corridor at least 1 cell wider/narrower on CORRIDOR_MIN_SECTIONS consecutive cross-sections
# along its travel direction. The roomier/cramped/narrow_corridor promise checks
# (strategies.py) read the same constants. Approved values (user decision 2026-12-04, option
# "B"): 2 open areas and 2 consecutive cross-sections. Offline trial: "B" kept roomier at
# 60/60 generated and 191/192 real maps and cramped at 60/60 and 191/192; "A+B" (4 and 2)
# dropped roomier to 48/60 and 157/192, below the agreed ~85% bar, and was not adopted.
SPACE_MIN_DELTA = 2  # open 2x2 areas
CORRIDOR_MIN_DELTA = 1  # cells of width per cross-section
CORRIDOR_MIN_SECTIONS = 2  # consecutive cross-sections
_DIFFICULTY_PROPERTIES = frozenset({"solutionSteps", "solutionPushes", "minimumPushes"})

DifficultyGoals = frozenset[tuple[str, str]]


@dataclass(frozen=True)
class DirectionContext:
    """Everything a direction check may look at for one verified candidate."""

    base_rows: Sequence[str]
    candidate_rows: Sequence[str]
    base_solve: Any
    candidate_solve: Any
    promises: Sequence[Mapping[str, Any]] = ()
    # (property, relation) step/push goals of the verified requirement record.
    goals: DifficultyGoals = field(default_factory=frozenset)


@dataclass(frozen=True)
class DirectionSpec:
    id: str
    label_key: str  # i18n key of the front-end button (phase 4)
    measure: str  # what the threshold is measured on (documentation and reports)
    threshold: int
    # check(ctx, require_all): A/B filtering accepts a candidate meeting ANY of the record's
    # step/push goals; final delivery requires ALL of them (phase-1 behaviour).
    check: Callable[[DirectionContext, bool], bool]
    miss_reason: str | None  # repair-hint reason when a verified branch misses the direction
    measured_flag: str | None  # measuredEffect flag shown to the model for this direction
    guidance: tuple[str, str] | None  # (phrase, verb) for the prompt's direction guidance
    # How a code-derived requirement encodes this direction: (property, relation, strength).
    requirement: tuple[str, str, str] | None
    statement_key: str | None  # i18n key of that requirement's statement


def difficulty_goals(record: Mapping[str, Any] | None) -> DifficultyGoals:
    """(property, relation) step/push goals of a verified requirement record."""
    if not isinstance(record, Mapping):
        return frozenset()
    return frozenset(
        (str(item["property"]), str(item["relation"]))
        for item in record.get("requirements") or ()
        if isinstance(item, Mapping)
        and item.get("property") in _DIFFICULTY_PROPERTIES
        and item.get("relation") in {"increase", "decrease"}
        and item.get("strength") != "invariant"
    )


def meets_step_goals(
    candidate: Any, base: Any, goals: DifficultyGoals, *, require_all: bool = False
) -> bool:
    """Steps move at least 2 the requested way; pushes at least 1 (no goals: always true)."""
    if not goals:
        return True
    results = []
    for prop, relation in goals:
        if prop == "solutionSteps":
            before, after = base.solution_steps, candidate.solution_steps
            min_increase, min_decrease = HARDER_MIN_STEP_DELTA, EASIER_MIN_STEP_DELTA
        else:
            before, after = base.solution_pushes, candidate.solution_pushes
            min_increase = min_decrease = 1
        results.append(
            (relation == "decrease" and before - after >= min_decrease)
            or (relation == "increase" and after - before >= min_increase)
        )
    return all(results) if require_all else any(results)


def _difficulty_check(relation: str) -> Callable[[DirectionContext, bool], bool]:
    def check(ctx: DirectionContext, require_all: bool) -> bool:
        goals = ctx.goals or frozenset({("solutionSteps", relation)})
        return meets_step_goals(ctx.candidate_solve, ctx.base_solve, goals, require_all=require_all)

    return check


def _promised_corridor_run(ctx: DirectionContext, kind: str, *, widen: bool) -> int:
    """Consecutive changed cross-sections of the corridor a `kind` tactic promised (0: none)."""
    for promise in ctx.promises:
        corridor = promise.get("corridor") if promise.get("kind") == kind else None
        if isinstance(corridor, Mapping):
            return corridor_section_run(
                ctx.base_rows,
                ctx.candidate_rows,
                int(corridor["row"]),
                int(corridor["column"]),
                str(corridor["axis"]),
                widen=widen,
            )
    return 0


def _roomier_check(ctx: DirectionContext, require_all: bool) -> bool:
    gained = open_block_count(ctx.candidate_rows) - open_block_count(ctx.base_rows)
    widened = _promised_corridor_run(ctx, "widen_corridor", widen=True)
    return gained >= SPACE_MIN_DELTA or widened >= CORRIDOR_MIN_SECTIONS


def _cramped_check(ctx: DirectionContext, require_all: bool) -> bool:
    lost = open_block_count(ctx.base_rows) - open_block_count(ctx.candidate_rows)
    narrowed = _promised_corridor_run(ctx, "narrow_corridor", widen=False)
    return lost >= SPACE_MIN_DELTA or narrowed >= CORRIDOR_MIN_SECTIONS


def _other_check(ctx: DirectionContext, require_all: bool) -> bool:
    # Free descriptions are judged by their requirement record; step/push goals still apply.
    return meets_step_goals(
        ctx.candidate_solve, ctx.base_solve, ctx.goals, require_all=require_all
    )


DIRECTIONS: tuple[DirectionSpec, ...] = (
    DirectionSpec(
        id="easier",
        label_key="direction.easier",
        measure="solutionSteps",
        threshold=EASIER_MIN_STEP_DELTA,
        check=_difficulty_check("decrease"),
        miss_reason=(
            f"does not shorten the solution by at least {EASIER_MIN_STEP_DELTA} moves; the "
            "designer asked for an easier/shorter level, so offer directions that open the "
            "solution route"
        ),
        measured_flag="shortensSolution",
        guidance=("an easier or shorter level", "prefer"),
        requirement=("solutionSteps", "decrease", "goal"),
        statement_key="requirements.difficulty.easier",
    ),
    DirectionSpec(
        id="harder",
        label_key="direction.harder",
        measure="solutionSteps",
        threshold=HARDER_MIN_STEP_DELTA,
        check=_difficulty_check("increase"),
        miss_reason=(
            f"does not lengthen the solution by at least {HARDER_MIN_STEP_DELTA} moves; the "
            "designer asked for a harder/longer level, so offer directions that block the "
            "current route (longer_solution or narrow_corridor)"
        ),
        measured_flag="lengthensSolution",
        guidance=("a harder or longer level", "use ONLY"),
        requirement=("solutionSteps", "increase", "goal"),
        statement_key="requirements.difficulty.harder",
    ),
    DirectionSpec(
        id="roomier",
        label_key="direction.roomier",
        measure="openBlocks | promised corridor width",
        threshold=SPACE_MIN_DELTA,
        check=_roomier_check,
        miss_reason=(
            f"does not open up space (needs at least {SPACE_MIN_DELTA} more open 2x2 floor "
            f"areas or the promised corridor at least {CORRIDOR_MIN_DELTA} cell wider on "
            f"{CORRIDOR_MIN_SECTIONS} consecutive cross-sections); offer "
            "roomier or widen_corridor directions"
        ),
        measured_flag="opensSpace",
        guidance=("more open space", "use"),
        requirement=("openBlocks", "increase", "preference"),
        statement_key="requirements.space.roomier",
    ),
    DirectionSpec(
        id="cramped",
        label_key="direction.cramped",
        measure="openBlocks | promised corridor width",
        threshold=SPACE_MIN_DELTA,
        check=_cramped_check,
        miss_reason=(
            f"does not tighten the space (needs at least {SPACE_MIN_DELTA} fewer open 2x2 "
            f"floor areas or the promised corridor at least {CORRIDOR_MIN_DELTA} cell "
            f"narrower on {CORRIDOR_MIN_SECTIONS} consecutive cross-sections); offer cramped "
            "or narrow_corridor directions"
        ),
        measured_flag="tightensSpace",
        guidance=("a tighter, more cramped layout", "use"),
        requirement=("openBlocks", "decrease", "preference"),
        statement_key="requirements.space.cramped",
    ),
    DirectionSpec(
        id="other",
        label_key="direction.other",
        measure="requirement record",
        threshold=0,
        check=_other_check,
        miss_reason=None,
        measured_flag=None,
        guidance=None,
        requirement=None,
        statement_key=None,
    ),
)

DIRECTION_BY_ID: dict[str, DirectionSpec] = {spec.id: spec for spec in DIRECTIONS}
DIRECTION_IDS: frozenset[str] = frozenset(DIRECTION_BY_ID)
CONCRETE_DIRECTIONS: frozenset[str] = DIRECTION_IDS - {"other"}
SPACE_DIRECTION_IDS: frozenset[str] = frozenset({"roomier", "cramped"})


def direction_from_record(record: Mapping[str, Any] | None) -> str:
    """The direction a verified requirement record encodes ('other' when none or mixed)."""
    found: set[str] = set()
    for item in (record or {}).get("requirements") or ():
        if not isinstance(item, Mapping):
            continue
        for spec in DIRECTIONS:
            if spec.requirement is None:
                continue
            prop, relation, _ = spec.requirement
            if (
                item.get("property") == prop
                and item.get("relation") == relation
                and item.get("strength") != "invariant"
            ):
                found.add(spec.id)
    # Push goals count as easier/harder too (phase-1 records).
    goals = difficulty_goals(record)
    if any(relation == "decrease" for _, relation in goals):
        found.add("easier")
    if any(relation == "increase" for _, relation in goals):
        found.add("harder")
    return found.pop() if len(found) == 1 else "other"


# Space directions also steer the search when the chosen tactic does not already provide the
# corridor alternative: (metric goal, tactic kind that makes it unnecessary, candidate order).
_SPACE_SEARCH: dict[str, tuple[dict[str, Any], str, str]] = {
    "roomier": (
        {"metric": "openBlocks", "direction": "increase", "minimumDelta": SPACE_MIN_DELTA},
        "widen_corridor",
        "open_block_seed",
    ),
    "cramped": (
        {"metric": "openBlocks", "direction": "decrease", "minimumDelta": SPACE_MIN_DELTA},
        "narrow_corridor",
        "open_block_interior",
    ),
}


def direction_search_goals(
    direction: str | None, promises: Sequence[Mapping[str, Any]]
) -> list[dict[str, Any]]:
    """metricGoals a search adds so its candidates achieve the topic direction.

    Only space directions add one (open 2x2 areas +-2), and not when a promised corridor
    tactic achieves the direction through its width instead; easier/harder are enforced by
    their tactics' own promises and the delivery guard.
    """
    entry = _SPACE_SEARCH.get(direction or "")
    if entry is None:
        return []
    goal, corridor_kind, _ = entry
    if any(promise.get("kind") == corridor_kind for promise in promises):
        return []
    return [dict(goal)]


def direction_candidate_order(direction: str | None) -> str | None:
    if direction == "easier":
        return "near_trace"  # removals next to the current route open shortcuts
    entry = _SPACE_SEARCH.get(direction or "")
    return entry[2] if entry is not None else None


def preset_requirement_envelope(
    direction: str, turn: Mapping[str, Any], language: str | None
) -> dict[str, Any]:
    """Raw requirement envelope for a direction button (phase 4), built without the model.

    The button decides the direction, so the record is the direction's own requirement
    (`DirectionSpec.requirement`), bound verbatim to the preset player turn. The caller still
    validates it like any record.
    """
    spec = DIRECTION_BY_ID.get(direction)
    if spec is None or spec.requirement is None or spec.statement_key is None:
        raise ValueError(f"preset direction must be one of {sorted(CONCRETE_DIRECTIONS)}")
    content = str(turn.get("content") or "").strip()
    if not content:
        raise ValueError("preset turn content must not be blank")
    prop, relation, strength = spec.requirement
    return {
        "requirements": [
            {
                "component": "gameplay",
                "property": prop,
                "relation": relation,
                "strength": strength,
                "entities": [],
                "value": None,
                "unit": "none",
                "priorityEvidenceSpan": "",
                "focused": False,
                "sourceTurnId": str(turn.get("id") or ""),
                "evidenceSpan": content[:400],
                "statement": get_message(spec.statement_key, language),
                "scope": "all",
            }
        ],
        "automaticBindings": [],
        "exactTransitions": [],
    }


def tactic_serves(direction: str | None, serves: Sequence[str]) -> bool:
    """A/B offers, for a concrete direction, only tactics declared for it (or general ones)."""
    if direction not in CONCRETE_DIRECTIONS:
        return True
    return direction in serves or "other" in serves


def meets_direction(
    direction: str | None,
    ctx: DirectionContext,
    *,
    require_all: bool = False,
) -> bool:
    spec = DIRECTION_BY_ID.get(direction or "other", DIRECTION_BY_ID["other"])
    return spec.check(ctx, require_all)


def miss_reason(direction: str | None, goals: DifficultyGoals) -> str:
    """Why a verified branch was rejected (phase-1 wording for step goals)."""
    spec = DIRECTION_BY_ID.get(direction or "other")
    if spec is not None and spec.miss_reason is not None:
        return spec.miss_reason
    harder = any(relation == "increase" for _, relation in goals)
    reason = DIRECTION_BY_ID["harder" if harder else "easier"].miss_reason
    assert reason is not None
    return reason


def _self_check() -> None:
    problems: list[str] = []
    ids = [spec.id for spec in DIRECTIONS]
    if len(ids) != len(set(ids)) or "other" not in ids:
        problems.append(f"direction ids must be unique and include 'other': {ids}")
    for spec in DIRECTIONS:
        if not callable(spec.check):
            problems.append(f"{spec.id}: check is not callable")
        entry = MESSAGES.get(spec.label_key) or {}
        if not entry.get("en") or not entry.get("zh-CN"):
            problems.append(f"{spec.id}: button label {spec.label_key!r} needs en and zh-CN")
        if spec.statement_key is not None:
            entry = MESSAGES.get(spec.statement_key) or {}
            if not entry.get("en") or not entry.get("zh-CN"):
                problems.append(f"{spec.id}: statement {spec.statement_key!r} needs en and zh-CN")
    if problems:
        raise RuntimeError("Invalid Policy-2 direction table: " + "; ".join(problems))


_self_check()


__all__ = [
    "CONCRETE_DIRECTIONS",
    "CORRIDOR_MIN_DELTA",
    "CORRIDOR_MIN_SECTIONS",
    "DIRECTIONS",
    "DIRECTION_BY_ID",
    "DIRECTION_IDS",
    "DirectionContext",
    "DirectionSpec",
    "SPACE_DIRECTION_IDS",
    "SPACE_MIN_DELTA",
    "difficulty_goals",
    "direction_candidate_order",
    "direction_from_record",
    "direction_search_goals",
    "meets_direction",
    "meets_step_goals",
    "miss_reason",
    "preset_requirement_envelope",
    "tactic_serves",
]
