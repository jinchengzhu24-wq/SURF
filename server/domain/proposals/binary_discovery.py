"""Policy 2 binary discovery models, step parsing, promise verification, and refusal text."""

from __future__ import annotations

import copy
import hashlib
import json
from collections.abc import Mapping, Sequence
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from server.domain.blueprints import GRID_HEIGHT, GRID_WIDTH
from server.i18n.messages import format_protected_refusal

# Re-exported: callers and tests import these geometry helpers from here.
from ._binary_geometry import _corridor_span as _corridor_span
from ._binary_geometry import _focus_cells as _focus_cells
from ._binary_geometry import corridor_candidates as corridor_candidates
from .models import EDITABLE_OPERATORS, BinaryError
from .plan_parser import parse_revision_plan
from .strategies import (
    CORRIDOR_KINDS,
    STRATEGY_BY_KIND,
    STRATEGY_KINDS,
    fallback_templates,
)
from .strategies import (
    METRIC_PROMISE_KINDS as METRIC_PROMISE_KINDS,
)

BINARY_POLICY_VERSION = 2
BINARY_PROMISE_VERSION = 1
# The promise kinds come from the strategy table; `BinaryPromise.kind` below stays a literal
# for pydantic and a test asserts both agree.
BINARY_KINDS: frozenset[str] = STRATEGY_KINDS
BINARY_ACTIVE_STATUSES: frozenset[str] = frozenset(
    {"clarifying", "planning", "retry_pending", "revision_needed"}
)
PROTECTED_ENTITY_KEYS: tuple[str, ...] = ("player", "boxes", "targets", "outer_shell")


class FocusModel(BaseModel):
    row: int = Field(ge=1, le=GRID_HEIGHT)
    column: int = Field(ge=1, le=GRID_WIDTH)
    radius: int = Field(ge=1, le=3)


class CorridorSpec(BaseModel):
    row: int = Field(ge=1, le=GRID_HEIGHT)
    column: int = Field(ge=1, le=GRID_WIDTH)
    axis: Literal["horizontal", "vertical"]


class BinaryPromise(BaseModel):
    kind: Literal[
        "reduce_obstacles",
        "widen_corridor",
        "shorter_solution",
        "reshape_water",
        "longer_solution",
        "roomier",
        "cramped",
        "narrow_corridor",
    ]
    component: Literal["water", "internal_walls", "obstacles"]
    focus: FocusModel | None = None
    corridor: CorridorSpec | None = None

    @field_validator("corridor")
    @classmethod
    def _validate_corridor_presence(
        cls,
        value: CorridorSpec | None,
        info: Any,
    ) -> CorridorSpec | None:
        kind = info.data.get("kind")
        if kind in CORRIDOR_KINDS and value is None:
            raise BinaryError(
                "BINARY_CORRIDOR_INVALID",
                "promise.corridor",
                detail=(
                    f"promise.kind={kind!r} requires a non-null 'corridor' object "
                    "with row, column, and axis."
                ),
            )
        if kind not in CORRIDOR_KINDS and value is not None:
            accepted = ", ".join(repr(item) for item in CORRIDOR_KINDS)
            raise BinaryError(
                "BINARY_CORRIDOR_UNEXPECTED",
                "promise.corridor",
                detail=(
                    f"promise.kind={kind!r} must set corridor=null "
                    f"(only {accepted} accepts corridor)."
                ),
            )
        return value


class BinaryBranch(BaseModel):
    label: str
    strategy: dict[str, Any]
    promise: BinaryPromise


