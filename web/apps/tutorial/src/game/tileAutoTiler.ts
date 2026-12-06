export interface TileSpriteCoord {
  col: number;
  row: number;
  imageUrl?: string;
}

export interface ResolvedCellSprites {
  base: TileSpriteCoord;
  upper?: TileSpriteCoord;
}

export interface AutoTileGridContext {
  width: number;
  height: number;
  isWall: (x: number, y: number) => boolean;
  isWater: (x: number, y: number) => boolean;
}

export const TILESET_WALL_DEFAULT: TileSpriteCoord = { col: 0, row: 0 }; // tileset_0
export const TILESET_WALL_CORNER_E_SE: TileSpriteCoord = { col: 1, row: 0 }; // tileset_1
export const TILESET_WALL_VERTICAL: TileSpriteCoord = { col: 2, row: 0 }; // tileset_2
export const TILESET_WALL_INTERNAL: TileSpriteCoord = { col: 3, row: 4 }; // tileset_23

export const TILESET_GROUND: TileSpriteCoord = { col: 0, row: 1 }; // tileset_5
export const TILESET_GROUND_RIGHT_WALL: TileSpriteCoord = { col: 1, row: 1 }; // tileset_6

export const TILESET_WATER_TOP_GROUND: TileSpriteCoord = { col: 0, row: 2 }; // tileset_10
export const TILESET_WATER_TOP_GROUND_RIGHT_WALL: TileSpriteCoord = {
  col: 1,
  row: 2,
}; // tileset_11
export const TILESET_WATER: TileSpriteCoord = { col: 0, row: 3 }; // tileset_15
export const TILESET_WATER_RIGHT_WALL: TileSpriteCoord = { col: 1, row: 3 }; // tileset_16
export const TILESET_WATER_TOP_WALL: TileSpriteCoord = {
  col: 0,
  row: 0,
  imageUrl: "/tutorial/assets/water_top_wall.png",
};
export const TILESET_WATER_TOP_WALL_RIGHT_WALL: TileSpriteCoord = {
  col: 0,
  row: 0,
  imageUrl: "/tutorial/assets/water_top_wall_right_shadow.png",
};

export const TILESET_TARGET_IDLE: TileSpriteCoord = { col: 3, row: 0 }; // tileset_3
export const TILESET_TARGET_OCCUPIED: TileSpriteCoord = { col: 4, row: 0 }; // tileset_4
export const TILESET_BOX_IDLE: TileSpriteCoord = { col: 0, row: 4 }; // tileset_20
export const TILESET_BOX_ON_TARGET: TileSpriteCoord = { col: 2, row: 4 }; // tileset_22

function inBounds(x: number, y: number, width: number, height: number): boolean {
  return x >= 0 && x < width && y >= 0 && y < height;
}

function isGroundCell(x: number, y: number, ctx: AutoTileGridContext): boolean {
  return (
    inBounds(x, y, ctx.width, ctx.height) &&
    !ctx.isWall(x, y) &&
    !ctx.isWater(x, y)
  );
}

function hasTilesAround(
  x: number,
  y: number,
  width: number,
  height: number,
): boolean {
  for (let dy = -1; dy <= 1; dy += 1) {
    for (let dx = -1; dx <= 1; dx += 1) {
      if (dx === 0 && dy === 0) continue;
      if (!inBounds(x + dx, y + dy, width, height)) {
        return false;
      }
    }
  }
  return true;
}

function isSurroundedWallCell(
  x: number,
  y: number,
  ctx: AutoTileGridContext,
): boolean {
  return (
    inBounds(x, y, ctx.width, ctx.height) &&
    ctx.isWall(x, y) &&
    hasTilesAround(x, y, ctx.width, ctx.height) &&
    !(inBounds(x, y + 1, ctx.width, ctx.height) && ctx.isWater(x, y + 1))
  );
}

function isRuleWallCell(
  x: number,
  y: number,
  ctx: AutoTileGridContext,
): boolean {
  return (
    inBounds(x, y, ctx.width, ctx.height) &&
    ctx.isWall(x, y) &&
    !isSurroundedWallCell(x, y, ctx)
  );
}

/**
 * Replicates Unity LevelLoader + LevelData + Wall.asset autotiling rules on tileset.png.
 * RuleTile only matches neighbor RuleTile walls (excluding surrounded internal pillars).
 */
export function resolveTileSprites(
  x: number,
  y: number,
  ctx: AutoTileGridContext,
): ResolvedCellSprites {
  const rightWall =
    inBounds(x + 1, y, ctx.width, ctx.height) && ctx.isWall(x + 1, y);

  if (ctx.isWall(x, y)) {
    if (isSurroundedWallCell(x, y, ctx)) {
      return {
        base: rightWall ? TILESET_GROUND_RIGHT_WALL : TILESET_GROUND,
        upper: TILESET_WALL_INTERNAL,
      };
    }

    const northWall = isRuleWallCell(x, y - 1, ctx);
    const southWall = isRuleWallCell(x, y + 1, ctx);
    const eastRuleWall = isRuleWallCell(x + 1, y, ctx);
    const southEastRuleWall = isRuleWallCell(x + 1, y + 1, ctx);

    // Wall.asset RuleTile priority:
    // 1) No north wall and no south wall -> tileset_0
    if (!northWall && !southWall) {
      return { base: TILESET_WALL_DEFAULT };
    }
    // 0) East wall and South-East wall -> tileset_1
    if (eastRuleWall && southEastRuleWall) {
      return { base: TILESET_WALL_CORNER_E_SE };
    }
    // 2) South wall -> tileset_2 (flat top-down stone wall for vertical borders/corners)
    if (southWall) {
      return { base: TILESET_WALL_VERTICAL };
    }

    return { base: TILESET_WALL_DEFAULT };
  }

  if (ctx.isWater(x, y)) {
    const topWall =
      inBounds(x, y - 1, ctx.width, ctx.height) && ctx.isWall(x, y - 1);
    const topGround = isGroundCell(x, y - 1, ctx);
    if (topWall && rightWall) {
      return { base: TILESET_WATER_TOP_WALL_RIGHT_WALL };
    }
    if (topWall) {
      return { base: TILESET_WATER_TOP_WALL };
    }
    if (topGround && rightWall) {
      return { base: TILESET_WATER_TOP_GROUND_RIGHT_WALL };
    }
    if (topGround) {
      return { base: TILESET_WATER_TOP_GROUND };
    }
    if (rightWall) {
      return { base: TILESET_WATER_RIGHT_WALL };
    }
    return { base: TILESET_WATER };
  }

  return {
    base: rightWall ? TILESET_GROUND_RIGHT_WALL : TILESET_GROUND,
  };
}

/**
 * Convenience helper to build an AutoTileGridContext from ASCII map rows.
 */
export function createRowsAutoTileContext(
  rows: readonly string[],
): AutoTileGridContext {
  const height = rows.length;
  const width = rows[0]?.length ?? 0;
  return {
    width,
    height,
    isWall: (x, y) => (rows[y]?.[x] ?? ".") === "#",
    isWater: (x, y) => (rows[y]?.[x] ?? ".") === "@",
  };
}
