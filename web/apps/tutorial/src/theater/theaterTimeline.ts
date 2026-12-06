import type { MemeKind } from "../components/MemeStickers";
import {
  MAP_AI_UPGRADED,
  MAP_DRAFT_1,
  MAP_DRAFT_2,
  MAP_PARTNER_SHOWDOWN,
  MAP_PLAYER_TWEAKED,
  type BadgeKey,
  type MemeTagKey,
  type SubtitleKey,
} from "../content/guideCopy";
import {
  computeDiffCoords,
  parseMap,
  stepGame,
  type BoxEntity,
  type Direction,
  type GameState,
  type MoveOutcome,
} from "../game/sokobanEngine";

export type ChapterId =
  | "onboarding"
  | "drafting"
  | "cocreate"
  | "showdown"
  | "finale";

export type VfxMode =
  | "none"
  | "scan_beam"
  | "freeze"
  | "rewind"
  | "clear_glint";

export type StageProp =
  | "none"
  | "dg_quiz"
  | "intro_dock"
  | "ai_ab_card"
  | "edit_palette"
  | "keycaps"
  | "finalize_card";

export type PropFocus =
  | "reroll"
  | "start"
  | "ai_a"
  | "edit_target"
  | "edit_water"
  | "finalize";

export type SceneOverlay =
  | "none"
  | "survey_flow"
  | "lobby_flow"
  | "swap_split"
  | "results_card";

export type KeycapName = "w" | "a" | "s" | "d" | "r";

export type SfxCue =
  | "step"
  | "push"
  | "bump"
  | "targetLock"
  | "aiSparkle"
  | "swapWhoosh"
  | "win"
  | "zap"
  | "recordScratch"
  | "rewind"
  | "dealWithIt"
  | "nope"
  | "cry";

export interface TheaterKeyframe {
  atMs: number;
  beatId: string;
  mapRows: readonly string[];
  character: "fox" | "frog";
  playerPos: { x: number; y: number };
  playerFacing: "left" | "right";
  boxes: readonly BoxEntity[];
  charAnim?: "idle" | "run" | "step" | "bump";
  diffCoords?: readonly { x: number; y: number }[];
  camera?: { zoom: number; focusX?: number; focusY?: number };
  stageProp?: StageProp;
  propFocus?: PropFocus;
  propClicking?: boolean;
  dgStep?: 1 | 2 | 3 | 4;
  activeKey?: KeycapName;
  boardCursor?: { x: number; y: number; clicking?: boolean };
  tileMarker?: { x: number; y: number; kind: "forbidden" | "target_set" };
  clockBadgeKey?: BadgeKey;
  clockOverride?: string;
  clockTone?: "paused" | "live" | "urgent";
  meme?: MemeKind | null;
  memeTagKey?: MemeTagKey;
  vfx?: VfxMode;
  overlay?: SceneOverlay;
  overlayPhase?: 1 | 2 | 3;
  resultsReveal?: "left" | "both" | "cta";
  subtitleKey: SubtitleKey;
  sfxCue?: SfxCue;
}

export interface TheaterChapter {
  id: ChapterId;
  durationMs: number;
  keyframes: readonly TheaterKeyframe[];
}

export interface TheaterBeatMeta {
  id: string;
  atMs: number;
}

export interface GlobalBeatEntry {
  chapterIdx: number;
  chapterId: ChapterId;
  beatId: string;
  atMs: number;
}

export const CH2_PLAYTEST_MOVES: readonly Direction[] = [
  "up",
  "right",
  "right",
  "down",
  "left",
  "down",
  "right",
  "right",
];

export const CH3_BLUNDER_MOVES: readonly Direction[] = [
  "right",
  "right",
  "right",
  "right",
  "right",
];

export const CH3_CLUTCH_PART1_MOVES: readonly Direction[] = [
  "right",
  "right",
  "right",
];

export const CH3_CLUTCH_PART2_MOVES: readonly Direction[] = [
  "left",
  "left",
  "left",
  "down",
  "down",
  "right",
  "right",
  "right",
];

