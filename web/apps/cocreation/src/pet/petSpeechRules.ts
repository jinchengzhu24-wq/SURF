import type { TranslationKey } from "../i18n";
import { PET_THROW_SPEECH_SPEED } from "./petEngine";

export const PET_IDLE_GUIDE_INTERVAL_MS = 30_000;
export const PET_TYPING_GRACE_MS = 15_000;
export const PET_THINKING_SLOW_MS = 10_000;
export const PET_CLICK_DEBOUNCE_MS = 1_200;
export const PET_FUN_COOLDOWN_MS = 18_000;
export const PET_RAPID_CLICK_WINDOW_MS = 20_000;
export const PET_RAPID_CLICK_THRESHOLD = 3;
export const PET_GREETING_DELAY_MS = 600;

const THINK_DURATION_MS = 3_800;
const REPLY_SUCCESS_DURATION_MS = 3_200;
const REPLY_FAILURE_DURATION_MS = 3_800;
const GUIDE_DURATION_MS = 4_500;
const CLICK_GUIDE_DURATION_MS = 4_200;
const CLICK_THINKING_DURATION_MS = 2_800;
const CLICK_POKE_DURATION_MS = 3_200;
const GREETING_DURATION_MS = 3_800;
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
  | "greeting"
  | "click"
  | "drag"
  | "throw";

export type PetSpeechKey = Extract<TranslationKey, `petSpeech.${string}`>;

export const SPEECH_POOLS = {
  thinkAssessment: [
    "petSpeech.thinkAssessment",
    "petSpeech.thinkAssessment2",
    "petSpeech.thinkAssessment3",
    "petSpeech.thinkAssessment4",
  ],
  thinkProposal: [
    "petSpeech.thinkProposal",
    "petSpeech.thinkProposal2",
    "petSpeech.thinkProposal3",
    "petSpeech.thinkProposal4",
  ],
  thinkChat: [
    "petSpeech.thinkChat",
    "petSpeech.thinkChat2",
    "petSpeech.thinkChat3",
    "petSpeech.thinkChat4",
  ],
  thinkSlow: [
    "petSpeech.thinkSlow",
    "petSpeech.thinkSlow2",
    "petSpeech.thinkSlow3",
    "petSpeech.thinkSlow4",
  ],
  replyReady: [
    "petSpeech.replyReady",
    "petSpeech.replyReady2",
    "petSpeech.replyReady3",
    "petSpeech.replyReady4",
  ],
  replyProposal: [
    "petSpeech.replyProposal",
    "petSpeech.replyProposal2",
    "petSpeech.replyProposal3",
    "petSpeech.replyProposal4",
  ],
  replyBinary: [
    "petSpeech.replyBinary",
    "petSpeech.replyBinary2",
    "petSpeech.replyBinary3",
    "petSpeech.replyBinary4",
  ],
  replyFailure: [
    "petSpeech.replyFailure",
    "petSpeech.replyFailure2",
    "petSpeech.replyFailure3",
    "petSpeech.replyFailure4",
  ],
  guideSaveDraft: [
    "petSpeech.guideSaveDraft",
    "petSpeech.guideSaveDraft2",
    "petSpeech.guideSaveDraft3",
  ],
  guideFixValidation: [
    "petSpeech.guideFixValidation",
    "petSpeech.guideFixValidation2",
    "petSpeech.guideFixValidation3",
  ],
  guideReturnCurrent: [
    "petSpeech.guideReturnCurrent",
    "petSpeech.guideReturnCurrent2",
    "petSpeech.guideReturnCurrent3",
  ],
  guidePendingProposal: [
    "petSpeech.guidePendingProposal",
    "petSpeech.guidePendingProposal2",
    "petSpeech.guidePendingProposal3",
  ],
  guideBinaryChoice: [
    "petSpeech.guideBinaryChoice",
    "petSpeech.guideBinaryChoice2",
    "petSpeech.guideBinaryChoice3",
  ],
  guideResolveCard: [
    "petSpeech.guideResolveCard",
    "petSpeech.guideResolveCard2",
    "petSpeech.guideResolveCard3",
  ],
  guideExpired: [
    "petSpeech.guideExpired",
    "petSpeech.guideExpired2",
  ],
  guideChatOrProposal: [
    "petSpeech.guideChatOrProposal",
    "petSpeech.guideChatOrProposal2",
    "petSpeech.guideChatOrProposal3",
  ],
  guideManualEdit: [
    "petSpeech.guideManualEdit",
    "petSpeech.guideManualEdit2",
    "petSpeech.guideManualEdit3",
  ],
  guidePlaytest: [
    "petSpeech.guidePlaytest",
    "petSpeech.guidePlaytest2",
    "petSpeech.guidePlaytest3",
  ],
  guideHistory: [
    "petSpeech.guideHistory",
    "petSpeech.guideHistory2",
  ],
  guideFinalize: [
    "petSpeech.guideFinalize",
    "petSpeech.guideFinalize2",
  ],
  guideChill: [
    "petSpeech.guideChill",
    "petSpeech.guideChill2",
  ],
  deadlineWarning: [
    "petSpeech.deadlineWarning",
    "petSpeech.deadlineWarning2",
  ],
  deadlineCritical: [
    "petSpeech.deadlineCritical",
    "petSpeech.deadlineCritical2",
  ],
  deadlineExpired: [
    "petSpeech.deadlineExpired",
    "petSpeech.deadlineExpired2",
  ],
  clickWhileThinking: [
    "petSpeech.clickWhileThinking",
    "petSpeech.clickWhileThinking2",
    "petSpeech.clickWhileThinking3",
    "petSpeech.clickWhileThinking4",
  ],
  clickPoke: [
    "petSpeech.clickPoke1",
    "petSpeech.clickPoke2",
    "petSpeech.clickPoke3",
  ],
  greeting: [
    "petSpeech.greeting1",
    "petSpeech.greeting2",
    "petSpeech.greeting3",
  ],
  drag: [
    "petSpeech.drag1",
    "petSpeech.drag2",
    "petSpeech.drag3",
    "petSpeech.drag4",
    "petSpeech.drag5",
  ],
  throw: [
    "petSpeech.throw1",
    "petSpeech.throw2",
    "petSpeech.throw3",
    "petSpeech.throw4",
  ],
} as const satisfies Record<string, readonly PetSpeechKey[]>;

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
  shownByPool: Record<string, PetSpeechKey[] | undefined>;
  poolCycles: Record<string, number | undefined>;
  freeGuideCursor: number;
  lastClickAtMs: number;
  recentClickTimestamps: number[];
  lastFunAtMs: number;
  dragGestureSpoke: boolean;
  announcedDeadlineKeys: string[];
  greetedSessionKeys: string[];
  thinkingSlowSpoken: boolean;
}

