"""Deterministic, stage-aware responders for the E2E mock LLM.

Pure functions only: `classify_task(schema)` identifies which of the server's structured
tasks a request belongs to, and `respond(task, payload, schema)` builds a reply that
passes the server's schema, grounding, and preflight checks for *any* valid Stage.

Design rules:
- Read the Stage, user text, and language from the request payload; never hard-code
  coordinates from a fixture map.
- Quote evidence spans verbatim from user text so grounding checks pass.
- After building a reply, `conform_to_schema` clamps numbers and enums to the JSON Schema
  the server embedded in the request, so runtime-narrowed models (DG, level plan,
  manual-edit classification) are honoured without duplicating their rules here.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from server.core.grid import outer_shell

SCHEMA_MARKER = "add no extra keys):\n"

GRID_HEIGHT = 10
GRID_WIDTH = 12
WALL = "#"
WATER = "@"
FLOOR = "."


class UnknownTaskError(ValueError):
    """Raised when a request schema matches no known server task."""


# ---------------------------------------------------------------------------
# Request parsing
# ---------------------------------------------------------------------------


def extract_schema(
    messages: Sequence[Mapping[str, Any]],
    response_format: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Return the request's JSON Schema (response_format json_schema or system message)."""
    if response_format and response_format.get("type") == "json_schema":
        return dict(response_format["json_schema"]["schema"])
    for message in messages:
        if message.get("role") != "system":
            continue
        content = str(message.get("content") or "")
        index = content.rfind(SCHEMA_MARKER)
        if index >= 0:
            return json.loads(content[index + len(SCHEMA_MARKER) :])
    raise UnknownTaskError("No embedded JSON Schema found in system message.")


