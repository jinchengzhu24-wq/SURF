import { describe, expect, it } from "vitest";
import {
  PET_FAILURE_DURATION_MS,
  PET_FLOOR_BOUNCE_SLEEP_VY,
  PET_JUMP_SPEED,
  PET_MAX_THROW_SPEED,
  PET_RUN_DURATION_MS,
  PET_SIDE_INSET,
  PET_SPRITE_HEIGHT,
  PET_SPRITE_WIDTH,
  PET_THINK_COOLDOWN_MS,
  PET_TOP_INSET,
  type PetBounds,
  type PetState,
  clampPetToBounds,
  createInitialPetState,
  endPetDrag,
  movePetDrag,
  needsPhysicsFrame,
  nextStationaryTimerMs,
  resolvePetPose,
  setPetThinking,
  startPetDrag,
  stepPet,
  triggerPetReplyFailure,
  triggerPetReplySuccess,
} from "../pet/petEngine";

const BOUNDS: PetBounds = { width: 1000, height: 700 };

function stepForMs(initial: PetState, totalMs: number, stepMs = 16, bounds = BOUNDS): PetState {
  let state = initial;
  let remaining = totalMs;
  while (remaining > 0) {
    const dtMs = Math.min(remaining, stepMs);
    state = stepPet(state, dtMs / 1000, bounds);
    remaining -= dtMs;
  }
  return state;
}

