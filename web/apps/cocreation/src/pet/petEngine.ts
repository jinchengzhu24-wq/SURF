export const PET_SPRITE_WIDTH = 116;
export const PET_SPRITE_HEIGHT = 112;
export const PET_TOP_INSET = 32;
export const PET_SIDE_INSET = 10;

export const PET_GRAVITY = 3000;
export const PET_WALL_RESTITUTION = 0.32;
export const PET_FLOOR_RESTITUTION = 0.22;
export const PET_FLOOR_BOUNCE_SLEEP_VY = 135;
export const PET_FLOOR_FRICTION = 1750;
export const PET_STOP_VX = 8;
export const PET_MAX_THROW_SPEED = 1750;
export const PET_JUMP_SPEED = 780;

export const PET_CLICK_MAX_DISTANCE_PX = 6;
export const PET_CLICK_MAX_DURATION_MS = 280;
export const PET_THROW_SPEECH_SPEED = 650;

export const PET_RUN_CYCLE_MS = 450;
export const PET_RUN_CYCLES = 4;
export const PET_RUN_DURATION_MS = PET_RUN_CYCLE_MS * PET_RUN_CYCLES;
export const PET_THINK_COOLDOWN_MS = 4000;

export const PET_FAILURE_DURATION_MS = 2200;
export const PET_FAILURE_SHAKE_MS = 350;
export const PET_PENDING_REACTION_TTL_MS = 1500;
export const PET_MAX_DT_SECONDS = 0.05;

const DRAG_SAMPLE_WINDOW_MS = 80;
const DRAG_MIN_SAMPLE_DT_MS = 8;
const DRAG_STALE_RELEASE_MS = 50;
const INITIAL_MARGIN_RIGHT = 24;
const FACING_VX_THRESHOLD = 15;
const FACING_DRAG_THRESHOLD = 2;

export type PetPose = "idle" | "run" | "jump_up" | "jump_down" | "drag" | "failure";
export type PetFacing = "right" | "left";

export interface PetBounds {
  width: number;
  height: number;
}

export interface PetPointerSample {
  x: number;
  y: number;
  timeMs: number;
}

export interface PetPendingReaction {
  kind: "jump" | "failure";
  ttlMs: number;
}

export interface PetState {
  x: number;
  y: number;
  vx: number;
  vy: number;
  grounded: boolean;
  dragging: boolean;
  dragOffsetX: number;
  dragOffsetY: number;
  dragSamples: PetPointerSample[];
  facing: PetFacing;
  thinkingActive: boolean;
  thinkPhase: "none" | "running" | "cooldown";
  thinkTimerMs: number;
  activeJump: boolean;
  failureTimerMs: number;
  failureSeq: number;
  pendingReaction: PetPendingReaction | null;
}

interface ResolvedLimits {
  minX: number;
  maxX: number;
  minY: number;
  maxY: number;
}

function resolveLimits(bounds: PetBounds): ResolvedLimits {
  const width = Number.isFinite(bounds.width) ? Math.max(PET_SPRITE_WIDTH, bounds.width) : 1280;
  const height = Number.isFinite(bounds.height) ? Math.max(PET_SPRITE_HEIGHT, bounds.height) : 720;
  const minX = -PET_SIDE_INSET;
  const maxX = Math.max(minX, width - PET_SPRITE_WIDTH + PET_SIDE_INSET);
  const maxY = Math.max(0, height - PET_SPRITE_HEIGHT);
  const minY = Math.min(maxY, -PET_TOP_INSET);
  return { minX, maxX, minY, maxY };
}

function clamp(value: number, min: number, max: number): number {
  if (value < min) return min;
  if (value > max) return max;
  return value;
}

function launchJump(state: PetState): PetState {
  return {
    ...state,
    vy: -PET_JUMP_SPEED,
    grounded: false,
    activeJump: true,
    failureTimerMs: 0,
    pendingReaction: null,
  };
}