def extract_payload(messages: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Return the task payload: the last user message that is a JSON object.

    Retries append plain-text repair feedback as a later user message, so the
    payload is not necessarily the final message.
    """
    for message in reversed(messages):
        if message.get("role") != "user":
            continue
        try:
            parsed = json.loads(str(message.get("content") or ""))
        except ValueError:
            continue
        if isinstance(parsed, dict):
            return parsed
    return {}


# Ordered: the first rule whose keys are all present wins.
_TASK_RULES: tuple[tuple[str, frozenset[str]], ...] = (
    ("translation_verification", frozenset({"accepted", "reason"})),
    ("translation", frozenset({"translations"})),
    ("binary_discovery", frozenset({"planStrategies", "action"})),
    ("revision_requirements", frozenset({"requirements", "automaticBindings"})),
    ("revision_plan", frozenset({"strategies"})),
    ("map_operations", frozenset({"candidates"})),
    ("manual_edit_conflict_classification", frozenset({"comparisons"})),
    ("manual_edit_review", frozenset({"reviewMessage", "openingMessage"})),
    ("challenge_reason_review", frozenset({"merit", "relation"})),
    ("turn_routing", frozenset({"routeTarget", "evidenceSpan"})),
    ("ordinary_chat", frozenset({"move", "intentDecision"})),
    ("stage_opening", frozenset({"assessment", "assistantMessage"})),
    ("dg_guide_summary", frozenset({"recommendedDifficulty", "recommendedLayout"})),
    ("level_plan", frozenset({"archetype", "targetLayout"})),
    ("proposal_failure_analysis", frozenset({"body"})),
)

TASKS: tuple[str, ...] = tuple(name for name, _ in _TASK_RULES)
DEEPSEEK_TASKS = frozenset({"dg_guide_summary", "level_plan"})


def classify_task(schema: Mapping[str, Any]) -> str:
    keys = set((schema.get("properties") or {}).keys())
    for task, required in _TASK_RULES:
        if required <= keys:
            return task
    raise UnknownTaskError(f"Unrecognised schema properties: {sorted(keys)}")


# ---------------------------------------------------------------------------
# Stage helpers (1-based row/column, matching the server's prompt contract)
# ---------------------------------------------------------------------------


def stage_rows(payload: Mapping[str, Any]) -> list[str]:
    snapshot = payload.get("stageSnapshot") or {}
    rows = snapshot.get("rows") if isinstance(snapshot, Mapping) else None
    return [str(r) for r in rows] if isinstance(rows, list) else []


def cells(rows: Sequence[str], tile: str) -> list[tuple[int, int]]:
    """1-based cells holding `tile`; walls exclude the outer shell (server definition)."""
    shell = outer_shell(rows) if tile == WALL and len(rows) == GRID_HEIGHT else frozenset()
    found: list[tuple[int, int]] = []
    for r, line in enumerate(rows, start=1):
        for c, ch in enumerate(line, start=1):
            if ch == tile and (c - 1, r - 1) not in shell:
                found.append((r, c))
    return found


def is_chinese(payload: Mapping[str, Any]) -> bool:
    language = str(payload.get("responseLanguage") or payload.get("targetLanguage") or "")
    return "zh" in language.lower() or "chinese" in language.lower()


def _text(payload: Mapping[str, Any], en: str, zh: str) -> str:
    return zh if is_chinese(payload) else en


def quote_span(text: str, *, max_words: int = 6) -> str:
    """A verbatim, non-empty substring of `text` suitable as an evidence span."""
    clean = str(text or "").strip()
    if not clean:
        return ""
    words = clean.split()
    if len(words) > 1:
        return " ".join(words[:max_words])
    return clean[:24]


# ---------------------------------------------------------------------------
# Schema conformance
# ---------------------------------------------------------------------------


def _resolve(node: Mapping[str, Any], root: Mapping[str, Any]) -> Mapping[str, Any]:
    ref = node.get("$ref")
    if isinstance(ref, str) and ref.startswith("#/"):
        target: Any = root
        for part in ref[2:].split("/"):
            target = target.get(part, {})
        return target
    return node


def _enum_values(node: Mapping[str, Any], root: Mapping[str, Any]) -> list[Any] | None:
    node = _resolve(node, root)
    if "const" in node:
        return [node["const"]]
    if isinstance(node.get("enum"), list):
        return list(node["enum"])
    for key in ("anyOf", "oneOf", "allOf"):
        options = node.get(key)
        if isinstance(options, list):
            values: list[Any] = []
            for option in options:
                sub = _enum_values(option, root)
                if sub is None:
                    return None
                values.extend(sub)
            return values or None
    return None


def conform_to_schema(value: Any, node: Mapping[str, Any], root: Mapping[str, Any]) -> Any:
    """Clamp ints/enums and drop undeclared keys per the request schema (recursive)."""
    node = _resolve(node, root)
    if value is None:
        return value
    allowed = _enum_values(node, root)
    if allowed is not None and value not in allowed and allowed:
        non_null = [v for v in allowed if v is not None]
        return non_null[0] if non_null else allowed[0]
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        lo, hi = node.get("minimum"), node.get("maximum")
        if isinstance(lo, int):
            value = max(lo, value)
        if isinstance(hi, int):
            value = min(hi, value)
        return value
    if isinstance(value, dict):
        props = node.get("properties")
        if not isinstance(props, Mapping):
            return value
        # Server payload models forbid extra keys: drop anything the schema does not declare.
        return {
            key: conform_to_schema(item, props[key], root)
            for key, item in value.items()
            if key in props
        }
    if isinstance(value, list):
        items = node.get("items")
        if isinstance(items, Mapping):
            return [conform_to_schema(item, items, root) for item in value]
    return value


# ---------------------------------------------------------------------------
# Strategy / promise builders shared by binary discovery, plans, and map operations
# ---------------------------------------------------------------------------

PRESERVE_ENTITIES = ["boxes", "targets", "player"]


def _obstacle_options(rows: Sequence[str]) -> list[tuple[str, tuple[int, int]]]:
    """Removable obstacles as (component, cell), interleaving walls and water."""
    walls = [("internal_walls", cell) for cell in cells(rows, WALL)]
    water = [("water", cell) for cell in cells(rows, WATER)]
    options: list[tuple[str, tuple[int, int]]] = []
    for pair in zip(walls, water, strict=False):
        options.extend(pair)
    longer = walls if len(walls) > len(water) else water
    options.extend(longer[min(len(walls), len(water)) :])
    return options


def _strategy(
    component: str, cell: tuple[int, int], *, binary: bool = False
) -> dict[str, Any]:
    """One-cell removal strategy.

    Binary-discovery strategies only accept component preserve keys ("water"/"walls");
    revision plans accept entity keys.
    """
    row, col = cell
    focus = {"row": row, "column": col, "radius": 1}
    is_water = component == "water"
    if binary:
        preserve = ["walls"] if is_water else ["water"]
    else:
        preserve = list(PRESERVE_ENTITIES)
    return {
        "effect": "reshape_water" if is_water else "adjust_internal_walls",
        "focus": focus,
        "operators": ["remove_water" if is_water else "remove_wall"],
        "preserve": preserve,
        "editBudget": 1,
    }


def _promise(component: str, cell: tuple[int, int]) -> dict[str, Any]:
    row, col = cell
    return {
        "kind": "reduce_obstacles",
        "component": component,
        "focus": {"row": row, "column": col, "radius": 1},
    }


def component_from_text(text: str) -> str | None:
    """Which obstacle the user named, if any ("water"/"水" or "wall"/"墙")."""
    lowered = str(text or "").lower()
    if "water" in lowered or "水" in lowered:
        return "water"
    if "wall" in lowered or "墙" in lowered:
        return "internal_walls"
    return None


def pick_obstacle(
    rows: Sequence[str], wanted: str | None, *, skip: int = 0
) -> tuple[str, tuple[int, int]] | None:
    """Pick a removable obstacle, preferring `wanted`; `skip` moves past earlier picks."""
    options = _obstacle_options(rows)
    preferred = [opt for opt in options if opt[0] == wanted] or options
    if not preferred:
        return None
    return preferred[min(skip, len(preferred) - 1)]


def _requirement(component: str, turn: Mapping[str, Any], language_zh: bool) -> dict[str, Any]:
    text = str(turn.get("content") or "")
    return {
        "component": "water" if component == "water" else "wall",
        "property": "count",
        "relation": "decrease",
        "strength": "goal",
        "entities": [],
        "value": None,
        "unit": "none",
        "priorityEvidenceSpan": "",
        "focused": False,
        "sourceTurnId": str(turn.get("id") or ""),
        "evidenceSpan": quote_span(text),
        "statement": "减少一个障碍" if language_zh else "Remove one obstacle",
        "scope": "all",
    }


def _branch_label(component: str, cell: tuple[int, int], zh: bool) -> str:
    if component == "water":
        return "移除一格水域" if zh else "Remove a water tile"
    return "移除一段内墙" if zh else "Remove an internal wall"


# ---------------------------------------------------------------------------
# Task responders
# ---------------------------------------------------------------------------


def _assessment(payload: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "solutionSummary": _text(
            payload, "Push each box straight toward its target.", "把每个箱子直接推向目标。"
        ),
        "difficultyOpinion": _text(payload, "A moderate warm-up layout.", "难度适中的热身布局。"),
        "features": [_text(payload, "Open central floor", "中央地面开阔")],
        "suggestions": [_text(payload, "Consider a small detour.", "可以考虑加一个小绕路。")],
    }


def respond_stage_opening(payload: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "assistantMessage": _text(
            payload,
            "This Stage is ready. The route is readable and every box has a clear lane.",
            "这个 Stage 已就绪。路线清晰，每个箱子都有明确的推动通道。",
        ),
        "coordinateLinks": [],
        "assessment": _assessment(payload),
    }


def respond_turn_routing(payload: Mapping[str, Any]) -> dict[str, Any]:
    message = str(payload.get("latestUserMessage") or "")
    wants_change = any(
        marker in message.lower()
        for marker in ("change", "remove", "simplif", "edit", "修改", "改", "移除", "简化")
    )
    routed: dict[str, Any] = {
        "acts": ["request_change"] if wants_change else ["evaluation"],
        "elements": ["internal_walls"],
        "mapRelated": True,
        "directionSufficient": not wants_change,
        "routeTarget": "binary_discovery" if wants_change else "ordinary",
        "evidenceSpan": quote_span(message),
        "changes": [],
    }
    if payload.get("activeHumanEditDisagreement") is not None:
        routed["humanEditEngagement"] = {"decision": "unchanged", "evidenceSpan": ""}
    return routed


def respond_ordinary_chat(payload: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "assistantMessage": _text(
            payload,
            "Good question. The current layout keeps the pushes short; "
            "tell me what feeling you want and I can suggest an edit.",
            "好问题。当前布局的推动路线较短；告诉我你想要的感觉，我可以给出修改建议。",
        ),
        "move": "offer_perspective",
        "intentDecision": {"classification": "none", "claims": [], "cardText": ""},
        "intentConfidence": None,
        "uiCues": [],
        "coordinateLinks": [],
        "designContextPatch": None,
    }


def respond_binary_discovery(payload: Mapping[str, Any], schema_keys: set[str]) -> dict[str, Any]:
    rows = stage_rows(payload)
    zh = is_chinese(payload)
    turns = payload.get("initialDesignerTurns") or []
    last_turn = turns[-1] if turns else {"id": "", "content": ""}
    options = _obstacle_options(rows)
    topic = payload.get("topic") or {}
    can_ask = "branches" in schema_keys and not topic.get("selectedChoices")

    result: dict[str, Any] = {"note": "", "protectedEntities": []}
    first_component = options[0][0] if options else "internal_walls"
    if "initialRequirements" in schema_keys:
        result["initialRequirements"] = {
            "requirements": [_requirement(first_component, last_turn, zh)],
            "automaticBindings": [],
            "exactTransitions": [],
        }

    verified = payload.get("verifiedFeasibleOptions") or []
    if can_ask and topic.get("presetDirection") and len(verified) >= 2:
        # Direction button: copy two verified options, as the prompt asks.
        result.update(
            {
                "action": "ask",
                "question": "你更喜欢哪种改法？" if zh else "Which way do you prefer?",
                "branches": [
                    {
                        "label": (f"方案{index}" if zh else f"Option {index}"),
                        "strategy": option["strategy"],
                        "promise": option["promise"],
                    }
                    for index, option in enumerate(verified[:2], start=1)
                ],
                "planStrategies": [],
            }
        )
        return result

    if can_ask and len(options) >= 2:
        result.update(
            {
                "action": "ask",
                "question": "你更想先简化哪一处？" if zh else "Which simplification first?",
                "note": "两个方向都保持可解。" if zh else "Both options stay solvable.",
                "branches": [
                    {
                        "label": _branch_label(component, cell, zh),
                        "strategy": _strategy(component, cell, binary=True),
                        "promise": _promise(component, cell),
                    }
                    for component, cell in options[:2]
                ],
                "planStrategies": [],
            }
        )
        return result

    component, cell = options[0] if options else ("internal_walls", (5, 6))
    result.update(
        {"action": "plan", "planStrategies": [_strategy(component, cell, binary=True)]}
    )
    if "branches" in schema_keys:
        result.update({"question": "", "branches": []})
    return result


def respond_revision_requirements(payload: Mapping[str, Any]) -> dict[str, Any]:
    rows = stage_rows(payload)
    turns = payload.get("designerTurns") or []
    last_turn = turns[-1] if turns else {"id": "", "content": ""}
    picked = pick_obstacle(rows, component_from_text(str(last_turn.get("content") or "")))
    component = picked[0] if picked else "internal_walls"
    return {
        "requirements": [_requirement(component, last_turn, is_chinese(payload))],
        "automaticBindings": [],
        "exactTransitions": [],
    }


def _requirement_component(payload: Mapping[str, Any]) -> str | None:
    record = payload.get("requirements") or {}
    for item in record.get("requirements") or []:
        component = str(item.get("component") or "")
        if component == "water":
            return "water"
        if component == "wall":
            return "internal_walls"
    return None


def respond_revision_plan(payload: Mapping[str, Any]) -> dict[str, Any]:
    rows = stage_rows(payload)
    wanted = _requirement_component(payload) or component_from_text(
        str(payload.get("authorizedBrief") or "")
    )
    # A non-empty excludedHint means earlier proposals are off-limits: move on.
    skip = 1 if str(payload.get("excludedHint") or "").strip() else 0
    component, cell = pick_obstacle(rows, wanted, skip=skip) or ("internal_walls", (5, 6))
    strategy = _strategy(component, cell)
    # No focus: if this exact edit was already proposed (CANDIDATE_DUPLICATED), the
    # server's beam search can still find another cell of the same component.
    strategy.update(
        {
            "focus": None,
            "metricGoals": [],
            "requiredTransitions": [],
            "anchorEntities": [],
            "playObjective": _text(payload, "Open one obstacle", "打开一个障碍"),
            "displayReason": _text(payload, "Remove one obstacle", "移除一个障碍"),
        }
    )
    return {"strategies": [strategy]}


def respond_map_operations(payload: Mapping[str, Any]) -> dict[str, Any]:
    rows = stage_rows(payload)
    strategies = (payload.get("revisionPlan") or {}).get("strategies") or []
    candidates: list[dict[str, Any]] = []
    for index, strategy in enumerate(strategies, start=1):
        operators = strategy.get("operators") or []
        focus = strategy.get("focus") or {}
        tile, op, to = (WATER, "remove_water", FLOOR)
        if "remove_wall" in operators:
            tile, op, to = (WALL, "remove_wall", FLOOR)
        elif "remove_water" not in operators:
            continue
        pool = cells(rows, tile)
        if focus:
            fr, fc, radius = focus.get("row"), focus.get("column"), focus.get("radius", 1)
            near = [
                (r, c) for r, c in pool if abs(r - fr) <= radius and abs(c - fc) <= radius
            ]
            pool = near or pool
        if not pool:
            continue
        row, col = pool[0]
        candidates.append(
            {
                "strategyIndex": index,
                "rationale": _text(payload, "Clear one obstacle tile.", "清除一个障碍格。"),
                "operations": [
                    {"row": row, "column": col, "op": op, "from": tile, "to": to}
                ],
            }
        )
        break
    return {"candidates": candidates}


def respond_manual_edit_conflict_classification(payload: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "comparisons": [
            {
                "directionId": str(direction.get("id") or ""),
                "relation": "unrelated",
                "explanation": _text(
                    payload,
                    "The edit does not change this direction.",
                    "这次编辑不影响这个方向。",
                ),
            }
            for direction in payload.get("directions") or []
        ]
    }


def respond_manual_edit_review(payload: Mapping[str, Any], schema_keys: set[str]) -> dict[str, Any]:
    reply: dict[str, Any] = {
        "reviewMessage": _text(
            payload,
            "I reviewed your edit. The Stage is still solvable and the route stays readable.",
            "我看过你的修改。这个 Stage 依然可解，路线也保持清晰。",
        ),
        "openingMessage": _text(
            payload, "Your edited Stage is ready to explore.", "你修改后的 Stage 已就绪。"
        ),
        "assessment": _assessment(payload),
    }
    if "conflict" in schema_keys:
        reply["conflict"] = {
            "userPosition": _text(payload, "Your manual edit", "你的手动修改"),
            "aiPosition": _text(payload, "The earlier direction", "之前确认的方向"),
            "coreDisagreement": _text(
                payload, "Which direction to keep", "保留哪个方向"
            ),
            "nextQuestion": _text(payload, "Which one should we keep?", "我们保留哪一个？"),
        }
    return reply


def respond_challenge_reason_review(payload: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "merit": "reasonable",
        "relation": "primary",
        "comparison": _text(
            payload,
            "The reason points at the changed area and matches the primary hypothesis.",
            "理由指向被修改的区域，与主要假设一致。",
        ),
        "reply": _text(
            payload,
            "Got it: you feel the obstacle near the targets is what makes this level work.",
            "明白，你觉得目标附近的障碍才是这关有意思的地方。",
        ),
    }


def respond_translation(payload: Mapping[str, Any]) -> dict[str, Any]:
    translated: list[dict[str, Any]] = []
    for item in payload.get("items") or []:
        out = dict(item)
        out["body"] = f"【译】{item.get('body', '')}"
        translated.append(out)
    return {"translations": translated}


def respond_translation_verification(_payload: Mapping[str, Any]) -> dict[str, Any]:
    return {"accepted": True, "reason": "Faithful and complete."}


def respond_dg_guide_summary(payload: Mapping[str, Any]) -> dict[str, Any]:
    difficulties = payload.get("allowedDifficulties") or ["Medium"]
    layouts = payload.get("allowedLayouts") or ["Balanced"]
    zh = "zh" in str(payload.get("responseLanguage") or "").lower()
    if zh:
        return {
            "summary": "明白，你偏好稳扎稳打的推动顺序。我们先试一个节奏平稳的关卡，看看是否合拍。",
            "recommendedDifficulty": difficulties[0],
            "difficultyRationale": "这个难度保留调整空间，同时需要思考推动顺序。",
            "recommendedLayout": layouts[0],
            "layoutRationale": "这种布局兼顾推箱区域和过渡走廊。",
        }
    return {
        "summary": (
            "Got it, you like steady planning. Let's try a calm, readable level "
            "and see whether the pushing rhythm suits you."
        ),
        "recommendedDifficulty": difficulties[0],
        "difficultyRationale": "This difficulty stays forgiving while rewarding look-ahead.",
        "recommendedLayout": layouts[0],
        "layoutRationale": "This layout balances open push areas with short connecting routes.",
    }


def respond_level_plan(payload: Mapping[str, Any]) -> dict[str, Any]:
    constraints = payload.get("featureConstraints") or {}
    no_water = bool(constraints.get("noWater"))
    no_walls = bool(constraints.get("noInternalWalls"))
    return {
        "minSolutionSteps": 22,
        "maxSolutionSteps": 42,
        "minWaterAreas": 0 if no_water else 1,
        "maxWaterAreas": 0 if no_water else 2,
        "minWallObstacleBlocks": 0 if no_walls else 2,
        "maxWallObstacleBlocks": 0 if no_walls else 3,
        "minPushes": 10,
        "maxPushes": 22,
        "minReversePulls": 18,
        "maxReversePulls": 34,
        "style": "calm classic route",
        "archetype": "bottleneck_corridor",
        "targetLayout": "split_pair",
        "obstacleStyle": "side_choke",
        "waterStyle": "side_pool",
        "designNote": "E2E mock blueprint.",
        "corridorPlacement": "none",
        "corridorWidth": 0,
        "corridorOrientation": "any",
        "corridorRole": "visual_only",
        "corridorPriority": "preferred",
    }


def respond_proposal_failure_analysis(payload: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "body": _text(
            payload,
            "I could not find a solvable version that meets this request. "
            "Try naming a different area to change.",
            "我没能找到满足这个要求且可解的版本。可以换一个想修改的区域试试。",
        )
    }


_PAYLOAD_ONLY: dict[str, Callable[[Mapping[str, Any]], dict[str, Any]]] = {
    "stage_opening": respond_stage_opening,
    "turn_routing": respond_turn_routing,
    "ordinary_chat": respond_ordinary_chat,
    "revision_requirements": respond_revision_requirements,
    "revision_plan": respond_revision_plan,
    "map_operations": respond_map_operations,
    "manual_edit_conflict_classification": respond_manual_edit_conflict_classification,
    "challenge_reason_review": respond_challenge_reason_review,
    "translation": respond_translation,
    "translation_verification": respond_translation_verification,
    "dg_guide_summary": respond_dg_guide_summary,
    "level_plan": respond_level_plan,
    "proposal_failure_analysis": respond_proposal_failure_analysis,
}


def respond(task: str, payload: Mapping[str, Any], schema: Mapping[str, Any]) -> dict[str, Any]:
    """Build a schema-conformant reply for `task`."""
    keys = set((schema.get("properties") or {}).keys())
    if task == "binary_discovery":
        reply = respond_binary_discovery(payload, keys)
    elif task == "manual_edit_review":
        reply = respond_manual_edit_review(payload, keys)
    elif task in _PAYLOAD_ONLY:
        reply = _PAYLOAD_ONLY[task](payload)
    else:
        raise UnknownTaskError(task)
    # Followup-with-disagreement chat variants require this key.
    if task == "ordinary_chat" and "followUpQuestion" in keys:
        reply["followUpQuestion"] = _text(
            payload, "Which version do you prefer?", "你更喜欢哪个版本？"
        )
    return conform_to_schema(reply, schema, schema)


def respond_to_messages(
    messages: Sequence[Mapping[str, Any]],
    response_format: Mapping[str, Any] | None = None,
) -> tuple[str, dict[str, Any]]:
    """Classify and answer one chat-completions request."""
    schema = extract_schema(messages, response_format)
    task = classify_task(schema)
    return task, respond(task, extract_payload(messages), schema)