const DIR_TO_KEY: Record<Direction, KeycapName> = {
  up: "w",
  down: "s",
  left: "a",
  right: "d",
};

function outcomeToSfx(
  outcome: MoveOutcome,
  landedOnTarget?: boolean,
): SfxCue {
  if (
    outcome === "bumped_wall" ||
    outcome === "bumped_water" ||
    outcome === "bumped_box"
  ) {
    return "bump";
  }
  if (landedOnTarget) return "targetLock";
  if (outcome === "pushed") return "push";
  return "step";
}

function buildMoveSequence(options: {
  initialState?: GameState;
  mapRows: readonly string[];
  moves: readonly Direction[];
  startMs: number;
  stepMs: number;
  beatId: string;
  character: "fox" | "frog";
  subtitleKey: SubtitleKey;
  stageProp?: StageProp;
  clockTone?: "paused" | "live" | "urgent";
  clockSeries?: readonly string[];
}): {
  keyframes: TheaterKeyframe[];
  history: GameState[];
  finalState: GameState;
  outcomes: MoveOutcome[];
} {
  let current = options.initialState ?? parseMap(options.mapRows);
  const keyframes: TheaterKeyframe[] = [];
  const history: GameState[] = [current];
  const outcomes: MoveOutcome[] = [];

  options.moves.forEach((dir, idx) => {
    const res = stepGame(current, dir);
    current = res.next;
    history.push(current);
    outcomes.push(res.outcome);

    const isBump =
      res.outcome === "bumped_wall" ||
      res.outcome === "bumped_water" ||
      res.outcome === "bumped_box";

    keyframes.push({
      atMs: options.startMs + idx * options.stepMs,
      beatId: options.beatId,
      mapRows: options.mapRows,
      character: options.character,
      playerPos: { ...current.player },
      playerFacing: current.facing,
      boxes: current.boxes.map((b) => ({ ...b })),
      charAnim: isBump
        ? "bump"
        : options.character === "fox"
          ? "run"
          : "step",
      stageProp: options.stageProp ?? "keycaps",
      activeKey: DIR_TO_KEY[dir],
      clockOverride: options.clockSeries?.[idx],
      clockTone: options.clockTone ?? "live",
      vfx: "none",
      subtitleKey: options.subtitleKey,
      sfxCue: outcomeToSfx(res.outcome, res.landedOnTarget),
    });
  });

  return {
    keyframes,
    history,
    finalState: current,
    outcomes,
  };
}

const AI_DIFF_COORDS = computeDiffCoords(MAP_DRAFT_1, MAP_AI_UPGRADED);
const DRAFT1_START = parseMap(MAP_DRAFT_1);
const PLAYER_TWEAKED_START = parseMap(MAP_PLAYER_TWEAKED);
const SHOWDOWN_START = parseMap(MAP_PARTNER_SHOWDOWN);

// Calm playtest steps (320ms/step, no speedlines)
const cocreatePlaytest = buildMoveSequence({
  mapRows: MAP_PLAYER_TWEAKED,
  moves: CH2_PLAYTEST_MOVES,
  startMs: 14350,
  stepMs: 320,
  beatId: "cocreate-playtest",
  character: "fox",
  subtitleKey: "cocreatePlaytest",
  clockTone: "live",
  clockSeries: [
    "19:44 ●",
    "19:44 ●",
    "19:43 ●",
    "19:43 ●",
    "19:42 ●",
    "19:42 ●",
    "19:41 ●",
    "19:41 ●",
  ],
});

// Blunder steps (340ms/step, steady step bob + 5th step bump)
const showdownBlunder = buildMoveSequence({
  mapRows: MAP_PARTNER_SHOWDOWN,
  moves: CH3_BLUNDER_MOVES,
  startMs: 3800,
  stepMs: 340,
  beatId: "showdown-freeze",
  character: "frog",
  subtitleKey: "showdownFreeze",
  clockTone: "live",
  clockSeries: ["00:29.4", "00:28.8", "00:28.1", "00:27.4", "00:27.0"],
});