function startFailure(state: PetState): PetState {
  return {
    ...state,
    failureTimerMs: PET_FAILURE_DURATION_MS,
    failureSeq: state.failureSeq + 1,
    pendingReaction: null,
  };
}

/** Creates a resting desktop fox anchored near the bottom-right workspace corner. */
export function createInitialPetState(bounds: PetBounds): PetState {
  const limits = resolveLimits(bounds);
  const spawnX = clamp(
    (Number.isFinite(bounds.width) ? bounds.width : 1280) - PET_SPRITE_WIDTH - INITIAL_MARGIN_RIGHT,
    limits.minX,
    limits.maxX,
  );
  return {
    x: spawnX,
    y: limits.maxY,
    vx: 0,
    vy: 0,
    grounded: true,
    dragging: false,
    dragOffsetX: 0,
    dragOffsetY: 0,
    dragSamples: [],
    facing: "left",
    thinkingActive: false,
    thinkPhase: "none",
    thinkTimerMs: 0,
    activeJump: false,
    failureTimerMs: 0,
    failureSeq: 0,
    pendingReaction: null,
  };
}

/** Clamps the pet inside the current viewport and releases ground contact if suspended after resize. */
export function clampPetToBounds(state: PetState, bounds: PetBounds): PetState {
  const limits = resolveLimits(bounds);
  const x = clamp(state.x, limits.minX, limits.maxX);
  const y = clamp(state.y, limits.minY, limits.maxY);
  const grounded = state.dragging ? false : y >= limits.maxY - 0.5 && state.vy >= 0 ? state.grounded : false;
  return {
    ...state,
    x,
    y: grounded ? limits.maxY : y,
    grounded,
  };
}

/** Begins a pointer drag on the fox, clearing motion and active jumps. */
export function startPetDrag(
  state: PetState,
  pointerX: number,
  pointerY: number,
  timeMs: number,
): PetState {
  return {
    ...state,
    dragging: true,
    grounded: false,
    activeJump: false,
    vx: 0,
    vy: 0,
    failureTimerMs: 0,
    dragOffsetX: pointerX - state.x,
    dragOffsetY: pointerY - state.y,
    dragSamples: [{ x: state.x, y: state.y, timeMs }],
  };
}

/** Updates fox position during pointer drag and records recent samples for throw velocity. */
export function movePetDrag(
  state: PetState,
  pointerX: number,
  pointerY: number,
  timeMs: number,
  bounds: PetBounds,
): PetState {
  if (!state.dragging) return state;
  const limits = resolveLimits(bounds);
  const nextX = clamp(pointerX - state.dragOffsetX, limits.minX, limits.maxX);
  const nextY = clamp(pointerY - state.dragOffsetY, limits.minY, limits.maxY);
  const dx = nextX - state.x;
  const facing: PetFacing =
    Math.abs(dx) > FACING_DRAG_THRESHOLD ? (dx < 0 ? "left" : "right") : state.facing;

  const cutoff = timeMs - DRAG_SAMPLE_WINDOW_MS;
  const recent = state.dragSamples.filter((sample) => sample.timeMs >= cutoff);
  recent.push({ x: nextX, y: nextY, timeMs });

  return {
    ...state,
    x: nextX,
    y: nextY,
    facing,
    dragSamples: recent,
  };
}

