"""Map grounding verification, visible text sanitization, and route link extraction."""

from __future__ import annotations

import logging
import re
from collections import deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from server.core.grid import (
    DIRECTIONS,
    HEIGHT,
    MOVE_DELTAS,
    TILE_BOX,
    TILE_FLOOR,
    TILE_LEGEND,
    TILE_PLAYER,
    TILE_TARGET,
    TILE_VOID,
    TILE_WALL,
    TILE_WATER,
    WALKABLE_TILES,
    WIDTH,
    Grid,
    parse_structural_grid,
)
from server.core.solver import SolverError, solve_min_pushes

from . import _grounding_patterns as gp

COORDINATE_LINK_LIMIT = 12
COORDINATE_LINK_TEXT_LIMIT = 220
LINK_KIND_WALK = "walk"
LINK_KIND_PUSH = "push"
LINK_KIND_LOCATE = "locate"
LINK_KINDS: tuple[str, ...] = (LINK_KIND_WALK, LINK_KIND_PUSH, LINK_KIND_LOCATE)
# One box on a 12x10 grid: at most ~14k (box, player) states, a few milliseconds.
PUSH_ROUTE_MAX_STATES = 20_000
PUSH_ROUTE_DEADLINE_SECONDS = 0.5

logger = logging.getLogger(__name__)