interface PoolPickResult {
  key: PetSpeechKey;
  lastKeyByPool: Record<string, PetSpeechKey | undefined>;
  shownByPool: Record<string, PetSpeechKey[] | undefined>;
  poolCycles: Record<string, number | undefined>;
}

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

/** Picks an unseen key from `items` so a full cycle plays before any line repeats. */
function pickFromPool(
  memory: PetSpeechMemory,
  poolId: string,
  items: readonly PetSpeechKey[],
): PoolPickResult {
  if (items.length === 1) {
    const only = items[0];
    return {
      key: only,
      lastKeyByPool: { ...memory.lastKeyByPool, [poolId]: only },
      shownByPool: { ...memory.shownByPool, [poolId]: [only] },
      poolCycles: memory.poolCycles,
    };
  }

  const lastKey = memory.lastKeyByPool[poolId];
  let shown = (memory.shownByPool[poolId] ?? []).filter((item) => items.includes(item));
  let cycle = memory.poolCycles[poolId] ?? 0;
  let unseen = items.filter((item) => !shown.includes(item));

  if (unseen.length === 0) {
    cycle += 1;
    shown = [];
    unseen = items.filter((item) => item !== lastKey);
    if (unseen.length === 0) {
      unseen = [...items];
    }
  }

  const index = cycle === 0 ? 0 : (cycle + memory.nextId) % unseen.length;
  const key = unseen[index];
  return {
    key,
    lastKeyByPool: { ...memory.lastKeyByPool, [poolId]: key },
    shownByPool: { ...memory.shownByPool, [poolId]: [...shown, key] },
    poolCycles: { ...memory.poolCycles, [poolId]: cycle },
  };
}