/** Releases the fox from pointer drag, applying a clamped throw velocity from recent samples. */
export function endPetDrag(state: PetState, timeMs: number, bounds: PetBounds): PetState {
  if (!state.dragging) return state;
  const limits = resolveLimits(bounds);
  const cutoff = timeMs - DRAG_SAMPLE_WINDOW_MS;
  const recent = state.dragSamples.filter((sample) => sample.timeMs >= cutoff);

  let vx = 0;
  let vy = 0;
  if (recent.length >= 2) {
    const first = recent[0];
    const last = recent[recent.length - 1];
    const dtMs = last.timeMs - first.timeMs;
    const staleMs = timeMs - last.timeMs;
    if (dtMs >= DRAG_MIN_SAMPLE_DT_MS && staleMs <= DRAG_STALE_RELEASE_MS) {
      const dtSec = dtMs / 1000;
      vx = (last.x - first.x) / dtSec;
      vy = (last.y - first.y) / dtSec;
      const speed = Math.hypot(vx, vy);
      if (speed > PET_MAX_THROW_SPEED) {
        const scale = PET_MAX_THROW_SPEED / speed;
        vx *= scale;
        vy *= scale;
      }
    }
  }

  const x = clamp(state.x, limits.minX, limits.maxX);
  const y = clamp(state.y, limits.minY, limits.maxY);
  const onFloor = y >= limits.maxY - 0.5 && vy >= 0 && Math.abs(vy) < PET_FLOOR_BOUNCE_SLEEP_VY;

  return {
    ...state,
    x,
    y: onFloor ? limits.maxY : y,
    vx,
    vy: onFloor ? 0 : vy,
    grounded: onFloor,
    dragging: false,
    dragOffsetX: 0,
    dragOffsetY: 0,
    dragSamples: [],
    facing: Math.abs(vx) > FACING_VX_THRESHOLD ? (vx < 0 ? "left" : "right") : state.facing,
  };
}

/** Updates AI thinking state: 4 run cycles (1.8s) followed by 4.0s idle cooldown while active. */
export function setPetThinking(state: PetState, active: boolean): PetState {
  if (state.thinkingActive === active) return state;
  if (active) {
    return {
      ...state,
      thinkingActive: true,
      thinkPhase: "running",
      thinkTimerMs: PET_RUN_DURATION_MS,
      failureTimerMs: 0,
    };
  }
  return {
    ...state,
    thinkingActive: false,
    thinkPhase: "none",
    thinkTimerMs: 0,
  };
}

/** Triggers a celebratory physical jump on AI reply success (or queues briefly if mid-air/drag). */
export function triggerPetReplySuccess(state: PetState): PetState {
  const stoppedThinking: PetState = state.thinkingActive
    ? state
    : { ...state, thinkPhase: "none", thinkTimerMs: 0 };
  if (!stoppedThinking.dragging && stoppedThinking.grounded) {
    return launchJump(stoppedThinking);
  }
  return {
    ...stoppedThinking,
    failureTimerMs: 0,
    pendingReaction: { kind: "jump", ttlMs: PET_PENDING_REACTION_TTL_MS },
  };
}

/** Triggers the Scheme A sweat + shake feedback on AI generation failure. */
export function triggerPetReplyFailure(state: PetState): PetState {
  if (!state.dragging && state.grounded) {
    return startFailure(state);
  }
  return {
    ...state,
    pendingReaction: { kind: "failure", ttlMs: PET_PENDING_REACTION_TTL_MS },
  };
}

