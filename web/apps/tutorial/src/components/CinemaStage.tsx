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
  type TileSpriteCoord,
} from "../game/tileAutoTiler";
import type { ChapterId, TheaterKeyframe } from "../theater/theaterTimeline";
import { MemeSticker } from "./MemeStickers";
import {
  FoxSprite,
  FrogSprite,
  KeycapIcon,
  TilesetSprite,
} from "./PixelSprites";

export interface CinemaStageProps {
  lang: Lang;
  chapterId: ChapterId;
  frame: TheaterKeyframe;
  frameIndex: number;
  finishedAll: boolean;
  paused?: boolean;
  onReplayAll: () => void;
}

function tilePosStyle(col: number, row: number): { backgroundPosition: string } {
  return {
    backgroundPosition: `calc(${-col} * var(--cell)) calc(${-row} * var(--cell))`,
  };
}

function tileSpriteStyle(
  sprite: TileSpriteCoord,
  miniSizePx?: number,
): { backgroundImage?: string; backgroundSize?: string; backgroundPosition: string } {
  if (sprite.imageUrl) {
    return {
      backgroundImage: `url("${sprite.imageUrl}")`,
      backgroundSize: "100% 100%",
      backgroundPosition: "0 0",
    };
  }
  if (miniSizePx !== undefined) {
    return {
      backgroundPosition: `${-sprite.col * miniSizePx}px ${-sprite.row * miniSizePx}px`,
    };
  }
  return tilePosStyle(sprite.col, sprite.row);
}

