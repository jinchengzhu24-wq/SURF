"""Policy-2 A/B strategy table: one `StrategySpec` per promise kind.

Everything the platform knows about a binary-discovery direction lives here: which components
and operators it needs, how its promise is verified, which requirement a chosen button
compiles to, which search goal its preflight uses, its deterministic fallback templates, its
menu slot, and the wording shown to the model. Adding a direction means adding one record
here, one `*PromisePayload` class in the LLM schema layer and its i18n labels; the module
checks itself at import time and refuses to load an incomplete table.

Kind names are the public promise `kind` values stored in topics and sent to the model, so
they never change. Every string here is part of a prompt, a repair hint or an error message:
edit them only together with the prompt contract.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from server.i18n.messages import MESSAGES, get_message

from ._binary_geometry import _corridor_span, _focus_cells, corridor_candidates
from .difficulty import HARDER_MIN_STEP_DELTA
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

MENU_SLOT_CAPS: dict[str, int] = {"other": 4, "harder": 2}


@dataclass(frozen=True)
class StrategySpec:
    kind: str
    group: str  # difficulty | space | element
    direction: str  # easier | harder | neutral
    components: tuple[str, ...]
    accepts_focus: bool
    needs_corridor: bool
    effect: str
    operator_issue: OperatorIssueFn
    check: CheckFn
    # Requirement a chosen button compiles to: promise component -> (component, property,
    # relation).
    requirement: Callable[[str], tuple[str, str, str]]
    # metricGoal the branch preflight searches with (None: the promise check alone decides).
    search_goal: Mapping[str, Any] | None
    templates: TemplatesFn
    template_rank: int
    label_keys: tuple[str, ...]
    menu_slot: str
    alt_hint: str
    prompt_rule: str
    precondition: PreconditionFn | None = None

    @property
    def menu_cap(self) -> int:
        return MENU_SLOT_CAPS[self.menu_slot]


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
    return after < before, before, after


def _check_longer_solution(
    base: Sequence[str],
    candidate: Sequence[str],
    promise: Mapping[str, Any],
    baseline: Any,
    validation: Any,
) -> CheckResult:
    before, after = _solution_steps("longer_solution", baseline, validation)
    return after - before >= HARDER_MIN_STEP_DELTA, before, after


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


def _longer_solution_issue(
    component: str, usable: frozenset[str], edit_budget: int
) -> str | None:
    needed = (
        {"add_wall"}
        if component == "internal_walls"
        else {"add_water"}
        if component == "water"
        else {"add_wall", "add_water"}
    )
    if not (usable & needed):
        return (
            f"promise longer_solution/{component} requires one of {sorted(needed)} in usable "
            f"strategy.operators (got usable={sorted(usable)})."
        )
    return None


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


def _no_templates(rows: Sequence[str], language: str | None) -> list[dict[str, Any]]:
    return []


def _count_decrease(component: str) -> tuple[str, str, str]:
    return ("water" if component == "water" else "wall", "count", "decrease")


# --- the table (declaration order = order of the promise kinds in the model prompt) ---------

STRATEGIES: tuple[StrategySpec, ...] = (
    StrategySpec(
        kind="reduce_obstacles",
        group="element",
        direction="easier",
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
        group="space",
        direction="easier",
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
        group="element",
        direction="neutral",
        components=("water",),
        accepts_focus=True,
        needs_corridor=False,
        effect="reshape_water",
        operator_issue=_reshape_water_issue,
        check=_check_reshape_water,
        requirement=lambda component: ("water", "positions", "relocate"),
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
        group="difficulty",
        direction="easier",
        components=("obstacles",),
        accepts_focus=False,
        needs_corridor=False,
        effect="open_route",
        operator_issue=_no_operator_issue,
        check=_check_shorter_solution,
        requirement=lambda component: ("gameplay", "solutionSteps", "decrease"),
        search_goal=None,
        templates=_shorter_solution_templates,
        template_rank=1,
        label_keys=("binary.fallback.shorter_solution",),
        menu_slot="other",
        alt_hint="switching to 'reduce_obstacles' or 'reshape_water'",
        prompt_rule="shorter_solution (component='obstacles')",
    ),
    StrategySpec(
        kind="longer_solution",
        group="difficulty",
        direction="harder",
        components=("water", "internal_walls", "obstacles"),
        accepts_focus=False,
        needs_corridor=False,
        effect="narrow_route",
        operator_issue=_longer_solution_issue,
        check=_check_longer_solution,
        requirement=lambda component: ("gameplay", "solutionSteps", "increase"),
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
        prompt_rule=(
            "longer_solution (harder: component in water/internal_walls/obstacles; requires "
            "matching add_water/add_wall in usable operators, effect='narrow_route'; focus "
            "null)"
        ),
    ),
)

STRATEGY_BY_KIND: dict[str, StrategySpec] = {spec.kind: spec for spec in STRATEGIES}
STRATEGY_KINDS: frozenset[str] = frozenset(STRATEGY_BY_KIND)
# Branch promises measured by the verified minimum moves (before -> after).
METRIC_PROMISE_KINDS: frozenset[str] = frozenset(
    spec.kind for spec in STRATEGIES if spec.group == "difficulty"
)
# Kinds that carry a `corridor` object (all others must send corridor=null).
CORRIDOR_KINDS: tuple[str, ...] = tuple(spec.kind for spec in STRATEGIES if spec.needs_corridor)

# Why a verified branch was rejected for a difficulty goal, keyed by the goal's direction.
GOAL_MISS_REASONS: dict[str, str] = {
    "harder": (
        f"does not lengthen the solution by at least {HARDER_MIN_STEP_DELTA} moves; the "
        "designer asked for a harder/longer level, so offer directions that block the "
        "current route (longer_solution)"
    ),
    "easier": (
        "does not shorten the solution; the designer asked for an easier/shorter level, so "
        "offer directions that open the solution route"
    ),
}


def strategy_for(promise: Mapping[str, Any]) -> StrategySpec | None:
    return STRATEGY_BY_KIND.get(str(promise.get("kind") or ""))


def fallback_templates(rows: Sequence[str], language: str | None) -> list[dict[str, Any]]:
    """All deterministic templates in menu order (the order bounds the verified menu)."""
    templates: list[dict[str, Any]] = []
    for spec in sorted(STRATEGIES, key=lambda item: item.template_rank):
        templates.extend(spec.templates(rows, language))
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
        if spec.group not in {"difficulty", "space", "element"}:
            problems.append(f"{spec.kind}: unknown group {spec.group!r}")
        if spec.direction not in {"easier", "harder", "neutral"}:
            problems.append(f"{spec.kind}: unknown direction {spec.direction!r}")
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
    if problems:
        raise RuntimeError("Invalid Policy-2 strategy table: " + "; ".join(problems))


_self_check()


__all__ = [
    "CORRIDOR_KINDS",
    "GOAL_MISS_REASONS",
    "MENU_SLOT_CAPS",
    "METRIC_PROMISE_KINDS",
    "STRATEGIES",
    "STRATEGY_BY_KIND",
    "STRATEGY_KINDS",
    "StrategySpec",
    "fallback_templates",
    "promise_kinds_prompt",
    "search_goals_for",
    "strategy_for",
]
