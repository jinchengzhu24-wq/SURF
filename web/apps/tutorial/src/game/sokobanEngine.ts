export interface Pos {
  x: number;
  y: number;
}

export type Direction = "up" | "down" | "left" | "right";

export type MoveOutcome =
  | "moved"
  | "pushed"
  | "bumped_wall"
  | "bumped_water"
  | "bumped_box";

export interface BoxEntity {
  id: number;
  x: number;
  y: number;
}

export interface GameState {
  width: number;
  height: number;
  walls: Set<string>;
  waters: Set<string>;
  targets: Set<string>;
  player: Pos;
  facing: "left" | "right";
  boxes: BoxEntity[];
  steps: number;
  pushes: number;
  won: boolean;
  stuck: boolean;
}

export interface EditorValidation {
  ok: boolean;
  reason:
    | "ok"
    | "outer_open"
    | "water_below_wall"
    | "player_count"
    | "box_target_mismatch"
    | "unsolvable";
  players: number;
  boxes: number;
  targets: number;
  minSteps?: number;
}

export interface BfsResult {
  solvable: boolean;
  steps: number;
  pushes: number;
}

export interface StepResult {
  next: GameState;
  outcome: MoveOutcome;
  pushedBoxId?: number;
  landedOnTarget?: boolean;
}

const DIRECTION_DELTAS: Record<Direction, Pos> = {
  up: { x: 0, y: -1 },
  down: { x: 0, y: 1 },
  left: { x: -1, y: 0 },
  right: { x: 1, y: 0 },
};

const ALL_DIRECTIONS: readonly Pos[] = [
  { x: 1, y: 0 },
  { x: -1, y: 0 },
  { x: 0, y: 1 },
  { x: 0, y: -1 },
];

export function coordKey(x: number, y: number): string {
  return `${x},${y}`;
}

function encodeBoxes(boxes: readonly Pos[]): string {
  return boxes
    .map((b) => `${b.x},${b.y}`)
    .sort()
    .join(";");
}

function areAllBoxesOnTargets(
  boxes: readonly Pos[],
  targets: ReadonlySet<string>,
): boolean {
  if (boxes.length === 0 || boxes.length !== targets.size) return false;
  return boxes.every((box) => targets.has(coordKey(box.x, box.y)));
}

/**
 * Parses a rectangular ASCII Sokoban map into a playable GameState.
 */
export function parseMap(rows: readonly string[]): GameState {
  const height = rows.length;
  const width = rows.reduce((max, row) => Math.max(max, row.length), 0);
  const walls = new Set<string>();
  const waters = new Set<string>();
  const targets = new Set<string>();
  const boxes: BoxEntity[] = [];
  let player: Pos = { x: 1, y: 1 };
  let nextBoxId = 1;

  for (let y = 0; y < height; y += 1) {
    const row = rows[y] ?? "";
    for (let x = 0; x < width; x += 1) {
      const tile = row[x] ?? ".";
      const key = coordKey(x, y);
      if (tile === "#") {
        walls.add(key);
      } else if (tile === "@") {
        waters.add(key);
      } else if (tile === "t") {
        targets.add(key);
      } else if (tile === "s") {
        boxes.push({ id: nextBoxId, x, y });
        nextBoxId += 1;
      } else if (tile === "p") {
        player = { x, y };
      }
    }
  }

  const won = areAllBoxesOnTargets(boxes, targets);
  const stuck = won
    ? false
    : !solveGameStateBfs(width, height, walls, waters, targets, player, boxes)
        .solvable;

  return {
    width,
    height,
    walls,
    waters,
    targets,
    player,
    facing: "right",
    boxes,
    steps: 0,
    pushes: 0,
    won,
    stuck,
  };
}

/**
 * Exact BFS over (playerPos, sortedBoxCoords) to check solvability and minimum steps.
 */