_TERRAIN_NOUN_TOKEN = (
    r"(?:墙体?|墙|地板|空地|水域|水(?![平准位面])|"
    r"(?<![A-Za-z0-9_-])(?:(?:a|an|the)\s+)?(?:wall|floor|ground|water)(?![A-Za-z0-9_'’\-]))"
)
_ANY_TILE_TOKEN = (
    r"(?:墙体?|墙|地板|空地|水域|水(?![平准位面])|箱子?|目标点?|玩家|起点|"
    r"(?<![A-Za-z0-9_-])(?:(?:a|an|the)\s+)?"
    r"(?:wall|floor|ground|water|box|crate|target|goal|player|start)(?![A-Za-z0-9_'’\-])|"
    r"#|\.|@|(?<![A-Za-z0-9_-])(?:p|s|t)(?![A-Za-z0-9_'’\-]))"
)
_ANY_COORD_TOKEN = (
    r"(?:[\(（]\s*(?P<row_p>\d{1,2})\s*[,，]\s*(?P<col_p>\d{1,2})\s*[\)）]"
    r"|(?:row|line)\s*(?P<row_e>\d{1,2})\s*,?\s*(?:column|col)\.?\s*(?P<col_e>\d{1,2})"
    r"|第\s*(?P<row_z>\d{1,2})\s*行[\s,，、]*第\s*(?P<col_z>\d{1,2})\s*列)"
)
_NAMED_COORD_TILE_CLAIM_RE = re.compile(
    r"(?:(?:row|line)\s*(?P<row_e>\d{1,2})\s*,?\s*(?:column|col)\.?\s*(?P<col_e>\d{1,2})"
    r"|第\s*(?P<row_z>\d{1,2})\s*行[\s,，、]*第\s*(?P<col_z>\d{1,2})\s*列)\s*"
    r"(?:是|为|属于|is|contains(?:\s+the)?|has)\s*"
    r"(?:(?:(?:a|an|the)\s+)?(?:(?:internal|interior|inner|outer|editable)\s+)?)?"
    rf"(?P<tile>{_ANY_TILE_TOKEN})",
    re.IGNORECASE,
)
_DIRECT_TILE_CLAIM_END_RE = re.compile(
    r"^\s*(?:(?:(?:cell|tile|block|square)\b|格子|格)\s*)?"
    r"(?:$|(?:\b(?:and|but|while|whereas|which|that|so|because|instead|now|currently)\b)"
    r"|(?:而不是|而非|且|并|并且|同时|而|现在|当前|，|,|。|\.|;|；|!|！|\?|？|\)|）))",
    re.IGNORECASE,
)
_VOID_TRANSITION_TO_TERRAIN_RE = re.compile(
    rf"(?:to|into|becomes?|变成|改成|换成|变为)\s*(?P<tile>{_TERRAIN_NOUN_TOKEN})\s*"
    rf"(?:cell|tile|block|area|格子)?\s*(?:at|on|in|位于|在)\s*{_ANY_COORD_TOKEN}",
    re.IGNORECASE,
)
_VOID_COORD_TRANSITION_RE = re.compile(
    rf"{_ANY_COORD_TOKEN}\s*.{{0,24}}?(?:从|由|from)\s*(?:{_TERRAIN_NOUN_TOKEN})\s*"
    rf"(?:变成|改成|换成|变为|to|into|becomes?)\s*(?P<tile>{_TERRAIN_NOUN_TOKEN})",
    re.IGNORECASE,
)
_VOID_TERRAIN_AT_COORD_RE = re.compile(
    rf"(?P<tile>{_TERRAIN_NOUN_TOKEN})\s*(?:cell|tile|block|area|格子)?\s*"
    rf"(?:at|on|in|位于|在)\s*{_ANY_COORD_TOKEN}",
    re.IGNORECASE,
)
_HYPOTHETICAL_CLAUSE_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?:if|when|would|could|might|suppose|hypothetically)(?![A-Za-z0-9_])"
    r"|(?:如果|若|假设|假如)",
    re.IGNORECASE,
)
_REFUSAL_OR_EXTERIOR_CLAUSE_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?:cannot|can't|couldn't|shouldn't|mustn't|won't|unable|invalid|illegal|"
    r"impossible|forbidden|prohibited|void|exterior|outside|beyond)(?![A-Za-z0-9_])"
    r"|(?:无法|不能|不可|禁止|不允许|无效|地图外|外部|外侧|边界外|外墙外|空白)",
    re.IGNORECASE,
)
_EXTERIOR_OR_REMOVAL_PREFIX_RE = re.compile(
    r"(?:\b(?:remov(?:e|ed|ing)|delet(?:e|ed|ing)|clear(?:ed|ing)?|eras(?:e|ed|ing)|"
    r"outside|beyond|past|near|beside|next\s+to|adjacent\s+to|around|facing)\b"
    r"|移除|删除|清除|去掉|外侧|外部|外面|之外|旁|靠近|相邻)\s*"
    r"(?:(?:the|an?|this|that)\s+)?(?:(?:outer|shell|boundary|border|internal|interior)\s+)?$",
    re.IGNORECASE,
)
_TRAILING_RELATION_RE = re.compile(
    r"^\s*(?:(?:is\s+)?(?:nearby|beside|next\s+to|adjacent|outside|beyond|away)\b|"
    r"旁|旁边|边|侧|外|外侧|附近|周围)",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class GroundingIssue:
    """Single deterministic contradiction between model text and the authoritative Grid."""

    code: str
    message: str


@dataclass(frozen=True, slots=True)
class StageMapFacts:
    """Authoritative map facts derived solely from Grid + optional entity bindings."""

    grid: Grid
    entities: dict[str, tuple[int, int]]
    uncertain_entities: frozenset[str]
    water_cells: frozenset[tuple[int, int]]
    editable_internal_walls: tuple[tuple[int, int], ...]

    def to_prompt_dict(self) -> dict[str, Any]:
        return {
            "rows": self.grid.to_rows(),
            "dimensions": {"rows": HEIGHT, "columns": WIDTH},
            "coordinateSystem": "one-based row,column; row 1 is top and column 1 is left",
            "entities": [
                {"id": label, "row": row, "column": col, "identityConfidence": "exact"}
                for label, (row, col) in sorted(self.entities.items())
            ],
            "waterCells": [{"row": r, "column": c} for r, c in sorted(self.water_cells)],
            "editableInternalWallCells": [
                {"row": r, "column": c} for r, c in self.editable_internal_walls
            ],
            "legend": dict(TILE_LEGEND),
        }


def build_stage_facts(
    grid_or_rows: Grid | Sequence[str],
    entity_bindings: Mapping[str, Any] | None = None,
) -> StageMapFacts:
    """Derive authoritative one-based entity coordinates and editable terrain from Grid."""
    grid = parse_structural_grid(grid_or_rows)
    entities: dict[str, tuple[int, int]] = {}
    uncertain: set[str] = set()

    raw_entities = (
        entity_bindings.get("entities") if isinstance(entity_bindings, Mapping) else None
    )
    if isinstance(raw_entities, list) and raw_entities:
        for item in raw_entities:
            if not isinstance(item, Mapping):
                continue
            label = str(item.get("label") or item.get("id") or "").upper()
            if not label:
                continue
            if str(item.get("identityConfidence") or "exact") != "exact":
                uncertain.add(label)
                continue
            row, col = item.get("row"), item.get("column")
            if isinstance(row, int) and isinstance(col, int):
                entities[label] = (row, col)
    else:
        for x, y in grid.find_tiles(TILE_PLAYER):
            entities["P"] = (y + 1, x + 1)
        for idx, (x, y) in enumerate(grid.find_tiles(TILE_BOX), start=1):
            entities[f"B{idx}"] = (y + 1, x + 1)
        for idx, (x, y) in enumerate(grid.find_tiles(TILE_TARGET), start=1):
            entities[f"T{idx}"] = (y + 1, x + 1)

    water_cells = frozenset((y + 1, x + 1) for x, y in grid.find_tiles(TILE_WATER))
    shell = grid.outer_shell()
    editable_walls = tuple(
        (y + 1, x + 1) for x, y in grid.find_tiles(TILE_WALL) if (x, y) not in shell
    )
    return StageMapFacts(
        grid=grid,
        entities=entities,
        uncertain_entities=frozenset(uncertain),
        water_cells=water_cells,
        editable_internal_walls=editable_walls,
    )


def _tile_from_claim(raw: str) -> str | None:
    cleaned = gp.LEADING_ARTICLE_RE.sub("", str(raw or "").strip().casefold())
    return gp.TILE_CLAIM_MAP.get(cleaned)


def _is_non_current_clause(clause: str) -> bool:
    return bool(
        gp.HISTORICAL_RE.search(clause)
        or gp.NON_CURRENT_RE.search(clause)
        or gp.NEGATION_RE.search(clause)
    )


def _extract_coord_from_match(match: re.Match[str]) -> tuple[int, int]:
    groups = match.groupdict()
    for suffix in ("p", "e", "z"):
        row_s, col_s = groups.get(f"row_{suffix}"), groups.get(f"col_{suffix}")
        if row_s is not None and col_s is not None:
            return int(row_s), int(col_s)
    raise ValueError("Unparseable coordinate match")


def verify_grounding(
    text: str,
    grid_or_rows: Grid | Sequence[str],
    entity_bindings: Mapping[str, Any] | None = None,
) -> list[GroundingIssue]:
    """Check explicit current-Stage tile, entity, and relation claims against Grid."""
    value = str(text or "").strip()
    if not value:
        return []
    facts = build_stage_facts(grid_or_rows, entity_bindings)
    issues: list[GroundingIssue] = []

    protected = gp.PROTECT_COORD_COMMA_RE.sub("\x00", value)
    protected = gp.PROTECT_ROW_COL_COMMA_RE.sub(
        lambda m: f"{m.group(1)}\x00 {m.group(2)}", protected
    )
    clauses = [piece.replace("\x00", ",").strip() for piece in gp.CLAUSE_SPLIT_RE.split(protected)]

    for clause in clauses:
        if not clause:
            continue

        flagged_coords: set[tuple[int, int]] = set()
        refusal_or_exterior = bool(
            gp.NEGATION_RE.search(clause) or _REFUSAL_OR_EXTERIOR_CLAUSE_RE.search(clause)
        )
        if not refusal_or_exterior and not _HYPOTHETICAL_CLAUSE_RE.search(clause):
            for pat in (_VOID_TRANSITION_TO_TERRAIN_RE, _VOID_COORD_TRANSITION_RE):
                for m in pat.finditer(clause):
                    prefix = clause[max(0, m.start() - 32) : m.start()]
                    if gp.NEIGHBOR_PREFIX_RE.search(prefix) or _TRAILING_RELATION_RE.search(
                        clause[m.end() :]
                    ):
                        continue
                    row, col = _extract_coord_from_match(m)
                    expected = _tile_from_claim(m.group("tile"))
                    if (row, col) in flagged_coords:
                        continue
                    if not (1 <= row <= HEIGHT and 1 <= col <= WIDTH):
                        flagged_coords.add((row, col))
                        issues.append(
                            GroundingIssue("OUT_OF_BOUNDS", f"({row},{col}) out of bounds.")
                        )
                        continue
                    actual = facts.grid.tile_at(col - 1, row - 1)
                    if expected is not None and actual == TILE_VOID:
                        flagged_coords.add((row, col))
                        msg = f"Claimed ({row},{col}) is {expected!r}, actual is {actual!r} (void)."
                        issues.append(GroundingIssue("VOID_TILE_MISMATCH", msg))

        if _is_non_current_clause(clause):
            continue

        if not refusal_or_exterior:
            for m in _VOID_TERRAIN_AT_COORD_RE.finditer(clause):
                prefix = clause[max(0, m.start() - 32) : m.start()]
                if (
                    gp.NEIGHBOR_PREFIX_RE.search(prefix)
                    or _EXTERIOR_OR_REMOVAL_PREFIX_RE.search(prefix)
                    or _TRAILING_RELATION_RE.search(clause[m.end() :])
                ):
                    continue
                row, col = _extract_coord_from_match(m)
                expected = _tile_from_claim(m.group("tile"))
                if (row, col) in flagged_coords:
                    continue
                if not (1 <= row <= HEIGHT and 1 <= col <= WIDTH):
                    flagged_coords.add((row, col))
                    issues.append(GroundingIssue("OUT_OF_BOUNDS", f"({row},{col}) out of bounds."))
                    continue
                actual = facts.grid.tile_at(col - 1, row - 1)
                if expected is not None and actual == TILE_VOID:
                    flagged_coords.add((row, col))
                    msg = f"Claimed ({row},{col}) is {expected!r}, actual is {actual!r} (void)."
                    issues.append(GroundingIssue("VOID_TILE_MISMATCH", msg))

        for m in gp.COORD_TILE_CLAIM_RE.finditer(clause):
            if gp.NEIGHBOR_PREFIX_RE.search(clause[max(0, m.start() - 24) : m.start()]):
                continue
            row, col, expected = int(m.group(1)), int(m.group(2)), _tile_from_claim(m.group(3))
            if (row, col) in flagged_coords:
                continue
            if not (1 <= row <= HEIGHT and 1 <= col <= WIDTH):
                flagged_coords.add((row, col))
                issues.append(GroundingIssue("OUT_OF_BOUNDS", f"({row},{col}) out of bounds."))
                continue
            actual = facts.grid.tile_at(col - 1, row - 1)
            if expected is not None and actual != expected:
                flagged_coords.add((row, col))
                msg = f"Claimed ({row},{col}) is {expected!r}, actual is {actual!r}."
                issues.append(GroundingIssue("TILE_MISMATCH", msg))

        for m in _NAMED_COORD_TILE_CLAIM_RE.finditer(clause):
            if gp.NEIGHBOR_PREFIX_RE.search(clause[max(0, m.start() - 24) : m.start()]):
                continue
            if not _DIRECT_TILE_CLAIM_END_RE.match(clause[m.end() :]):
                continue
            row, col = _extract_coord_from_match(m)
            expected = _tile_from_claim(m.group("tile"))
            if (row, col) in flagged_coords:
                continue
            if not (1 <= row <= HEIGHT and 1 <= col <= WIDTH):
                flagged_coords.add((row, col))
                issues.append(GroundingIssue("OUT_OF_BOUNDS", f"({row},{col}) out of bounds."))
                continue
            actual = facts.grid.tile_at(col - 1, row - 1)
            if expected is not None and actual != expected:
                flagged_coords.add((row, col))
                msg = f"Claimed ({row},{col}) is {expected!r}, actual is {actual!r}."
                issues.append(GroundingIssue("TILE_MISMATCH", msg))

        for m in gp.COORD_TRANSITION_RE.finditer(clause):
            row, col, before = int(m.group(1)), int(m.group(2)), _tile_from_claim(m.group(3))
            if not (1 <= row <= HEIGHT and 1 <= col <= WIDTH):
                issues.append(GroundingIssue("OUT_OF_BOUNDS", f"({row},{col}) out of bounds."))
                continue
            actual = facts.grid.tile_at(col - 1, row - 1)
            if before is not None and actual != before:
                msg = f"Claimed ({row},{col}) starts as {before!r}, actual is {actual!r}."
                issues.append(GroundingIssue("TRANSITION_SOURCE_MISMATCH", msg))

        for pat in (gp.ENTITY_FORWARD_RE, gp.ENTITY_REVERSE_RE):
            for m in pat.finditer(clause):
                row, col = _extract_coord_from_match(m)
                entity = m.group("entity").upper()
                if entity in {"玩家", "起点"}:
                    entity = "P"
                if entity in facts.uncertain_entities:
                    issues.append(
                        GroundingIssue("ENTITY_IDENTITY_UNCERTAIN", f"{entity} identity not exact.")
                    )
                elif entity not in facts.entities:
                    issues.append(GroundingIssue("UNKNOWN_ENTITY", f"Unknown entity {entity}."))
                elif facts.entities[entity] != (row, col):
                    ar, ac = facts.entities[entity]
                    msg = f"Claimed {entity} at ({row},{col}), actual is ({ar},{ac})."
                    issues.append(GroundingIssue("ENTITY_POSITION_MISMATCH", msg))

        for m in gp.ENTITY_PAIR_PROX_RE.finditer(clause):
            a, b = m.group("first").upper(), m.group("second").upper()
            pa, pb = facts.entities.get(a), facts.entities.get(b)
            if pa and pb and abs(pa[0] - pb[0]) + abs(pa[1] - pb[1]) > 2:
                issues.append(GroundingIssue("PROXIMITY_MISMATCH", f"Claimed {a} near {b}."))

        for pat in (gp.BOX_WATER_FWD_RE, gp.BOX_WATER_REV_RE):
            for m in pat.finditer(clause):
                box = m.group("box").upper()
                pos = facts.entities.get(box)
                if pos and not any(
                    (pos[0] + dy, pos[1] + dx) in facts.water_cells for dx, dy in DIRECTIONS
                ):
                    issues.append(
                        GroundingIssue("WATER_ADJACENCY_MISMATCH", f"Claimed {box} touches water.")
                    )

    return issues


def sanitize_visible_text(text: str | None, language: str = "en") -> str:
    """Clean markdown fences, leaked internal identifiers, and multi-level wording."""
    if text is None:
        return ""
    cleaned = gp.CODE_FENCE_RE.sub("", str(text))
    cleaned = gp.INLINE_CODE_RE.sub(r"\1", cleaned)
    for pattern, zh_label, en_label in gp.INTERNAL_TERM_PATTERNS:
        cleaned = pattern.sub(zh_label if language == "zh-CN" else en_label, cleaned)
    for pattern, replacement in gp.SINGLE_LEVEL_REPLACEMENTS:
        cleaned = pattern.sub(replacement, cleaned)
    cleaned = gp.MULTI_SPACE_RE.sub(" ", cleaned)
    cleaned = gp.LINE_INDENT_RE.sub("\n", cleaned)
    return cleaned.strip()


def validate_visible_language(text: str | None, language: str = "en") -> list[str]:
    """Detect leaked implementation identifiers without brittle English-word allowlists."""
    _ = language
    value = str(text or "")
    if not value:
        return []
    leaked = [
        tok for tok in gp.INTERNAL_IDENT_RE.findall(value) if tok in gp.LEAKED_INTERNAL_TOKENS
    ]
    return [f"Leaked internal identifier: {tok}" for tok in dict.fromkeys(leaked)]


def find_internal_player_terms(text: str | None) -> list[str]:
    """Return internal analysis terms that must not appear in player-facing text."""
    found = gp.PLAYER_TEXT_BANNED_RE.findall(str(text or ""))
    return list(dict.fromkeys(term.strip() for term in found if term.strip()))


def find_applied_edit_claims(text: str | None) -> list[str]:
    """Return wording that claims a map edit was already applied (e.g. '已经移除了')."""
    found = gp.APPLIED_EDIT_CLAIM_RE.findall(str(text or ""))
    return list(dict.fromkeys(term.strip() for term in found if term.strip()))


def _in_bounds(point: tuple[int, int]) -> bool:
    return 1 <= point[0] <= HEIGHT and 1 <= point[1] <= WIDTH


def find_walk_route(
    grid_or_rows: Grid | Sequence[str],
    start: tuple[int, int],
    end: tuple[int, int],
) -> list[tuple[int, int]] | None:
    """Shortest walking route between two 1-based (row, col) cells, or None.

    Walls, water and void block the way; so do boxes, except on the two endpoints.
    """
    if start == end or not _in_bounds(start) or not _in_bounds(end):
        return None
    grid = parse_structural_grid(grid_or_rows)

    def _open(r: int, c: int) -> bool:
        tile = grid.tile_at(c - 1, r - 1)
        return tile in WALKABLE_TILES and (tile != TILE_BOX or (r, c) in {start, end})

    if not _open(*start) or not _open(*end):
        return None
    queue: deque[tuple[int, int]] = deque([start])
    previous: dict[tuple[int, int], tuple[int, int] | None] = {start: None}
    while queue:
        r, c = queue.popleft()
        if (r, c) == end:
            break
        for dx, dy in DIRECTIONS:
            nxt = (r + dy, c + dx)
            if _in_bounds(nxt) and nxt not in previous and _open(*nxt):
                previous[nxt] = (r, c)
                queue.append(nxt)
    if end not in previous:
        return None
    route: list[tuple[int, int]] = []
    cursor: tuple[int, int] | None = end
    while cursor is not None:
        route.append(cursor)
        cursor = previous[cursor]
    route.reverse()
    return route


def route_exists(
    grid_or_rows: Grid | Sequence[str],
    start: tuple[int, int],
    end: tuple[int, int],
) -> bool:
    """BFS walkability check between two 1-based (row, col) endpoints."""
    return find_walk_route(grid_or_rows, start, end) is not None


def find_push_route(
    grid_or_rows: Grid | Sequence[str],
    box: tuple[int, int],
    destination: tuple[int, int],
) -> list[tuple[int, int]] | None:
    """Cells one box really travels when pushed from `box` to `destination`, or None.

    Solved on the current Stage with the player at its current position and only this box
    moving: every other box stays where it is and blocks the way. The route is therefore
    always one the player can push right now, which is not necessarily the wording's own
    route when the text describes a later step of a longer solution.
    """
    if box == destination or not _in_bounds(box) or not _in_bounds(destination):
        return None
    grid = parse_structural_grid(grid_or_rows)
    if grid.tile_at(box[1] - 1, box[0] - 1) != TILE_BOX:
        return None
    if grid.tile_at(destination[1] - 1, destination[0] - 1) not in {TILE_FLOOR, TILE_TARGET}:
        return None
    rows: list[str] = []
    for y, row in enumerate(grid.rows):
        cells: list[str] = []
        for x, tile in enumerate(row):
            here = (y + 1, x + 1)
            if here == destination:
                cells.append(TILE_TARGET)
            elif tile == TILE_BOX and here != box:
                cells.append(TILE_WALL)
            elif tile == TILE_TARGET:
                cells.append(TILE_FLOOR)
            else:
                cells.append(tile)
        rows.append("".join(cells))
    try:
        # Fewest pushes, not fewest player steps: that is the shortest way for the box
        # itself, so the drawn route does not loop where the player would only reposition.
        solved = solve_min_pushes(
            rows, max_states=PUSH_ROUTE_MAX_STATES, deadline_seconds=PUSH_ROUTE_DEADLINE_SECONDS
        )
    except (SolverError, ValueError):
        return None
    if not solved.solvable:
        return None
    player = next(
        (y + 1, x + 1) for y, row in enumerate(rows) for x, tile in enumerate(row)
        if tile == TILE_PLAYER
    )
    route = [box]
    for move in solved.solution:
        dx, dy = MOVE_DELTAS[move]
        player = (player[0] + dy, player[1] + dx)
        if player == route[-1]:
            route.append((player[0] + dy, player[1] + dx))
    return route if route[-1] == destination and len(route) > 1 else None


def _anchor_matches(clause: str, facts: StageMapFacts) -> list[tuple[int, int, tuple[int, int]]]:
    matches: list[tuple[int, int, tuple[int, int]]] = []
    for m in gp.PAREN_COORD_RE.finditer(clause):
        if gp.ENTITY_FROM_PREFIX_RE.search(clause[: m.start()]):
            continue
        r, c = int(m.group(1)), int(m.group(2))
        if 1 <= r <= HEIGHT and 1 <= c <= WIDTH:
            matches.append((m.start(), m.end(), (r, c)))
    for m in gp.ENTITY_ANCHOR_RE.finditer(clause):
        label = m.group(0).upper()
        if label in {"玩家", "起点"}:
            label = "P"
        if label in facts.uncertain_entities:
            return []
        pt = facts.entities.get(label)
        if pt is not None:
            matches.append((m.start(), m.end(), pt))
    matches.sort(key=lambda item: item[0])
    return matches


def _find_free_span(
    body: str, needle: str, occupied: list[tuple[int, int]]
) -> tuple[int, int] | None:
    offset = 0
    while needle:
        start = body.find(needle, offset)
        if start < 0:
            return None
        end = start + len(needle)
        if not any(start < oe and end > os for os, oe in occupied):
            return (start, end)
        offset = start + 1
    return None


def _split_spans(text: str, pattern: re.Pattern[str]) -> list[tuple[int, str]]:
    """Split `text` on `pattern`, keeping each piece's start offset."""
    pieces: list[tuple[int, str]] = []
    start = 0
    for match in pattern.finditer(text):
        if match.end() <= start:
            continue
        pieces.append((start, text[start : match.start()]))
        start = match.end()
    pieces.append((start, text[start:]))
    return pieces


@dataclass(frozen=True, slots=True)
class _AnchorPair:
    """Two neighbouring map anchors inside one clause of the visible body.

    `text` runs from the first anchor to the second one only. `lead` and `tail` are the
    words right before and after it (up to the nearest comma or neighbouring anchor); they
    carry a leading English verb ("push B1 to T1") or a trailing "…被水挡住了".
    """

    text: str
    lead: str
    between: str
    tail: str
    start_pt: tuple[int, int]
    end_pt: tuple[int, int]
    # The anchor right before the pair names the same cell ("B2 must travel from (7,6)"):
    # the start is the subject of the sentence, not a place someone else leaves from.
    start_restated: bool = False


def _anchor_groups(clause: str, facts: StageMapFacts) -> list[tuple[int, int, tuple[int, int]]]:
    """Anchors of a clause, with a label and its own coordinate ("B1 (3,6)") as one anchor."""
    groups: list[tuple[int, int, tuple[int, int]]] = []
    for s_idx, e_idx, pt in _anchor_matches(clause, facts):
        if (
            groups
            and groups[-1][2] == pt
            and gp.ANCHOR_APPOSITION_GAP_RE.fullmatch(clause[groups[-1][1] : s_idx])
        ):
            groups[-1] = (groups[-1][0], max(groups[-1][1], e_idx), pt)
        else:
            groups.append((s_idx, e_idx, pt))
    return groups


def _anchor_pairs(visible: str, facts: StageMapFacts) -> list[_AnchorPair]:
    """Every pair of neighbouring distinct anchors per clause, in reading order."""
    pairs: list[_AnchorPair] = []
    for _, sentence in _split_spans(visible, gp.SENTENCE_SPLIT_RE):
        for _, clause in _split_spans(sentence, gp.ROUTE_CLAUSE_SPLIT_RE):
            if not clause.strip():
                continue
            groups = _anchor_groups(clause, facts)
            for idx, (left, right) in enumerate(zip(groups, groups[1:], strict=False)):
                if left[2] == right[2]:
                    continue
                text = clause[left[0] : right[1]]
                if "\n" in text or "\r" in text or len(text) > COORDINATE_LINK_TEXT_LIMIT:
                    continue
                lead_from = groups[idx - 1][1] if idx > 0 else 0
                tail_to = groups[idx + 2][0] if idx + 2 < len(groups) else len(clause)
                pairs.append(
                    _AnchorPair(
                        text=text,
                        lead=gp.LINK_CONTEXT_BREAK_RE.split(clause[lead_from : left[0]])[-1],
                        between=clause[left[1] : right[0]],
                        tail=gp.LINK_CONTEXT_BREAK_RE.split(clause[right[1] : tail_to])[0],
                        start_pt=left[2],
                        end_pt=right[2],
                        start_restated=idx > 0 and groups[idx - 1][2] == left[2],
                    )
                )
    return pairs


def _resolve_link_kind(
    pair: _AnchorPair, facts: StageMapFacts
) -> tuple[str, list[tuple[int, int]] | None]:
    """Decide what a link shows on the map: (kind, route cells or None).

    - `push`: the link starts on a box, the wording moves it and the box really can be
      pushed there now. A box never walks: "B1 needs to reach T1" is a push, so a link
      whose subject is a box is a push route or, failing that, only marks the two cells.
    - `walk`: the wording walks and the cells are connected on foot. This includes
      walking away from a box ("walk from B2 to T2", "从 B2 走到 T2"): the box is only
      where the player sets off, and nothing in the wording pushes it.
    - `locate`: everything else, including wording that says the way is blocked, any
      route that does not exist, and a pair whose two anchors sit on different sides of
      a comma. Such a pair often joins two unrelated places ("… to T1 to loop around its
      northern edge, and reaching T2 …"), so it keeps its link but never draws an arrow.
      It only marks the two cells and never claims a route.
    """
    # The comma inside a restated coordinate ("B2 … from (8,5) east to T2") is not a break.
    if gp.LINK_CONTEXT_BREAK_RE.search(gp.PROTECT_COORD_COMMA_RE.sub("", pair.between)):
        return LINK_KIND_LOCATE, None
    if gp.ROUTE_BLOCKED_RE.search(f"{pair.lead}{pair.between}{pair.tail}"):
        return LINK_KIND_LOCATE, None
    action = f"{pair.lead}{pair.between}"
    start_tile = facts.grid.tile_at(pair.start_pt[1] - 1, pair.start_pt[0] - 1)
    pushes, walks = gp.PUSH_VERB_RE.search(action), gp.WALK_VERB_RE.search(action)
    if start_tile == TILE_BOX:
        leaves_from_box = (
            walks
            and not pushes
            and not pair.start_restated
            and gp.DEPARTURE_BEFORE_ANCHOR_RE.search(pair.lead)
        )
        if not leaves_from_box:
            if not (pushes or walks):
                return LINK_KIND_LOCATE, None
            route = find_push_route(facts.grid, pair.start_pt, pair.end_pt)
            return (LINK_KIND_PUSH, route) if route else (LINK_KIND_LOCATE, None)
    if walks:
        route = find_walk_route(facts.grid, pair.start_pt, pair.end_pt)
        return (LINK_KIND_WALK, route) if route else (LINK_KIND_LOCATE, None)
    return LINK_KIND_LOCATE, None


def _link_record(
    text: str,
    start_pt: tuple[int, int],
    end_pt: tuple[int, int],
    kind: str,
    route: list[tuple[int, int]] | None,
) -> dict[str, Any]:
    record: dict[str, Any] = {
        "text": text,
        "from": {"row": start_pt[0], "column": start_pt[1]},
        "to": {"row": end_pt[0], "column": end_pt[1]},
        "kind": kind,
    }
    if route:
        record["path"] = [[row, column] for row, column in route]
    return record


def _link_point(raw: Any) -> tuple[int, int] | None:
    if not isinstance(raw, Mapping):
        return None
    row, column = raw.get("row"), raw.get("column")
    if isinstance(row, bool) or isinstance(column, bool):
        return None
    if isinstance(row, int) and isinstance(column, int):
        return (row, column)
    return None


def extract_coordinate_links(
    body: str,
    grid_or_rows: Grid | Sequence[str],
    entity_bindings: Mapping[str, Any] | None = None,
    *,
    limit: int = COORDINATE_LINK_LIMIT,
) -> list[dict[str, Any]]:
    """Derive map links from validated visible prose (the model no longer emits them).

    A link is two distinct map anchors in one clause joined by a movement connector. Its
    `kind` says what the map shows for it (see `_resolve_link_kind`); `walk` and `push`
    links carry the verified route as `path`. This runs only after the body passed its own
    validation and never raises a model-retryable error.
    """
    visible = str(body or "")
    if not visible.strip():
        return []
    facts = build_stage_facts(grid_or_rows, entity_bindings)
    accepted: list[dict[str, Any]] = []
    occupied: list[tuple[int, int]] = []
    seen: set[tuple[str, tuple[int, int], tuple[int, int]]] = set()
    for pair in _anchor_pairs(visible, facts):
        if len(accepted) >= limit:
            break
        if gp.STATIC_BETWEEN_RE.search(pair.between) or not gp.MOVEMENT_RE.search(pair.between):
            continue
        key = (pair.text, pair.start_pt, pair.end_pt)
        if key in seen:
            continue
        span = _find_free_span(visible, pair.text, occupied)
        if span is None:
            continue
        kind, route = _resolve_link_kind(pair, facts)
        occupied.append(span)
        seen.add(key)
        accepted.append(_link_record(pair.text, pair.start_pt, pair.end_pt, kind, route))
    return accepted


def project_coordinate_links(
    body: str,
    grid_or_rows: Grid | Sequence[str],
    source_links: Sequence[Mapping[str, Any]] | None,
    entity_bindings: Mapping[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Carry the source turn's links over to a translated body.

    Links are decided once, on the original text. A translation keeps map labels (P, B1,
    T1) and coordinates unchanged, so each source link is re-anchored on the pair of the
    same two anchors in the translated body and keeps every other field of the source
    link. Among several such pairs the one that reads like the source link wins: same
    direction and a movement connector first, then same direction, then either order.
    A link whose pair cannot be found is left out; nothing here can fail a translation.
    """
    visible = str(body or "")
    links = [link for link in (source_links or ()) if isinstance(link, Mapping)]
    if not visible.strip() or not links:
        return []
    facts = build_stage_facts(grid_or_rows, entity_bindings)
    pairs = _anchor_pairs(visible, facts)
    moving = [
        bool(gp.MOVEMENT_RE.search(pair.between)) and not gp.STATIC_BETWEEN_RE.search(pair.between)
        for pair in pairs
    ]
    used: set[int] = set()
    occupied: list[tuple[int, int]] = []
    projected: list[dict[str, Any]] = []
    for link in links:
        start, end = _link_point(link.get("from")), _link_point(link.get("to"))
        if start is None or end is None or start == end:
            continue

        def rank(idx: int, start=start, end=end) -> int | None:
            pair = pairs[idx]
            if (pair.start_pt, pair.end_pt) == (start, end):
                return 0 if moving[idx] else 1
            return 2 if (pair.start_pt, pair.end_pt) == (end, start) else None

        candidates = sorted(
            (idx for idx in range(len(pairs)) if idx not in used and rank(idx) is not None),
            key=lambda idx: (rank(idx), idx),
        )
        for idx in candidates:
            span = _find_free_span(visible, pairs[idx].text, occupied)
            if span is None:
                continue
            used.add(idx)
            occupied.append(span)
            projected.append({**dict(link), "text": pairs[idx].text})
            break
    return projected


def safe_extract_coordinate_links(
    body: str,
    grid_or_rows: Grid | Sequence[str],
    entity_bindings: Mapping[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], bool]:
    """`extract_coordinate_links` for a reply that is already validated.

    Links are an optional decoration: any failure here is logged with its traceback and
    reported as `(no links, True)` so the caller still delivers the body and records the
    failure in its audit payload instead of retrying the model.
    """
    try:
        return extract_coordinate_links(body, grid_or_rows, entity_bindings), False
    except Exception:
        logger.exception("Coordinate link extraction failed; delivering the reply without links")
        return [], True


def coordinate_link_stats(links: Sequence[Any], *, error: bool) -> dict[str, Any]:
    """Counts-only audit record of a reply's links (no text, no coordinates)."""
    kinds = dict.fromkeys(LINK_KINDS, 0)
    for link in links:
        kind = link.get("kind") if isinstance(link, Mapping) else None
        if kind in kinds:
            kinds[kind] += 1
    return {"count": len(links), "error": bool(error), "kinds": kinds}