const blunderFreezeState = showdownBlunder.finalState;

const showdownRewindFrames: TheaterKeyframe[] = showdownBlunder.history
  .slice(0, 4)
  .reverse()
  .map((st, idx) => ({
    atMs: 10700 + idx * 180,
    beatId: "showdown-rewind",
    mapRows: MAP_PARTNER_SHOWDOWN,
    character: "frog",
    playerPos: { ...st.player },
    playerFacing: st.facing,
    boxes: st.boxes.map((b) => ({ ...b })),
    charAnim: "step",
    stageProp: "keycaps",
    activeKey: "r",
    clockOverride: `00:${(24.9 - idx * 0.2).toFixed(1)}`,
    clockTone: "live",
    vfx: "rewind",
    subtitleKey: "showdownRewind",
  }));

// Calm clutch run (300ms/step, clear pause after locking Box 1)
const showdownClutchPart1 = buildMoveSequence({
  mapRows: MAP_PARTNER_SHOWDOWN,
  moves: CH3_CLUTCH_PART1_MOVES,
  startMs: 13600,
  stepMs: 300,
  beatId: "showdown-clutch",
  character: "frog",
  subtitleKey: "showdownClutch",
  clockTone: "urgent",
  clockSeries: ["00:07.8", "00:07.1", "00:06.4"],
});

const showdownClutchPart2 = buildMoveSequence({
  initialState: showdownClutchPart1.finalState,
  mapRows: MAP_PARTNER_SHOWDOWN,
  moves: CH3_CLUTCH_PART2_MOVES,
  startMs: 15000,
  stepMs: 290,
  beatId: "showdown-clutch",
  character: "frog",
  subtitleKey: "showdownClutch",
  clockTone: "urgent",
  clockSeries: [
    "00:05.6",
    "00:04.9",
    "00:04.3",
    "00:03.7",
    "00:03.1",
    "00:02.5",
    "00:01.9",
    "00:01.4",
  ],
});

const showdownWinState = showdownClutchPart2.finalState;

