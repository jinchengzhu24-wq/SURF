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

export type ChapterId = "intro" | "cocreate" | "showdown" | "finale";

export type VfxMode =
  | "none"
  | "speedlines"
  | "lightning"
  | "freeze"
  | "rewind"
  | "confetti"
  | "shake";

export type SceneOverlay = "none" | "lobby" | "swap_banner" | "results_card";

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

export interface FloatingEmoji {
  id: string;
  char: string;
  xPct: number;
  yPct: number;
}

export interface CursorPose {
  xPct: number;
  yPct: number;
  clicking?: boolean;
  badgeKey?: BadgeKey;
}

export interface TheaterKeyframe {
  atMs: number;
  mapRows: readonly string[];
  character: "fox" | "frog";
  playerPos: { x: number; y: number };
  playerFacing: "left" | "right";
  boxes: readonly { id: number; x: number; y: number }[];
  diffCoords?: readonly { x: number; y: number }[];
  clockBadgeKey?: BadgeKey;
  clockOverride?: string;
  clockTone?: "paused" | "live" | "urgent";
  meme?: MemeKind | null;
  memeTagKey?: MemeTagKey;
  emojis?: readonly FloatingEmoji[];
  cursor?: CursorPose | null;
  vfx?: VfxMode;
  overlay?: SceneOverlay;
  actionPillKey?: BadgeKey;
  actionTone?: "gold" | "green" | "danger" | "dark";
  subtitleKey: SubtitleKey;
  sfxCue?: SfxCue;
}

export interface TheaterChapter {
  id: ChapterId;
  durationMs: number;
  keyframes: readonly TheaterKeyframe[];
}