export function solveGameStateBfs(
  width: number,
  height: number,
  walls: ReadonlySet<string>,
  waters: ReadonlySet<string>,
  targets: ReadonlySet<string>,
  player: Pos,
  boxes: readonly Pos[],
  maxStates = 6000,
): BfsResult {
  if (boxes.length === 0 || targets.size !== boxes.length) {
    return { solvable: false, steps: -1, pushes: -1 };
  }
  if (areAllBoxesOnTargets(boxes, targets)) {
    return { solvable: true, steps: 0, pushes: 0 };
  }

  interface QueueNode {
    px: number;
    py: number;
    boxes: Pos[];
    steps: number;
    pushes: number;
  }

  const startBoxes = boxes.map((b) => ({ x: b.x, y: b.y }));
  const seen = new Set<string>();
  seen.add(`${player.x},${player.y}|${encodeBoxes(startBoxes)}`);

  const queue: QueueNode[] = [
    { px: player.x, py: player.y, boxes: startBoxes, steps: 0, pushes: 0 },
  ];

  let head = 0;
  while (head < queue.length && seen.size <= maxStates) {
    const cur = queue[head];
    head += 1;

    for (const delta of ALL_DIRECTIONS) {
      const nx = cur.px + delta.x;
      const ny = cur.py + delta.y;
      if (nx < 0 || nx >= width || ny < 0 || ny >= height) continue;
      const nextKey = coordKey(nx, ny);
      if (walls.has(nextKey) || waters.has(nextKey)) continue;

      const boxIdx = cur.boxes.findIndex((b) => b.x === nx && b.y === ny);
      if (boxIdx !== -1) {
        const bx = nx + delta.x;
        const by = ny + delta.y;
        if (bx < 0 || bx >= width || by < 0 || by >= height) continue;
        const beyondKey = coordKey(bx, by);
        if (walls.has(beyondKey) || waters.has(beyondKey)) continue;
        if (cur.boxes.some((b) => b.x === bx && b.y === by)) continue;

        const nextBoxes = cur.boxes.map((b, idx) =>
          idx === boxIdx ? { x: bx, y: by } : b,
        );
        const nextSteps = cur.steps + 1;
        const nextPushes = cur.pushes + 1;

        if (areAllBoxesOnTargets(nextBoxes, targets)) {
          return { solvable: true, steps: nextSteps, pushes: nextPushes };
        }

        const stateHash = `${nx},${ny}|${encodeBoxes(nextBoxes)}`;
        if (!seen.has(stateHash)) {
          seen.add(stateHash);
          queue.push({
            px: nx,
            py: ny,
            boxes: nextBoxes,
            steps: nextSteps,
            pushes: nextPushes,
          });
        }
      } else {
        const stateHash = `${nx},${ny}|${encodeBoxes(cur.boxes)}`;
        if (!seen.has(stateHash)) {
          seen.add(stateHash);
          queue.push({
            px: nx,
            py: ny,
            boxes: cur.boxes,
            steps: cur.steps + 1,
            pushes: cur.pushes,
          });
        }
      }
    }
  }

  return { solvable: false, steps: -1, pushes: -1 };
}

/**
 * Convenience BFS solver directly from ASCII map rows.
 */
export function solveMapBfs(
  rows: readonly string[],
  maxStates = 6000,
): BfsResult {
  const height = rows.length;
  const width = rows.reduce((max, row) => Math.max(max, row.length), 0);
  const walls = new Set<string>();
  const waters = new Set<string>();
  const targets = new Set<string>();
  const boxes: Pos[] = [];
  let player: Pos | null = null;

  for (let y = 0; y < height; y += 1) {
    const row = rows[y] ?? "";
    for (let x = 0; x < width; x += 1) {
      const tile = row[x] ?? ".";
      const key = coordKey(x, y);
      if (tile === "#") walls.add(key);
      else if (tile === "@") waters.add(key);
      else if (tile === "t") targets.add(key);
      else if (tile === "s") boxes.push({ x, y });
      else if (tile === "p") player = { x, y };
    }
  }

  if (!player) {
    return { solvable: false, steps: -1, pushes: -1 };
  }

  return solveGameStateBfs(
    width,
    height,
    walls,
    waters,
    targets,
    player,
    boxes,
    maxStates,
  );
}

/**
 * Advances one movement step, preserving box IDs for smooth CSS transitions.
 */
