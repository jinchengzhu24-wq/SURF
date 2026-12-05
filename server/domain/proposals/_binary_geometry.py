"""Map geometry shared by binary promise checks, preconditions and templates."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from server.domain.blueprints import GRID_HEIGHT, GRID_WIDTH

from .models import _WALKABLE_TILES


def _focus_cells(
    rows: Sequence[str],
    focus: Mapping[str, Any] | None,
) -> list[tuple[int, int, str]]:
    return [
        (y, x, tile)
        for y, row in enumerate(rows)
        for x, tile in enumerate(row)
        if focus is None
        or max(abs(y + 1 - focus["row"]), abs(x + 1 - focus["column"])) <= focus["radius"]
    ]


def _corridor_span(rows: Sequence[str], row: int, col: int, axis: str) -> int:
    y, x = row - 1, col - 1
    if rows[y][x] not in _WALKABLE_TILES:
        return 0
    dx, dy = (1, 0) if axis == "horizontal" else (0, 1)
    size = 1
    for sign in (-1, 1):
        a, b = x + sign * dx, y + sign * dy
        while 0 <= a < GRID_WIDTH and 0 <= b < GRID_HEIGHT and rows[b][a] in _WALKABLE_TILES:
            size += 1
            a, b = a + sign * dx, b + sign * dy
    return size


def corridor_candidates(rows: Sequence[str], limit: int = 2) -> list[tuple[int, int, str]]:
    """Walkable 1-based cells whose narrow cross-section satisfies widen_corridor geometry.

    Same geometry as `check_promises` (0 < width < length, length >= 3), narrowest first.
    """
    found: list[tuple[int, int, int, int, str]] = []
    for row in range(2, GRID_HEIGHT):
        for col in range(2, GRID_WIDTH):
            for axis in ("vertical", "horizontal"):
                width = _corridor_span(rows, row, col, axis)
                if width == 0:
                    continue
                along = _corridor_span(
                    rows, row, col, "horizontal" if axis == "vertical" else "vertical"
                )
                if along >= 3 and width < along:
                    found.append((width, -along, row, col, axis))
    found.sort()
    picked: list[tuple[int, int, str]] = []
    for _, _, row, col, axis in found:
        if all(abs(row - r) + abs(col - c) > 2 for r, c, _ in picked):
            picked.append((row, col, axis))
        if len(picked) >= limit:
            break
    return picked


def narrowable_corridor_candidates(
    rows: Sequence[str], limit: int = 2
) -> list[tuple[int, int, str]]:
    """Corridor cells that can be narrowed: same geometry as `corridor_candidates`
    (width < length, length >= 3) with a cross-section at least 2 cells wide, so one added
    tile still leaves the cell walkable. Narrowest such corridor first; `corridor_candidates`
    itself is unchanged (it bounds the widen_corridor templates)."""
    found: list[tuple[int, int, int, int, str]] = []
    for row in range(2, GRID_HEIGHT):
        for col in range(2, GRID_WIDTH):
            for axis in ("vertical", "horizontal"):
                width = _corridor_span(rows, row, col, axis)
                if width < 2:
                    continue
                along = _corridor_span(
                    rows, row, col, "horizontal" if axis == "vertical" else "vertical"
                )
                if along >= 3 and width < along:
                    found.append((width, -along, row, col, axis))
    found.sort()
    picked: list[tuple[int, int, str]] = []
    for _, _, row, col, axis in found:
        if all(abs(row - r) + abs(col - c) > 2 for r, c, _ in picked):
            picked.append((row, col, axis))
        if len(picked) >= limit:
            break
    return picked


def corridor_section_run(
    base: Sequence[str],
    candidate: Sequence[str],
    row: int,
    col: int,
    axis: str,
    *,
    widen: bool,
) -> int:
    """Consecutive cross-sections, through (row, col) along the travel direction, whose width
    changed by at least one cell the requested way (0 when the promised section did not).

    `axis` is the cross-section axis (as in widen_corridor); the neighbouring sections lie one
    cell away perpendicular to it. Widening needs a walkable section in `base` that is wider
    in `candidate`; narrowing needs a section at least 2 wide in `base` that is narrower in
    `candidate` and still walkable.
    """

    def changed(r: int, c: int) -> bool:
        if not (1 <= r <= len(base) and 1 <= c <= len(base[0])):
            return False
        before = _corridor_span(base, r, c, axis)
        after = _corridor_span(candidate, r, c, axis)
        if widen:
            return before > 0 and after > before
        return before >= 2 and 0 < after < before

    if not changed(row, col):
        return 0
    dr, dc = (0, 1) if axis == "vertical" else (1, 0)
    run = 1
    for sign in (-1, 1):
        r, c = row + sign * dr, col + sign * dc
        while changed(r, c):
            run += 1
            r, c = r + sign * dr, c + sign * dc
    return run