class BinaryChoice(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    question_id: str = Field(alias="questionId")
    choice_id: str = Field(alias="choiceId")
    question: str = ""
    note: str = ""
    label: str
    letter: str = ""
    promise: BinaryPromise
    source_turn_id: str = Field(default="", alias="sourceTurnId")
    display_language: Literal["en", "zh-CN"] | None = Field(default=None, alias="displayLanguage")


class BinaryQuestion(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    question_id: str = Field(alias="questionId")
    topic_id: str = Field(default="", alias="topicId")
    base_version_id: str = Field(default="", alias="baseVersionId")
    question: str
    note: str = ""
    number: int = 1
    choices: list[dict[str, Any]] = Field(default_factory=list)
    selected_choice_id: str | None = Field(default=None, alias="selectedChoiceId")
    status: Literal["pending", "selected", "expired"] = "pending"


class BinaryStep(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    action: Literal["ask", "plan", "protected_refusal", "blocked"]
    question: str = ""
    note: str = ""
    branches: list[BinaryBranch] = Field(default_factory=list, max_length=2)
    plan_strategies: list[dict[str, Any]] = Field(
        default_factory=list, max_length=3, alias="planStrategies"
    )
    protected_entities: list[str] = Field(
        default_factory=list, max_length=4, alias="protectedEntities"
    )
    initial_requirements: dict[str, Any] | None = Field(default=None, alias="initialRequirements")


class BinaryDiscoveryState(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    topic_id: str = Field(alias="topicId")
    session_id: str = Field(alias="sessionId")
    version_id: str = Field(alias="versionId")
    binding: str
    language: Literal["en", "zh-CN"] = "en"
    status: Literal[
        "clarifying",
        "planning",
        "retry_pending",
        "revision_needed",
        "proposal_ready",
        "cancelled",
    ] = "clarifying"
    question_count: int = Field(default=0, alias="questionCount")
    user_turns: list[dict[str, str]] = Field(default_factory=list, alias="userTurns")
    choices: list[BinaryChoice] = Field(default_factory=list)
    pending_question: dict[str, Any] | None = Field(default=None, alias="pendingQuestion")
    selected_candidate: dict[str, Any] | None = Field(default=None, alias="selectedCandidate")
    retry_action: dict[str, Any] | None = Field(default=None, alias="retryAction")
    failure_code: str | None = Field(default=None, alias="failureCode")
    initial_message_key: str | None = Field(default=None, alias="initialMessageKey")
    lease_until: float = Field(default=0.0, alias="leaseUntil")
    # Topic direction (easier/harder/roomier/cramped/other); absent on topics saved before
    # 2026-12-04, which read it from their requirement record.
    direction: str | None = None

    def public_question(self) -> dict[str, Any] | None:
        question = self.pending_question
        if not question:
            return None
        selected = next(
            (item.choice_id for item in self.choices if item.question_id == question["questionId"]),
            None,
        )
        return {
            "questionId": question["questionId"],
            "topicId": self.topic_id,
            "baseVersionId": self.version_id,
            "question": question["question"],
            "note": question["note"],
            "number": question["number"],
            "sourceLanguage": self.language,
            "choices": [
                {"choiceId": item["choiceId"], "label": item["label"], "letter": item["letter"]}
                for item in question["choices"]
            ],
            "selectedChoiceId": selected,
            "status": (
                "selected"
                if selected
                else "pending"
                if self.status == "clarifying"
                else "expired"
            ),
        }

    def public_flow(self) -> dict[str, Any]:
        return {
            "active": self.status in BINARY_ACTIVE_STATUSES,
            "status": self.status,
            "topicId": self.topic_id,
            "interactionMode": "binary_choice",
            "clarificationQuestionCount": self.question_count,
            "recordedUserTurnIds": [turn["id"] for turn in self.user_turns if "id" in turn],
            "pendingQuestion": self.public_question(),
            "retryAction": self.retry_action,
            "retryable": self.status == "retry_pending",
            "failureCategory": self.failure_code,
            "canSupplement": False,
            "recoverySuggestions": [],
        }


def binary_signature(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    ).hexdigest()


def _unwrap_binary_error(error: Exception, default_code: str) -> tuple[str, str]:
    if isinstance(error, BinaryError):
        return error.code, error.detail or str(error)
    if isinstance(error, ValidationError):
        for err in error.errors():
            ctx_err = (err.get("ctx") or {}).get("error")
            if isinstance(ctx_err, BinaryError):
                return ctx_err.code, ctx_err.detail or str(ctx_err)
        first = error.errors()[0] if error.errors() else {}
        loc = ".".join(str(part) for part in first.get("loc", ()))
        msg = str(first.get("msg") or error)
        return default_code, f"{loc}: {msg}" if loc else msg
    return getattr(error, "code", default_code), str(error)


def _validate_binary_strategy_dict(
    strategy: Any,
    *,
    field_prefix: str,
    fallback_code: str,
) -> None:
    if not isinstance(strategy, Mapping):
        raise BinaryError(
            fallback_code,
            field_prefix,
            detail=f"{field_prefix} must be a strategy object.",
        )
    raw_goals = strategy.get("metricGoals")
    if raw_goals:
        raise BinaryError(
            "BINARY_METRIC_GOALS_FORBIDDEN",
            f"{field_prefix}.metricGoals",
            detail=(
                "strategy.metricGoals must be empty [] in binary discovery; "
                "express step/difficulty goals via branch.promise instead."
            ),
        )
    raw_ops = strategy.get("operators")
    if isinstance(raw_ops, list):
        non_editable = sorted(
            {str(op) for op in raw_ops if op not in EDITABLE_OPERATORS}
        )
        if non_editable:
            raise BinaryError(
                "BINARY_PROTECTED_STRATEGY",
                f"{field_prefix}.operators",
                detail=(
                    f"{field_prefix}.operators contains non-editable operator(s) {non_editable}; "
                    f"only {sorted(EDITABLE_OPERATORS)} are permitted."
                ),
            )
    strategy_for_parse = (
        dict(strategy) if "metricGoals" in strategy else {**dict(strategy), "metricGoals": []}
    )
    try:
        plan = parse_revision_plan({"strategies": [strategy_for_parse]})
    except (ValueError, TypeError, KeyError) as error:
        code, detail = _unwrap_binary_error(error, fallback_code)
        raise BinaryError(
            code,
            field_prefix,
            detail=f"{field_prefix}: {detail}",
        ) from error
    if set(plan.strategies[0].operators) - EDITABLE_OPERATORS:
        bad = sorted(set(plan.strategies[0].operators) - EDITABLE_OPERATORS)
        raise BinaryError(
            "BINARY_PROTECTED_STRATEGY",
            f"{field_prefix}.operators",
            detail=(
                f"{field_prefix}.operators contains non-editable operator(s) {bad}; "
                f"only {sorted(EDITABLE_OPERATORS)} are permitted."
            ),
        )


def parse_binary_branch(branch: Any, position: int) -> dict[str, Any]:
    """Validate and normalize one A/B branch (1-based `position` is used in error fields)."""
    branch_field = f"branch-{position}"
    if not isinstance(branch, dict) or set(branch) != {"label", "strategy", "promise"}:
        got_keys = sorted(branch.keys()) if isinstance(branch, Mapping) else type(branch).__name__
        raise BinaryError(
            "BINARY_BRANCH_INVALID",
            branch_field,
            detail=(
                f"{branch_field} must be an object with exact keys "
                "['label', 'promise', 'strategy']; "
                f"got {got_keys}."
            ),
        )
    if (
        not isinstance(branch["label"], str)
        or not branch["label"].strip()
        or len(branch["label"]) > 240
    ):
        raise BinaryError(
            "BINARY_LABEL_INVALID",
            f"{branch_field}.label",
            detail=f"{branch_field}.label must be a non-blank string of at most 240 characters.",
        )
    parsed = copy.deepcopy(branch)
    parsed["label"] = " ".join(parsed["label"].split())
    _validate_binary_strategy_dict(
        parsed["strategy"],
        field_prefix=f"{branch_field}.strategy",
        fallback_code="BINARY_STRATEGY_INVALID",
    )
    try:
        parsed["promise"] = BinaryPromise.model_validate(parsed["promise"]).model_dump()
    except (ValueError, TypeError, KeyError) as error:
        code, detail = _unwrap_binary_error(error, "BINARY_STRATEGY_INVALID")
        raise BinaryError(
            code,
            f"{branch_field}.promise",
            detail=f"{branch_field}.promise: {detail}",
        ) from error
    return parsed


DEFAULT_BINARY_QUESTION_LIMIT = 3


def parse_binary_step(
    value: Any,
    question_count: int,
    *,
    screened_branches: bool = False,
    question_limit: int = DEFAULT_BINARY_QUESTION_LIMIT,
) -> dict[str, Any]:
    """Validate a binary discovery step.

    ``question_limit`` is the topic's question cap: 3 by default, 1 once the player's verified
    goal is an easier/shorter level (the first answer already picked a verified shortening
    direction).

    With ``screened_branches=True`` an ``ask`` step's branches are left as given: the caller
    validates each one with `parse_binary_branch` and judges count and distinctness itself, so
    a single bad branch can be reported and replaced instead of failing the whole step.
    """
    core_keys = {"action", "question", "note", "branches", "initialRequirements"}
    allowed_keys = core_keys | {"planStrategies", "protectedEntities"}
    if not isinstance(value, Mapping):
        raise BinaryError(
            "BINARY_ENVELOPE_INVALID",
            "envelope",
            detail="Binary discovery step must be a JSON object.",
        )
    missing_keys = sorted(core_keys - set(value))
    extra_keys = sorted(set(value) - allowed_keys)
    if missing_keys or extra_keys:
        parts = []
        if missing_keys:
            parts.append(f"missing keys {missing_keys}")
        if extra_keys:
            parts.append(f"unexpected keys {extra_keys}")
        raise BinaryError(
            "BINARY_ENVELOPE_INVALID",
            "envelope",
            detail=f"Invalid binary discovery envelope: {', '.join(parts)}.",
        )
    data = copy.deepcopy(dict(value))
    data.setdefault("planStrategies", [])
    data.setdefault("protectedEntities", [])
    if data["action"] not in {"ask", "plan", "protected_refusal", "blocked"}:
        raise BinaryError(
            "BINARY_ACTION_INVALID",
            "action",
            detail=(
                f"action={data['action']!r} is invalid; expected one of "
                "['ask', 'plan', 'protected_refusal', 'blocked']."
            ),
        )
    for list_field in ("branches", "planStrategies", "protectedEntities"):
        if not isinstance(data[list_field], list):
            raise BinaryError(
                "BINARY_ACTION_INVALID",
                list_field,
                detail=f"{list_field} must be a list.",
            )

    for field_name in ("question", "note"):
        if not isinstance(data[field_name], str) or len(data[field_name]) > 1200:
            raise BinaryError(
                "BINARY_TEXT_INVALID",
                field_name,
                detail=f"{field_name} must be a string of at most 1200 characters.",
            )
        data[field_name] = " ".join(data[field_name].split())

    if data["action"] == "protected_refusal":
        populated = [
            f
            for f in ("question", "branches", "planStrategies")
            if data[f]
        ]
        if populated:
            raise BinaryError(
                "BINARY_UNUSED_FIELDS",
                "envelope",
                detail=f"action='protected_refusal' requires {', '.join(populated)} to be empty.",
            )
        entities = data["protectedEntities"]
        if (
            not entities
            or len(entities) > 4
            or any(
                not isinstance(item, str) or item not in PROTECTED_ENTITY_KEYS
                for item in entities
            )
        ):
            raise BinaryError(
                "BINARY_PROTECTED_ENTITIES_REQUIRED",
                "protectedEntities",
                detail=(
                    f"action='protected_refusal' requires 1..4 items from "
                    f"{list(PROTECTED_ENTITY_KEYS)}; got {entities!r}."
                ),
            )
        data["protectedEntities"] = list(dict.fromkeys(entities))
        return data

    if data["action"] == "plan":
        populated = [
            f
            for f in ("question", "branches", "protectedEntities")
            if data[f]
        ]
        if populated:
            raise BinaryError(
                "BINARY_UNUSED_FIELDS",
                "envelope",
                detail=f"action='plan' requires {', '.join(populated)} to be empty.",
            )
        if len(data["planStrategies"]) > 3:
            raise BinaryError(
                "BINARY_PLAN_STRATEGY_INVALID",
                "planStrategies",
                detail=(
                    f"planStrategies allows at most 3 strategies, "
                    f"got {len(data['planStrategies'])}."
                ),
            )
        for index, item in enumerate(data["planStrategies"]):
            _validate_binary_strategy_dict(
                item,
                field_prefix=f"planStrategies[{index}]",
                fallback_code="BINARY_PLAN_STRATEGY_INVALID",
            )
        return data

    if data["action"] == "blocked":
        populated = [
            f
            for f in ("question", "branches", "planStrategies", "protectedEntities")
            if data[f]
        ]
        if populated:
            raise BinaryError(
                "BINARY_UNUSED_FIELDS",
                "envelope",
                detail=f"action='blocked' requires {', '.join(populated)} to be empty.",
            )
        if not data["note"]:
            raise BinaryError(
                "BINARY_TEXT_INVALID",
                "note",
                detail=(
                    "action='blocked' requires a non-blank 'note' explaining why no editable "
                    "path is available."
                ),
            )
        return data

    populated = [f for f in ("planStrategies", "protectedEntities") if data[f]]
    if populated:
        raise BinaryError(
            "BINARY_UNUSED_FIELDS",
            "envelope",
            detail=f"action='ask' requires {', '.join(populated)} to be empty [].",
        )
    if question_count >= question_limit:
        raise BinaryError(
            "BINARY_QUESTION_LIMIT",
            "action",
            detail=(
                f"action='ask' is forbidden when questionCount={question_count} >= "
                f"{question_limit}; use action='plan' or action='blocked'."
            ),
        )
    if not data["question"]:
        raise BinaryError(
            "BINARY_TWO_BRANCHES_REQUIRED",
            "question",
            detail="action='ask' requires a non-blank 'question' string.",
        )
    if screened_branches:
        return data
    if len(data["branches"]) != 2:
        raise BinaryError(
            "BINARY_TWO_BRANCHES_REQUIRED",
            "branches",
            detail=f"action='ask' requires exactly 2 branches, got {len(data['branches'])}.",
        )
    data["branches"] = [
        parse_binary_branch(branch, index + 1) for index, branch in enumerate(data["branches"])
    ]
    if data["branches"][0]["label"] == data["branches"][1]["label"]:
        raise BinaryError(
            "BINARY_DUPLICATE_BRANCHES",
            "branches",
            detail=(
                f"Both branches share the same label {data['branches'][0]['label']!r}; "
                "branch labels must be distinct."
            ),
        )
    if binary_signature(data["branches"][0]["promise"]) == binary_signature(
        data["branches"][1]["promise"]
    ):
        raise BinaryError(
            "BINARY_DUPLICATE_BRANCHES",
            "branches",
            detail=(
                f"Both branches share the same normalized promise "
                f"{data['branches'][0]['promise']}; branch promises must be materially distinct."
            ),
        )
    return data


def check_promises(
    base: Sequence[str],
    candidate: Sequence[str],
    promises: Sequence[Mapping[str, Any]],
    baseline: Any = None,
    validation: Any = None,
) -> list[dict[str, Any]]:
    outcomes: list[dict[str, Any]] = []
    for raw_promise in promises:
        promise = BinaryPromise.model_validate(raw_promise).model_dump()
        kind = promise["kind"]
        passed, before, after = STRATEGY_BY_KIND[kind].check(
            base, candidate, promise, baseline, validation
        )
        outcomes.append({"kind": kind, "passed": bool(passed), "before": before, "after": after})

    failed = [item for item in outcomes if not item["passed"]]
    if failed:
        summary = "; ".join(
            f"{item['kind']} (before={item['before']}, after={item['after']})"
            for item in failed
        )
        raise BinaryError(
            "BINARY_PROMISE_NOT_REALIZED",
            "promise",
            retryable=False,
            detail=f"Candidate did not realize branch promise(s): {summary}.",
        )
    return outcomes


def fallback_branch_templates(
    rows: Sequence[str], language: str | None
) -> list[dict[str, Any]]:
    """Deterministic candidate A/B branches (label, strategy, promise) for this Stage.

    Used when model-proposed branches fail preflight: the binary pipeline verifies each
    template with the same deterministic search before offering or using it. The order comes
    from the strategy table (`template_rank`) and bounds the verified menu.
    """
    return fallback_templates(rows, language)


def compile_choice_requirements_deterministic(
    choices: Sequence[Mapping[str, Any]],
    user_turns: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Compile selected binary button choices into validated typed requirement items."""
    sources = {str(item["id"]): str(item["content"]) for item in user_turns or ()}
    compiled: list[dict[str, Any]] = []
    for choice in choices or ():
        turn_id = choice["sourceTurnId"]
        span = sources.get(turn_id) or str(choice.get("label") or "")
        promise = choice["promise"]
        for req_component, req_property, req_relation, req_strength in STRATEGY_BY_KIND[
            promise["kind"]
        ].requirement(promise["component"]):
            compiled.append(
                {
                    "component": req_component,
                    "property": req_property,
                    "relation": req_relation,
                    "strength": req_strength,
                    "entities": [],
                    "value": None,
                    "unit": "none",
                    "priorityEvidenceSpan": "",
                    "focused": True,
                    "sourceTurnId": turn_id,
                    "evidenceSpan": span,
                    "statement": str(choice.get("label") or span).strip()[:400],
                    "scope": "all",
                }
            )
    return compiled


def render_protected_refusal(
    protected_entities: Sequence[str] | None,
    initial_request: str | None,
    language: str | None,
) -> str:
    """Delegate protected entity refusal formatting to server.i18n.messages."""
    return format_protected_refusal(protected_entities, initial_request, language)
