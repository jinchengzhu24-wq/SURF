import { useMemo } from "preact/hooks";
import type { JSX } from "preact";
import {
  MAP_PARTNER_SHOWDOWN,
  MAP_PLAYER_TWEAKED,
  UI_COPY,
  type Lang,
} from "../content/guideCopy";
import {
  createRowsAutoTileContext,
  resolveTileSprites,
  TILESET_BOX_IDLE,
  TILESET_TARGET_IDLE,
  TILESET_TARGET_OCCUPIED,
} from "../game/tileAutoTiler";
import type { ChapterId, TheaterKeyframe } from "../theater/theaterTimeline";
import { MemeSticker } from "./MemeStickers";
import { FoxSprite, FrogSprite } from "./PixelSprites";

export interface CinemaStageProps {
  lang: Lang;
  chapterId: ChapterId;
  frame: TheaterKeyframe;
  frameIndex: number;
  finishedAll: boolean;
  onReplayAll: () => void;
}

const CONFETTI_PIECES = [
  { left: "10%", color: "#ffe28c", delay: "0ms" },
  { left: "22%", color: "#6fd14f", delay: "60ms" },
  { left: "34%", color: "#6ec1ff", delay: "25ms" },
  { left: "48%", color: "#ff8c5a", delay: "90ms" },
  { left: "61%", color: "#ffe28c", delay: "15ms" },
  { left: "75%", color: "#6fd14f", delay: "80ms" },
  { left: "88%", color: "#ff8c5a", delay: "40ms" },
] as const;

function tilePosStyle(col: number, row: number): { backgroundPosition: string } {
  return {
    backgroundPosition: `calc(${-col} * var(--cell)) calc(${-row} * var(--cell))`,
  };
}

function MiniSnapshot({
  rows,
  character,
}: {
  rows: readonly string[];
  character: "fox" | "frog";
}): JSX.Element {
  const width = rows[0]?.length ?? 9;
  const ctx = createRowsAutoTileContext(rows);
  return (
    <div
      class="cinema-mini-grid"
      style={{ gridTemplateColumns: `repeat(${width}, 14px)` }}
      aria-hidden="true"
    >
      {rows.flatMap((row, y) =>
        Array.from({ length: width }, (_, x) => {
          const ch = row[x] ?? ".";
          const resolved = resolveTileSprites(x, y, ctx);
          return (
            <span
              key={`${x}-${y}`}
              class="cinema-mini-tile"
              style={{
                backgroundPosition: `${-resolved.base.col * 14}px ${
                  -resolved.base.row * 14
                }px`,
              }}
            >
              {resolved.upper ? (
                <span
                  class="cinema-mini-overlay"
                  style={{
                    backgroundPosition: `${-resolved.upper.col * 14}px ${
                      -resolved.upper.row * 14
                    }px`,
                  }}
                />
              ) : null}
              {ch === "t" ? (
                <span
                  class="cinema-mini-overlay"
                  style={{
                    backgroundPosition: `${-TILESET_TARGET_IDLE.col * 14}px ${
                      -TILESET_TARGET_IDLE.row * 14
                    }px`,
                  }}
                />
              ) : null}
              {ch === "s" ? (
                <span
                  class="cinema-mini-overlay"
                  style={{
                    backgroundPosition: `${-TILESET_BOX_IDLE.col * 14}px ${
                      -TILESET_BOX_IDLE.row * 14
                    }px`,
                  }}
                />
              ) : null}
              {ch === "p" ? (
                <span
                  class={
                    character === "frog" ? "mini-char--frog" : "mini-char--fox"
                  }
                />
              ) : null}
            </span>
          );
        }),
      )}
    </div>
  );
}