function resolveFreeGuidePool(ctx: PetWorkspaceContext): readonly PetSpeechKey[] {
  // Interleave primary lines from each guidance dimension first so early rotations cover every capability.
  const pool: PetSpeechKey[] = [
    SPEECH_POOLS.guideChatOrProposal[0],
    SPEECH_POOLS.guideManualEdit[0],
  ];
  if (!ctx.hasPlayAttemptsOnSelected) {
    pool.push(SPEECH_POOLS.guidePlaytest[0]);
  }
  if (ctx.stageCount >= 2) {
    pool.push(SPEECH_POOLS.guideHistory[0], SPEECH_POOLS.guideFinalize[0]);
  }
  pool.push(
    SPEECH_POOLS.guideChill[0],
    SPEECH_POOLS.guideChatOrProposal[1],
    SPEECH_POOLS.guideManualEdit[1],
  );
  if (!ctx.hasPlayAttemptsOnSelected) {
    pool.push(SPEECH_POOLS.guidePlaytest[1]);
  }
  if (ctx.stageCount >= 2) {
    pool.push(SPEECH_POOLS.guideHistory[1], SPEECH_POOLS.guideFinalize[1]);
  }
  pool.push(
    SPEECH_POOLS.guideChill[1],
    SPEECH_POOLS.guideChatOrProposal[2],
    SPEECH_POOLS.guideManualEdit[2],
  );
  if (!ctx.hasPlayAttemptsOnSelected) {
    pool.push(SPEECH_POOLS.guidePlaytest[2]);
  }
  return pool;
}

/** Creates an empty speech state memory for a workspace session. */
export function createPetSpeechMemory(): PetSpeechMemory {
  return {
    nextId: 1,
    active: null,
    lastKeyByPool: {},
    shownByPool: {},
    poolCycles: {},
    freeGuideCursor: 0,
    lastClickAtMs: -Infinity,
    recentClickTimestamps: [],
    lastFunAtMs: -Infinity,
    dragGestureSpoke: false,
    announcedDeadlineKeys: [],
    greetedSessionKeys: [],
    thinkingSlowSpoken: false,
  };
}

/** Clears an expired active bubble without touching cooldowns or pool history. */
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

function pickContextualGuide(
  ctx: PetWorkspaceContext,
  memory: PetSpeechMemory,
): { poolPick: PoolPickResult; nextCursor: number } {
  if (ctx.isDeadlineExpired) {
    return {
      poolPick: pickFromPool(memory, "guideExpired", SPEECH_POOLS.guideExpired),
      nextCursor: memory.freeGuideCursor,
    };
  }
  if (ctx.isDirty) {
    return {
      poolPick: pickFromPool(memory, "guideSaveDraft", SPEECH_POOLS.guideSaveDraft),
      nextCursor: memory.freeGuideCursor,
    };
  }
  if (ctx.hasValidationError) {
    return {
      poolPick: pickFromPool(memory, "guideFixValidation", SPEECH_POOLS.guideFixValidation),
      nextCursor: memory.freeGuideCursor,
    };
  }
  if (ctx.isHistoricalStage) {
    return {
      poolPick: pickFromPool(memory, "guideReturnCurrent", SPEECH_POOLS.guideReturnCurrent),
      nextCursor: memory.freeGuideCursor,
    };
  }
  if (ctx.hasPendingProposal) {
    return {
      poolPick: pickFromPool(memory, "guidePendingProposal", SPEECH_POOLS.guidePendingProposal),
      nextCursor: memory.freeGuideCursor,
    };
  }
  if (ctx.isBinaryClarifying) {
    return {
      poolPick: pickFromPool(memory, "guideBinaryChoice", SPEECH_POOLS.guideBinaryChoice),
      nextCursor: memory.freeGuideCursor,
    };
  }
  if (ctx.hasBlockingCard) {
    return {
      poolPick: pickFromPool(memory, "guideResolveCard", SPEECH_POOLS.guideResolveCard),
      nextCursor: memory.freeGuideCursor,
    };
  }

  return {
    poolPick: pickFromPool(memory, "free", resolveFreeGuidePool(ctx)),
    nextCursor: memory.freeGuideCursor + 1,
  };
}

/** Resolves the most helpful neutral guide line for the current workspace state. */
export function resolveContextualGuideKey(
  ctx: PetWorkspaceContext,
  memory: PetSpeechMemory,
): { key: PetSpeechKey; nextCursor: number } {
  const { poolPick, nextCursor } = pickContextualGuide(ctx, memory);
  return { key: poolPick.key, nextCursor };
}

/** Emits a one-time welcome greeting when entering a workspace session if still quiet. */
export function onPetWorkspaceGreeting(
  memory: PetSpeechMemory,
  ctx: PetWorkspaceContext,
  sessionKey: string,
  nowMs: number,
): PetSpeechMemory {
  if (
    !sessionKey ||
    memory.greetedSessionKeys.includes(sessionKey) ||
    ctx.thinkingKind !== "none" ||
    ctx.finalizeModalOpen ||
    ctx.unityPlayActive
  ) {
    return memory;
  }
  if (memory.active && memory.active.expiresAtMs > nowMs) {
    return {
      ...memory,
      greetedSessionKeys: [...memory.greetedSessionKeys, sessionKey],
    };
  }

  const pick = pickFromPool(memory, "greeting", SPEECH_POOLS.greeting);
  return emitBubble(
    memory,
    {
      textKey: pick.key,
      tone: "guide",
      priority: "normal",
      durationMs: GREETING_DURATION_MS,
      source: "greeting",
      nowMs,
    },
    {
      lastKeyByPool: pick.lastKeyByPool,
      shownByPool: pick.shownByPool,
      poolCycles: pick.poolCycles,
      greetedSessionKeys: [...memory.greetedSessionKeys, sessionKey],
    },
  );
}

