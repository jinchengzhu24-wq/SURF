"""Policy-2 tactics: one `TacticSpec` per promise kind (the "how" under each direction).

Directions (`directions.py`) say what the designer wants and judge candidates once; a tactic
is one concrete way to edit the map and declares which directions it `serves` (the first is
its main direction). Everything the platform knows about a tactic lives here: components and
operators, how its own promise is verified, which requirement a chosen button compiles to,
its preflight search goal and candidate-tile order, its fallback templates, its menu slot and
the wording shown to the model. Adding a tactic means one record here, one `*PromisePayload`
class in the LLM schema layer and its i18n labels; both tables check themselves at import
time and refuse to load when incomplete.

Kind names are the public promise `kind` values stored in topics and sent to the model, so
they never change. Every string here is part of a prompt, a repair hint or an error message:
edit them only together with the prompt contract.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from server.core.space_features import open_block_count
from server.i18n.messages import MESSAGES, get_message

from ._binary_geometry import (
    _corridor_span,
    _focus_cells,
    corridor_candidates,
    corridor_section_run,
    narrowable_corridor_candidates,
)
from .difficulty import EASIER_MIN_STEP_DELTA, HARDER_MIN_STEP_DELTA
from .directions import (
    CORRIDOR_MIN_DELTA,
    CORRIDOR_MIN_SECTIONS,
    DIRECTION_BY_ID,
    DIRECTION_IDS,
    DIRECTIONS,
    SPACE_MIN_DELTA,
)
from .models import BinaryError

# (passed, before, after) for one promise on one candidate.
CheckResult = tuple[bool, Any, Any]
CheckFn = Callable[[Sequence[str], Sequence[str], Mapping[str, Any], Any, Any], CheckResult]
# Message for a model branch whose usable operators cannot realize the promise, or None.
OperatorIssueFn = Callable[[str, frozenset[str], int], str | None]
# Message for a promise that cannot hold on the base map at all (fast check), or None.
PreconditionFn = Callable[
    [Sequence[str], set[tuple[int, int]], int, Mapping[str, Any], Mapping[str, Any] | None],
    str | None,
]
TemplatesFn = Callable[[Sequence[str], str | None], list[dict[str, Any]]]

MENU_SLOT_CAPS: dict[str, int] = {"other": 4, "harder": 2, "roomier": 2, "cramped": 3}


@dataclass(frozen=True)
class TacticSpec:
    kind: str
    # Directions this tactic serves (first = main direction). A tactic still has to pass the
    # direction's own check to be offered for it.
    serves: tuple[str, ...]
    components: tuple[str, ...]
    accepts_focus: bool
    needs_corridor: bool
    effect: str
    operator_issue: OperatorIssueFn
    check: CheckFn
    # Requirements a chosen button compiles to: promise component -> [(component, property,
    # relation, strength), ...].
    requirement: Callable[[str], list[tuple[str, str, str, str]]]
    # metricGoal the branch preflight searches with (None: the promise check alone decides).
    search_goal: Mapping[str, Any] | None
    templates: TemplatesFn
    template_rank: int
    label_keys: tuple[str, ...]
    menu_slot: str
    alt_hint: str
    prompt_rule: str
    # True when the promise check needs solver metrics (otherwise it is read off the map and
    # can reject a candidate before the solver runs).
    needs_solver_metrics: bool = False
    # Where the search takes candidate tiles from first (None: off the current solution route,
    # which keeps the level solvable). See `_search_primitives.CANDIDATE_ORDERS`.
    candidate_order: str | None = None
    precondition: PreconditionFn | None = None

    @property
    def menu_cap(self) -> int:
        return MENU_SLOT_CAPS[self.menu_slot]


# Phase-2 name of the same record.
StrategySpec = TacticSpec


# --- checks ---------------------------------------------------------------------------------


def _check_reduce_obstacles(
    base: Sequence[str],
    candidate: Sequence[str],
    promise: Mapping[str, Any],
    baseline: Any,
    validation: Any,
) -> CheckResult:
    focus = promise["focus"]
    tiles = (
        {"@"}
        if promise["component"] == "water"
        else {"#"}
        if promise["component"] == "internal_walls"
        else {"#", "@"}
    )
    before = sum(tile in tiles for _, _, tile in _focus_cells(base, focus))
    after = sum(tile in tiles for _, _, tile in _focus_cells(candidate, focus))
    return after < before, before, after


def _check_reshape_water(
    base: Sequence[str],
    candidate: Sequence[str],
    promise: Mapping[str, Any],
    baseline: Any,
    validation: Any,
) -> CheckResult:
    focus = promise["focus"]
    before_set = {(y, x) for y, x, tile in _focus_cells(base, focus) if tile == "@"}
    after_set = {(y, x) for y, x, tile in _focus_cells(candidate, focus) if tile == "@"}
    passed = (
        before_set != after_set
        and len(before_set) == len(after_set)
        and sum(r.count("@") for r in base) == sum(r.count("@") for r in candidate)
    )
    return passed, len(before_set), len(after_set)


def _check_widen_corridor(
    base: Sequence[str],
    candidate: Sequence[str],
    promise: Mapping[str, Any],
    baseline: Any,
    validation: Any,
) -> CheckResult:
    c = promise["corridor"]
    before = _corridor_span(base, c["row"], c["column"], c["axis"])
    after = _corridor_span(candidate, c["row"], c["column"], c["axis"])
    along = _corridor_span(
        base,
        c["row"],
        c["column"],
        "vertical" if c["axis"] == "horizontal" else "horizontal",
    )
    return before > 0 and along >= 3 and before < along and after > before, before, after


def _solution_steps(kind: str, baseline: Any, validation: Any) -> tuple[int, int]:
    if baseline is None or validation is None:
        raise BinaryError(
            "BINARY_METRIC_UNVERIFIED",
            "promise",
            detail=(f"{kind} promise requires baseline and candidate solver metrics."),
        )
    before = (
        baseline.get("solutionSteps") if isinstance(baseline, Mapping) else baseline.solution_steps
    )
    after = (
        validation.get("solutionSteps")
        if isinstance(validation, Mapping)
        else validation.solution_steps
    )
    if type(before) is not int or type(after) is not int:
        raise BinaryError(
            "BINARY_METRIC_UNVERIFIED",
            "promise",
            detail=(
                f"{kind} promise requires integer solutionSteps "
                f"(got before={before!r}, after={after!r})."
            ),
        )
    return before, after


def _check_shorter_solution(
    base: Sequence[str],
    candidate: Sequence[str],
    promise: Mapping[str, Any],
    baseline: Any,
    validation: Any,
) -> CheckResult:
    before, after = _solution_steps("shorter_solution", baseline, validation)
    return before - after >= EASIER_MIN_STEP_DELTA, before, after


def _check_longer_solution(
    base: Sequence[str],
    candidate: Sequence[str],
    promise: Mapping[str, Any],
    baseline: Any,
    validation: Any,
) -> CheckResult:
    before, after = _solution_steps("longer_solution", baseline, validation)
    return after - before >= HARDER_MIN_STEP_DELTA, before, after


def _check_roomier(
    base: Sequence[str],
    candidate: Sequence[str],
    promise: Mapping[str, Any],
    baseline: Any,
    validation: Any,
) -> CheckResult:
    before, after = open_block_count(base), open_block_count(candidate)
    return after - before >= SPACE_MIN_DELTA, before, after


def _check_cramped(
    base: Sequence[str],
    candidate: Sequence[str],
    promise: Mapping[str, Any],
    baseline: Any,
    validation: Any,
) -> CheckResult:
    before, after = open_block_count(base), open_block_count(candidate)
    return before - after >= SPACE_MIN_DELTA, before, after


def _check_narrow_corridor(
    base: Sequence[str],
    candidate: Sequence[str],
    promise: Mapping[str, Any],
    baseline: Any,
    validation: Any,
) -> CheckResult:
    """The promised corridor is at least 1 cell narrower on CORRIDOR_MIN_SECTIONS consecutive
    cross-sections (through the promised one) and still walkable there."""
    c = promise["corridor"]
    before = _corridor_span(base, c["row"], c["column"], c["axis"])
    after = _corridor_span(candidate, c["row"], c["column"], c["axis"])
    along = _corridor_span(
        base,
        c["row"],
        c["column"],
        "vertical" if c["axis"] == "horizontal" else "horizontal",
    )
    passed = (
        before >= 2
        and along >= 3
        and before < along
        and 0 < after
        and before - after >= CORRIDOR_MIN_DELTA
        and corridor_section_run(
            base, candidate, c["row"], c["column"], c["axis"], widen=False
        )
        >= CORRIDOR_MIN_SECTIONS
    )
    return passed, before, after


# --- operator requirements (schema-level, per model branch) ---------------------------------


def _removal_issue(kind: str) -> OperatorIssueFn:
    def issue(component: str, usable: frozenset[str], edit_budget: int) -> str | None:
        if component == "internal_walls" and "remove_wall" not in usable:
            return (
                f"promise {kind}/internal_walls requires 'remove_wall' in usable "
                f"strategy.operators (got usable={sorted(usable)})."
            )
        if component == "water" and "remove_water" not in usable:
            return (
                f"promise {kind}/water requires 'remove_water' in usable "
                f"strategy.operators (got usable={sorted(usable)})."
            )
        if component == "obstacles" and not (usable & {"remove_wall", "remove_water"}):
            return (
                f"promise {kind}/obstacles requires 'remove_wall' or 'remove_water' in "
                f"usable strategy.operators (got usable={sorted(usable)})."
            )
        return None

    return issue


def _reshape_water_issue(component: str, usable: frozenset[str], edit_budget: int) -> str | None:
    if not {"add_water", "remove_water"}.issubset(usable):
        return (
            "promise reshape_water requires both 'add_water' and 'remove_water' in "
            f"usable strategy.operators (got usable={sorted(usable)})."
        )
    if edit_budget < 2:
        return (
            "promise reshape_water requires strategy.editBudget >= 2 "
            f"(got editBudget={edit_budget})."
        )
    return None


def _addition_issue(kind: str) -> OperatorIssueFn:
    def issue(component: str, usable: frozenset[str], edit_budget: int) -> str | None:
        needed = (
            {"add_wall"}
            if component == "internal_walls"
            else {"add_water"}
            if component == "water"
            else {"add_wall", "add_water"}
        )
        if not (usable & needed):
            return (
                f"promise {kind}/{component} requires one of {sorted(needed)} in usable "
                f"strategy.operators (got usable={sorted(usable)})."
            )
        return None

    return issue


def _no_operator_issue(component: str, usable: frozenset[str], edit_budget: int) -> str | None:
    return None


# --- fast base-map preconditions -----------------------------------------------------------


def _widen_corridor_precondition(
    rows: Sequence[str],
    outer_shell: set[tuple[int, int]],
    branch_index: int,
    promise: Mapping[str, Any],
    strategy: Mapping[str, Any] | None,
) -> str | None:
    corridor = promise.get("corridor")
    if not isinstance(corridor, Mapping):
        return None
    row = int(corridor["row"])
    col = int(corridor["column"])
    axis = str(corridor["axis"])
    orth_axis = "vertical" if axis == "horizontal" else "horizontal"
    before = _corridor_span(rows, row, col, axis)
    if before == 0:
        tile = rows[row - 1][col - 1]
        return (
            f"Branch {branch_index} widen_corridor cell ({row},{col}) is not "
            f"walkable (tile={tile!r}); choose a walkable floor cell inside a "
            "narrow corridor, or switch promise.kind to 'reduce_obstacles' or "
            "'shorter_solution'."
        )
    along = _corridor_span(rows, row, col, orth_axis)
    if along < 3 or before >= along:
        return (
            f"Branch {branch_index} widen_corridor at ({row},{col}) axis='{axis}' "
            f"fails corridor geometry on the current Stage (width={before}, "
            f"orthogonal length={along}; requires width < length and length >= 3). "
            "Note: corridor.axis is the narrow cross-section axis to widen "
            "(perpendicular to travel direction: use axis='vertical' for a horizontal "
            "corridor and axis='horizontal' for a vertical corridor). Pick the "
            "narrower axis/cell, or switch promise.kind to 'reduce_obstacles' or "
            "'shorter_solution'."
        )
    return None


def _focused_interior_cells(
    rows: Sequence[str],
    promise: Mapping[str, Any],
    strategy: Mapping[str, Any] | None,
) -> tuple[list[tuple[int, int, str]], Any, Any]:
    prom_focus = promise.get("focus") if isinstance(promise.get("focus"), Mapping) else None
    strat_focus = (
        strategy.get("focus")
        if isinstance(strategy, Mapping) and isinstance(strategy.get("focus"), Mapping)
        else None
    )
    height = len(rows)
    inter_cells = [
        (y, x, tile)
        for y, x, tile in _focus_cells(rows, prom_focus)
        if 0 < y < height - 1
        and 0 < x < len(rows[y]) - 1
        and (
            strat_focus is None
            or max(
                abs(y + 1 - int(strat_focus["row"])),
                abs(x + 1 - int(strat_focus["column"])),
            )
            <= int(strat_focus["radius"])
        )
    ]
    return inter_cells, strat_focus, prom_focus


def _reshape_water_precondition(
    rows: Sequence[str],
    outer_shell: set[tuple[int, int]],
    branch_index: int,
    promise: Mapping[str, Any],
    strategy: Mapping[str, Any] | None,
) -> str | None:
    inter_cells, strat_focus, prom_focus = _focused_interior_cells(rows, promise, strategy)
    water_count = sum(1 for _, _, tile in inter_cells if tile == "@")
    dest_count = sum(
        1
        for y, x, tile in inter_cells
        if tile == "." or (tile == "#" and (x, y) not in outer_shell)
    )
    if water_count == 0 or dest_count == 0:
        return (
            f"Branch {branch_index} reshape_water/water requires both '@' "
            f"(got {water_count}) and destination '.' or editable '#' "
            f"(got {dest_count}) inside strategy.focus={strat_focus} & "
            f"promise.focus={prom_focus}; widen/align focus, set focus=null, "
            "or switch to 'reduce_obstacles'."
        )
    return None


def _reduce_obstacles_precondition(
    rows: Sequence[str],
    outer_shell: set[tuple[int, int]],
    branch_index: int,
    promise: Mapping[str, Any],
    strategy: Mapping[str, Any] | None,
) -> str | None:
    component = str(promise.get("component") or "")
    inter_cells, strat_focus, prom_focus = _focused_interior_cells(rows, promise, strategy)
    if component == "water":
        editable_count = sum(1 for _, _, tile in inter_cells if tile == "@")
    elif component == "internal_walls":
        editable_count = sum(
            1 for y, x, tile in inter_cells if tile == "#" and (x, y) not in outer_shell
        )
    else:
        editable_count = sum(
            1
            for y, x, tile in inter_cells
            if tile == "@" or (tile == "#" and (x, y) not in outer_shell)
        )
    if editable_count == 0:
        return (
            f"Branch {branch_index} reduce_obstacles/{component} contains 0 matching "
            f"editable tiles inside strategy.focus={strat_focus} & "
            f"promise.focus={prom_focus} on the current Stage; align/widen focus, "
            "set focus=null, or pick another component."
        )
    return None


# --- deterministic fallback templates ------------------------------------------------------


def _reduce_obstacles_templates(rows: Sequence[str], language: str | None) -> list[dict[str, Any]]:
    return [
        {
            "label": get_message("binary.fallback.reduce_walls", language),
            "strategy": {
                "effect": "open_route",
                "focus": None,
                "operators": ["remove_wall"],
                "preserve": ["water"],
                "editBudget": 2,
            },
            "promise": {"kind": "reduce_obstacles", "component": "internal_walls", "focus": None},
        },
        {
            "label": get_message("binary.fallback.reduce_water", language),
            "strategy": {
                "effect": "open_route",
                "focus": None,
                "operators": ["remove_water"],
                "preserve": ["walls"],
                "editBudget": 2,
            },
            "promise": {"kind": "reduce_obstacles", "component": "water", "focus": None},
        },
    ]


def _shorter_solution_templates(rows: Sequence[str], language: str | None) -> list[dict[str, Any]]:
    return [
        {
            "label": get_message("binary.fallback.shorter_solution", language),
            "strategy": {
                "effect": "open_route",
                "focus": None,
                "operators": ["remove_wall", "remove_water"],
                "preserve": [],
                "editBudget": 3,
            },
            "promise": {"kind": "shorter_solution", "component": "obstacles", "focus": None},
        }
    ]


def _longer_solution_templates(rows: Sequence[str], language: str | None) -> list[dict[str, Any]]:
    # Harder: one added tile that blocks the current solution route (the search tries cells
    # on that route first when the promise asks for a longer solution).
    return [
        {
            "label": get_message("binary.fallback.longer_walls", language),
            "strategy": {
                "effect": "narrow_route",
                "focus": None,
                "operators": ["add_wall"],
                "preserve": ["water"],
                "editBudget": 2,
            },
            "promise": {"kind": "longer_solution", "component": "internal_walls", "focus": None},
        },
        {
            "label": get_message("binary.fallback.longer_water", language),
            "strategy": {
                "effect": "narrow_route",
                "focus": None,
                "operators": ["add_water"],
                "preserve": ["walls"],
                "editBudget": 2,
            },
            "promise": {"kind": "longer_solution", "component": "water", "focus": None},
        },
    ]


def _widen_corridor_templates(rows: Sequence[str], language: str | None) -> list[dict[str, Any]]:
    return [
        {
            "label": get_message("binary.fallback.widen_corridor", language, row=row, column=col),
            "strategy": {
                "effect": "open_route",
                "focus": {"row": row, "column": col, "radius": 1},
                "operators": ["remove_wall", "remove_water"],
                "preserve": [],
                "editBudget": 2,
            },
            "promise": {
                "kind": "widen_corridor",
                "component": "obstacles",
                "focus": None,
                "corridor": {"row": row, "column": col, "axis": axis},
            },
        }
        for row, col, axis in corridor_candidates(rows)
    ]


def _space_templates(kind: str, effect: str, verb: str) -> TemplatesFn:
    def templates(rows: Sequence[str], language: str | None) -> list[dict[str, Any]]:
        return [
            {
                "label": get_message(f"binary.fallback.{kind}_walls", language),
                "strategy": {
                    "effect": effect,
                    "focus": None,
                    "operators": [f"{verb}_wall"],
                    "preserve": ["water"],
                    "editBudget": 2,
                },
                "promise": {"kind": kind, "component": "internal_walls", "focus": None},
            },
            {
                "label": get_message(f"binary.fallback.{kind}_water", language),
                "strategy": {
                    "effect": effect,
                    "focus": None,
                    "operators": [f"{verb}_water"],
                    "preserve": ["walls"],
                    "editBudget": 2,
                },
                "promise": {"kind": kind, "component": "water", "focus": None},
            },
        ]

    return templates


def _no_templates(rows: Sequence[str], language: str | None) -> list[dict[str, Any]]:
    return []


def _count_decrease(component: str) -> list[tuple[str, str, str, str]]:
    # "obstacles" means walls OR water: a single wall-count goal would mark a verified
    # water-only edit as unmet on the card, so that promise is judged by its own check alone.
    if component == "obstacles":
        return []
    return [("water" if component == "water" else "wall", "count", "decrease", "goal")]


def _narrow_corridor_precondition(
    rows: Sequence[str],
    outer_shell: set[tuple[int, int]],
    branch_index: int,
    promise: Mapping[str, Any],
    strategy: Mapping[str, Any] | None,
) -> str | None:
    corridor = promise.get("corridor")
    if not isinstance(corridor, Mapping):
        return None
    row, col, axis = int(corridor["row"]), int(corridor["column"]), str(corridor["axis"])
    width = _corridor_span(rows, row, col, axis)
    along = _corridor_span(rows, row, col, "vertical" if axis == "horizontal" else "horizontal")
    if width < 2 or along < 3 or width >= along:
        return (
            f"Branch {branch_index} narrow_corridor at ({row},{col}) axis='{axis}' needs a "
            f"corridor at least 2 cells wide on the current Stage (width={width}, orthogonal "
            f"length={along}; requires 2 <= width < length and length >= 3). Pick a wider "
            "cross-section, or switch promise.kind to 'cramped'."
        )
    return None


def _narrow_corridor_templates(rows: Sequence[str], language: str | None) -> list[dict[str, Any]]:
    return [
        {
            "label": get_message("binary.fallback.narrow_corridor", language, row=row, column=col),
            "strategy": {
                "effect": "narrow_route",
                "focus": {"row": row, "column": col, "radius": 1},
                "operators": ["add_wall", "add_water"],
                "preserve": [],
                "editBudget": 2,
            },
            "promise": {
                "kind": "narrow_corridor",
                "component": "obstacles",
                "focus": None,
                "corridor": {"row": row, "column": col, "axis": axis},
            },
        }
        for row, col, axis in narrowable_corridor_candidates(rows, limit=1)
    ]


# --- the table (declaration order = order of the promise kinds in the model prompt) ---------

STRATEGIES: tuple[StrategySpec, ...] = (
    StrategySpec(
        kind="reduce_obstacles",
        serves=("other",),
        components=("water", "internal_walls", "obstacles"),
        accepts_focus=True,
        needs_corridor=False,
        effect="open_route",
        operator_issue=_removal_issue("reduce_obstacles"),
        check=_check_reduce_obstacles,
        requirement=_count_decrease,
        search_goal=None,
        templates=_reduce_obstacles_templates,
        template_rank=0,
        label_keys=("binary.fallback.reduce_walls", "binary.fallback.reduce_water"),
        menu_slot="other",
        alt_hint="switching to 'shorter_solution' or 'reshape_water'",
        prompt_rule=(
            "reduce_obstacles (component in water/internal_walls/obstacles; requires matching "
            "remove_wall/remove_water in usable operators; optional focus containing matching "
            "editable tiles on the current Stage or null)"
        ),
        precondition=_reduce_obstacles_precondition,
    ),
    StrategySpec(
        kind="widen_corridor",
        serves=("roomier", "easier"),
        components=("water", "internal_walls", "obstacles"),
        accepts_focus=False,
        needs_corridor=True,
        effect="open_route",
        operator_issue=_removal_issue("widen_corridor"),
        check=_check_widen_corridor,
        requirement=_count_decrease,
        search_goal=None,
        templates=_widen_corridor_templates,
        template_rank=3,
        label_keys=("binary.fallback.widen_corridor",),
        menu_slot="other",
        alt_hint="switching to 'reduce_obstacles' or 'shorter_solution'",
        prompt_rule=(
            "widen_corridor (component in water/internal_walls/obstacles; requires matching "
            "remove_wall/remove_water in usable operators; REQUIRED corridor with "
            "interior walkable floor cell row 2..9, column 2..11 where axis is the narrow "
            "cross-section axis to widen, perpendicular to travel direction — use axis='vertical' "
            "to widen a horizontal corridor and axis='horizontal' to widen a vertical corridor — "
            "with span along axis strictly narrower than perpendicular length >= 3; prefer "
            "reduce_obstacles or shorter_solution when unsure)"
        ),
        precondition=_widen_corridor_precondition,
    ),
    StrategySpec(
        kind="reshape_water",
        serves=("other",),
        components=("water",),
        accepts_focus=True,
        needs_corridor=False,
        effect="reshape_water",
        operator_issue=_reshape_water_issue,
        check=_check_reshape_water,
        requirement=lambda component: [("water", "positions", "relocate", "goal")],
        search_goal=None,
        templates=_no_templates,
        template_rank=4,
        label_keys=(),
        menu_slot="other",
        alt_hint="switching to 'reduce_obstacles' or 'shorter_solution'",
        prompt_rule=(
            "reshape_water (component='water'; requires both add_water and remove_water in "
            "usable operators with editBudget>=2; optional focus containing both '@' and interior "
            "'.'/editable '#' or null)"
        ),
        precondition=_reshape_water_precondition,
    ),
    StrategySpec(
        kind="shorter_solution",
        serves=("easier",),
        needs_solver_metrics=True,
        components=("obstacles",),
        accepts_focus=False,
        needs_corridor=False,
        effect="open_route",
        operator_issue=_no_operator_issue,
        check=_check_shorter_solution,
        requirement=lambda component: [("gameplay", "solutionSteps", "decrease", "goal")],
        search_goal=None,
        templates=_shorter_solution_templates,
        template_rank=1,
        label_keys=("binary.fallback.shorter_solution",),
        menu_slot="other",
        alt_hint="switching to 'reduce_obstacles' or 'reshape_water'",
        prompt_rule="shorter_solution (component='obstacles')",
        candidate_order="near_trace",
    ),
    StrategySpec(
        kind="longer_solution",
        serves=("harder",),
        needs_solver_metrics=True,
        components=("water", "internal_walls", "obstacles"),
        accepts_focus=False,
        needs_corridor=False,
        effect="narrow_route",
        operator_issue=_addition_issue("longer_solution"),
        check=_check_longer_solution,
        requirement=lambda component: [("gameplay", "solutionSteps", "increase", "goal")],
        # Preflight searches for "more steps" so added tiles on the current route come first.
        search_goal={
            "metric": "solutionSteps",
            "direction": "increase",
            "minimumDelta": HARDER_MIN_STEP_DELTA,
        },
        templates=_longer_solution_templates,
        template_rank=2,
        label_keys=("binary.fallback.longer_walls", "binary.fallback.longer_water"),
        menu_slot="harder",
        alt_hint="switching component (internal_walls <-> water) or using a verified entry",
        candidate_order="on_trace",
        prompt_rule=(
            "longer_solution (harder: component in water/internal_walls/obstacles; requires "
            "matching add_water/add_wall in usable operators, effect='narrow_route'; focus "
            "null)"
        ),
    ),
    StrategySpec(
        kind="roomier",
        serves=("roomier",),
        components=("water", "internal_walls", "obstacles"),
        accepts_focus=False,
        needs_corridor=False,
        effect="open_route",
        operator_issue=_removal_issue("roomier"),
        check=_check_roomier,
        requirement=lambda component: [("gameplay", "openBlocks", "increase", "goal")],
        search_goal={
            "metric": "openBlocks",
            "direction": "increase",
            "minimumDelta": SPACE_MIN_DELTA,
        },
        templates=_space_templates("roomier", "open_route", "remove"),
        template_rank=5,
        label_keys=("binary.fallback.roomier_walls", "binary.fallback.roomier_water"),
        menu_slot="roomier",
        alt_hint="switching component (internal_walls <-> water) or using a verified entry",
        prompt_rule=(
            "roomier (more open space: component in water/internal_walls/obstacles; requires "
            "matching remove_wall/remove_water in usable operators; creates at least "
            f"{SPACE_MIN_DELTA} more "
            "open 2x2 floor areas; focus null)"
        ),
        candidate_order="open_block_seed",
    ),
    StrategySpec(
        kind="cramped",
        serves=("cramped",),
        components=("water", "internal_walls", "obstacles"),
        accepts_focus=False,
        needs_corridor=False,
        effect="narrow_route",
        operator_issue=_addition_issue("cramped"),
        check=_check_cramped,
        requirement=lambda component: [("gameplay", "openBlocks", "decrease", "goal")],
        search_goal={
            "metric": "openBlocks",
            "direction": "decrease",
            "minimumDelta": SPACE_MIN_DELTA,
        },
        templates=_space_templates("cramped", "narrow_route", "add"),
        template_rank=7,
        label_keys=("binary.fallback.cramped_walls", "binary.fallback.cramped_water"),
        menu_slot="cramped",
        alt_hint="switching component (internal_walls <-> water) or using a verified entry",
        prompt_rule=(
            "cramped (tighter layout: component in water/internal_walls/obstacles; requires "
            "matching add_wall/add_water in usable operators, effect='narrow_route'; removes "
            f"at least {SPACE_MIN_DELTA} open 2x2 floor areas; focus null)"
        ),
        candidate_order="open_block_interior",
    ),
    StrategySpec(
        kind="narrow_corridor",
        # Mirror of widen_corridor (roomier, easier): a narrower corridor serves harder only
        # when the direction check measures at least 2 more minimum moves.
        serves=("cramped", "harder"),
        components=("water", "internal_walls", "obstacles"),
        accepts_focus=False,
        needs_corridor=True,
        effect="narrow_route",
        operator_issue=_addition_issue("narrow_corridor"),
        check=_check_narrow_corridor,
        requirement=lambda component: [],
        search_goal=None,
        templates=_narrow_corridor_templates,
        template_rank=6,
        label_keys=("binary.fallback.narrow_corridor",),
        menu_slot="cramped",
        alt_hint="switching to 'cramped' or picking a wider corridor cross-section",
        prompt_rule=(
            "narrow_corridor (tighter: component in water/internal_walls/obstacles; requires "
            "matching add_wall/add_water in usable operators, effect='narrow_route'; REQUIRED "
            "corridor exactly like widen_corridor whose current width is at least 2; the width "
            f"shrinks by at least 1 on {CORRIDOR_MIN_SECTIONS} consecutive cross-sections "
            "through that cell, which stays walkable)"
        ),
        precondition=_narrow_corridor_precondition,
    ),
)

STRATEGY_BY_KIND: dict[str, StrategySpec] = {spec.kind: spec for spec in STRATEGIES}
STRATEGY_KINDS: frozenset[str] = frozenset(STRATEGY_BY_KIND)
# Branch promises measured by the verified minimum moves (before -> after).
METRIC_PROMISE_KINDS: frozenset[str] = frozenset(
    spec.kind for spec in STRATEGIES if spec.needs_solver_metrics
)
TACTICS = STRATEGIES
TACTIC_BY_KIND = STRATEGY_BY_KIND
# Kinds that carry a `corridor` object (all others must send corridor=null).
CORRIDOR_KINDS: tuple[str, ...] = tuple(spec.kind for spec in STRATEGIES if spec.needs_corridor)

def strategy_for(promise: Mapping[str, Any]) -> StrategySpec | None:
    return STRATEGY_BY_KIND.get(str(promise.get("kind") or ""))


def fallback_templates(rows: Sequence[str], language: str | None) -> list[dict[str, Any]]:
    """All deterministic templates in menu order (the order bounds the verified menu).

    Round-robin by tactic (2026-12-04): first one template of every tactic in `template_rank`
    order, then each tactic's second variant, and so on. Every tactic, and so every
    direction, is verified early within the menu budget, and the verified list (and an A/B
    built from it) prefers two different tactics over two variants of one.
    """
    per_kind = [
        spec.templates(rows, language)
        for spec in sorted(STRATEGIES, key=lambda item: item.template_rank)
    ]
    templates: list[dict[str, Any]] = []
    for round_index in range(max((len(items) for items in per_kind), default=0)):
        templates.extend(items[round_index] for items in per_kind if round_index < len(items))
    return templates


def promise_kinds_prompt() -> str:
    """The tagged-promise sentence of the binary prompt, one rule per kind in table order."""
    parts: list[str] = []
    last = len(STRATEGIES) - 1
    for index, spec in enumerate(STRATEGIES):
        parts.append(spec.prompt_rule)
        if index == last:
            parts.append(". ")
        else:
            parts.append(", or " if index >= 2 else ", ")
    return "".join(parts)


CANDIDATE_ORDERS: frozenset[str] = frozenset(
    {"on_trace", "off_trace", "open_block_seed", "open_block_interior", "near_trace"}
)
# Order of the direction guidance in the prompt.
_GUIDANCE_ORDER: tuple[str, ...] = ("harder", "easier", "roomier", "cramped")


def tactics_serving(direction: str) -> list[TacticSpec]:
    return [spec for spec in STRATEGIES if direction in spec.serves]


def direction_guidance_prompt() -> str:
    """The binary prompt's guidance: which tactics serve each direction (from the tables)."""
    clauses: list[str] = []
    for direction in _GUIDANCE_ORDER:
        guidance = DIRECTION_BY_ID[direction].guidance
        kinds = [spec.kind for spec in tactics_serving(direction)]
        if guidance is None or not kinds:
            continue
        phrase, verb = guidance
        listed = kinds[0] if len(kinds) == 1 else ", ".join(kinds[:-1]) + " or " + kinds[-1]
        clauses.append(f"for {phrase} {verb} {listed} branches")
    return (
        "Match the branches to the designer's wish: "
        + "; ".join(clauses)
        + ". Never remove obstacles or shorten the route for a harder request; otherwise "
        "prefer removing obstacles when compatible. "
    )


