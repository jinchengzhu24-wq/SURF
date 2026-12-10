"""Refined Pydantic v2 contracts for Policy-2 binary discovery, proposals, and requirements."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from typing import Annotated, Any, Literal, get_args

from pydantic import (
    AliasChoices,
    Field,
    PrivateAttr,
    ValidationError,
    ValidatorFunctionWrapHandler,
    field_validator,
    model_validator,
)

from server.domain.proposals.models import (
    EFFECT_OPERATORS,
    OPERATOR_COMPONENT,
    PROPERTY_RELATIONS,
)
from server.domain.proposals.strategies import STRATEGY_BY_KIND, STRATEGY_KINDS

from ._schemas_tasks import (
    EditableOpName,
    EditableTileChar,
    EffectKind,
    PreserveKey,
    ProtectedEntityKey,
    StrictSchema,
)

EntityId = Literal["P", "B1", "B2", "T1", "T2"]
BinaryPreserveKey = Literal["water", "walls"]
_PLATFORM_FIXED_PRESERVE: frozenset[str] = frozenset(
    {"outer_shell", "player", "boxes", "targets", "unrelated_areas"}
)
_GENERIC_ENTITY_LABELS: frozenset[str] = frozenset(
    {
        "PLAYER",
        "BOX",
        "BOXES",
        "TARGET",
        "TARGETS",
        "WALL",
        "WALLS",
        "WATER",
        "OUTER_SHELL",
        "GAMEPLAY",
    }
)

_OP_TO_TRANSITION: dict[str, tuple[str, str]] = {
    "add_wall": (".", "#"),
    "remove_wall": ("#", "."),
    "add_water": (".", "@"),
    "remove_water": ("@", "."),
}
_TRANSITION_TO_OP: dict[tuple[str, str], str] = {
    transition: op for op, transition in _OP_TO_TRANSITION.items()
}
_REQUIRED_TRANSITION_OPS: dict[tuple[str, str], tuple[str, ...]] = {
    (".", "#"): ("add_wall",),
    ("#", "."): ("remove_wall",),
    (".", "@"): ("add_water",),
    ("@", "."): ("remove_water",),
    ("@", "#"): ("remove_water", "add_wall"),
    ("#", "@"): ("remove_wall", "add_water"),
}


class FocusAreaPayload(StrictSchema):
    row: int = Field(ge=1, le=10)
    column: int = Field(ge=1, le=12)
    radius: int = Field(ge=1, le=3)


class MetricGoalPayload(StrictSchema):
    metric: Literal[
        "solutionSteps",
        "solutionPushes",
        "minimumPushes",
        "searchedStates",
        "openBlocks",
        "corridorCells",
    ]
    direction: Literal["increase", "decrease", "preserve"]
    minimum_delta: int = Field(default=1, alias="minimumDelta", ge=1, le=1000)


class RequiredTransitionPayload(StrictSchema):
    row: int = Field(ge=2, le=9)
    column: int = Field(ge=2, le=11)
    before: EditableTileChar = Field(alias="from")
    after: EditableTileChar = Field(alias="to")

    @model_validator(mode="after")
    def _validate_transition(self) -> RequiredTransitionPayload:
        if self.before == self.after:
            raise ValueError(
                f"requiredTransition at ({self.row}, {self.column}) has identical 'from' and 'to' "
                f"tile {self.before!r}; 'from' and 'to' must differ."
            )
        return self


class RevisionStrategyPayload(StrictSchema):
    effect: EffectKind
    focus: FocusAreaPayload | None = None
    operators: list[EditableOpName] = Field(min_length=1, max_length=4)
    preserve: list[PreserveKey] = Field(default_factory=list, max_length=7)
    edit_budget: int = Field(alias="editBudget", ge=1, le=12)
    metric_goals: list[MetricGoalPayload] = Field(
        default_factory=list, alias="metricGoals", max_length=3
    )
    required_transitions: list[RequiredTransitionPayload] = Field(
        default_factory=list, alias="requiredTransitions", max_length=12
    )
    anchor_entities: list[EntityId] = Field(
        default_factory=list, alias="anchorEntities", max_length=5
    )
    play_objective: str | None = Field(default=None, alias="playObjective", max_length=120)
    display_reason: str | None = Field(default=None, alias="displayReason", max_length=600)

    @field_validator("operators", "preserve", "anchor_entities", mode="before")
    @classmethod
    def _dedupe_sets(cls, value: Any) -> Any:
        return _dedupe_list(value)

    @field_validator("play_objective", mode="before")
    @classmethod
    def _single_line_objective(cls, value: Any) -> Any:
        return " ".join(value.split()) if isinstance(value, str) else value

    @model_validator(mode="after")
    def _validate_strategy(self) -> RevisionStrategyPayload:
        self.metric_goals = _drop_identical_repeats(
            self.metric_goals, lambda goal: goal.metric, "metricGoals"
        )
        self.required_transitions = _drop_identical_repeats(
            self.required_transitions, lambda tr: (tr.row, tr.column), "requiredTransitions"
        )

        usable_operators = [
            op for op in self.operators if OPERATOR_COMPONENT.get(op) not in self.preserve
        ]
        if not usable_operators:
            raise ValueError(
                f"strategy preserves every component it asks to edit "
                f"(operators={self.operators}, preserve={self.preserve}); "
                "remove 'walls' or 'water' from preserve or change operators."
            )
        allowed_for_effect = EFFECT_OPERATORS[self.effect]
        if not (set(usable_operators) & allowed_for_effect):
            raise ValueError(
                f"usable operators {usable_operators} cannot realize effect {self.effect!r}; "
                f"include at least one of {sorted(allowed_for_effect)}."
            )

        if len(self.required_transitions) > self.edit_budget:
            raise ValueError(
                f"requiredTransitions has {len(self.required_transitions)} items, exceeding "
                f"editBudget={self.edit_budget}."
            )
        usable_set = set(usable_operators)
        for tr in self.required_transitions:
            coord = (tr.row, tr.column)
            needed_ops = _REQUIRED_TRANSITION_OPS.get((tr.before, tr.after))
            if needed_ops is None or not set(needed_ops).issubset(usable_set):
                raise ValueError(
                    f"requiredTransition at {coord} ({tr.before!r}->{tr.after!r}) requires "
                    f"operators {list(needed_ops or ())}, which are not covered by usable "
                    f"operators {usable_operators}."
                )
            if self.focus is not None:
                if (
                    max(abs(self.focus.row - tr.row), abs(self.focus.column - tr.column))
                    > self.focus.radius
                ):
                    raise ValueError(
                        f"requiredTransition at {coord} is outside focus "
                        f"(row={self.focus.row}, column={self.focus.column}, "
                        f"radius={self.focus.radius})."
                    )

        if self.play_objective is not None:
            self.play_objective = self.play_objective.strip() or None
        return self


# "减少到 3 格" / "down to 3" name the total after the change; "加两格" names the change.
_TARGET_AMOUNT_RE = re.compile(
    r"(?:到|至|变成|剩下?|总共|一共|只留|只保留)\s*[0-9一二两三四五六七八九十]"
    r"|\b(?:down|up)\s+to\s+\d|\b(?:leave|keep)\s+only\s+\d|\d+\s+\w+\s+in\s+total\b",
    re.IGNORECASE,
)


def _infer_unit(relation: str, evidence_span: str) -> str | None:
    """Unit for a stated number written with unit='none': 'absolute' for keep/equal and for
    a total ("减少到 3 格"), 'delta' for a change ("加两格墙"); None when the relation has no
    obvious reading."""
    if relation in {"preserve", "equal"}:
        return "absolute"
    if relation in {"increase", "decrease"}:
        return "absolute" if _TARGET_AMOUNT_RE.search(evidence_span) else "delta"
    return None


def _dedupe_list(value: Any) -> Any:
    """Set-like lists (operators, preserve, entity ids): a repeated value adds nothing."""
    if not isinstance(value, list):
        return value
    try:
        return list(dict.fromkeys(value))
    except TypeError:
        return value


def _drop_identical_repeats(items: list[Any], key: Callable[[Any], Any], label: str) -> list[Any]:
    """Keep the first of exact repeats (same key, same content); a key repeated with
    different content is a real conflict and still fails."""
    kept: dict[Any, Any] = {}
    for item in items:
        k = key(item)
        if k not in kept:
            kept[k] = item
        elif kept[k] != item:
            raise ValueError(
                f"{label} repeats {k} with different content; each may appear once."
            )
    return list(kept.values())


def _filter_valid_backup_items(value: Any, item_cls: type[StrictSchema]) -> Any:
    """Drop invalid backup items only when 2..3 items are supplied and >=1 is valid."""
    if not isinstance(value, list) or not (2 <= len(value) <= 3):
        return value
    valid_items: list[Any] = []
    for item in value:
        try:
            item_cls.model_validate(item)
        except ValidationError:
            continue
        valid_items.append(item)
    return valid_items if valid_items else value


class RevisionPlanPayload(StrictSchema):
    strategies: list[RevisionStrategyPayload] = Field(min_length=1, max_length=3)

    @field_validator("strategies", mode="before")
    @classmethod
    def _filter_strategies(cls, value: Any) -> Any:
        return _filter_valid_backup_items(value, RevisionStrategyPayload)


class RequirementItemPayload(StrictSchema):
    component: Literal["water", "wall", "player", "box", "target", "gameplay"]
    property: Literal[
        "count",
        "positions",
        "distribution",
        "distance",
        "change_scope",
        "solutionSteps",
        "minimumPushes",
        "solutionPushes",
        "boxAlternations",
        "longestPushRun",
        "openBlocks",
        "corridorCells",
        "timing",
        "dependency",
        "experience",
        "appearance",
    ]
    relation: Literal[
        "increase",
        "decrease",
        "equal",
        "preserve",
        "relocate",
        "nearer",
        "farther",
        "early",
        "later",
        "seek",
        "avoid",
    ]
    strength: Literal["invariant", "goal", "preference"]
    entities: list[EntityId] = Field(default_factory=list, max_length=5)
    value: int | None = Field(default=None, ge=0)
    unit: Literal["absolute", "delta", "none"]
    priority_evidence_span: str = Field(default="", alias="priorityEvidenceSpan", max_length=400)
    focused: bool = False
    source_turn_id: str = Field(alias="sourceTurnId", min_length=1, max_length=128)
    evidence_span: str = Field(alias="evidenceSpan", min_length=1, max_length=400)
    statement: str = Field(min_length=1, max_length=400)
    scope: Literal["all", "original_cells"] = "all"

    @field_validator("entities", mode="before")
    @classmethod
    def _normalize_entities(cls, value: Any) -> Any:
        if value is None:
            return []
        if not isinstance(value, list):
            return value
        normalized: list[Any] = []
        seen: set[str] = set()
        for item in value:
            if isinstance(item, str):
                upper = item.strip().upper()
                if not upper or upper in _GENERIC_ENTITY_LABELS or upper in seen:
                    continue
                seen.add(upper)
                normalized.append(upper)
            else:
                normalized.append(item)
        return normalized

    @model_validator(mode="after")
    def _validate_requirement_item(self) -> RequirementItemPayload:
        if not self.source_turn_id.strip():
            raise ValueError("sourceTurnId must be a non-blank string.")
        if not self.evidence_span.strip():
            raise ValueError("evidenceSpan must be a non-blank string.")
        if not self.statement.strip():
            raise ValueError("statement must be a non-blank string.")
        if len(set(self.entities)) != len(self.entities):
            raise ValueError(f"entities must not contain duplicates; got {self.entities}.")
        if self.value is not None and self.unit == "none":
            inferred = _infer_unit(self.relation, self.evidence_span)
            if inferred is not None:
                self.unit = inferred
        if (
            self.value == 0 and self.unit == "delta" and self.relation in {"increase", "decrease"}
        ) or (self.property == "appearance" and self.value is not None):
            # "change by 0" and an amount on a look-and-feel wish carry no measurable amount:
            # keep the wish qualitative, like an unstated number.
            self.value = None
        if self.value is None:
            # "减少一些水" has no amount, so a unit carries nothing to measure; models write
            # 'delta' for such relative wishes, and rejecting it failed the whole turn.
            self.unit = "none"
        if (
            self.value is None
            and self.relation in {"seek", "avoid"}
            and self.property not in {"appearance", "experience", "timing", "dependency"}
        ):
            self.component = "gameplay"
            self.property = "experience"
            self.unit = "none"
            self.scope = "all"
            if self.strength == "invariant":
                self.strength = "goal"
        if self.scope == "original_cells" and (
            self.property != "count"
            or self.component not in {"water", "wall"}
            or self.relation == "increase"
        ):
            # Original cells can only be kept or lost, so an increase counts all cells.
            self.scope = "all"
        if self.component == "gameplay" and self.property in {
            "count",
            "positions",
            "distribution",
            "distance",
        }:
            raise ValueError(
                f"component='gameplay' cannot use map property {self.property!r}; "
                "select a map component ('water', 'wall', 'player', 'box', 'target')."
            )
        if (
            self.strength == "invariant"
            and self.relation not in {"preserve", "equal"}
            and self.component in {"water", "wall", "gameplay"}
        ):
            # An invariant can only keep something as it is; a directional wish on an
            # editable component labelled invariant is a goal. Directional "invariants" on
            # player, boxes or targets still fail: they may be protected-edit requests.
            self.strength = "goal"
        if self.strength == "invariant" and not (
            (
                self.property in {"count", "positions", "distribution"}
                and self.relation in {"preserve", "equal"}
            )
            or (self.property == "change_scope" and self.value is not None)
        ):
            raise ValueError(
                f"strength='invariant' is invalid for property={self.property!r}, "
                f"relation={self.relation!r}; use strength='goal' for directional wishes."
            )
        if self.property in PROPERTY_RELATIONS and (
            self.relation not in PROPERTY_RELATIONS[self.property]
        ):
            raise ValueError(
                f"property={self.property!r} does not allow relation={self.relation!r}; "
                f"allowed relations: {sorted(PROPERTY_RELATIONS[self.property])}."
            )
        if self.property == "positions" and self.relation not in {"preserve", "equal", "relocate"}:
            raise ValueError(
                f"property='positions' requires relation in ['equal', 'preserve', 'relocate']; "
                f"got {self.relation!r}."
            )
        if self.property == "appearance" and (
            self.relation not in {"seek", "avoid"}
            or self.value is not None
            or self.unit != "none"
        ):
            raise ValueError(
                "property='appearance' requires relation in ['avoid', 'seek'] with "
                "value=null and unit='none'."
            )
        if self.value is not None and self.unit == "none":
            raise ValueError(
                f"unit cannot be 'none' when value={self.value} is set; use 'absolute' or 'delta'."
            )
        if (
            self.unit == "delta"
            and self.relation in {"increase", "decrease"}
            and self.value == 0
        ):
            raise ValueError(
                f"delta {self.relation!r} requirement must have value >= 1, got 0."
            )
        return self


class AutomaticBindingPayload(StrictSchema):
    entity: EntityId
    reason: str = Field(min_length=1, max_length=300)

    @field_validator("entity", mode="before")
    @classmethod
    def _normalize_entity(cls, value: Any) -> Any:
        if isinstance(value, str):
            return value.strip().upper()
        return value

    @model_validator(mode="after")
    def _validate_reason(self) -> AutomaticBindingPayload:
        if not self.reason.strip():
            raise ValueError("automaticBinding.reason must be a non-blank string.")
        return self


class ExactTransitionPayload(StrictSchema):
    row: int = Field(ge=2, le=9)
    column: int = Field(ge=2, le=11)
    before: EditableTileChar = Field(alias="from")
    after: EditableTileChar = Field(alias="to")
    source_turn_id: str = Field(alias="sourceTurnId", min_length=1, max_length=128)
    evidence_span: str = Field(alias="evidenceSpan", min_length=1, max_length=400)

    @model_validator(mode="after")
    def _validate_exact_transition(self) -> ExactTransitionPayload:
        if self.before == self.after:
            raise ValueError(
                f"exactTransition at ({self.row}, {self.column}) has identical 'from' and 'to' "
                f"tile {self.before!r}; 'from' and 'to' must differ."
            )
        if not self.source_turn_id.strip():
            raise ValueError("exactTransition.sourceTurnId must be a non-blank string.")
        if not self.evidence_span.strip():
            raise ValueError("exactTransition.evidenceSpan must be a non-blank string.")
        return self


class RequirementRecordPayload(StrictSchema):
    # The model only classifies the wish's direction; the platform derives the matching goal
    # (`server.domain.proposals.difficulty.apply_direction`) and strips this key before
    # validation. `difficultyDirection` is the phase-1 name and is still accepted.
    direction: Literal["easier", "harder", "roomier", "cramped", "none"] = Field(
        default="none",
        validation_alias=AliasChoices("direction", "difficultyDirection"),
        serialization_alias="direction",
    )
    requirements: list[RequirementItemPayload] = Field(default_factory=list, max_length=48)
    automatic_bindings: list[AutomaticBindingPayload] = Field(
        default_factory=list, alias="automaticBindings", max_length=8
    )
    exact_transitions: list[ExactTransitionPayload] = Field(
        default_factory=list, alias="exactTransitions", max_length=12
    )

    @field_validator("automatic_bindings", mode="before")
    @classmethod
    def _normalize_automatic_bindings(cls, value: Any) -> Any:
        if value is None:
            return []
        if not isinstance(value, list):
            return value
        cleaned: list[Any] = []
        for item in value:
            if isinstance(item, Mapping):
                raw_entity = item.get("entity")
                if isinstance(raw_entity, str):
                    upper = raw_entity.strip().upper()
                    if upper in _GENERIC_ENTITY_LABELS:
                        continue
                    item = {**dict(item), "entity": upper}
            cleaned.append(item)
        return cleaned

    @model_validator(mode="after")
    def _validate_record(self) -> RequirementRecordPayload:
        self.exact_transitions = _drop_identical_repeats(
            self.exact_transitions, lambda tr: (tr.row, tr.column), "exactTransitions"
        )
        if self.automatic_bindings and not any(not req.entities for req in self.requirements):
            self.automatic_bindings = []
        return self


class MapOperationItemPayload(StrictSchema):
    """Single AI-editable map operation (strictly interior wall/water edits ONLY)."""

    row: int = Field(ge=2, le=9)
    column: int = Field(ge=2, le=11)
    op: EditableOpName
    before: EditableTileChar = Field(alias="from")
    after: EditableTileChar = Field(alias="to")

    @model_validator(mode="after")
    def _validate_op_transition(self) -> MapOperationItemPayload:
        # from/to say what changes; an op name that disagrees is a label slip, and `from`
        # is still checked against the saved Stage when the operations are applied.
        op = _TRANSITION_TO_OP.get((self.before, self.after))
        if op is None:
            raise ValueError(
                f"from={self.before!r} -> to={self.after!r} at ({self.row}, {self.column}) is "
                f"not an editable operation; allowed: {sorted(_TRANSITION_TO_OP)}."
            )
        self.op = op
        return self


class MapOperationCandidatePayload(StrictSchema):
    strategy_index: int = Field(default=1, alias="strategyIndex", ge=1, le=3)
    rationale: str = Field(default="", max_length=400)
    operations: list[MapOperationItemPayload] = Field(min_length=1, max_length=12)

    @model_validator(mode="after")
    def _validate_unique_coords(self) -> MapOperationCandidatePayload:
        self.operations = _drop_identical_repeats(
            self.operations, lambda op: (op.row, op.column), "candidate"
        )
        return self


class MapOperationsPayload(StrictSchema):
    candidates: list[MapOperationCandidatePayload] = Field(min_length=1, max_length=3)

    @field_validator("candidates", mode="before")
    @classmethod
    def _filter_candidates(cls, value: Any) -> Any:
        return _filter_valid_backup_items(value, MapOperationCandidatePayload)


class BinaryStrategyPayload(StrictSchema):
    """Lean Policy-2 binary discovery strategy (no metricGoals or unused fields)."""

    effect: EffectKind
    focus: FocusAreaPayload | None = None
    operators: list[EditableOpName] = Field(min_length=1, max_length=4)
    preserve: list[BinaryPreserveKey] = Field(default_factory=list, max_length=2)
    edit_budget: int = Field(alias="editBudget", ge=1, le=12)

    @field_validator("preserve", mode="before")
    @classmethod
    def _strip_platform_fixed_preserve(cls, value: Any) -> Any:
        if isinstance(value, list):
            return _dedupe_list(
                [
                    item
                    for item in value
                    if not (isinstance(item, str) and item in _PLATFORM_FIXED_PRESERVE)
                ]
            )
        return value

    @field_validator("operators", mode="before")
    @classmethod
    def _dedupe_operators(cls, value: Any) -> Any:
        return _dedupe_list(value)

    @model_validator(mode="after")
    def _validate_binary_strategy(self) -> BinaryStrategyPayload:
        usable = [op for op in self.operators if OPERATOR_COMPONENT.get(op) not in self.preserve]
        if not usable:
            raise ValueError(
                f"strategy preserves every component it asks to edit "
                f"(operators={self.operators}, preserve={self.preserve}); "
                "remove 'walls' or 'water' from preserve or change operators."
            )
        allowed_for_effect = EFFECT_OPERATORS[self.effect]
        if not (set(usable) & allowed_for_effect):
            raise ValueError(
                f"usable operators {usable} cannot realize effect {self.effect!r}; "
                f"include at least one of {sorted(allowed_for_effect)}."
            )
        return self


class BinaryCorridorPayload(StrictSchema):
    row: int = Field(ge=2, le=9)
    column: int = Field(ge=2, le=11)
    axis: Literal["horizontal", "vertical"]


class ReduceObstaclesPromisePayload(StrictSchema):
    kind: Literal["reduce_obstacles"]
    component: Literal["water", "internal_walls", "obstacles"]
    focus: FocusAreaPayload | None = None


class WidenCorridorPromisePayload(StrictSchema):
    kind: Literal["widen_corridor"]
    component: Literal["water", "internal_walls", "obstacles"]
    corridor: BinaryCorridorPayload


class ReshapeWaterPromisePayload(StrictSchema):
    kind: Literal["reshape_water"]
    component: Literal["water"]
    focus: FocusAreaPayload | None = None


class ShorterSolutionPromisePayload(StrictSchema):
    kind: Literal["shorter_solution"]
    component: Literal["obstacles"]
    # Only null is accepted: the other promise kinds carry an optional focus and models tend to
    # emit focus=null uniformly; downstream normalization fills focus=None for every kind anyway.
    focus: None = None


class LongerSolutionPromisePayload(StrictSchema):
    """Harder: added walls/water that make the verified minimum solution longer."""

    kind: Literal["longer_solution"]
    component: Literal["water", "internal_walls", "obstacles"]
    focus: None = None


class RoomierPromisePayload(StrictSchema):
    """More open space: removed walls/water create at least 2 more open 2x2 floor areas."""

    kind: Literal["roomier"]
    component: Literal["water", "internal_walls", "obstacles"]
    focus: None = None


class NarrowCorridorPromisePayload(StrictSchema):
    """Tighter: a corridor cross-section (same geometry as widen_corridor) loses >= 1 cell."""

    kind: Literal["narrow_corridor"]
    component: Literal["water", "internal_walls", "obstacles"]
    corridor: BinaryCorridorPayload


class CrampedPromisePayload(StrictSchema):
    """Tighter: added walls/water remove at least 2 open 2x2 floor areas."""

    kind: Literal["cramped"]
    component: Literal["water", "internal_walls", "obstacles"]
    focus: None = None


# Discriminated by `kind` so a malformed promise reports only the errors of its own kind
# instead of one error per union member (L8).
BinaryPromisePayload = Annotated[
    ReduceObstaclesPromisePayload
    | WidenCorridorPromisePayload
    | ReshapeWaterPromisePayload
    | ShorterSolutionPromisePayload
    | LongerSolutionPromisePayload
    | RoomierPromisePayload
    | CrampedPromisePayload
    | NarrowCorridorPromisePayload,
    Field(discriminator="kind"),
]


def _promise_payload_by_kind() -> dict[str, type[StrictSchema]]:
    """kind -> payload class, read from the discriminated union and checked against the table.

    The domain strategy table owns the kinds; this layer owns their response schemas. A kind
    without a payload class (or a payload without a table entry) fails at import time.
    """
    union = get_args(get_args(BinaryPromisePayload)[0])
    mapping: dict[str, type[StrictSchema]] = {}
    for payload_cls in union:
        (kind,) = get_args(payload_cls.model_fields["kind"].annotation)
        mapping[kind] = payload_cls
    if set(mapping) != set(STRATEGY_KINDS) or len(mapping) != len(union):
        raise RuntimeError(
            "BinaryPromisePayload kinds "
            f"{sorted(mapping)} do not match the strategy table {sorted(STRATEGY_KINDS)}."
        )
    return mapping


PROMISE_PAYLOAD_BY_KIND: dict[str, type[StrictSchema]] = _promise_payload_by_kind()


class BinaryBranchPayload(StrictSchema):
    label: str = Field(min_length=1, max_length=240)
    strategy: BinaryStrategyPayload
    promise: BinaryPromisePayload

    @model_validator(mode="after")
    def _validate_branch(self) -> BinaryBranchPayload:
        if not self.label.strip():
            raise ValueError("branch.label must be a non-blank string.")
        usable = {
            op
            for op in self.strategy.operators
            if OPERATOR_COMPONENT.get(op) not in self.strategy.preserve
        }
        issue = STRATEGY_BY_KIND[self.promise.kind].operator_issue(
            self.promise.component, frozenset(usable), self.strategy.edit_budget
        )
        if issue is not None:
            raise ValueError(issue)
        return self


def _validation_error_summary(exc: ValidationError) -> str:
    """Field paths and messages only (never input values), for repair hints and logs."""
    return "; ".join(
        f"{'.'.join(str(part) for part in err['loc']) or 'branch'}: {err['msg']}"
        for err in exc.errors(include_url=False, include_input=False)
    )


def _screen_ask_branches(
    data: Any,
) -> tuple[Any, tuple[tuple[int, str], ...], tuple[int, ...]]:
    """Split schema-invalid branches out of an `ask` step.

    Returns the data with only schema-valid branches, the rejected branches as
    ``(1-based position, error summary)``, and the original positions of the kept branches.
    The pipeline reports every rejection back to the model and can fill the slot from the
    verified template menu; nothing is dropped silently.
    """
    if (
        not isinstance(data, Mapping)
        or data.get("action") != "ask"
        or not isinstance(data.get("branches"), list)
    ):
        return data, (), ()
    kept: list[Any] = []
    positions: list[int] = []
    rejected: list[tuple[int, str]] = []
    for position, item in enumerate(data["branches"], start=1):
        try:
            BinaryBranchPayload.model_validate(item)
        except ValidationError as exc:
            rejected.append((position, _validation_error_summary(exc)))
            continue
        kept.append(item)
        positions.append(position)
    return {**data, "branches": kept}, tuple(rejected), tuple(positions)


class _AskBranchScreening(StrictSchema):
    """Mixin for binary discovery steps that may ask: per-branch schema screening."""

    _rejected_branches: tuple[tuple[int, str], ...] = PrivateAttr(default=())
    _branch_positions: tuple[int, ...] = PrivateAttr(default=())

    @model_validator(mode="wrap")
    @classmethod
    def _screen_branches(cls, data: Any, handler: ValidatorFunctionWrapHandler) -> Any:
        screened, rejected, positions = _screen_ask_branches(data)
        model = handler(screened)
        model._rejected_branches = rejected
        model._branch_positions = positions or tuple(range(1, len(model.branches) + 1))
        return model

    @property
    def rejected_branches(self) -> tuple[tuple[int, str], ...]:
        return self._rejected_branches

    @property
    def branch_positions(self) -> tuple[int, ...]:
        return self._branch_positions


def _validate_binary_discovery_step(
    model: Any,
    *,
    is_initial: bool,
    can_ask: bool,
) -> None:
    action: str = model.action
    question: str = getattr(model, "question", "") if can_ask else ""
    note: str = model.note
    protected_entities: list[str] = model.protected_entities
    initial_requirements: RequirementRecordPayload | None = (
        getattr(model, "initial_requirements", None) if is_initial else None
    )

    # Fields the chosen action does not use are cleared, not rejected: the action decides
    # what happens. protectedEntities is the exception, because a non-empty list outside
    # 'protected_refusal' may mean the request touches a fixed object.
    if action != "ask" and can_ask:
        model.question = ""
        model.branches = []
    if action != "plan":
        model.plan_strategies = []
    protected_entities = list(dict.fromkeys(protected_entities))
    model.protected_entities = protected_entities

    if action == "ask":
        if protected_entities:
            raise ValueError("action='ask' forbids non-empty protectedEntities (must be []).")
        if not question.strip():
            raise ValueError("action='ask' requires a non-blank 'question'.")
        # Branch count and distinctness are judged per branch by the binary discovery pipeline
        # after initialRequirements are verified, so one bad branch can be repaired or replaced
        # by a verified template instead of discarding the whole step (L9).
        if is_initial and initial_requirements is None:
            raise ValueError(
                "action='ask' on the initial turn requires non-null 'initialRequirements'."
            )
        return

    if action == "plan":
        if protected_entities:
            raise ValueError("action='plan' forbids non-empty protectedEntities (must be []).")
        if is_initial and initial_requirements is None:
            raise ValueError(
                "action='plan' on the initial turn requires non-null 'initialRequirements'."
            )
        model.note = ""
        return

    if action == "protected_refusal":
        if is_initial:
            model.initial_requirements = None
        if not protected_entities:
            raise ValueError(
                "action='protected_refusal' requires 1 to 4 unique items in 'protectedEntities'."
            )
        model.note = ""
        return

    # action == "blocked"
    if protected_entities:
        raise ValueError("action='blocked' forbids non-empty protectedEntities (must be []).")
    if is_initial:
        model.initial_requirements = None
    if not note.strip():
        raise ValueError(
            "action='blocked' requires a non-blank 'note' explaining why no editable path exists."
        )


class BinaryDiscoveryInitialPayload(_AskBranchScreening):
    """Policy-2 binary discovery output on initial turn when asking is still allowed."""

    action: Literal["ask", "plan", "protected_refusal", "blocked"]
    question: str = Field(default="", max_length=600)
    note: str = Field(default="", max_length=600)
    branches: list[BinaryBranchPayload] = Field(default_factory=list, max_length=2)
    plan_strategies: list[BinaryStrategyPayload] = Field(
        default_factory=list, alias="planStrategies", max_length=3
    )
    protected_entities: list[ProtectedEntityKey] = Field(
        default_factory=list, alias="protectedEntities", max_length=4
    )
    initial_requirements: RequirementRecordPayload | None = Field(
        default=None, alias="initialRequirements"
    )

    @field_validator("plan_strategies", mode="before")
    @classmethod
    def _filter_plan_strategies(cls, value: Any) -> Any:
        return _filter_valid_backup_items(value, BinaryStrategyPayload)

    @model_validator(mode="after")
    def _validate_step(self) -> BinaryDiscoveryInitialPayload:
        _validate_binary_discovery_step(self, is_initial=True, can_ask=True)
        return self


class BinaryDiscoveryFollowupPayload(_AskBranchScreening):
    """Policy-2 binary discovery output on follow-up turns (initialRequirements omitted)."""

    action: Literal["ask", "plan", "protected_refusal", "blocked"]
    question: str = Field(default="", max_length=600)
    note: str = Field(default="", max_length=600)
    branches: list[BinaryBranchPayload] = Field(default_factory=list, max_length=2)
    plan_strategies: list[BinaryStrategyPayload] = Field(
        default_factory=list, alias="planStrategies", max_length=3
    )
    protected_entities: list[ProtectedEntityKey] = Field(
        default_factory=list, alias="protectedEntities", max_length=4
    )

    @field_validator("plan_strategies", mode="before")
    @classmethod
    def _filter_plan_strategies(cls, value: Any) -> Any:
        return _filter_valid_backup_items(value, BinaryStrategyPayload)

    @model_validator(mode="after")
    def _validate_step(self) -> BinaryDiscoveryFollowupPayload:
        _validate_binary_discovery_step(self, is_initial=False, can_ask=True)
        return self


class BinaryDiscoveryInitialFinalPayload(StrictSchema):
    """Policy-2 binary discovery output on initial turn when question limit is reached."""

    action: Literal["plan", "protected_refusal", "blocked"]
    note: str = Field(default="", max_length=600)
    plan_strategies: list[BinaryStrategyPayload] = Field(
        default_factory=list, alias="planStrategies", max_length=3
    )
    protected_entities: list[ProtectedEntityKey] = Field(
        default_factory=list, alias="protectedEntities", max_length=4
    )
    initial_requirements: RequirementRecordPayload | None = Field(
        default=None, alias="initialRequirements"
    )

    @field_validator("plan_strategies", mode="before")
    @classmethod
    def _filter_plan_strategies(cls, value: Any) -> Any:
        return _filter_valid_backup_items(value, BinaryStrategyPayload)

    @model_validator(mode="after")
    def _validate_step(self) -> BinaryDiscoveryInitialFinalPayload:
        _validate_binary_discovery_step(self, is_initial=True, can_ask=False)
        return self


class BinaryDiscoveryFollowupFinalPayload(StrictSchema):
    """Policy-2 binary discovery output on final follow-up turn (ask/initialReqs omitted)."""

    action: Literal["plan", "protected_refusal", "blocked"]
    note: str = Field(default="", max_length=600)
    plan_strategies: list[BinaryStrategyPayload] = Field(
        default_factory=list, alias="planStrategies", max_length=3
    )
    protected_entities: list[ProtectedEntityKey] = Field(
        default_factory=list, alias="protectedEntities", max_length=4
    )

    @field_validator("plan_strategies", mode="before")
    @classmethod
    def _filter_plan_strategies(cls, value: Any) -> Any:
        return _filter_valid_backup_items(value, BinaryStrategyPayload)

    @model_validator(mode="after")
    def _validate_step(self) -> BinaryDiscoveryFollowupFinalPayload:
        _validate_binary_discovery_step(self, is_initial=False, can_ask=False)
        return self


BinaryDiscoveryPayload = BinaryDiscoveryInitialPayload


def select_binary_discovery_schema(
    *,
    needs_initial_requirements: bool,
    can_ask: bool,
) -> type[StrictSchema]:
    """Select the tightest context-scoped BinaryDiscovery schema for the current turn."""
    if needs_initial_requirements and can_ask:
        return BinaryDiscoveryInitialPayload
    if not needs_initial_requirements and can_ask:
        return BinaryDiscoveryFollowupPayload
    if needs_initial_requirements and not can_ask:
        return BinaryDiscoveryInitialFinalPayload
    return BinaryDiscoveryFollowupFinalPayload


class ProposalFailureAnalysisPayload(StrictSchema):
    body: str = Field(min_length=1, max_length=2000)

    @model_validator(mode="after")
    def _validate_body(self) -> ProposalFailureAnalysisPayload:
        stripped = self.body.strip()
        if not stripped:
            raise ValueError("body must be a non-blank string.")
        self.body = stripped
        return self


__all__ = [
    "AutomaticBindingPayload",
    "BinaryBranchPayload",
    "BinaryCorridorPayload",
    "BinaryDiscoveryFollowupFinalPayload",
    "BinaryDiscoveryFollowupPayload",
    "BinaryDiscoveryInitialFinalPayload",
    "BinaryDiscoveryInitialPayload",
    "BinaryDiscoveryPayload",
    "BinaryPreserveKey",
    "BinaryPromisePayload",
    "BinaryStrategyPayload",
    "EntityId",
    "ExactTransitionPayload",
    "FocusAreaPayload",
    "MapOperationCandidatePayload",
    "MapOperationItemPayload",
    "MapOperationsPayload",
    "MetricGoalPayload",
    "ProposalFailureAnalysisPayload",
    "ReduceObstaclesPromisePayload",
    "RequiredTransitionPayload",
    "RequirementItemPayload",
    "RequirementRecordPayload",
    "ReshapeWaterPromisePayload",
    "RevisionPlanPayload",
    "RevisionStrategyPayload",
    "ShorterSolutionPromisePayload",
    "CrampedPromisePayload",
    "LongerSolutionPromisePayload",
    "NarrowCorridorPromisePayload",
    "PROMISE_PAYLOAD_BY_KIND",
    "RoomierPromisePayload",
    "WidenCorridorPromisePayload",
    "select_binary_discovery_schema",
]
