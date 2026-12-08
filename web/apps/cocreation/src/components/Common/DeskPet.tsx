import type { DOMAttributes, JSX } from "preact";
import { useCallback, useEffect, useRef, useState } from "preact/hooks";

type DivPointerEvent = Parameters<NonNullable<DOMAttributes<HTMLDivElement>["onPointerDown"]>>[0];
import foxSweatImg from "../../assets/pet/fox-sweat.png";
import playerIdleImg from "../../assets/pet/player-idle.png";
import playerJumpImg from "../../assets/pet/player-jump.png";
import playerRunImg from "../../assets/pet/player-run.png";
import {
  type PetBounds,
  type PetFacing,
  type PetPose,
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
} from "../../pet/petEngine";
import { isPetThinking, petReaction, petVisible } from "../../store/petStore";
import { unityPlayActive } from "../../store/sessionStore";

interface PetRenderSnapshot {
  pose: PetPose;
  facing: PetFacing;
  dragging: boolean;
  failureSeq: number;
}

function getViewportBounds(): PetBounds {
  if (typeof window === "undefined") {
    return { width: 1280, height: 720 };
  }
  const width = window.innerWidth || document.documentElement?.clientWidth || 1280;
  const height = window.innerHeight || document.documentElement?.clientHeight || 720;
  return { width, height };
}

function nowMs(): number {
  return typeof performance !== "undefined" ? performance.now() : Date.now();
}

function snapshotOf(state: PetState): PetRenderSnapshot {
  return {
    pose: resolvePetPose(state),
    facing: state.facing,
    dragging: state.dragging,
    failureSeq: state.failureSeq,
  };
}

function poseClass(pose: PetPose): string {
  switch (pose) {
    case "run":
      return "desk-pet-sprite--run";
    case "jump_up":
      return "desk-pet-sprite--jump-up";
    case "jump_down":
      return "desk-pet-sprite--jump-down";
    case "drag":
      return "desk-pet-sprite--drag";
    case "failure":
      return "desk-pet-sprite--failure";
    default:
      return "desk-pet-sprite--idle";
  }
}