export const THEATER_CHAPTERS: readonly TheaterChapter[] = [
  {
    id: "intro",
    durationMs: 5600,
    keyframes: [
      {
        atMs: 0,
        mapRows: MAP_DRAFT_1,
        character: "fox",
        playerPos: { x: 2, y: 3 },
        playerFacing: "right",
        boxes: [{ id: 1, x: 4, y: 3 }],
        clockBadgeKey: "clockPaused20",
        clockTone: "paused",
        overlay: "lobby",
        emojis: [{ id: "hi5", char: "🤝", xPct: 50, yPct: 48 }],
        subtitleKey: "introLobby",
        sfxCue: "aiSparkle",
      },
      {
        atMs: 1700,
        mapRows: MAP_DRAFT_1,
        character: "fox",
        playerPos: { x: 2, y: 3 },
        playerFacing: "right",
        boxes: [{ id: 1, x: 4, y: 3 }],
        clockBadgeKey: "clockPaused20",
        clockTone: "paused",
        actionPillKey: "rerollBtn",
        actionTone: "dark",
        cursor: { xPct: 76, yPct: 16 },
        subtitleKey: "introReroll",
      },
      {
        atMs: 2450,
        mapRows: MAP_DRAFT_2,
        character: "fox",
        playerPos: { x: 2, y: 3 },
        playerFacing: "right",
        boxes: [{ id: 1, x: 4, y: 3 }],
        clockBadgeKey: "clockPaused20",
        clockTone: "paused",
        actionPillKey: "rerollBtn",
        actionTone: "gold",
        cursor: { xPct: 76, yPct: 16, clicking: true },
        meme: "cool",
        memeTagKey: "cool",
        emojis: [{ id: "tea", char: "☕", xPct: 31, yPct: 24 }],
        subtitleKey: "introReroll",
        sfxCue: "dealWithIt",
      },
      {
        atMs: 3500,
        mapRows: MAP_DRAFT_1,
        character: "fox",
        playerPos: { x: 2, y: 3 },
        playerFacing: "right",
        boxes: [{ id: 1, x: 4, y: 3 }],
        clockBadgeKey: "clockPaused20",
        clockTone: "paused",
        actionPillKey: "startCoCreateBtn",
        actionTone: "green",
        cursor: { xPct: 74, yPct: 82 },
        meme: "cool",
        memeTagKey: "cool",
        subtitleKey: "introReroll",
        sfxCue: "step",
      },
      {
        atMs: 4350,
        mapRows: MAP_DRAFT_1,
        character: "fox",
        playerPos: { x: 2, y: 3 },
        playerFacing: "right",
        boxes: [{ id: 1, x: 4, y: 3 }],
        clockBadgeKey: "clockLive20",
        clockTone: "live",
        actionPillKey: "startCoCreateBtn",
        actionTone: "green",
        cursor: { xPct: 74, yPct: 82, clicking: true },
        emojis: [{ id: "go", char: "✨", xPct: 74, yPct: 16 }],
        subtitleKey: "introStart",
        sfxCue: "targetLock",
      },
    ],
  },
  {
    id: "cocreate",
    durationMs: 9600,
    keyframes: [
      {
        atMs: 0,
        mapRows: MAP_DRAFT_1,
        character: "fox",
        playerPos: { x: 2, y: 3 },
        playerFacing: "right",
        boxes: [{ id: 1, x: 4, y: 3 }],
        clockOverride: "19:52 ●",
        clockTone: "live",
        actionPillKey: "askAiBtn",
        actionTone: "gold",
        cursor: { xPct: 74, yPct: 20, clicking: true },
        subtitleKey: "cocreateAi",
      },
      {
        atMs: 700,
        mapRows: MAP_AI_UPGRADED,
        character: "fox",
        playerPos: { x: 2, y: 3 },
        playerFacing: "right",
        boxes: [{ id: 1, x: 4, y: 3 }],
        diffCoords: [
          { x: 5, y: 2 },
          { x: 5, y: 3 },
          { x: 3, y: 5 },
        ],
        clockOverride: "19:51 ●",
        clockTone: "live",
        vfx: "lightning",
        meme: "shock",
        memeTagKey: "shock",
        emojis: [
          { id: "zap", char: "⚡", xPct: 58, yPct: 44 },
          { id: "qm", char: "⁉️", xPct: 33, yPct: 22 },
        ],
        subtitleKey: "cocreateAi",
        sfxCue: "zap",
      },
      {
        atMs: 2600,
        mapRows: MAP_PLAYER_TWEAKED,
        character: "fox",
        playerPos: { x: 2, y: 3 },
        playerFacing: "right",
        boxes: [{ id: 1, x: 4, y: 3 }],
        diffCoords: [
          { x: 6, y: 2 },
          { x: 6, y: 4 },
        ],
        clockOverride: "19:48 ●",
        clockTone: "live",
        cursor: { xPct: 72, yPct: 62, clicking: true },
        meme: "smug",
        memeTagKey: "smug",
        emojis: [{ id: "dev", char: "😈", xPct: 33, yPct: 24 }],
        subtitleKey: "cocreatePlayer",
        sfxCue: "push",
      },
      {
        atMs: 4200,
        mapRows: MAP_PLAYER_TWEAKED,
        character: "fox",
        playerPos: { x: 2, y: 3 },
        playerFacing: "right",
        boxes: [{ id: 1, x: 4, y: 3 }],
        diffCoords: [{ x: 3, y: 1 }],
        clockOverride: "19:46 ●",
        clockTone: "live",
        vfx: "shake",
        actionPillKey: "waterNopeBtn",
        actionTone: "danger",
        cursor: { xPct: 39, yPct: 22, clicking: true },
        meme: "shock",
        memeTagKey: "nope",
        emojis: [{ id: "no", char: "💦", xPct: 39, yPct: 24 }],
        subtitleKey: "cocreateWaterRule",
        sfxCue: "nope",
      },
      {
        atMs: 5600,
        mapRows: MAP_PLAYER_TWEAKED,
        character: "fox",
        playerPos: { x: 4, y: 2 },
        playerFacing: "right",
        boxes: [{ id: 1, x: 4, y: 3 }],
        clockOverride: "19:44 ●",
        clockTone: "live",
        vfx: "speedlines",
        emojis: [{ id: "dash1", char: "💨", xPct: 38, yPct: 36 }],
        subtitleKey: "cocreatePlaytest",
        sfxCue: "step",
      },
      {
        atMs: 6350,
        mapRows: MAP_PLAYER_TWEAKED,
        character: "fox",
        playerPos: { x: 3, y: 4 },
        playerFacing: "right",
        boxes: [{ id: 1, x: 4, y: 4 }],
        clockOverride: "19:43 ●",
        clockTone: "live",
        vfx: "speedlines",
        emojis: [{ id: "dash2", char: "💨", xPct: 33, yPct: 62 }],
        subtitleKey: "cocreatePlaytest",
        sfxCue: "push",
      },
      {
        atMs: 7050,
        mapRows: MAP_PLAYER_TWEAKED,
        character: "fox",
        playerPos: { x: 5, y: 4 },
        playerFacing: "right",
        boxes: [{ id: 1, x: 6, y: 4 }],
        clockOverride: "19:42 ●",
        clockTone: "live",
        vfx: "confetti",
        meme: "star",
        memeTagKey: "star",
        actionPillKey: "finalizeBtn",
        actionTone: "gold",
        emojis: [
          { id: "ok", char: "👍", xPct: 60, yPct: 40 },
          { id: "win", char: "🎉", xPct: 72, yPct: 50 },
        ],
        subtitleKey: "cocreatePlaytest",
        sfxCue: "win",
      },
    ],
  },
  {
    id: "showdown",
    durationMs: 10000,
    keyframes: [
      {
        atMs: 0,
        mapRows: MAP_PARTNER_SHOWDOWN,
        character: "frog",
        playerPos: { x: 2, y: 2 },
        playerFacing: "right",
        boxes: [
          { id: 1, x: 4, y: 2 },
          { id: 2, x: 3, y: 4 },
        ],
        overlay: "swap_banner",
        subtitleKey: "showdownSwap",
        sfxCue: "swapWhoosh",
      },
      {
        atMs: 1250,
        mapRows: MAP_PARTNER_SHOWDOWN,
        character: "frog",
        playerPos: { x: 2, y: 2 },
        playerFacing: "right",
        boxes: [
          { id: 1, x: 4, y: 2 },
          { id: 2, x: 3, y: 4 },
        ],
        clockBadgeKey: "clockPaused30",
        clockTone: "paused",
        subtitleKey: "showdownStart",
      },
      {
        atMs: 2000,
        mapRows: MAP_PARTNER_SHOWDOWN,
        character: "frog",
        playerPos: { x: 6, y: 2 },
        playerFacing: "right",
        boxes: [
          { id: 1, x: 7, y: 2 },
          { id: 2, x: 3, y: 4 },
        ],
        clockOverride: "00:28.4",
        clockTone: "live",
        emojis: [{ id: "splash", char: "💨", xPct: 58, yPct: 35 }],
        subtitleKey: "showdownStart",
        sfxCue: "push",
      },
      {
        atMs: 2750,
        mapRows: MAP_PARTNER_SHOWDOWN,
        character: "frog",
        playerPos: { x: 7, y: 2 },
        playerFacing: "right",
        boxes: [
          { id: 1, x: 7, y: 1 },
          { id: 2, x: 3, y: 4 },
        ],
        clockOverride: "00:27.1",
        clockTone: "live",
        subtitleKey: "showdownFreeze",
        sfxCue: "push",
      },
      {
        atMs: 3450,
        mapRows: MAP_PARTNER_SHOWDOWN,
        character: "frog",
        playerPos: { x: 7, y: 2 },
        playerFacing: "right",
        boxes: [
          { id: 1, x: 7, y: 1 },
          { id: 2, x: 3, y: 4 },
        ],
        clockOverride: "00:27.1",
        clockTone: "urgent",
        vfx: "freeze",
        meme: "sweat",
        memeTagKey: "sweat",
        emojis: [{ id: "rip", char: "💔", xPct: 78, yPct: 22 }],
        subtitleKey: "showdownFreeze",
        sfxCue: "recordScratch",
      },
      {
        atMs: 4750,
        mapRows: MAP_PARTNER_SHOWDOWN,
        character: "frog",
        playerPos: { x: 2, y: 2 },
        playerFacing: "right",
        boxes: [
          { id: 1, x: 4, y: 2 },
          { id: 2, x: 3, y: 4 },
        ],
        clockOverride: "00:25.8",
        clockTone: "live",
        vfx: "rewind",
        actionPillKey: "pressRBtn",
        actionTone: "gold",
        cursor: { xPct: 75, yPct: 85, clicking: true },
        emojis: [{ id: "rev", char: "⏪", xPct: 50, yPct: 48 }],
        subtitleKey: "showdownRewind",
        sfxCue: "rewind",
      },
      {
        atMs: 5750,
        mapRows: MAP_PARTNER_SHOWDOWN,
        character: "frog",
        playerPos: { x: 5, y: 2 },
        playerFacing: "right",
        boxes: [
          { id: 1, x: 6, y: 2 },
          { id: 2, x: 3, y: 4 },
        ],
        clockOverride: "00:05.4",
        clockTone: "urgent",
        vfx: "speedlines",
        meme: "cool",
        memeTagKey: "clutch",
        emojis: [{ id: "lock1", char: "✨", xPct: 72, yPct: 32 }],
        subtitleKey: "showdownRewind",
        sfxCue: "targetLock",
      },
      {
        atMs: 6750,
        mapRows: MAP_PARTNER_SHOWDOWN,
        character: "frog",
        playerPos: { x: 2, y: 4 },
        playerFacing: "left",
        boxes: [
          { id: 1, x: 6, y: 2 },
          { id: 2, x: 3, y: 4 },
        ],
        clockOverride: "00:03.1",
        clockTone: "urgent",
        vfx: "speedlines",
        meme: "cool",
        emojis: [{ id: "zip", char: "💨", xPct: 36, yPct: 50 }],
        subtitleKey: "showdownClutch",
        sfxCue: "step",
      },
      {
        atMs: 7850,
        mapRows: MAP_PARTNER_SHOWDOWN,
        character: "frog",
        playerPos: { x: 5, y: 4 },
        playerFacing: "right",
        boxes: [
          { id: 1, x: 6, y: 2 },
          { id: 2, x: 6, y: 4 },
        ],
        clockOverride: "00:01.4",
        clockTone: "live",
        vfx: "confetti",
        meme: "star",
        memeTagKey: "star",
        emojis: [
          { id: "party1", char: "🎉", xPct: 30, yPct: 30 },
          { id: "party2", char: "🔥", xPct: 72, yPct: 56 },
        ],
        subtitleKey: "showdownClutch",
        sfxCue: "win",
      },
    ],
  },
  {
    id: "finale",
    durationMs: 4800,
    keyframes: [
      {
        atMs: 0,
        mapRows: MAP_PARTNER_SHOWDOWN,
        character: "frog",
        playerPos: { x: 5, y: 4 },
        playerFacing: "right",
        boxes: [
          { id: 1, x: 6, y: 2 },
          { id: 2, x: 6, y: 4 },
        ],
        overlay: "results_card",
        vfx: "confetti",
        subtitleKey: "finaleResults",
        sfxCue: "cry",
      },
      {
        atMs: 2200,
        mapRows: MAP_PARTNER_SHOWDOWN,
        character: "frog",
        playerPos: { x: 5, y: 4 },
        playerFacing: "right",
        boxes: [
          { id: 1, x: 6, y: 2 },
          { id: 2, x: 6, y: 4 },
        ],
        overlay: "results_card",
        subtitleKey: "finaleResults",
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