describe("petEngine physics and state machine", () => {
  it("spawns grounded at bottom-right and rests dormant without rAF", () => {
    const state = createInitialPetState(BOUNDS);
    expect(state.grounded).toBe(true);
    expect(state.y).toBe(BOUNDS.height - PET_SPRITE_HEIGHT);
    expect(resolvePetPose(state)).toBe("idle");
    expect(needsPhysicsFrame(state)).toBe(false);
    expect(nextStationaryTimerMs(state)).toBeNull();
  });

  it("pulls an airborne pet down with gravity, bounces lightly on bottom edge, and settles", () => {
    let state = {
      ...createInitialPetState(BOUNDS),
      y: 200,
      grounded: false,
      vy: 0,
    };

    let sawBounce = false;
    for (let i = 0; i < 200; i += 1) {
      const prevVy = state.vy;
      state = stepPet(state, 0.016, BOUNDS);
      if (prevVy > PET_FLOOR_BOUNCE_SLEEP_VY && state.vy < 0) {
        sawBounce = true;
      }
    }

    expect(sawBounce).toBe(true);
    expect(state.grounded).toBe(true);
    expect(state.y).toBe(BOUNDS.height - PET_SPRITE_HEIGHT);
    expect(state.vy).toBe(0);
    expect(needsPhysicsFrame(state)).toBe(false);
  });

  it("bounces lightly off left, right, and top boundaries", () => {
    const minX = -PET_SIDE_INSET;
    const maxX = BOUNDS.width - PET_SPRITE_WIDTH + PET_SIDE_INSET;
    const minY = -PET_TOP_INSET;

    const hitLeft = stepPet(
      { ...createInitialPetState(BOUNDS), x: minX + 1, y: 200, vx: -400, vy: 0, grounded: false },
      0.02,
      BOUNDS,
    );
    expect(hitLeft.x).toBe(minX);
    expect(hitLeft.vx).toBeGreaterThan(0);

    const hitRight = stepPet(
      { ...createInitialPetState(BOUNDS), x: maxX - 1, y: 200, vx: 400, vy: 0, grounded: false },
      0.02,
      BOUNDS,
    );
    expect(hitRight.x).toBe(maxX);
    expect(hitRight.vx).toBeLessThan(0);

    const hitTop = stepPet(
      { ...createInitialPetState(BOUNDS), x: 300, y: minY + 1, vx: 0, vy: -500, grounded: false },
      0.02,
      BOUNDS,
    );
    expect(hitTop.y).toBe(minY);
    expect(hitTop.vy).toBeGreaterThan(0);
  });

  it("decelerates unpowered horizontal sliding on the bottom edge via friction", () => {
    let state: PetState = {
      ...createInitialPetState(BOUNDS),
      x: 200,
      vx: 360,
      vy: 0,
      grounded: true,
    };

    const afterHalfSec = stepForMs(state, 500);
    expect(afterHalfSec.x).toBeGreaterThan(200);
    expect(afterHalfSec.vx).toBe(0);
    expect(afterHalfSec.grounded).toBe(true);
    expect(needsPhysicsFrame(afterHalfSec)).toBe(false);
  });

  it("supports drag, bounded throw velocity, and facing updates", () => {
    let state = { ...createInitialPetState(BOUNDS), x: 120 };
    state = startPetDrag(state, state.x + 20, state.y + 20, 100);
    expect(resolvePetPose(state)).toBe("drag");

    state = movePetDrag(state, 260, 180, 120, BOUNDS);
    state = movePetDrag(state, 500, 100, 140, BOUNDS);
    expect(state.facing).toBe("right");

    const thrown = endPetDrag(state, 145, BOUNDS);
    expect(thrown.dragging).toBe(false);
    expect(Math.hypot(thrown.vx, thrown.vy)).toBeLessThanOrEqual(PET_MAX_THROW_SPEED + 0.01);
    expect(thrown.vx).toBeGreaterThan(0);
  });

  it("cycles 4 runs (1.8s) and 4s idle cooldown continuously while AI is thinking", () => {
    let state = createInitialPetState(BOUNDS);
    state = setPetThinking(state, true);
    expect(resolvePetPose(state)).toBe("run");
    expect(needsPhysicsFrame(state)).toBe(false);
    expect(nextStationaryTimerMs(state)).toBe(PET_RUN_DURATION_MS);

    state = stepForMs(state, PET_RUN_DURATION_MS - 50, 25);
    expect(resolvePetPose(state)).toBe("run");

    state = stepForMs(state, 100, 25);
    expect(resolvePetPose(state)).toBe("idle");
    expect(state.thinkPhase).toBe("cooldown");

    state = stepForMs(state, PET_THINK_COOLDOWN_MS, 50);
    expect(resolvePetPose(state)).toBe("run");
    expect(state.thinkPhase).toBe("running");

    state = setPetThinking(state, false);
    expect(resolvePetPose(state)).toBe("idle");
    expect(nextStationaryTimerMs(state)).toBeNull();
  });

  it("performs a physical vertical jump on reply success without bouncing on landing", () => {
    let state = createInitialPetState(BOUNDS);
    const floorY = state.y;

    state = triggerPetReplySuccess(state);
    expect(state.vy).toBe(-PET_JUMP_SPEED);
    expect(state.grounded).toBe(false);
    expect(resolvePetPose(state)).toBe("jump_up");

    state = stepForMs(state, 160, 16);
    expect(state.y).toBeLessThan(floorY - 40);

    // Near apex and descending
    state = stepForMs(state, 220, 16);
    expect(state.vy).toBeGreaterThan(0);
    expect(resolvePetPose(state)).toBe("jump_down");

    // Land cleanly with zero post-jump bounce
    state = stepForMs(state, 400, 16);
    expect(state.grounded).toBe(true);
    expect(state.y).toBe(floorY);
    expect(state.vy).toBe(0);
    expect(resolvePetPose(state)).toBe("idle");
  });

  it("queues a pending jump if reply arrives mid-drag and jumps immediately upon landing", () => {
    let state = createInitialPetState(BOUNDS);
    state = startPetDrag(state, state.x + 10, state.y + 10, 0);
    state = movePetDrag(state, state.x + 10, state.y - 40, 20, BOUNDS);
    state = triggerPetReplySuccess(state);
    expect(resolvePetPose(state)).toBe("drag");
    expect(state.pendingReaction?.kind).toBe("jump");

    state = endPetDrag(state, 100, BOUNDS);
    // Let it fall to the floor, then observe the queued celebratory jump launch
    let jumpedAfterLanding = false;
    for (let i = 0; i < 60; i += 1) {
      state = stepPet(state, 0.016, BOUNDS);
      if (state.activeJump && state.vy < 0) {
        jumpedAfterLanding = true;
        break;
      }
    }
    expect(jumpedAfterLanding).toBe(true);
  });

  it("shows failure sweat for 2.2s and returns to idle", () => {
    let state = createInitialPetState(BOUNDS);
    state = triggerPetReplyFailure(state);
    expect(resolvePetPose(state)).toBe("failure");
    expect(state.failureSeq).toBe(1);
    expect(nextStationaryTimerMs(state)).toBe(PET_FAILURE_DURATION_MS);

    state = stepForMs(state, PET_FAILURE_DURATION_MS - 100, 50);
    expect(resolvePetPose(state)).toBe("failure");

    state = stepForMs(state, 150, 50);
    expect(resolvePetPose(state)).toBe("idle");
    expect(nextStationaryTimerMs(state)).toBeNull();
  });

  it("clamps coordinates when viewport shrinks and releases ground if floor drops", () => {
    const state = createInitialPetState({ width: 1200, height: 800 });
    const shrunk = clampPetToBounds(state, { width: 600, height: 500 });
    expect(shrunk.x).toBeLessThanOrEqual(600 - PET_SPRITE_WIDTH + PET_SIDE_INSET);
    expect(shrunk.y).toBe(500 - PET_SPRITE_HEIGHT);

    const expanded = clampPetToBounds(shrunk, { width: 600, height: 800 });
    expect(expanded.grounded).toBe(false);
  });
});