export const THEATER_CHAPTERS: readonly TheaterChapter[] = [
  {
    id: "onboarding",
    durationMs: 10800,
    keyframes: [
      {
        atMs: 0,
        beatId: "onboard-survey",
        mapRows: MAP_DRAFT_1,
        character: "fox",
        playerPos: { ...DRAFT1_START.player },
        playerFacing: "right",
        boxes: DRAFT1_START.boxes,
        overlay: "survey_flow",
        overlayPhase: 1,
        subtitleKey: "onboardSurvey",
        sfxCue: "step",
      },
      {
        atMs: 1800,
        beatId: "onboard-survey",
        mapRows: MAP_DRAFT_1,
        character: "fox",
        playerPos: { ...DRAFT1_START.player },
        playerFacing: "right",
        boxes: DRAFT1_START.boxes,
        overlay: "survey_flow",
        overlayPhase: 2,
        subtitleKey: "onboardSurvey",
        sfxCue: "aiSparkle",
      },
      {
        atMs: 3400,
        beatId: "onboard-survey",
        mapRows: MAP_DRAFT_1,
        character: "fox",
        playerPos: { ...DRAFT1_START.player },
        playerFacing: "right",
        boxes: DRAFT1_START.boxes,
        overlay: "survey_flow",
        overlayPhase: 3,
        subtitleKey: "onboardSurvey",
        sfxCue: "targetLock",
      },
      {
        atMs: 5600,
        beatId: "onboard-lobby",
        mapRows: MAP_DRAFT_1,
        character: "fox",
        playerPos: { ...DRAFT1_START.player },
        playerFacing: "right",
        boxes: DRAFT1_START.boxes,
        overlay: "lobby_flow",
        overlayPhase: 1,
        subtitleKey: "onboardLobby",
        sfxCue: "step",
      },
      {
        atMs: 7300,
        beatId: "onboard-lobby",
        mapRows: MAP_DRAFT_1,
        character: "fox",
        playerPos: { ...DRAFT1_START.player },
        playerFacing: "right",
        boxes: DRAFT1_START.boxes,
        overlay: "lobby_flow",
        overlayPhase: 2,
        subtitleKey: "onboardLobby",
        sfxCue: "step",
      },
      {
        atMs: 8800,
        beatId: "onboard-lobby",
        mapRows: MAP_DRAFT_1,
        character: "fox",
        playerPos: { ...DRAFT1_START.player },
        playerFacing: "right",
        boxes: DRAFT1_START.boxes,
        overlay: "lobby_flow",
        overlayPhase: 3,
        subtitleKey: "onboardLobby",
        sfxCue: "targetLock",
      },
    ],
  },
  {
    id: "drafting",
    durationMs: 13800,
    keyframes: [
      {
        atMs: 0,
        beatId: "draft-dg",
        mapRows: MAP_DRAFT_1,
        character: "fox",
        playerPos: { ...DRAFT1_START.player },
        playerFacing: "right",
        boxes: DRAFT1_START.boxes,
        clockBadgeKey: "clockPaused20",
        clockTone: "paused",
        stageProp: "dg_quiz",
        dgStep: 1,
        subtitleKey: "draftDg",
        sfxCue: "step",
      },
      {
        atMs: 1100,
        beatId: "draft-dg",
        mapRows: MAP_DRAFT_1,
        character: "fox",
        playerPos: { ...DRAFT1_START.player },
        playerFacing: "right",
        boxes: DRAFT1_START.boxes,
        clockBadgeKey: "clockPaused20",
        clockTone: "paused",
        stageProp: "dg_quiz",
        dgStep: 2,
        subtitleKey: "draftDg",
      },
      {
        atMs: 2200,
        beatId: "draft-dg",
        mapRows: MAP_DRAFT_1,
        character: "fox",
        playerPos: { ...DRAFT1_START.player },
        playerFacing: "right",
        boxes: DRAFT1_START.boxes,
        clockBadgeKey: "clockPaused20",
        clockTone: "paused",
        stageProp: "dg_quiz",
        dgStep: 3,
        subtitleKey: "draftDg",
      },
      {
        atMs: 3300,
        beatId: "draft-dg",
        mapRows: MAP_DRAFT_1,
        character: "fox",
        playerPos: { ...DRAFT1_START.player },
        playerFacing: "right",
        boxes: DRAFT1_START.boxes,
        clockBadgeKey: "clockPaused20",
        clockTone: "paused",
        stageProp: "dg_quiz",
        dgStep: 4,
        subtitleKey: "draftDg",
        sfxCue: "aiSparkle",
      },
      {
        atMs: 4600,
        beatId: "draft-reroll",
        mapRows: MAP_DRAFT_1,
        character: "fox",
        playerPos: { ...DRAFT1_START.player },
        playerFacing: "right",
        boxes: DRAFT1_START.boxes,
        clockBadgeKey: "clockPaused20",
        clockTone: "paused",
        stageProp: "intro_dock",
        propFocus: "reroll",
        subtitleKey: "draftReroll",
      },
      {
        atMs: 5400,
        beatId: "draft-reroll",
        mapRows: MAP_DRAFT_2,
        character: "fox",
        playerPos: { ...DRAFT1_START.player },
        playerFacing: "right",
        boxes: DRAFT1_START.boxes,
        clockBadgeKey: "clockPaused20",
        clockTone: "paused",
        stageProp: "intro_dock",
        propFocus: "reroll",
        propClicking: true,
        subtitleKey: "draftReroll",
        sfxCue: "step",
      },
      {
        atMs: 5750,
        beatId: "draft-reroll",
        mapRows: MAP_DRAFT_2,
        character: "fox",
        playerPos: { ...DRAFT1_START.player },
        playerFacing: "right",
        boxes: DRAFT1_START.boxes,
        clockBadgeKey: "clockPaused20",
        clockTone: "paused",
        stageProp: "intro_dock",
        propFocus: "reroll",
        meme: "fox-cool",
        memeTagKey: "cool",
        subtitleKey: "draftReroll",
        sfxCue: "dealWithIt",
      },
      {
        atMs: 7600,
        beatId: "draft-reroll",
        mapRows: MAP_DRAFT_1,
        character: "fox",
        playerPos: { ...DRAFT1_START.player },
        playerFacing: "right",
        boxes: DRAFT1_START.boxes,
        clockBadgeKey: "clockPaused20",
        clockTone: "paused",
        stageProp: "intro_dock",
        propFocus: "reroll",
        propClicking: true,
        meme: "fox-cool",
        memeTagKey: "cool",
        subtitleKey: "draftReroll",
        sfxCue: "step",
      },
      {
        atMs: 9600,
        beatId: "draft-start",
        mapRows: MAP_DRAFT_1,
        character: "fox",
        playerPos: { ...DRAFT1_START.player },
        playerFacing: "right",
        boxes: DRAFT1_START.boxes,
        clockBadgeKey: "clockPaused20",
        clockTone: "paused",
        stageProp: "intro_dock",
        propFocus: "start",
        subtitleKey: "draftStart",
      },
      {
        atMs: 10600,
        beatId: "draft-start",
        mapRows: MAP_DRAFT_1,
        character: "fox",
        playerPos: { ...DRAFT1_START.player },
        playerFacing: "right",
        boxes: DRAFT1_START.boxes,
        clockBadgeKey: "clockLive20",
        clockTone: "live",
        stageProp: "intro_dock",
        propFocus: "start",
        propClicking: true,
        subtitleKey: "draftStart",
        sfxCue: "targetLock",
      },
    ],
  },
  {
    id: "cocreate",
    durationMs: 20400,
    keyframes: [
      {
        atMs: 0,
        beatId: "cocreate-ai",
        mapRows: MAP_DRAFT_1,
        character: "fox",
        playerPos: { ...DRAFT1_START.player },
        playerFacing: "right",
        boxes: DRAFT1_START.boxes,
        clockOverride: "19:52 ●",
        clockTone: "live",
        stageProp: "ai_ab_card",
        propFocus: "ai_a",
        subtitleKey: "cocreateAi",
      },
      {
        atMs: 1200,
        beatId: "cocreate-ai",
        mapRows: MAP_DRAFT_1,
        character: "fox",
        playerPos: { ...DRAFT1_START.player },
        playerFacing: "right",
        boxes: DRAFT1_START.boxes,
        clockOverride: "19:52 ●",
        clockTone: "live",
        stageProp: "ai_ab_card",
        propFocus: "ai_a",
        propClicking: true,
        subtitleKey: "cocreateAi",
        sfxCue: "step",
      },
      {
        atMs: 1600,
        beatId: "cocreate-ai",
        mapRows: MAP_AI_UPGRADED,
        character: "fox",
        playerPos: { ...DRAFT1_START.player },
        playerFacing: "right",
        boxes: DRAFT1_START.boxes,
        diffCoords: AI_DIFF_COORDS,
        clockOverride: "19:51 ●",
        clockTone: "live",
        stageProp: "ai_ab_card",
        propFocus: "ai_a",
        vfx: "scan_beam",
        meme: "fox-shock",
        memeTagKey: "shock",
        subtitleKey: "cocreateAi",
        sfxCue: "zap",
      },
      {
        atMs: 5400,
        beatId: "cocreate-player",
        mapRows: MAP_AI_UPGRADED,
        character: "fox",
        playerPos: { ...DRAFT1_START.player },
        playerFacing: "right",
        boxes: DRAFT1_START.boxes,
        clockOverride: "19:48 ●",
        clockTone: "live",
        stageProp: "edit_palette",
        propFocus: "edit_target",
        boardCursor: { x: 6, y: 4 },
        subtitleKey: "cocreatePlayer",
      },
      {
        atMs: 6300,
        beatId: "cocreate-player",
        mapRows: MAP_PLAYER_TWEAKED,
        character: "fox",
        playerPos: { ...PLAYER_TWEAKED_START.player },
        playerFacing: "right",
        boxes: PLAYER_TWEAKED_START.boxes,
        diffCoords: [
          { x: 6, y: 2 },
          { x: 6, y: 4 },
        ],
        clockOverride: "19:47 ●",
        clockTone: "live",
        stageProp: "edit_palette",
        propFocus: "edit_target",
        boardCursor: { x: 6, y: 4, clicking: true },
        tileMarker: { x: 6, y: 4, kind: "target_set" },
        subtitleKey: "cocreatePlayer",
        sfxCue: "push",
      },
      {
        atMs: 6700,
        beatId: "cocreate-player",
        mapRows: MAP_PLAYER_TWEAKED,
        character: "fox",
        playerPos: { ...PLAYER_TWEAKED_START.player },
        playerFacing: "right",
        boxes: PLAYER_TWEAKED_START.boxes,
        diffCoords: [
          { x: 6, y: 2 },
          { x: 6, y: 4 },
        ],
        clockOverride: "19:47 ●",
        clockTone: "live",
        stageProp: "edit_palette",
        propFocus: "edit_target",
        tileMarker: { x: 6, y: 4, kind: "target_set" },
        meme: "fox-smug",
        memeTagKey: "smug",
        subtitleKey: "cocreatePlayer",
      },
      {
        atMs: 9800,
        beatId: "cocreate-water",
        mapRows: MAP_PLAYER_TWEAKED,
        character: "fox",
        playerPos: { ...PLAYER_TWEAKED_START.player },
        playerFacing: "right",
        boxes: PLAYER_TWEAKED_START.boxes,
        clockOverride: "19:46 ●",
        clockTone: "live",
        stageProp: "edit_palette",
        propFocus: "edit_water",
        boardCursor: { x: 3, y: 0 },
        subtitleKey: "cocreateWaterRule",
      },
      {
        atMs: 10650,
        beatId: "cocreate-water",
        mapRows: MAP_PLAYER_TWEAKED,
        character: "fox",
        playerPos: { ...PLAYER_TWEAKED_START.player },
        playerFacing: "right",
        boxes: PLAYER_TWEAKED_START.boxes,
        diffCoords: [{ x: 3, y: 0 }],
        clockOverride: "19:45 ●",
        clockTone: "live",
        stageProp: "edit_palette",
        propFocus: "edit_water",
        boardCursor: { x: 3, y: 0, clicking: true },
        tileMarker: { x: 3, y: 0, kind: "forbidden" },
        subtitleKey: "cocreateWaterRule",
        sfxCue: "nope",
      },
      {
        atMs: 11000,
        beatId: "cocreate-water",
        mapRows: MAP_PLAYER_TWEAKED,
        character: "fox",
        playerPos: { ...PLAYER_TWEAKED_START.player },
        playerFacing: "right",
        boxes: PLAYER_TWEAKED_START.boxes,
        diffCoords: [{ x: 3, y: 0 }],
        clockOverride: "19:45 ●",
        clockTone: "live",
        stageProp: "edit_palette",
        propFocus: "edit_water",
        tileMarker: { x: 3, y: 0, kind: "forbidden" },
        meme: "fox-sweat",
        memeTagKey: "nope",
        subtitleKey: "cocreateWaterRule",
      },
      {
        atMs: 14000,
        beatId: "cocreate-playtest",
        mapRows: MAP_PLAYER_TWEAKED,
        character: "fox",
        playerPos: { ...PLAYER_TWEAKED_START.player },
        playerFacing: "right",
        boxes: PLAYER_TWEAKED_START.boxes,
        clockOverride: "19:44 ●",
        clockTone: "live",
        stageProp: "keycaps",
        subtitleKey: "cocreatePlaytest",
      },
      ...cocreatePlaytest.keyframes,
      {
        atMs: 16950,
        beatId: "cocreate-playtest",
        mapRows: MAP_PLAYER_TWEAKED,
        character: "fox",
        playerPos: { ...cocreatePlaytest.finalState.player },
        playerFacing: cocreatePlaytest.finalState.facing,
        boxes: cocreatePlaytest.finalState.boxes,
        charAnim: "idle",
        clockOverride: "19:41 ●",
        clockTone: "live",
        stageProp: "finalize_card",
        propFocus: "finalize",
        propClicking: true,
        vfx: "clear_glint",
        meme: "fox-cool",
        memeTagKey: "star",
        subtitleKey: "cocreatePlaytest",
        sfxCue: "win",
      },
    ],
  },
  {
    id: "showdown",
    durationMs: 21000,
    keyframes: [
      {
        atMs: 0,
        beatId: "showdown-swap",
        mapRows: MAP_PARTNER_SHOWDOWN,
        character: "frog",
        playerPos: { ...SHOWDOWN_START.player },
        playerFacing: "right",
        boxes: SHOWDOWN_START.boxes,
        overlay: "swap_split",
        subtitleKey: "showdownSwap",
        sfxCue: "swapWhoosh",
      },
      {
        atMs: 2100,
        beatId: "showdown-swap",
        mapRows: MAP_PARTNER_SHOWDOWN,
        character: "frog",
        playerPos: { ...SHOWDOWN_START.player },
        playerFacing: "right",
        boxes: SHOWDOWN_START.boxes,
        clockBadgeKey: "clockPaused30",
        clockTone: "paused",
        stageProp: "keycaps",
        subtitleKey: "showdownStart",
      },
      ...showdownBlunder.keyframes,
      {
        atMs: 5650,
        beatId: "showdown-freeze",
        mapRows: MAP_PARTNER_SHOWDOWN,
        character: "frog",
        playerPos: { ...blunderFreezeState.player },
        playerFacing: "right",
        boxes: blunderFreezeState.boxes,
        camera: { zoom: 1.15, focusX: 6.2, focusY: 2.2 },
        clockOverride: "00:26.9",
        clockTone: "urgent",
        stageProp: "keycaps",
        vfx: "freeze",
        subtitleKey: "showdownFreeze",
        sfxCue: "recordScratch",
      },
      {
        atMs: 5950,
        beatId: "showdown-freeze",
        mapRows: MAP_PARTNER_SHOWDOWN,
        character: "frog",
        playerPos: { ...blunderFreezeState.player },
        playerFacing: "right",
        boxes: blunderFreezeState.boxes,
        camera: { zoom: 1.15, focusX: 6.2, focusY: 2.2 },
        clockOverride: "00:26.9",
        clockTone: "urgent",
        stageProp: "keycaps",
        vfx: "freeze",
        meme: "frog-breakdown",
        memeTagKey: "sweat",
        subtitleKey: "showdownFreeze",
      },
      {
        atMs: 10000,
        beatId: "showdown-rewind",
        mapRows: MAP_PARTNER_SHOWDOWN,
        character: "frog",
        playerPos: { ...blunderFreezeState.player },
        playerFacing: "right",
        boxes: blunderFreezeState.boxes,
        clockOverride: "00:25.2",
        clockTone: "live",
        stageProp: "keycaps",
        activeKey: "r",
        vfx: "rewind",
        subtitleKey: "showdownRewind",
        sfxCue: "rewind",
      },
      ...showdownRewindFrames,
      {
        atMs: 11500,
        beatId: "showdown-rewind",
        mapRows: MAP_PARTNER_SHOWDOWN,
        character: "frog",
        playerPos: { ...SHOWDOWN_START.player },
        playerFacing: "right",
        boxes: SHOWDOWN_START.boxes,
        clockOverride: "00:24.1",
        clockTone: "live",
        stageProp: "keycaps",
        subtitleKey: "showdownRewind",
      },
      ...showdownClutchPart1.keyframes,
      {
        atMs: 14550,
        beatId: "showdown-clutch",
        mapRows: MAP_PARTNER_SHOWDOWN,
        character: "frog",
        playerPos: { ...showdownClutchPart1.finalState.player },
        playerFacing: showdownClutchPart1.finalState.facing,
        boxes: showdownClutchPart1.finalState.boxes,
        clockOverride: "00:06.1",
        clockTone: "urgent",
        stageProp: "keycaps",
        subtitleKey: "showdownClutch",
      },
      ...showdownClutchPart2.keyframes,
      {
        atMs: 17400,
        beatId: "showdown-clutch",
        mapRows: MAP_PARTNER_SHOWDOWN,
        character: "frog",
        playerPos: { ...showdownWinState.player },
        playerFacing: showdownWinState.facing,
        boxes: showdownWinState.boxes,
        charAnim: "idle",
        clockOverride: "00:01.4",
        clockTone: "live",
        stageProp: "keycaps",
        vfx: "clear_glint",
        meme: "frog-hype",
        memeTagKey: "clutch",
        subtitleKey: "showdownClutch",
        sfxCue: "win",
      },
    ],
  },
  {
    id: "finale",
    durationMs: 8400,
    keyframes: [
      {
        atMs: 0,
        beatId: "finale-compare",
        mapRows: MAP_PARTNER_SHOWDOWN,
        character: "frog",
        playerPos: { ...showdownWinState.player },
        playerFacing: "right",
        boxes: showdownWinState.boxes,
        overlay: "results_card",
        resultsReveal: "left",
        subtitleKey: "finaleCompare",
        sfxCue: "cry",
      },
      {
        atMs: 1700,
        beatId: "finale-compare",
        mapRows: MAP_PARTNER_SHOWDOWN,
        character: "frog",
        playerPos: { ...showdownWinState.player },
        playerFacing: "right",
        boxes: showdownWinState.boxes,
        overlay: "results_card",
        resultsReveal: "both",
        subtitleKey: "finaleCompare",
        sfxCue: "dealWithIt",
      },
      {
        atMs: 4000,
        beatId: "finale-wrapup",
        mapRows: MAP_PARTNER_SHOWDOWN,
        character: "frog",
        playerPos: { ...showdownWinState.player },
        playerFacing: "right",
        boxes: showdownWinState.boxes,
        overlay: "results_card",
        resultsReveal: "cta",
        subtitleKey: "finaleWrapup",
      },
    ],
  },
];

