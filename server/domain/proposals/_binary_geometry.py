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