# Phase-3 draft name.
wish_guidance_prompt = direction_guidance_prompt


def candidate_order_for(promises: Sequence[Mapping[str, Any]]) -> str | None:
    """Candidate-tile order the search should use for these promises (first one declared)."""
    for promise in promises:
        spec = strategy_for(promise)
        if spec is not None and spec.candidate_order is not None:
            return spec.candidate_order
    return None


def search_goals_for(promises: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """metricGoals a branch preflight searches with for these cumulative promises."""
    goals: list[dict[str, Any]] = []
    seen: set[str] = set()
    for promise in promises:
        spec = strategy_for(promise)
        goal = spec.search_goal if spec is not None else None
        if goal is not None and goal["metric"] not in seen:
            seen.add(str(goal["metric"]))
            goals.append(dict(goal))
    return goals


def _self_check() -> None:
    problems: list[str] = []
    kinds = [spec.kind for spec in STRATEGIES]
    if len(kinds) != len(set(kinds)):
        problems.append(f"duplicate kinds {kinds}")
    ranks = [spec.template_rank for spec in STRATEGIES]
    if len(ranks) != len(set(ranks)):
        problems.append(f"duplicate template ranks {ranks}")
    for spec in STRATEGIES:
        if not spec.serves or any(item not in DIRECTION_IDS for item in spec.serves):
            problems.append(f"{spec.kind}: serves {spec.serves!r} must name known directions")
        if spec.candidate_order is not None and spec.candidate_order not in CANDIDATE_ORDERS:
            problems.append(f"{spec.kind}: unknown candidate order {spec.candidate_order!r}")
        if spec.menu_slot not in MENU_SLOT_CAPS:
            problems.append(f"{spec.kind}: unknown menu slot {spec.menu_slot!r}")
        if not spec.components:
            problems.append(f"{spec.kind}: no components")
        for name in ("check", "operator_issue", "requirement", "templates"):
            if not callable(getattr(spec, name)):
                problems.append(f"{spec.kind}: {name} is not callable")
        if not spec.prompt_rule.startswith(f"{spec.kind} ("):
            problems.append(f"{spec.kind}: prompt_rule must start with '{spec.kind} ('")
        for key in spec.label_keys:
            entry = MESSAGES.get(key) or {}
            if not entry.get("en") or not entry.get("zh-CN"):
                problems.append(f"{spec.kind}: i18n key {key!r} needs en and zh-CN text")
    for direction in DIRECTIONS:
        if not tactics_serving(direction.id):
            problems.append(f"direction {direction.id!r} has no tactic serving it")
    if problems:
        raise RuntimeError("Invalid Policy-2 strategy table: " + "; ".join(problems))


_self_check()


__all__ = [
    "CANDIDATE_ORDERS",
    "CORRIDOR_KINDS",
    "MENU_SLOT_CAPS",
    "METRIC_PROMISE_KINDS",
    "SPACE_MIN_DELTA",
    "STRATEGIES",
    "STRATEGY_BY_KIND",
    "STRATEGY_KINDS",
    "StrategySpec",
    "TACTICS",
    "TACTIC_BY_KIND",
    "TacticSpec",
    "direction_guidance_prompt",
    "candidate_order_for",
    "fallback_templates",
    "promise_kinds_prompt",
    "search_goals_for",
    "strategy_for",
    "tactics_serving",
    "wish_guidance_prompt",
]