export function CinemaStage({
  lang,
  chapterId,
  frame,
  frameIndex,
  finishedAll,
  onReplayAll,
}: CinemaStageProps): JSX.Element {
  const copy = UI_COPY[lang];
  const rows = frame.mapRows;
  const height = rows.length;
  const width = rows[0]?.length ?? 9;

  const autoTileCtx = useMemo(() => createRowsAutoTileContext(rows), [rows]);
  const targetSet = useMemo(() => {
    const s = new Set<string>();
    rows.forEach((r, y) => {
      for (let x = 0; x < r.length; x += 1) {
        if (r[x] === "t") s.add(`${x},${y}`);
      }
    });
    return s;
  }, [rows]);

  const boxCoordSet = useMemo(
    () => new Set(frame.boxes.map((b) => `${b.x},${b.y}`)),
    [frame.boxes],
  );
  const diffSet = useMemo(
    () => new Set((frame.diffCoords ?? []).map((c) => `${c.x},${c.y}`)),
    [frame.diffCoords],
  );

  const cells: JSX.Element[] = [];
  for (let y = 0; y < height; y += 1) {
    for (let x = 0; x < width; x += 1) {
      const key = `${x},${y}`;
      const resolved = resolveTileSprites(x, y, autoTileCtx);
      const isTarget = targetSet.has(key);
      const hasBox = boxCoordSet.has(key);
      const isDiff = diffSet.has(key);

      cells.push(
        <div
          key={key}
          class={`board-tile${isDiff ? " is-diff" : ""}`}
          style={tilePosStyle(resolved.base.col, resolved.base.row)}
        >
          {resolved.upper ? (
            <span
              class="tile-overlay"
              style={tilePosStyle(resolved.upper.col, resolved.upper.row)}
              aria-hidden="true"
            />
          ) : null}
          {isTarget ? (
            <span
              class={`tile-overlay ${
                hasBox ? "tile-overlay--target-green" : "tile-overlay--target"
              }`}
              style={tilePosStyle(
                hasBox
                  ? TILESET_TARGET_OCCUPIED.col
                  : TILESET_TARGET_IDLE.col,
                hasBox
                  ? TILESET_TARGET_OCCUPIED.row
                  : TILESET_TARGET_IDLE.row,
              )}
              aria-hidden="true"
            />
          ) : null}
        </div>,
      );
    }
  }

  const clockLabel = frame.clockBadgeKey
    ? copy.badges[frame.clockBadgeKey]
    : frame.clockOverride ?? null;

  const vfx = frame.vfx ?? "none";

  return (
    <section
      class={`stone-panel cinema-stage-panel vfx-${vfx}`}
      data-chapter={chapterId}
    >
      <div class="cinema-viewport">
        {/* Top-left Chapter Badge & Top-right Clock Pill */}
        <div class="cinema-hud-bar">
          <span class="cinema-chapter-tag">{copy.chapters[chapterId]}</span>
          {clockLabel ? (
            <span
              class={`clock-pill clock-pill--${frame.clockTone ?? "paused"}`}
            >
              {clockLabel}
            </span>
          ) : null}
        </div>

        {/* Radial Comic Speedlines */}
        {vfx === "speedlines" ? (
          <svg
            class="vfx-speedlines"
            viewBox="0 0 800 450"
            preserveAspectRatio="none"
            aria-hidden="true"
          >
            <g stroke="#fff8c9" stroke-width="3" opacity="0.55">
              <line x1="0" y1="0" x2="220" y2="125" />
              <line x1="160" y1="0" x2="280" y2="110" />
              <line x1="640" y1="0" x2="520" y2="110" />
              <line x1="800" y1="0" x2="580" y2="125" />
              <line x1="0" y1="225" x2="180" y2="225" />
              <line x1="800" y1="225" x2="620" y2="225" />
              <line x1="0" y1="450" x2="220" y2="325" />
              <line x1="160" y1="450" x2="280" y2="340" />
              <line x1="640" y1="450" x2="520" y2="340" />
              <line x1="800" y1="450" x2="580" y2="325" />
            </g>
          </svg>
        ) : null}

        {/* Lightning / Rewind Flash */}
        {vfx === "lightning" || vfx === "rewind" ? (
          <div
            key={`flash-${chapterId}-${frameIndex}`}
            class={`vfx-flash vfx-flash--${vfx}`}
            aria-hidden="true"
          />
        ) : null}

        {/* Main Centered Board */}
        <div class="cinema-board-center">
          <div
            class="board-stage"
            style={{ "--cols": String(width), "--rows": String(height) }}
          >
            <div class="board-grid" role="img" aria-label={copy.chapters[chapterId]}>
              {cells}
            </div>

            <div class="board-entities" aria-hidden="true">
              {frame.boxes.map((box) => {
                const onTarget = targetSet.has(`${box.x},${box.y}`);
                return (
                  <div
                    key={box.id}
                    class={`entity-box${onTarget ? " is-on-target" : ""}`}
                    style={{
                      transform: `translate3d(calc(${box.x} * var(--cell)), calc(${box.y} * var(--cell)), 0)`,
                    }}
                  >
                    <span class="entity-box-sprite" />
                  </div>
                );
              })}

              <div
                class={`entity-player${
                  frame.playerFacing === "left" ? " is-facing-left" : ""
                }`}
                style={{
                  transform: `translate3d(calc(${frame.playerPos.x} * var(--cell)), calc(${frame.playerPos.y} * var(--cell)), 0)`,
                }}
              >
                <div class="entity-player-anim">
                  {frame.character === "fox" ? (
                    <FoxSprite size="board" label="Fox character" />
                  ) : (
                    <FrogSprite size="board" label="Frog character" />
                  )}

                  {frame.meme ? (
                    <MemeSticker
                      kind={frame.meme}
                      tag={
                        frame.memeTagKey
                          ? copy.memeTags[frame.memeTagKey]
                          : undefined
                      }
                    />
                  ) : null}
                </div>
              </div>
            </div>
          </div>
        </div>

        {/* Floating Comic Emojis */}
        {frame.emojis?.map((em) => (
          <span
            key={`${chapterId}-${frameIndex}-${em.id}`}
            class="floating-emoji"
            style={{ left: `${em.xPct}%`, top: `${em.yPct}%` }}
            aria-hidden="true"
          >
            {em.char}
          </span>
        ))}

        {/* In-Scene Action Pill + Animated Pointer */}
        {frame.actionPillKey ? (
          <div
            key={`pill-${chapterId}-${frame.actionPillKey}`}
            class={`scene-action-pill scene-action-pill--${
              frame.actionTone ?? "dark"
            }${frame.cursor?.clicking ? " is-clicked" : ""}`}
          >
            {copy.badges[frame.actionPillKey]}
          </div>
        ) : null}

        {frame.cursor ? (
          <div
            class={`theater-cursor${
              frame.cursor.clicking ? " is-clicking" : ""
            }`}
            style={{
              left: `${frame.cursor.xPct}%`,
              top: `${frame.cursor.yPct}%`,
            }}
            aria-hidden="true"
          >
            <span class="cursor-hand">👆</span>
            {frame.cursor.clicking ? <span class="cursor-ring" /> : null}
          </div>
        ) : null}

        {/* Scene Overlays: Lobby / Swap Banner / Dual Results */}
        {frame.overlay === "lobby" ? (
          <div class="cinema-overlay-card cinema-overlay-card--lobby">
            <div class="lobby-cast-row">
              <FoxSprite size="md" label="Fox" />
              <span class="lobby-bolt">⚡</span>
              <FrogSprite size="md" label="Frog" />
            </div>
            <div class="lobby-room-pill">{copy.badges.roomCode}</div>
          </div>
        ) : null}

        {frame.overlay === "swap_banner" ? (
          <div class="cinema-overlay-card cinema-overlay-card--swap">
            <div class="swap-pair-row">
              <div class="swap-mini-hero">
                <FoxSprite size="md" label="Fox leaving" />
                <span>→</span>
              </div>
              <div class="swap-banner-center">
                <strong>{copy.badges.swapTitle}</strong>
                <span>{copy.badges.swapSubtitle}</span>
              </div>
              <div class="swap-mini-hero">
                <span>←</span>
                <FrogSprite size="md" label="Frog entering" />
              </div>
            </div>
          </div>
        ) : null}

        {frame.overlay === "results_card" ? (
          <div class="cinema-overlay-card cinema-overlay-card--results">
            <div class="results-duo-grid">
              <div class="duo-card duo-card--lose">
                <div class="duo-head">
                  <span>{copy.badges.partnerSimTag}</span>
                  <span class="duo-badge duo-badge--timeout">
                    {copy.badges.partnerTimeout}
                  </span>
                </div>
                <div class="duo-body">
                  <MiniSnapshot rows={MAP_PLAYER_TWEAKED} character="fox" />
                  <div class="duo-meme-col">
                    <div class="duo-hero-face">
                      <FoxSprite size="sm" label="Partner Fox" />
                      <MemeSticker
                        kind="cry"
                        tag={copy.memeTags.cry}
                      />
                    </div>
                    <p>{copy.badges.noteYours}</p>
                  </div>
                </div>
              </div>

              <div class="duo-card duo-card--win">
                <div class="duo-head">
                  <span>{copy.badges.yourRunTag}</span>
                  <span class="duo-badge duo-badge--win">
                    {copy.badges.yourCleared}
                  </span>
                </div>
                <div class="duo-body">
                  <MiniSnapshot rows={MAP_PARTNER_SHOWDOWN} character="frog" />
                  <div class="duo-meme-col">
                    <div class="duo-hero-face">
                      <span class="duo-crown" aria-hidden="true">👑</span>
                      <FrogSprite size="sm" label="Your Frog" />
                      <MemeSticker
                        kind="cool"
                        tag={copy.memeTags.champ}
                      />
                    </div>
                    <p>{copy.badges.notePartner}</p>
                  </div>
                </div>
              </div>
            </div>

            {finishedAll ? (
              <div class="finale-actions-bar">
                <a class="pixel-btn pixel-btn--play" href="/game/">
                  ▶ {copy.ctaGame}
                </a>
                <a class="pixel-btn pixel-btn--gold" href="/cocreation/">
                  ★ {copy.ctaSandbox}
                </a>
                <button
                  type="button"
                  class="pixel-btn pixel-btn--secondary"
                  onClick={onReplayAll}
                >
                  ↺ {copy.replayAllBtn}
                </button>
              </div>
            ) : null}
          </div>
        ) : null}

        {/* Confetti */}
        {vfx === "confetti" ? (
          <div class="board-confetti" aria-hidden="true">
            {CONFETTI_PIECES.map((piece, idx) => (
              <span
                key={idx}
                class="confetti-piece"
                style={{
                  left: piece.left,
                  backgroundColor: piece.color,
                  animationDelay: piece.delay,
                }}
              />
            ))}
          </div>
        ) : null}
      </div>

      {/* Movie-Style 1-Line Subtitle Bar */}
      <div class="cinema-subtitle-bar" role="status" aria-live="polite">
        <p class="cinema-subtitle-text">{copy.subtitles[frame.subtitleKey]}</p>
      </div>
    </section>
  );
}