/** Advances physics, thinking cadence, failure timers, and queued reactions by `rawDtSeconds`. */
export function stepPet(state: PetState, rawDtSeconds: number, bounds: PetBounds): PetState {
  const dt = Math.min(Math.max(0, Number.isFinite(rawDtSeconds) ? rawDtSeconds : 0), PET_MAX_DT_SECONDS);
  if (dt === 0) return state;
  const dtMs = dt * 1000;
  const limits = resolveLimits(bounds);

  let failureTimerMs = state.failureTimerMs > 0 ? Math.max(0, state.failureTimerMs - dtMs) : 0;

  let pendingReaction: PetPendingReaction | null = state.pendingReaction
    ? {
        ...state.pendingReaction,
        ttlMs: state.pendingReaction.ttlMs - dtMs,
      }
    : null;
  if (pendingReaction && pendingReaction.ttlMs <= 0) {
    pendingReaction = null;
  }

  let thinkPhase = state.thinkPhase;
  let thinkTimerMs = state.thinkTimerMs;
  if (state.thinkingActive) {
    let remaining = thinkTimerMs - dtMs;
    while (remaining <= 0) {
      if (thinkPhase === "running") {
        thinkPhase = "cooldown";
        remaining += PET_THINK_COOLDOWN_MS;
      } else {
        thinkPhase = "running";
        remaining += PET_RUN_DURATION_MS;
      }
    }
    thinkTimerMs = remaining;
  } else {
    thinkPhase = "none";
    thinkTimerMs = 0;
  }

  if (state.dragging) {
    return {
      ...state,
      failureTimerMs,
      pendingReaction,
      thinkPhase,
      thinkTimerMs,
    };
  }

  let { x, y, vx, vy, grounded, activeJump, facing } = state;

  if (!grounded) {
    vy += PET_GRAVITY * dt;
    x += vx * dt;
    y += vy * dt;
  } else if (Math.abs(vx) > 0) {
    x += vx * dt;
    const decel = PET_FLOOR_FRICTION * dt;
    if (Math.abs(vx) <= decel || Math.abs(vx) - decel <= PET_STOP_VX) {
      vx = 0;
    } else {
      vx -= Math.sign(vx) * decel;
    }
  }

  if (Math.abs(vx) > FACING_VX_THRESHOLD) {
    facing = vx < 0 ? "left" : "right";
  }

  if (x < limits.minX) {
    x = limits.minX;
    vx = Math.abs(vx) * PET_WALL_RESTITUTION;
    if (Math.abs(vx) < PET_STOP_VX) vx = 0;
    if (vx > FACING_VX_THRESHOLD) facing = "right";
  } else if (x > limits.maxX) {
    x = limits.maxX;
    vx = -Math.abs(vx) * PET_WALL_RESTITUTION;
    if (Math.abs(vx) < PET_STOP_VX) vx = 0;
    if (vx < -FACING_VX_THRESHOLD) facing = "left";
  }

  if (y < limits.minY) {
    y = limits.minY;
    vy = Math.abs(vy) * PET_WALL_RESTITUTION;
    grounded = false;
  }

  if (y >= limits.maxY) {
    y = limits.maxY;
    if (activeJump || Math.abs(vy) < PET_FLOOR_BOUNCE_SLEEP_VY) {
      vy = 0;
      grounded = true;
      activeJump = false;
    } else {
      vy = -Math.abs(vy) * PET_FLOOR_RESTITUTION;
      grounded = false;
    }
  }

  let next: PetState = {
    ...state,
    x,
    y,
    vx,
    vy,
    grounded,
    facing,
    activeJump,
    failureTimerMs,
    pendingReaction,
    thinkPhase,
    thinkTimerMs,
  };

  if (next.grounded && next.pendingReaction) {
    next =
      next.pendingReaction.kind === "jump"
        ? launchJump(next)
        : startFailure(next);
  }

  return next;
}

/** Resolves the active animation pose according to priority order. */
export function resolvePetPose(state: PetState): PetPose {
  if (state.dragging) return "drag";
  if (!state.grounded) return state.vy < 0 ? "jump_up" : "jump_down";
  if (state.failureTimerMs > 0) return "failure";
  if (state.thinkingActive && state.thinkPhase === "running") return "run";
  return "idle";
}

/** Returns true when continuous 60fps physics integration is needed. */
export function needsPhysicsFrame(state: PetState): boolean {
  return (
    state.dragging ||
    !state.grounded ||
    Math.abs(state.vx) > 0 ||
    Math.abs(state.vy) > 0 ||
    state.pendingReaction !== null
  );
}

/** Returns the next stationary timer delay in ms when physics is asleep, or null if fully dormant. */
export function nextStationaryTimerMs(state: PetState): number | null {
  if (needsPhysicsFrame(state)) return null;
  const candidates: number[] = [];
  if (state.failureTimerMs > 0) {
    candidates.push(state.failureTimerMs);
  }
  if (state.thinkingActive && state.thinkTimerMs > 0) {
    candidates.push(state.thinkTimerMs);
  }
  if (candidates.length === 0) return null;
  return Math.max(16, Math.min(...candidates));
}
