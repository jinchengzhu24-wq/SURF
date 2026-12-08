import type { TranslationKey } from "../i18n";
import { PET_THROW_SPEECH_SPEED } from "./petEngine";

export const PET_IDLE_GUIDE_INTERVAL_MS = 30_000;
export const PET_TYPING_GRACE_MS = 15_000;
export const PET_THINKING_SLOW_MS = 10_000;
export const PET_CLICK_DEBOUNCE_MS = 1_200;
export const PET_FUN_COOLDOWN_MS = 18_000;

const THINK_DURATION_MS = 3_800;
const REPLY_SUCCESS_DURATION_MS = 3_200;
const REPLY_FAILURE_DURATION_MS = 3_800;
const GUIDE_DURATION_MS = 4_500;
const CLICK_GUIDE_DURATION_MS = 4_200;
const CLICK_THINKING_DURATION_MS = 2_800;
const DEADLINE_DURATION_MS = 4_500;
const DRAG_DURATION_MS = 2_000;
const THROW_DURATION_MS = 1_800;

export type PetSpeechTone = "guide" | "thinking" | "success" | "warning" | "fun";
export type PetSpeechPriority = "low" | "normal" | "high";
export type PetSpeechSource =
  | "thinking"
  | "thinking_slow"
  | "success"
  | "failure"
  | "guide"
  | "deadline"
  | "click"
  | "drag"
  | "throw";

export type PetSpeechKey = Extract<TranslationKey, `petSpeech.${string}`>;

export interface PetSpeechBubble {
  id: number;
  textKey: PetSpeechKey;
  tone: PetSpeechTone;
  priority: PetSpeechPriority;
  expiresAtMs: number;
  source: PetSpeechSource;
}

export interface PetWorkspaceContext {
  thinkingKind: "none" | "assessment" | "proposal" | "chat";
  autoRetrying: boolean;
  isDirty: boolean;
  hasValidationError: boolean;
  isHistoricalStage: boolean;
  hasPendingProposal: boolean;
  isBinaryClarifying: boolean;
  hasBlockingCard: boolean;
  canEditSelected: boolean;
  hasPlayAttemptsOnSelected: boolean;
  stageCount: number;
  isDeadlineExpired: boolean;
  deadlineState: "normal" | "warning" | "critical" | "expired" | "";
  deadlineSessionKey: string;
  finalizeModalOpen: boolean;
  unityPlayActive: boolean;
}

export interface PetSpeechMemory {
  nextId: number;
  active: PetSpeechBubble | null;
  lastKeyByPool: Record<string, PetSpeechKey | undefined>;
  freeGuideCursor: number;
  lastClickAtMs: number;
  lastFunAtMs: number;
  dragGestureSpoke: boolean;
  announcedDeadlineKeys: string[];
  thinkingSlowSpoken: boolean;
}

const DRAG_POOL: readonly PetSpeechKey[] = [
  "petSpeech.drag1",
  "petSpeech.drag2",
  "petSpeech.drag3",
];

const THROW_POOL: readonly PetSpeechKey[] = [
  "petSpeech.throw1",
  "petSpeech.throw2",
];

function emitBubble(
  memory: PetSpeechMemory,
  params: {
    textKey: PetSpeechKey;
    tone: PetSpeechTone;
    priority: PetSpeechPriority;
    durationMs: number;
    source: PetSpeechSource;
    nowMs: number;
  },
  patch: Partial<PetSpeechMemory> = {},
): PetSpeechMemory {
  const id = memory.nextId;
  return {
    ...memory,
    ...patch,
    nextId: id + 1,
    active: {
      id,
      textKey: params.textKey,
      tone: params.tone,
      priority: params.priority,
      expiresAtMs: params.nowMs + params.durationMs,
      source: params.source,
    },
  };
}

function hasActiveHighPriorityBubble(memory: PetSpeechMemory, nowMs: number): boolean {
  return Boolean(
    memory.active && memory.active.expiresAtMs > nowMs && memory.active.priority === "high",
  );
}