/** Emits context-aware thinking speech when AI starts generating. */
export function onPetThinkingStarted(
  memory: PetSpeechMemory,
  ctx: PetWorkspaceContext,
  nowMs: number,
): PetSpeechMemory {
  if (ctx.thinkingKind === "none") return memory;
  const poolId =
    ctx.thinkingKind === "assessment"
      ? "thinkAssessment"
      : ctx.thinkingKind === "proposal"
        ? "thinkProposal"
        : "thinkChat";
  const pick = pickFromPool(memory, poolId, SPEECH_POOLS[poolId]);
  return emitBubble(
    memory,
    {
      textKey: pick.key,
      tone: "thinking",
      priority: "high",
      durationMs: THINK_DURATION_MS,
      source: "thinking",
      nowMs,
    },
    {
      lastKeyByPool: pick.lastKeyByPool,
      shownByPool: pick.shownByPool,
      poolCycles: pick.poolCycles,
      thinkingSlowSpoken: false,
    },
  );
}

/** Emits a follow-up reassurance line once when thinking takes >= 10s or enters auto-retry. */
export function onPetThinkingStillWaiting(
  memory: PetSpeechMemory,
  ctx: PetWorkspaceContext,
  nowMs: number,
): PetSpeechMemory {
  if (ctx.thinkingKind === "none" || memory.thinkingSlowSpoken) return memory;
  const pick = pickFromPool(memory, "thinkSlow", SPEECH_POOLS.thinkSlow);
  return emitBubble(
    memory,
    {
      textKey: pick.key,
      tone: "thinking",
      priority: "high",
      durationMs: THINK_DURATION_MS,
      source: "thinking_slow",
      nowMs,
    },
    {
      lastKeyByPool: pick.lastKeyByPool,
      shownByPool: pick.shownByPool,
      poolCycles: pick.poolCycles,
      thinkingSlowSpoken: true,
    },
  );
}

/** Emits a celebratory reply cue tailored to what just arrived (proposal, A/B card, or text). */
export function onPetReplySuccessSpeech(
  memory: PetSpeechMemory,
  ctx: PetWorkspaceContext,
  nowMs: number,
): PetSpeechMemory {
  const poolId = ctx.hasPendingProposal
    ? "replyProposal"
    : ctx.isBinaryClarifying
      ? "replyBinary"
      : "replyReady";
  const pick = pickFromPool(memory, poolId, SPEECH_POOLS[poolId]);
  return emitBubble(
    memory,
    {
      textKey: pick.key,
      tone: "success",
      priority: "high",
      durationMs: REPLY_SUCCESS_DURATION_MS,
      source: "success",
      nowMs,
    },
    {
      lastKeyByPool: pick.lastKeyByPool,
      shownByPool: pick.shownByPool,
      poolCycles: pick.poolCycles,
      thinkingSlowSpoken: false,
    },
  );
}