export function DeskPet(): JSX.Element {
  const visible = petVisible.value;
  const thinking = isPetThinking.value;
  const reaction = petReaction.value;
  const unityPlaying = unityPlayActive.value;

  const stateRef = useRef<PetState | null>(null);
  if (!stateRef.current) {
    stateRef.current = createInitialPetState(getViewportBounds());
  }

  const [ui, setUi] = useState<PetRenderSnapshot>(() => snapshotOf(stateRef.current!));
  const bodyRef = useRef<HTMLDivElement | null>(null);
  const rafIdRef = useRef<number | null>(null);
  const timerIdRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const lastFrameMsRef = useRef<number>(0);
  const lastStationaryMsRef = useRef<number>(0);
  const lastHandledReactionSeqRef = useRef<number>(reaction?.seq ?? 0);
  const activePointerIdRef = useRef<number | null>(null);
  const unityPlayingRef = useRef<boolean>(unityPlaying);
  unityPlayingRef.current = unityPlaying;

  const applyTransform = useCallback((state: PetState) => {
    const el = bodyRef.current;
    if (!el) return;
    el.style.transform = `translate3d(${Math.round(state.x * 10) / 10}px, ${Math.round(state.y * 10) / 10}px, 0)`;
  }, []);

  const syncUi = useCallback((state: PetState) => {
    const next = snapshotOf(state);
    setUi((prev) =>
      prev.pose === next.pose &&
      prev.facing === next.facing &&
      prev.dragging === next.dragging &&
      prev.failureSeq === next.failureSeq
        ? prev
        : next,
    );
  }, []);

  const cancelTimers = useCallback(() => {
    if (rafIdRef.current !== null && typeof cancelAnimationFrame === "function") {
      cancelAnimationFrame(rafIdRef.current);
      rafIdRef.current = null;
    }
    if (timerIdRef.current !== null) {
      clearTimeout(timerIdRef.current);
      timerIdRef.current = null;
    }
  }, []);

  const syncLoop = useCallback(() => {
    const state = stateRef.current;
    if (!state) return;
    applyTransform(state);
    syncUi(state);

    if (unityPlayingRef.current) {
      cancelTimers();
      return;
    }

    if (needsPhysicsFrame(state)) {
      if (timerIdRef.current !== null) {
        clearTimeout(timerIdRef.current);
        timerIdRef.current = null;
      }
      if (rafIdRef.current === null && typeof requestAnimationFrame === "function") {
        lastFrameMsRef.current = nowMs();
        const tick = (frameTime: number) => {
          rafIdRef.current = null;
          if (unityPlayingRef.current || !stateRef.current) return;
          const prevMs = lastFrameMsRef.current || frameTime;
          lastFrameMsRef.current = frameTime;
          const dtSec = Math.max(0, (frameTime - prevMs) / 1000);
          const stepped = stepPet(stateRef.current, dtSec, getViewportBounds());
          stateRef.current = stepped;
          applyTransform(stepped);
          syncUi(stepped);

          if (needsPhysicsFrame(stepped)) {
            rafIdRef.current = requestAnimationFrame(tick);
          } else {
            syncLoop();
          }
        };
        rafIdRef.current = requestAnimationFrame(tick);
      }
      return;
    }

    if (rafIdRef.current !== null && typeof cancelAnimationFrame === "function") {
      cancelAnimationFrame(rafIdRef.current);
      rafIdRef.current = null;
    }

    const delayMs = nextStationaryTimerMs(state);
    if (timerIdRef.current !== null) {
      clearTimeout(timerIdRef.current);
      timerIdRef.current = null;
    }
    if (delayMs !== null) {
      lastStationaryMsRef.current = nowMs();
      timerIdRef.current = globalThis.setTimeout(() => {
        timerIdRef.current = null;
        if (unityPlayingRef.current || !stateRef.current) return;
        const currentMs = nowMs();
        const elapsedSec = Math.max(delayMs / 1000, (currentMs - lastStationaryMsRef.current) / 1000);
        // Step in bounded slices so long stationary intervals advance accurately despite dt clamping.
        let cur = stateRef.current;
        let remaining = elapsedSec;
        const bounds = getViewportBounds();
        while (remaining > 0.0001) {
          const slice = Math.min(remaining, 0.05);
          cur = stepPet(cur, slice, bounds);
          remaining -= slice;
        }
        stateRef.current = cur;
        syncLoop();
      }, delayMs);
    }
  }, [applyTransform, cancelTimers, syncUi]);

  // Initial mount positioning & resize handling
  useEffect(() => {
    syncLoop();
    const handleResize = () => {
      if (!stateRef.current) return;
      stateRef.current = clampPetToBounds(stateRef.current, getViewportBounds());
      syncLoop();
    };
    window.addEventListener("resize", handleResize);
    return () => {
      window.removeEventListener("resize", handleResize);
      cancelTimers();
    };
  }, [cancelTimers, syncLoop]);

  // Pause/resume during Unity play mode
  useEffect(() => {
    syncLoop();
  }, [unityPlaying, syncLoop]);

  // Thinking cadence linkage (4 run cycles -> 4s idle -> repeat)
  useEffect(() => {
    if (!stateRef.current) return;
    stateRef.current = setPetThinking(stateRef.current, thinking);
    syncLoop();
  }, [thinking, syncLoop]);

  // Semantic success / failure outcome reactions
  useEffect(() => {
    if (!reaction || reaction.seq <= lastHandledReactionSeqRef.current) return;
    lastHandledReactionSeqRef.current = reaction.seq;
    if (!stateRef.current) return;
    stateRef.current =
      reaction.kind === "success"
        ? triggerPetReplySuccess(stateRef.current)
        : triggerPetReplyFailure(stateRef.current);
    syncLoop();
  }, [reaction, syncLoop]);

  // Release active pointer drag safely if hidden mid-drag without resetting position or timers
  useEffect(() => {
    if (visible || !stateRef.current?.dragging) return;
    activePointerIdRef.current = null;
    stateRef.current = endPetDrag(stateRef.current, nowMs(), getViewportBounds());
    syncLoop();
  }, [visible, syncLoop]);

  const handlePointerDown = (event: DivPointerEvent) => {
    if (!visible || unityPlayingRef.current || event.button !== 0 || !stateRef.current) return;
    event.preventDefault();
    activePointerIdRef.current = event.pointerId;
    try {
      event.currentTarget.setPointerCapture?.(event.pointerId);
    } catch {
      // Ignore synthetic PointerEvent environments without active pointer tracking.
    }
    stateRef.current = startPetDrag(stateRef.current, event.clientX, event.clientY, nowMs());
    syncLoop();
  };

  const handlePointerMove = (event: DivPointerEvent) => {
    if (!stateRef.current?.dragging) return;
    if (activePointerIdRef.current !== null && event.pointerId !== activePointerIdRef.current) return;
    stateRef.current = movePetDrag(
      stateRef.current,
      event.clientX,
      event.clientY,
      nowMs(),
      getViewportBounds(),
    );
    applyTransform(stateRef.current);
    syncUi(stateRef.current);
  };

  const finishDrag = (event: DivPointerEvent) => {
    if (!stateRef.current?.dragging) return;
    if (activePointerIdRef.current !== null && event.pointerId !== activePointerIdRef.current) return;
    activePointerIdRef.current = null;
    try {
      if (event.currentTarget.hasPointerCapture?.(event.pointerId)) {
        event.currentTarget.releasePointerCapture?.(event.pointerId);
      }
    } catch {
      // Ignore synthetic PointerEvent environments.
    }
    stateRef.current = endPetDrag(stateRef.current, nowMs(), getViewportBounds());
    syncLoop();
  };

  const layerStyle: Record<string, string> = {
    "--pet-idle-img": `url(${playerIdleImg})`,
    "--pet-run-img": `url(${playerRunImg})`,
    "--pet-jump-img": `url(${playerJumpImg})`,
    "--pet-sweat-img": `url(${foxSweatImg})`,
  };

  return (
    <div
      class={`desk-pet-layer${visible ? "" : " is-hidden"}`}
      data-testid="desk-pet-layer"
      data-hidden={visible ? "false" : "true"}
      aria-hidden="true"
      style={layerStyle}
    >
      <div
        ref={bodyRef}
        class={`desk-pet-body${ui.dragging ? " is-dragging" : ""}`}
        data-testid="desk-pet"
        data-pose={ui.pose}
        data-facing={ui.facing}
        onPointerDown={handlePointerDown}
        onPointerMove={handlePointerMove}
        onPointerUp={finishDrag}
        onPointerCancel={finishDrag}
        onLostPointerCapture={finishDrag}
      >
        <div
          key={ui.pose === "failure" ? `fail-${ui.failureSeq}` : "actor"}
          class={`desk-pet-actor${ui.facing === "left" ? " is-facing-left" : ""}${
            ui.pose === "failure" ? " is-failure-shake" : ""
          }`}
        >
          <span class={`desk-pet-sprite ${poseClass(ui.pose)}`} />
        </div>
      </div>
    </div>
  );
}