/** Creates an empty speech state memory for a workspace session. */
export function createPetSpeechMemory(): PetSpeechMemory {
  return {
    nextId: 1,
    active: null,
    lastKeyByPool: {},
    freeGuideCursor: 0,
    lastClickAtMs: -Infinity,
    lastFunAtMs: -Infinity,
    dragGestureSpoke: false,
    announcedDeadlineKeys: [],
    thinkingSlowSpoken: false,
  };
}

/** Clears an expired active bubble without touching cooldowns or cursor history. */
export function pruneExpiredSpeech(memory: PetSpeechMemory, nowMs: number): PetSpeechMemory {
  if (!memory.active || memory.active.expiresAtMs > nowMs) {
    return memory;
  }
  return {
    ...memory,
    active: null,
  };
}

/** Picks an item from `pool` deterministically without repeating `lastKey` when alternatives exist. */
export function pickNonRepeatingKey(
  pool: readonly PetSpeechKey[],
  lastKey: PetSpeechKey | undefined,
  seed: number,
): PetSpeechKey {
  if (pool.length === 1) return pool[0];
  const normalizedIndex = Math.abs(Math.floor(seed)) % pool.length;
  const candidate = pool[normalizedIndex];
  if (candidate !== lastKey) return candidate;
  return pool[(normalizedIndex + 1) % pool.length];
}

/** Resolves the most helpful neutral guide line for the current workspace state. */
export function resolveContextualGuideKey(
  ctx: PetWorkspaceContext,
  memory: PetSpeechMemory,
): { key: PetSpeechKey; nextCursor: number } {
  if (ctx.isDeadlineExpired) {
    return { key: "petSpeech.guideExpired", nextCursor: memory.freeGuideCursor };
  }
  if (ctx.isDirty) {
    return { key: "petSpeech.guideSaveDraft", nextCursor: memory.freeGuideCursor };
  }
  if (ctx.hasValidationError) {
    return { key: "petSpeech.guideFixValidation", nextCursor: memory.freeGuideCursor };
  }
  if (ctx.isHistoricalStage) {
    return { key: "petSpeech.guideReturnCurrent", nextCursor: memory.freeGuideCursor };
  }
  if (ctx.hasPendingProposal) {
    return { key: "petSpeech.guidePendingProposal", nextCursor: memory.freeGuideCursor };
  }
  if (ctx.isBinaryClarifying) {
    return { key: "petSpeech.guideBinaryChoice", nextCursor: memory.freeGuideCursor };
  }
  if (ctx.hasBlockingCard) {
    return { key: "petSpeech.guideResolveCard", nextCursor: memory.freeGuideCursor };
  }

  const freePool: PetSpeechKey[] = [
    "petSpeech.guideChatOrProposal",
    "petSpeech.guideManualEdit",
  ];
  if (!ctx.hasPlayAttemptsOnSelected) {
    freePool.push("petSpeech.guidePlaytest");
  }
  if (ctx.stageCount >= 2) {
    freePool.push("petSpeech.guideFinalize");
  }

  const lastFree = memory.lastKeyByPool.free;
  const key = pickNonRepeatingKey(freePool, lastFree, memory.freeGuideCursor);
  return {
    key,
    nextCursor: memory.freeGuideCursor + 1,
  };
}

/** Emits context-aware thinking speech when AI starts generating. */
export function onPetThinkingStarted(
  memory: PetSpeechMemory,
  ctx: PetWorkspaceContext,
  nowMs: number,
): PetSpeechMemory {
  if (ctx.thinkingKind === "none") return memory;
  const textKey: PetSpeechKey =
    ctx.thinkingKind === "assessment"
      ? "petSpeech.thinkAssessment"
      : ctx.thinkingKind === "proposal"
        ? "petSpeech.thinkProposal"
        : "petSpeech.thinkChat";
  return emitBubble(
    memory,
    {
      textKey,
      tone: "thinking",
      priority: "high",
      durationMs: THINK_DURATION_MS,
      source: "thinking",
      nowMs,
    },
    { thinkingSlowSpoken: false },
  );
}