export function stepGame(state: GameState, dir: Direction): StepResult {
  const facing: "left" | "right" =
    dir === "left" ? "left" : dir === "right" ? "right" : state.facing;

  if (state.won) {
    return { next: { ...state, facing }, outcome: "bumped_wall" };
  }

  const delta = DIRECTION_DELTAS[dir];
  const nx = state.player.x + delta.x;
  const ny = state.player.y + delta.y;
  const nextKey = coordKey(nx, ny);

  if (
    nx < 0 ||
    nx >= state.width ||
    ny < 0 ||
    ny >= state.height ||
    state.walls.has(nextKey)
  ) {
    return { next: { ...state, facing }, outcome: "bumped_wall" };
  }

  if (state.waters.has(nextKey)) {
    return { next: { ...state, facing }, outcome: "bumped_water" };
  }

  const boxIndex = state.boxes.findIndex((b) => b.x === nx && b.y === ny);
  if (boxIndex !== -1) {
    const pushedBox = state.boxes[boxIndex];
    const bx = nx + delta.x;
    const by = ny + delta.y;
    const beyondKey = coordKey(bx, by);

    if (
      bx < 0 ||
      bx >= state.width ||
      by < 0 ||
      by >= state.height ||
      state.walls.has(beyondKey)
    ) {
      return { next: { ...state, facing }, outcome: "bumped_wall" };
    }
    if (state.waters.has(beyondKey)) {
      return { next: { ...state, facing }, outcome: "bumped_water" };
    }
    if (state.boxes.some((b) => b.x === bx && b.y === by)) {
      return { next: { ...state, facing }, outcome: "bumped_box" };
    }

    const nextBoxes = state.boxes.map((b, idx) =>
      idx === boxIndex ? { ...b, x: bx, y: by } : b,
    );
    const nextPlayer = { x: nx, y: ny };
    const won = areAllBoxesOnTargets(nextBoxes, state.targets);
    const landedOnTarget = state.targets.has(beyondKey);
    const stuck = won
      ? false
      : !solveGameStateBfs(
          state.width,
          state.height,
          state.walls,
          state.waters,
          state.targets,
          nextPlayer,
          nextBoxes,
        ).solvable;

    return {
      next: {
        ...state,
        player: nextPlayer,
        facing,
        boxes: nextBoxes,
        steps: state.steps + 1,
        pushes: state.pushes + 1,
        won,
        stuck,
      },
      outcome: "pushed",
      pushedBoxId: pushedBox.id,
      landedOnTarget,
    };
  }

  return {
    next: {
      ...state,
      player: { x: nx, y: ny },
      facing,
      steps: state.steps + 1,
    },
    outcome: "moved",
  };
}

/**
 * Returns every coordinate whose tile differs between baseRows and targetRows.
 */
export function computeDiffCoords(
  baseRows: readonly string[],
  targetRows: readonly string[],
): Pos[] {
  const height = Math.max(baseRows.length, targetRows.length);
  const diff: Pos[] = [];
  for (let y = 0; y < height; y += 1) {
    const a = baseRows[y] ?? "";
    const b = targetRows[y] ?? "";
    const width = Math.max(a.length, b.length);
    for (let x = 0; x < width; x += 1) {
      if ((a[x] ?? ".") !== (b[x] ?? ".")) {
        diff.push({ x, y });
      }
    }
  }
  return diff;
}

/**
 * Applies a brush tile at (x, y); placing 'p' moves the existing player cleanly.
 */
export function applyBrushTile(
  rows: readonly string[],
  x: number,
  y: number,
  tile: string,
): string[] {
  if (y < 0 || y >= rows.length) return [...rows];
  const rowLen = rows[y].length;
  if (x < 0 || x >= rowLen) return [...rows];

  return rows.map((row, rowIdx) => {
    let nextRow = tile === "p" ? row.replaceAll("p", ".") : row;
    if (rowIdx === y) {
      nextRow = nextRow.slice(0, x) + tile + nextRow.slice(x + 1);
    }
    return nextRow;
  });
}

/**
 * Validates outer wall seal, entity counts, and BFS solvability for editor maps.
 */
export function validateEditorMap(rows: readonly string[]): EditorValidation {
  const height = rows.length;
  const width = rows[0]?.length ?? 0;
  let outerOpen = false;
  let waterBelowWall = false;
  let players = 0;
  let boxes = 0;
  let targets = 0;

  for (let y = 0; y < height; y += 1) {
    const row = rows[y] ?? "";
    for (let x = 0; x < width; x += 1) {
      const ch = row[x] ?? ".";
      if (
        (y === 0 || y === height - 1 || x === 0 || x === width - 1) &&
        ch !== "#"
      ) {
        outerOpen = true;
      }
      if (ch === "@" && y > 0 && (rows[y - 1]?.[x] ?? ".") === "#") {
        waterBelowWall = true;
      }
      if (ch === "p") players += 1;
      else if (ch === "s") boxes += 1;
      else if (ch === "t") targets += 1;
    }
  }

  if (outerOpen) {
    return { ok: false, reason: "outer_open", players, boxes, targets };
  }
  if (waterBelowWall) {
    return { ok: false, reason: "water_below_wall", players, boxes, targets };
  }
  if (players !== 1) {
    return { ok: false, reason: "player_count", players, boxes, targets };
  }
  if (boxes < 1 || boxes > 2 || boxes !== targets) {
    return {
      ok: false,
      reason: "box_target_mismatch",
      players,
      boxes,
      targets,
    };
  }

  const solved = solveMapBfs(rows);
  if (!solved.solvable) {
    return { ok: false, reason: "unsolvable", players, boxes, targets };
  }

  return {
    ok: true,
    reason: "ok",
    players,
    boxes,
    targets,
    minSteps: solved.steps,
  };
}