/** Emits a gentle retry hint on terminal generation failure. */
export function onPetReplyFailureSpeech(
  memory: PetSpeechMemory,
  nowMs: number,
): PetSpeechMemory {
  const pick = pickFromPool(memory, "replyFailure", SPEECH_POOLS.replyFailure);
  return emitBubble(
    memory,
    {
      textKey: pick.key,
      tone: "warning",
      priority: "high",
      durationMs: REPLY_FAILURE_DURATION_MS,
      source: "failure",
      nowMs,
    },
    {
      lastKeyByPool: pick.lastKeyByPool,
      shownByPool: pick.shownByPool,
      poolCycles: pick.poolCycles,
      thinkingSlowSpoken: false,
    },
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

  const poolId =
    ctx.deadlineState === "warning"
      ? "deadlineWarning"
      : ctx.deadlineState === "critical"
        ? "deadlineCritical"
        : "deadlineExpired";
  const pick = pickFromPool(memory, poolId, SPEECH_POOLS[poolId]);

  return emitBubble(
    memory,
    {
      textKey: pick.key,
      tone: "warning",
      priority: "high",
      durationMs: DEADLINE_DURATION_MS,
      source: "deadline",
      nowMs,
    },
    {
      lastKeyByPool: pick.lastKeyByPool,
      shownByPool: pick.shownByPool,
      poolCycles: pick.poolCycles,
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

  const { poolPick, nextCursor } = pickContextualGuide(ctx, memory);
  return emitBubble(
    memory,
    {
      textKey: poolPick.key,
      tone: "guide",
      priority: "normal",
      durationMs: GUIDE_DURATION_MS,
      source: "guide",
      nowMs,
    },
    {
      freeGuideCursor: nextCursor,
      lastKeyByPool: poolPick.lastKeyByPool,
      shownByPool: poolPick.shownByPool,
      poolCycles: poolPick.poolCycles,
    },
  );
}

/** On-demand guide when the user clicks the fox, with a rapid-click poke easter egg. */
export function onPetClicked(
  memory: PetSpeechMemory,
  ctx: PetWorkspaceContext,
  nowMs: number,
): PetSpeechMemory {
  if (nowMs - memory.lastClickAtMs < PET_CLICK_DEBOUNCE_MS) {
    return memory;
  }
  if (ctx.thinkingKind !== "none") {
    const pick = pickFromPool(memory, "clickWhileThinking", SPEECH_POOLS.clickWhileThinking);
    return emitBubble(
      memory,
      {
        textKey: pick.key,
        tone: "thinking",
        priority: "normal",
        durationMs: CLICK_THINKING_DURATION_MS,
        source: "click",
        nowMs,
      },
      {
        lastClickAtMs: nowMs,
        lastKeyByPool: pick.lastKeyByPool,
        shownByPool: pick.shownByPool,
        poolCycles: pick.poolCycles,
      },
    );
  }

  const recentClicks = [
    ...memory.recentClickTimestamps.filter((ts) => nowMs - ts <= PET_RAPID_CLICK_WINDOW_MS),
    nowMs,
  ];
  if (recentClicks.length >= PET_RAPID_CLICK_THRESHOLD) {
    const pick = pickFromPool(memory, "clickPoke", SPEECH_POOLS.clickPoke);
    return emitBubble(
      memory,
      {
        textKey: pick.key,
        tone: "fun",
        priority: "normal",
        durationMs: CLICK_POKE_DURATION_MS,
        source: "click",
        nowMs,
      },
      {
        lastClickAtMs: nowMs,
        recentClickTimestamps: [],
        lastKeyByPool: pick.lastKeyByPool,
        shownByPool: pick.shownByPool,
        poolCycles: pick.poolCycles,
      },
    );
  }

  const { poolPick, nextCursor } = pickContextualGuide(ctx, memory);
  return emitBubble(
    memory,
    {
      textKey: poolPick.key,
      tone: "guide",
      priority: "normal",
      durationMs: CLICK_GUIDE_DURATION_MS,
      source: "click",
      nowMs,
    },
    {
      lastClickAtMs: nowMs,
      recentClickTimestamps: recentClicks,
      freeGuideCursor: nextCursor,
      lastKeyByPool: poolPick.lastKeyByPool,
      shownByPool: poolPick.shownByPool,
      poolCycles: poolPick.poolCycles,
    },
  );
}

/** Low-priority playful reaction when dragging the fox away from rest (18s cooldown). */
export function onPetDragMoved(memory: PetSpeechMemory, nowMs: number): PetSpeechMemory {
  if (hasActiveHighPriorityBubble(memory, nowMs)) return memory;
  if (nowMs - memory.lastFunAtMs < PET_FUN_COOLDOWN_MS) return memory;

  const pick = pickFromPool(memory, "drag", SPEECH_POOLS.drag);
  return emitBubble(
    memory,
    {
      textKey: pick.key,
      tone: "fun",
      priority: "low",
      durationMs: DRAG_DURATION_MS,
      source: "drag",
      nowMs,
    },
    {
      lastFunAtMs: nowMs,
      dragGestureSpoke: true,
      lastKeyByPool: pick.lastKeyByPool,
      shownByPool: pick.shownByPool,
      poolCycles: pick.poolCycles,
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

  const pick = pickFromPool(baseMemory, "throw", SPEECH_POOLS.throw);
  return emitBubble(
    baseMemory,
    {
      textKey: pick.key,
      tone: "fun",
      priority: "low",
      durationMs: THROW_DURATION_MS,
      source: "throw",
      nowMs,
    },
    {
      lastFunAtMs: nowMs,
      lastKeyByPool: pick.lastKeyByPool,
      shownByPool: pick.shownByPool,
      poolCycles: pick.poolCycles,
    },
  );
}