/** Emits a follow-up reassurance line once when thinking takes >= 10s or enters auto-retry. */
export function onPetThinkingStillWaiting(
  memory: PetSpeechMemory,
  ctx: PetWorkspaceContext,
  nowMs: number,
): PetSpeechMemory {
  if (ctx.thinkingKind === "none" || memory.thinkingSlowSpoken) return memory;
  return emitBubble(
    memory,
    {
      textKey: "petSpeech.thinkSlow",
      tone: "thinking",
      priority: "high",
      durationMs: THINK_DURATION_MS,
      source: "thinking_slow",
      nowMs,
    },
    { thinkingSlowSpoken: true },
  );
}

/** Emits a celebratory reply cue tailored to what just arrived (proposal, A/B card, or text). */
export function onPetReplySuccessSpeech(
  memory: PetSpeechMemory,
  ctx: PetWorkspaceContext,
  nowMs: number,
): PetSpeechMemory {
  const textKey: PetSpeechKey = ctx.hasPendingProposal
    ? "petSpeech.replyProposal"
    : ctx.isBinaryClarifying
      ? "petSpeech.replyBinary"
      : "petSpeech.replyReady";
  return emitBubble(
    memory,
    {
      textKey,
      tone: "success",
      priority: "high",
      durationMs: REPLY_SUCCESS_DURATION_MS,
      source: "success",
      nowMs,
    },
    { thinkingSlowSpoken: false },
  );
}

/** Emits a gentle retry hint on terminal generation failure. */
export function onPetReplyFailureSpeech(
  memory: PetSpeechMemory,
  nowMs: number,
): PetSpeechMemory {
  return emitBubble(
    memory,
    {
      textKey: "petSpeech.replyFailure",
      tone: "warning",
      priority: "high",
      durationMs: REPLY_FAILURE_DURATION_MS,
      source: "failure",
      nowMs,
    },
    { thinkingSlowSpoken: false },
  );
}

/** Announces each formal deadline milestone (`warning`, `critical`, `expired`) once per deadline. */
export function onPetDeadlineTier(
  memory: PetSpeechMemory,
  ctx: PetWorkspaceContext,
  nowMs: number,
): PetSpeechMemory {
  if (
    !ctx.deadlineSessionKey ||
    (ctx.deadlineState !== "warning" &&
      ctx.deadlineState !== "critical" &&
      ctx.deadlineState !== "expired")
  ) {
    return memory;
  }

  const token = `${ctx.deadlineSessionKey}:${ctx.deadlineState}`;
  if (memory.announcedDeadlineKeys.includes(token)) {
    return memory;
  }

  const textKey: PetSpeechKey =
    ctx.deadlineState === "warning"
      ? "petSpeech.deadlineWarning"
      : ctx.deadlineState === "critical"
        ? "petSpeech.deadlineCritical"
        : "petSpeech.deadlineExpired";

  return emitBubble(
    memory,
    {
      textKey,
      tone: "warning",
      priority: "high",
      durationMs: DEADLINE_DURATION_MS,
      source: "deadline",
      nowMs,
    },
    {
      announcedDeadlineKeys: [...memory.announcedDeadlineKeys, token],
    },
  );
}

/** Triggers a contextual guide bubble after fixed 30s inactivity if nothing blocks it. */
export function onPetIdleGuideTick(
  memory: PetSpeechMemory,
  ctx: PetWorkspaceContext,
  nowMs: number,
  lastActivityAtMs: number,
  lastTypingAtMs: number,
): PetSpeechMemory {
  if (ctx.thinkingKind !== "none" || ctx.finalizeModalOpen || ctx.unityPlayActive) {
    return memory;
  }
  if (
    nowMs - lastActivityAtMs < PET_IDLE_GUIDE_INTERVAL_MS ||
    nowMs - lastTypingAtMs < PET_TYPING_GRACE_MS
  ) {
    return memory;
  }
  if (hasActiveHighPriorityBubble(memory, nowMs)) {
    return memory;
  }

  const { key, nextCursor } = resolveContextualGuideKey(ctx, memory);
  const nextLastKeyByPool =
    nextCursor !== memory.freeGuideCursor
      ? { ...memory.lastKeyByPool, free: key }
      : memory.lastKeyByPool;

  return emitBubble(
    memory,
    {
      textKey: key,
      tone: "guide",
      priority: "normal",
      durationMs: GUIDE_DURATION_MS,
      source: "guide",
      nowMs,
    },
    {
      freeGuideCursor: nextCursor,
      lastKeyByPool: nextLastKeyByPool,
    },
  );
}