function clamp(val: number, min: number, max: number): number {
  return Math.max(min, Math.min(max, val));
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
      style={{ gridTemplateColumns: `repeat(${width}, 16px)` }}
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
              style={tileSpriteStyle(resolved.base, 16)}
            >
              {resolved.upper ? (
                <span
                  class="cinema-mini-overlay"
                  style={tileSpriteStyle(resolved.upper, 16)}
                />
              ) : null}
              {ch === "t" ? (
                <span
                  class="cinema-mini-overlay"
                  style={{
                    backgroundPosition: `${-TILESET_TARGET_IDLE.col * 16}px ${
                      -TILESET_TARGET_IDLE.row * 16
                    }px`,
                  }}
                />
              ) : null}
              {ch === "s" ? (
                <span
                  class="cinema-mini-overlay"
                  style={{
                    backgroundPosition: `${-TILESET_BOX_IDLE.col * 16}px ${
                      -TILESET_BOX_IDLE.row * 16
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

function AnchoredPropCursor({ clicking }: { clicking?: boolean }): JSX.Element {
  return (
    <span
      class={`prop-inline-cursor${clicking ? " is-clicking" : ""}`}
      aria-hidden="true"
    >
      <span class="cursor-hand">👆</span>
      {clicking ? <span class="cursor-ring" /> : null}
    </span>
  );
}

export function CinemaStage({
  lang,
  chapterId,
  frame,
  frameIndex,
  finishedAll,
  paused = false,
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
          style={tileSpriteStyle(resolved.base)}
        >
          {resolved.upper ? (
            <span
              class="tile-overlay"
              style={tileSpriteStyle(resolved.upper)}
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
                  ? TILESET_TARGET_IDLE.col + 1
                  : TILESET_TARGET_IDLE.col,
                TILESET_TARGET_IDLE.row,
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
  const stageProp = frame.stageProp ?? "none";
  const isFullOverlay =
    frame.overlay === "survey_flow" ||
    frame.overlay === "lobby_flow" ||
    frame.overlay === "swap_split" ||
    frame.overlay === "results_card";
  const hasPropDock = stageProp !== "none" && !isFullOverlay;

  // Subtle camera zoom anchored cleanly on target tile
  const zoom = frame.camera?.zoom ?? 1;
  const focusX = frame.camera?.focusX ?? (width - 1) / 2;
  const focusY = frame.camera?.focusY ?? (height - 1) / 2;
  const panX = zoom > 1 ? clamp(((width - 1) / 2 - focusX) * 0.55, -1.4, 1.4) : 0;
  const panY = zoom > 1 ? clamp(((height - 1) / 2 - focusY) * 0.4, -0.45, 0.32) : 0;
  const cameraStyle =
    zoom > 1
      ? {
          transform: `scale(${zoom}) translate3d(calc(${panX} * var(--cell)), calc(${panY} * var(--cell)), 0)`,
        }
      : undefined;

  const foxAnim = frame.charAnim === "run" ? "run" : "idle";
  const frogAnim = frame.charAnim === "step" ? "hop" : "idle";
  const playerAnimKey =
    frame.charAnim === "step" || frame.charAnim === "bump"
      ? `anim-${chapterId}-${frameIndex}`
      : `steady-${chapterId}`;
  const surveyPhase = frame.overlayPhase ?? 1;
  const lobbyPhase = frame.overlayPhase ?? 1;

  const showRightResultCard =
    frame.resultsReveal === "both" ||
    frame.resultsReveal === "cta" ||
    finishedAll;
  const showResultsCta = frame.resultsReveal === "cta" || finishedAll;

  return (
    <section
      class={`stone-panel cinema-stage-panel vfx-${vfx}${
        paused ? " is-paused" : ""
      }`}
      data-chapter={chapterId}
    >
      <span class="stage-bolt stage-bolt--tl" aria-hidden="true" />
      <span class="stage-bolt stage-bolt--tr" aria-hidden="true" />
      <span class="stage-bolt stage-bolt--bl" aria-hidden="true" />
      <span class="stage-bolt stage-bolt--br" aria-hidden="true" />
      <div
        class={`cinema-viewport${isFullOverlay ? " has-full-overlay" : ""}`}
      >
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

        {/* Soft Rewind Flash */}
        {vfx === "rewind" ? (
          <div
            key={`flash-${chapterId}-${frame.beatId}`}
            class="vfx-flash vfx-flash--rewind"
            aria-hidden="true"
          />
        ) : null}

        {/* Main Theater Layout: Board Camera + Stage Prop Dock */}
        <div
          class={`cinema-stage-layout${hasPropDock ? " has-prop-dock" : ""}`}
        >
          <div class="cinema-board-camera" style={cameraStyle}>
            <div
              class={`board-stage${vfx === "scan_beam" ? " is-scanning" : ""}${
                vfx === "rewind" ? " is-rewinding" : ""
              }`}
              style={{ "--cols": String(width), "--rows": String(height) }}
            >
              <div
                class="board-grid"
                role="img"
                aria-label={copy.chapters[chapterId]}
              >
                {cells}
              </div>

              {vfx === "scan_beam" ? (
                <div class="board-vfx-clip" aria-hidden="true">
                  <div
                    key={`scan-${chapterId}-${frameIndex}`}
                    class="vfx-scan-beam"
                  />
                </div>
              ) : null}

              {vfx === "clear_glint" ? (
                <div class="vfx-clear-badge" aria-hidden="true">
                  <span class="glint-spark glint-spark--1">✦</span>
                  <span class="glint-pill">{copy.props.clearedBanner}</span>
                  <span class="glint-spark glint-spark--2">✦</span>
                </div>
              ) : null}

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
                  }${frame.charAnim === "bump" ? " is-bumping" : ""}${
                    frame.charAnim === "step" ? " is-stepping" : ""
                  }`}
                  style={{
                    transform: `translate3d(calc(${frame.playerPos.x} * var(--cell)), calc(${frame.playerPos.y} * var(--cell)), 0)`,
                  }}
                >
                  <div key={playerAnimKey} class="entity-player-anim">
                    {frame.meme ? (
                      <MemeSticker
                        key={`${chapterId}-${frame.beatId}-${frame.meme}`}
                        kind={frame.meme}
                        mode="board"
                        tag={
                          frame.memeTagKey
                            ? copy.memeTags[frame.memeTagKey]
                            : undefined
                        }
                        fallback={
                          frame.character === "fox" ? (
                            <FoxSprite
                              size="board"
                              anim={foxAnim}
                              label="Fox character"
                            />
                          ) : (
                            <FrogSprite
                              size="board"
                              anim={frogAnim}
                              label="Frog character"
                            />
                          )
                        }
                      />
                    ) : frame.character === "fox" ? (
                      <FoxSprite
                        size="board"
                        anim={foxAnim}
                        label="Fox character"
                      />
                    ) : (
                      <FrogSprite
                        size="board"
                        anim={frogAnim}
                        label="Frog character"
                      />
                    )}
                  </div>
                </div>

                {/* Board-anchored tile markers */}
                {frame.tileMarker ? (
                  <div
                    key={`marker-${frame.tileMarker.kind}-${frame.tileMarker.x}-${frame.tileMarker.y}`}
                    class={`board-tile-marker board-tile-marker--${frame.tileMarker.kind}`}
                    style={{
                      transform: `translate3d(calc(${frame.tileMarker.x} * var(--cell)), calc(${frame.tileMarker.y} * var(--cell)), 0)`,
                    }}
                  >
                    <span class="tile-marker-glyph">
                      {frame.tileMarker.kind === "forbidden" ? "✕" : "✓"}
                    </span>
                    <span class="tile-marker-pill">
                      {frame.tileMarker.kind === "forbidden"
                        ? copy.props.forbiddenTag
                        : copy.props.targetMovedTag}
                    </span>
                  </div>
                ) : null}

                {/* Board-anchored hand cursor */}
                {frame.boardCursor ? (
                  <div
                    class={`board-cursor${
                      frame.boardCursor.clicking ? " is-clicking" : ""
                    }`}
                    style={{
                      transform: `translate3d(calc(${frame.boardCursor.x} * var(--cell)), calc(${frame.boardCursor.y} * var(--cell)), 0)`,
                    }}
                  >
                    <span class="cursor-hand">👆</span>
                    {frame.boardCursor.clicking ? (
                      <span class="cursor-ring" />
                    ) : null}
                  </div>
                ) : null}
              </div>
            </div>
          </div>

          {/* Right-side Stage Prop Dock */}
          {hasPropDock ? (
            <aside class="cinema-prop-dock" aria-hidden="true">
              {stageProp === "dg_quiz" ? (
                <div class="prop-card prop-card--dg">
                  <div class="prop-card-title">{copy.props.dgTitle}</div>
                  {copy.props.dgQuestions.map((qLabel, qIdx) => {
                    const currentStep = frame.dgStep ?? 1;
                    const done = qIdx + 1 <= currentStep;
                    const active = qIdx + 1 === currentStep;
                    return (
                      <div
                        key={qLabel}
                        class={`prop-dg-item${done ? " is-done" : ""}${
                          active ? " is-target" : ""
                        }`}
                      >
                        <span>{done ? "✓" : "○"}</span>
                        <span>{qLabel}</span>
                      </div>
                    );
                  })}
                </div>
              ) : null}

              {stageProp === "intro_dock" ? (
                <div class="prop-card prop-card--intro">
                  <div class="prop-card-title">{copy.props.introTitle}</div>
                  <div
                    class={`prop-btn${
                      frame.propFocus === "reroll" ? " is-target" : ""
                    }${
                      frame.propFocus === "reroll" && frame.propClicking
                        ? " is-clicked"
                        : ""
                    }`}
                  >
                    <span>{copy.badges.rerollBtn}</span>
                    {frame.propFocus === "reroll" ? (
                      <AnchoredPropCursor clicking={frame.propClicking} />
                    ) : null}
                  </div>
                  <div class="prop-lang-chip">{copy.props.langChip}</div>
                  <div
                    class={`prop-btn prop-btn--green${
                      frame.propFocus === "start" ? " is-target" : ""
                    }${
                      frame.propFocus === "start" && frame.propClicking
                        ? " is-clicked"
                        : ""
                    }`}
                  >
                    <span>{copy.badges.startCoCreateBtn}</span>
                    {frame.propFocus === "start" ? (
                      <AnchoredPropCursor clicking={frame.propClicking} />
                    ) : null}
                  </div>
                </div>
              ) : null}

              {stageProp === "ai_ab_card" ? (
                <div class="prop-card prop-card--ai">
                  <div class="prop-card-title">{copy.props.aiTitle}</div>
                  <div class="prop-chat-bubble">{copy.props.aiUserPrompt}</div>
                  <div
                    class={`prop-option${
                      frame.propFocus === "ai_a" ? " is-target" : ""
                    }${
                      frame.propFocus === "ai_a" && frame.propClicking
                        ? " is-clicked"
                        : ""
                    }`}
                  >
                    <span>{copy.props.aiOptionA}</span>
                    {frame.propFocus === "ai_a" ? (
                      <AnchoredPropCursor clicking={frame.propClicking} />
                    ) : null}
                  </div>
                  <div class="prop-option prop-option--dim">
                    <span>{copy.props.aiOptionB}</span>
                  </div>
                  <div class="prop-rule-chip">
                    <TilesetSprite kind="wall" />
                    <TilesetSprite kind="water" />
                    <span>{copy.props.aiRuleHint}</span>
                  </div>
                </div>
              ) : null}

              {stageProp === "edit_palette" ? (
                <div class="prop-card prop-card--edit">
                  <div class="prop-card-title">{copy.props.editTitle}</div>
                  <div
                    class={`prop-tool-row${
                      frame.propFocus === "edit_target" ? " is-target" : ""
                    }`}
                  >
                    <TilesetSprite kind="target" />
                    <span>{copy.props.editTarget}</span>
                  </div>
                  <div
                    class={`prop-tool-row${
                      frame.propFocus === "edit_water" ? " is-target" : ""
                    }`}
                  >
                    <TilesetSprite kind="water" />
                    <span>{copy.props.editWater}</span>
                  </div>
                </div>
              ) : null}

              {stageProp === "keycaps" ? (
                <div class="prop-card prop-card--keys">
                  <div class="prop-card-title">{copy.props.keycapsTitle}</div>
                  <div class="prop-keycap-cluster">
                    <div class="prop-keycap-row">
                      <KeycapIcon
                        name="w"
                        alt="W"
                        pressed={frame.activeKey === "w"}
                      />
                    </div>
                    <div class="prop-keycap-row">
                      <KeycapIcon
                        name="a"
                        alt="A"
                        pressed={frame.activeKey === "a"}
                      />
                      <KeycapIcon
                        name="s"
                        alt="S"
                        pressed={frame.activeKey === "s"}
                      />
                      <KeycapIcon
                        name="d"
                        alt="D"
                        pressed={frame.activeKey === "d"}
                      />
                    </div>
                  </div>
                  <div class="prop-reset-key-row">
                    <KeycapIcon
                      name="r"
                      alt="R"
                      pressed={frame.activeKey === "r"}
                      highlight={frame.vfx === "freeze"}
                      mash={frame.activeKey === "r"}
                    />
                    <span class="prop-key-hint">{copy.props.keycapsHint}</span>
                  </div>
                </div>
              ) : null}

              {stageProp === "finalize_card" ? (
                <div class="prop-card prop-card--finalize">
                  <div class="prop-card-title">{copy.props.finalizeTitle}</div>
                  <div
                    class={`prop-btn prop-btn--gold${
                      frame.propFocus === "finalize" ? " is-target" : ""
                    }${frame.propClicking ? " is-clicked" : ""}`}
                  >
                    <span>{copy.badges.finalizeBtn}</span>
                    <AnchoredPropCursor clicking={frame.propClicking} />
                  </div>
                </div>
              ) : null}
            </aside>
          ) : null}
        </div>

        {/* Scene Overlays */}
        {frame.overlay === "survey_flow" ? (
          <div class="cinema-overlay-card cinema-overlay-card--onboarding">
            <div class="overlay-wood-header">
              <span class="wood-bolt" aria-hidden="true" />
              <div class="onboarding-card-title">
                <FoxSprite size="sm" label="Fox" />
                <span>{copy.props.surveyTitle}</span>
              </div>
              <span class="wood-bolt" aria-hidden="true" />
            </div>

            <div class="overlay-parchment-body">
              <div class="onboarding-steps-row">
                <div
                  class={`onboarding-step-box${
                    surveyPhase === 1 ? " is-active" : " is-done"
                  }`}
                >
                  <span class="onboarding-step-text">
                    {copy.props.surveyStep1}
                  </span>
                  <span class="unity-mock-btn unity-mock-btn--blue">
                    {copy.props.surveyOpenBtn}
                  </span>
                </div>

                <span class="onboarding-arrow">→</span>

                <div
                  class={`onboarding-step-box${
                    surveyPhase === 2
                      ? " is-active"
                      : surveyPhase > 2
                        ? " is-done"
                        : ""
                  }`}
                >
                  <span class="onboarding-step-text">
                    {copy.props.surveyStep2}
                  </span>
                  <span
                    class={`survey-status-pill${
                      surveyPhase >= 2 ? " is-ready" : ""
                    }`}
                  >
                    {surveyPhase >= 2
                      ? "✓ Submitted"
                      : copy.props.surveyLockedLabel}
                  </span>
                </div>

                <span class="onboarding-arrow">→</span>

                <div
                  class={`onboarding-step-box${
                    surveyPhase === 3 ? " is-active is-done" : ""
                  }`}
                >
                  <span class="onboarding-step-text">
                    {copy.props.surveyStep3}
                  </span>
                  <span
                    class={`unity-mock-btn${
                      surveyPhase >= 3
                        ? " unity-mock-btn--green"
                        : " unity-mock-btn--locked"
                    }`}
                  >
                    {copy.props.surveyContinueBtn}
                  </span>
                </div>
              </div>

              <div class="onboarding-footnote">
                💡 {copy.props.surveyRound2Tip}
              </div>
            </div>
          </div>
        ) : null}

        {frame.overlay === "lobby_flow" ? (
          <div class="cinema-overlay-card cinema-overlay-card--onboarding">
            <div class="overlay-wood-header">
              <span class="wood-bolt" aria-hidden="true" />
              <div class="onboarding-card-title">
                <FoxSprite size="sm" label="Fox" />
                <span>{copy.props.lobbyTitle}</span>
                <FrogSprite size="sm" label="Frog" />
              </div>
              <span class="wood-bolt" aria-hidden="true" />
            </div>

            <div class="overlay-parchment-body">
              <div class="lobby-pair-grid">
                <div
                  class={`lobby-player-box${
                    lobbyPhase >= 1 ? " is-ready" : ""
                  }`}
                >
                  <FoxSprite size="md" label="Host Fox" />
                  <strong>{copy.props.p1CreateLabel}</strong>
                  <span class="lobby-room-pill">K7M9P2</span>
                  <span
                    class={`unity-mock-btn${
                      lobbyPhase >= 3
                        ? " unity-mock-btn--green"
                        : " unity-mock-btn--blue"
                    }`}
                  >
                    {lobbyPhase >= 3
                      ? `${copy.props.readyBtn} ✓`
                      : copy.props.readyBtn}
                  </span>
                </div>

                <div class="lobby-code-bridge">
                  <span>⇄</span>
                  <span class="lobby-bridge-code">K7M9P2</span>
                </div>

                <div
                  class={`lobby-player-box${
                    lobbyPhase >= 2 ? " is-ready" : ""
                  }`}
                >
                  <FrogSprite size="md" label="Partner Frog" />
                  <strong>{copy.props.p2JoinLabel}</strong>
                  <span class="lobby-room-pill">
                    {lobbyPhase >= 2 ? "K7M9P2 ✓" : "------"}
                  </span>
                  <span
                    class={`unity-mock-btn${
                      lobbyPhase >= 3
                        ? " unity-mock-btn--green"
                        : " unity-mock-btn--locked"
                    }`}
                  >
                    {lobbyPhase >= 3
                      ? `${copy.props.readyBtn} ✓`
                      : copy.props.readyBtn}
                  </span>
                </div>
              </div>
            </div>
          </div>
        ) : null}

        {frame.overlay === "swap_split" ? (
          <div class="cinema-overlay-card cinema-overlay-card--swap">
            <div class="swap-split-grid">
              <div class="swap-split-pane swap-split-pane--left">
                <div class="swap-pane-head">
                  <FoxSprite size="sm" label="Fox" />
                  <span>{copy.props.swapLeftLabel}</span>
                </div>
                <MiniSnapshot rows={MAP_PLAYER_TWEAKED} character="fox" />
              </div>

              <div class="swap-banner-center">
                <strong>{copy.badges.swapTitle}</strong>
                <span>{copy.badges.swapSubtitle}</span>
              </div>

              <div class="swap-split-pane swap-split-pane--right">
                <div class="swap-pane-head">
                  <FrogSprite size="sm" label="Frog" />
                  <span>{copy.props.swapRightLabel}</span>
                </div>
                <MiniSnapshot rows={MAP_PARTNER_SHOWDOWN} character="frog" />
              </div>
            </div>
          </div>
        ) : null}

        {frame.overlay === "results_card" ? (
          <div class="cinema-overlay-card cinema-overlay-card--results">
            <div class="overlay-wood-header">
              <span class="wood-bolt" aria-hidden="true" />
              <div class="onboarding-card-title">
                <FoxSprite size="sm" label="Fox" />
                <span>{copy.chapters.finale}</span>
                <FrogSprite size="sm" label="Frog" />
              </div>
              <span class="wood-bolt" aria-hidden="true" />
            </div>

            <div class="overlay-parchment-body">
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
                        <MemeSticker
                          kind="fox-cry"
                          mode="card"
                          tag={copy.memeTags.cry}
                        />
                      </div>
                      <p>{copy.badges.noteYours}</p>
                    </div>
                  </div>
                </div>

                {showRightResultCard ? (
                  <div class="duo-card duo-card--win">
                    <div class="duo-head">
                      <span>{copy.badges.yourRunTag}</span>
                      <span class="duo-badge duo-badge--win">
                        {copy.badges.yourCleared}
                      </span>
                    </div>
                    <div class="duo-body">
                      <MiniSnapshot
                        rows={MAP_PARTNER_SHOWDOWN}
                        character="frog"
                      />
                      <div class="duo-meme-col">
                        <div class="duo-hero-face">
                          <MemeSticker
                            kind="frog-hype"
                            mode="card"
                            tag={copy.memeTags.champ}
                          />
                        </div>
                        <p>{copy.badges.notePartner}</p>
                      </div>
                    </div>
                  </div>
                ) : null}
              </div>

              {showResultsCta ? (
                <>
                  <div class="finale-wrapup-strip">
                    {copy.props.postSurveyBanner}
                  </div>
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
                </>
              ) : null}
            </div>
          </div>
        ) : null}
      </div>

      {/* Classic RPG Dialogue Box Subtitle Bar */}
      <div class="cinema-subtitle-bar" role="status" aria-live="polite">
        <div
          class={`rpg-speaker-portrait${
            chapterId === "finale" ? " is-duo" : ""
          }`}
          aria-hidden="true"
        >
          {chapterId === "showdown" ? (
            <FrogSprite size="sm" label="Frog speaker" />
          ) : chapterId === "finale" ? (
            <>
              <FoxSprite size="sm" label="Fox speaker" />
              <FrogSprite size="sm" label="Frog speaker" />
            </>
          ) : (
            <FoxSprite size="sm" label="Fox speaker" />
          )}
        </div>
        <p class="cinema-subtitle-text">{copy.subtitles[frame.subtitleKey]}</p>
      </div>
    </section>
  );
}
