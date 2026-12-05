"""Space features of a Sokoban map (pure functions, no dependencies).

Walkable tiles are floor, player, box and target (". p s t"); walls and water both block
movement, exactly like `server.core.grid.WALKABLE_TILES` and the solver.

- floorCells: walkable cells.
- openBlocks: 2x2 windows whose four cells are all walkable (how "open" the map feels).
- corridorCells: walkable cells whose walkable neighbours are exactly one opposite pair
  (only left+right, or only up+down) — the inside of a one-tile-wide passage.
- deadEnds: walkable cells with exactly one walkable neighbour.
"""

from __future__ import annotations

from collections.abc import Sequence

SPACE_WALKABLE = frozenset(".pst")
SPACE_METRICS: tuple[str, ...] = ("floorCells", "openBlocks", "corridorCells", "deadEnds")


def _walkable(rows: Sequence[str], x: int, y: int) -> bool:
    return 0 <= y < len(rows) and 0 <= x < len(rows[y]) and rows[y][x] in SPACE_WALKABLE


def open_block_count(rows: Sequence[str]) -> int:
    return sum(
        1
        for y in range(len(rows) - 1)
        for x in range(len(rows[y]) - 1)
        if _walkable(rows, x, y)
        and _walkable(rows, x + 1, y)
        and _walkable(rows, x, y + 1)
        and _walkable(rows, x + 1, y + 1)
    )


def is_corridor_cell(rows: Sequence[str], x: int, y: int) -> bool:
    if not _walkable(rows, x, y):
        return False
    left, right = _walkable(rows, x - 1, y), _walkable(rows, x + 1, y)
    up, down = _walkable(rows, x, y - 1), _walkable(rows, x, y + 1)
    return (left and right and not up and not down) or (up and down and not left and not right)


def space_features(rows: Sequence[str]) -> dict[str, int]:
    floor = corridor = dead_ends = 0
    for y, row in enumerate(rows):
        for x, tile in enumerate(row):
            if tile not in SPACE_WALKABLE:
                continue
            floor += 1
            neighbours = sum(
                _walkable(rows, x + dx, y + dy) for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))
            )
            if neighbours == 1:
                dead_ends += 1
            if is_corridor_cell(rows, x, y):
                corridor += 1
    return {
        "floorCells": floor,
        "openBlocks": open_block_count(rows),
        "corridorCells": corridor,
        "deadEnds": dead_ends,
    }


__all__ = [
    "SPACE_METRICS",
    "SPACE_WALKABLE",
    "is_corridor_cell",
    "open_block_count",
    "space_features",
]