export interface ResolvedTheaterFrame {
  frame: TheaterKeyframe;
  frameIndex: number;
  progressPct: number;
}

/**
 * Deterministically resolves the active keyframe and chapter progress percentage for a timestamp.
 */
export function resolveFrameAt(
  chapter: TheaterChapter,
  elapsedMs: number,
): ResolvedTheaterFrame {
  const clamped = Math.max(0, Math.min(elapsedMs, chapter.durationMs));
  let frameIndex = 0;
  for (let i = 0; i < chapter.keyframes.length; i += 1) {
    if (chapter.keyframes[i].atMs <= clamped) {
      frameIndex = i;
    } else {
      break;
    }
  }
  const progressPct =
    chapter.durationMs > 0
      ? Math.min(100, Math.round((clamped / chapter.durationMs) * 100))
      : 100;

  return {
    frame: chapter.keyframes[frameIndex],
    frameIndex,
    progressPct,
  };
}

/**
 * Returns the unique ordered beats inside one chapter (start timestamp of first keyframe per beatId).
 */
export function getChapterBeats(chapter: TheaterChapter): TheaterBeatMeta[] {
  const beats: TheaterBeatMeta[] = [];
  const seen = new Set<string>();
  for (const kf of chapter.keyframes) {
    if (!seen.has(kf.beatId)) {
      seen.add(kf.beatId);
      beats.push({ id: kf.beatId, atMs: kf.atMs });
    }
  }
  return beats;
}

/**
 * Returns the flattened list of all beats across all chapters in playback order.
 */
export function getAllBeats(): GlobalBeatEntry[] {
  const all: GlobalBeatEntry[] = [];
  THEATER_CHAPTERS.forEach((chapter, chapterIdx) => {
    for (const beat of getChapterBeats(chapter)) {
      all.push({
        chapterIdx,
        chapterId: chapter.id,
        beatId: beat.id,
        atMs: beat.atMs,
      });
    }
  });
  return all;
}