/** On-demand guide when the user clicks the fox (with 1.2s debounce). */
export function onPetClicked(
  memory: PetSpeechMemory,
  ctx: PetWorkspaceContext,
  nowMs: number,
): PetSpeechMemory {
  if (nowMs - memory.lastClickAtMs < PET_CLICK_DEBOUNCE_MS) {
    return memory;
  }
  if (ctx.thinkingKind !== "none") {
    return emitBubble(
      memory,
      {
        textKey: "petSpeech.clickWhileThinking",
        tone: "thinking",
        priority: "normal",
        durationMs: CLICK_THINKING_DURATION_MS,
        source: "click",
        nowMs,
      },
      { lastClickAtMs: nowMs },
    );
  }

  const { key, nextCursor } = resolveContextualGuideKey(ctx, memory);
  const nextLastKeyByPool =
    nextCursor !== memory.freeGuideCursor
      ? { ...memory.lastKeyByPool, free: key }
      : memory.lastKeyByPool;

  return emitBubble(
    memory,
    {
      textKey: key,
      tone: "guide",
      priority: "normal",
      durationMs: CLICK_GUIDE_DURATION_MS,
      source: "click",
      nowMs,
    },
    {
      lastClickAtMs: nowMs,
      freeGuideCursor: nextCursor,
      lastKeyByPool: nextLastKeyByPool,
    },
  );
}

/** Low-priority playful reaction when dragging the fox away from rest (18s cooldown). */
export function onPetDragMoved(memory: PetSpeechMemory, nowMs: number): PetSpeechMemory {
  if (hasActiveHighPriorityBubble(memory, nowMs)) return memory;
  if (nowMs - memory.lastFunAtMs < PET_FUN_COOLDOWN_MS) return memory;

  const key = pickNonRepeatingKey(DRAG_POOL, memory.lastKeyByPool.drag, memory.nextId);
  return emitBubble(
    memory,
    {
      textKey: key,
      tone: "fun",
      priority: "low",
      durationMs: DRAG_DURATION_MS,
      source: "drag",
      nowMs,
    },
    {
      lastFunAtMs: nowMs,
      dragGestureSpoke: true,
      lastKeyByPool: { ...memory.lastKeyByPool, drag: key },
    },
  );
}

/** Low-priority flight line when flung fast (> 650 px/s); gentle drops stay quiet. */
export function onPetThrown(
  memory: PetSpeechMemory,
  releaseSpeed: number,
  nowMs: number,
): PetSpeechMemory {
  const baseMemory = memory.dragGestureSpoke ? { ...memory, dragGestureSpoke: false } : memory;
  if (releaseSpeed <= PET_THROW_SPEECH_SPEED) return baseMemory;
  if (hasActiveHighPriorityBubble(baseMemory, nowMs)) return baseMemory;
  if (!memory.dragGestureSpoke && nowMs - baseMemory.lastFunAtMs < PET_FUN_COOLDOWN_MS) {
    return baseMemory;
  }

  const key = pickNonRepeatingKey(THROW_POOL, baseMemory.lastKeyByPool.throw, baseMemory.nextId);
  return emitBubble(
    baseMemory,
    {
      textKey: key,
      tone: "fun",
      priority: "low",
      durationMs: THROW_DURATION_MS,
      source: "throw",
      nowMs,
    },
    {
      lastFunAtMs: nowMs,
      lastKeyByPool: { ...baseMemory.lastKeyByPool, throw: key },
    },
  );
}
