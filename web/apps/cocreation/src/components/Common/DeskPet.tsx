import type { DOMAttributes, JSX } from "preact";
import { useCallback, useEffect, useRef, useState } from "preact/hooks";

type DivPointerEvent = Parameters<NonNullable<DOMAttributes<HTMLDivElement>["onPointerDown"]>>[0];
import foxSweatImg from "../../assets/pet/fox-sweat.png";
import playerIdleImg from "../../assets/pet/player-idle.png";
import playerJumpImg from "../../assets/pet/player-jump.png";
import playerRunImg from "../../assets/pet/player-run.png";
import { t } from "../../i18n";
import {
  PET_CLICK_MAX_DISTANCE_PX,
  PET_CLICK_MAX_DURATION_MS,
  PET_SPRITE_HEIGHT,
  PET_SPRITE_WIDTH,
  PET_TOP_INSET,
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
import {
  PET_GREETING_DELAY_MS,
  PET_IDLE_GUIDE_INTERVAL_MS,
  PET_THINKING_SLOW_MS,
  type PetSpeechBubble,
  type PetSpeechMemory,
  type PetWorkspaceContext,
  createPetSpeechMemory,
  onPetClicked,
  onPetDeadlineTier,
  onPetDragMoved,
  onPetIdleGuideTick,
  onPetReplyFailureSpeech,
  onPetReplySuccessSpeech,
  onPetThinkingStarted,
  onPetThinkingStillWaiting,
  onPetThrown,
  onPetWorkspaceGreeting,
  pruneExpiredSpeech,
} from "../../pet/petSpeechRules";
import { composerText } from "../../store/chatStore";
import {
  isPetThinking,
  petReaction,
  petVisible,
  petWorkspaceContext,
} from "../../store/petStore";
import { language, sessionId, unityPlayActive } from "../../store/sessionStore";

interface PetRenderSnapshot {
  pose: PetPose;
  facing: PetFacing;
  dragging: boolean;
  failureSeq: number;
}

interface PendingGesture {
  pointerId: number;
  startX: number;
  startY: number;
  startMs: number;
  maxDist: number;
  draggingStarted: boolean;
  dragSpeechChecked: boolean;
}

const BUBBLE_VIEWPORT_MARGIN = 12;
const BUBBLE_GAP_PX = 8;
const BUBBLE_FALLBACK_WIDTH = 228;
const BUBBLE_FALLBACK_HEIGHT = 56;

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

function clampValue(value: number, min: number, max: number): number {
  if (value < min) return min;
  if (value > max) return max;
  return value;
}

function isTypingElement(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  return target.tagName === "TEXTAREA" || target.tagName === "INPUT" || target.isContentEditable;
}

export function DeskPet(): JSX.Element {
  const visible = petVisible.value;
  const thinking = isPetThinking.value;
  const reaction = petReaction.value;
  const unityPlaying = unityPlayActive.value;
  const lang = language.value;
  const sid = sessionId.value;
  const speechCtx = petWorkspaceContext.value;
  const draftText = composerText.value;

  const stateRef = useRef<PetState | null>(null);
  if (!stateRef.current) {
    stateRef.current = createInitialPetState(getViewportBounds());
  }

  const [ui, setUi] = useState<PetRenderSnapshot>(() => snapshotOf(stateRef.current!));
  const [activeBubble, setActiveBubble] = useState<PetSpeechBubble | null>(null);

  const bodyRef = useRef<HTMLDivElement | null>(null);
  const bubbleRef = useRef<HTMLDivElement | null>(null);
  const rafIdRef = useRef<number | null>(null);
  const timerIdRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const bubbleExpiryTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const slowThinkTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const greetingTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const lastFrameMsRef = useRef<number>(0);
  const lastStationaryMsRef = useRef<number>(0);
  const lastHandledReactionSeqRef = useRef<number>(reaction?.seq ?? 0);
  const gestureRef = useRef<PendingGesture | null>(null);

  const speechMemRef = useRef<PetSpeechMemory>(createPetSpeechMemory());
  const lastActivityMsRef = useRef<number>(nowMs());
  const lastTypingMsRef = useRef<number>(-Infinity);
  const prevThinkingKindRef = useRef<PetWorkspaceContext["thinkingKind"]>("none");
  const prevAutoRetryingRef = useRef<boolean>(false);

  const unityPlayingRef = useRef<boolean>(unityPlaying);
  unityPlayingRef.current = unityPlaying;
  const speechCtxRef = useRef<PetWorkspaceContext>(speechCtx);
  speechCtxRef.current = speechCtx;

  const applySpeechMemory = useCallback((nextMemory: PetSpeechMemory) => {
    speechMemRef.current = nextMemory;
    setActiveBubble((prev) => {
      const next = nextMemory.active;
      if (
        prev?.id === next?.id &&
        prev?.textKey === next?.textKey &&
        prev?.expiresAtMs === next?.expiresAtMs
      ) {
        return prev;
      }
      return next;
    });
  }, []);

  const positionBubble = useCallback((state: PetState) => {
    const bubbleEl = bubbleRef.current;
    if (!bubbleEl) return;
    const bounds = getViewportBounds();
    const measuredW = bubbleEl.offsetWidth || BUBBLE_FALLBACK_WIDTH;
    const measuredH = bubbleEl.offsetHeight || BUBBLE_FALLBACK_HEIGHT;

    const headCenterX = state.x + PET_SPRITE_WIDTH / 2;
    const visualTopY = state.y + PET_TOP_INSET;
    const minLeft = BUBBLE_VIEWPORT_MARGIN;
    const maxLeft = Math.max(minLeft, bounds.width - measuredW - BUBBLE_VIEWPORT_MARGIN);
    const left = clampValue(headCenterX - measuredW / 2, minLeft, maxLeft);

    const aboveTop = visualTopY - measuredH - BUBBLE_GAP_PX;
    const belowTop = state.y + PET_SPRITE_HEIGHT + BUBBLE_GAP_PX;
    const fitsAbove = aboveTop >= BUBBLE_VIEWPORT_MARGIN;
    const fitsBelow = belowTop + measuredH <= bounds.height - BUBBLE_VIEWPORT_MARGIN;
    const placement = fitsAbove || !fitsBelow ? "above" : "below";
    const maxTop = Math.max(BUBBLE_VIEWPORT_MARGIN, bounds.height - measuredH - BUBBLE_VIEWPORT_MARGIN);
    const top = clampValue(placement === "above" ? aboveTop : belowTop, BUBBLE_VIEWPORT_MARGIN, maxTop);
    const tailX = clampValue(headCenterX - left, 18, Math.max(18, measuredW - 18));

    bubbleEl.dataset.placement = placement;
    bubbleEl.style.transform = `translate3d(${Math.round(left)}px, ${Math.round(top)}px, 0)`;
    bubbleEl.style.setProperty("--bubble-tail-x", `${Math.round(tailX)}px`);
  }, []);

  const applyTransform = useCallback(
    (state: PetState) => {
      const el = bodyRef.current;
      if (el) {
        el.style.transform = `translate3d(${Math.round(state.x * 10) / 10}px, ${Math.round(state.y * 10) / 10}px, 0)`;
      }
      positionBubble(state);
    },
    [positionBubble],
  );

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
      if (bubbleExpiryTimerRef.current !== null) {
        clearTimeout(bubbleExpiryTimerRef.current);
        bubbleExpiryTimerRef.current = null;
      }
      if (slowThinkTimerRef.current !== null) {
        clearTimeout(slowThinkTimerRef.current);
        slowThinkTimerRef.current = null;
      }
      if (greetingTimerRef.current !== null) {
        clearTimeout(greetingTimerRef.current);
        greetingTimerRef.current = null;
      }
    };
  }, [cancelTimers, syncLoop]);

  // Track typing and general workspace activity for the fixed 30s idle guide timer
  useEffect(() => {
    const touchActivity = (event: Event) => {
      const now = nowMs();
      lastActivityMsRef.current = now;
      if (event.type === "input" || (event.type === "keydown" && isTypingElement(event.target))) {
        lastTypingMsRef.current = now;
      }
    };
    document.addEventListener("pointerdown", touchActivity, { passive: true });
    document.addEventListener("keydown", touchActivity, { passive: true });
    document.addEventListener("input", touchActivity, { passive: true });
    return () => {
      document.removeEventListener("pointerdown", touchActivity);
      document.removeEventListener("keydown", touchActivity);
      document.removeEventListener("input", touchActivity);
    };
  }, []);

  useEffect(() => {
    if (draftText.trim().length > 0) {
      const now = nowMs();
      lastActivityMsRef.current = now;
      lastTypingMsRef.current = now;
    }
  }, [draftText]);

  // Fixed 30s idle contextual guide timer
  useEffect(() => {
    const timer = globalThis.setInterval(() => {
      const now = nowMs();
      const ctx = speechCtxRef.current;
      const pruned = pruneExpiredSpeech(speechMemRef.current, now);
      const next = onPetIdleGuideTick(
        pruned,
        ctx,
        now,
        lastActivityMsRef.current,
        lastTypingMsRef.current,
      );
      if (next !== pruned) {
        lastActivityMsRef.current = now;
        applySpeechMemory(next);
      } else if (pruned !== speechMemRef.current) {
        applySpeechMemory(pruned);
      }
    }, 1000);
    return () => clearInterval(timer);
  }, [applySpeechMemory]);

  // Reposition bubble and schedule expiry whenever activeBubble or language updates
  useEffect(() => {
    if (bubbleExpiryTimerRef.current !== null) {
      clearTimeout(bubbleExpiryTimerRef.current);
      bubbleExpiryTimerRef.current = null;
    }
    if (!activeBubble) return;
    if (stateRef.current) {
      positionBubble(stateRef.current);
    }
    const delay = Math.max(16, activeBubble.expiresAtMs - nowMs());
    bubbleExpiryTimerRef.current = globalThis.setTimeout(() => {
      bubbleExpiryTimerRef.current = null;
      applySpeechMemory(pruneExpiredSpeech(speechMemRef.current, nowMs()));
    }, delay);
  }, [activeBubble, lang, positionBubble, applySpeechMemory]);

  // Pause/resume during Unity play mode
  useEffect(() => {
    syncLoop();
  }, [unityPlaying, syncLoop]);

  // Thinking animation cadence + Layer 1 thinking/slow-wait speech
  useEffect(() => {
    if (stateRef.current) {
      stateRef.current = setPetThinking(stateRef.current, thinking);
      syncLoop();
    }
  }, [thinking, syncLoop]);

  useEffect(() => {
    const prevKind = prevThinkingKindRef.current;
    const nextKind = speechCtx.thinkingKind;
    prevThinkingKindRef.current = nextKind;

    if (nextKind === "none") {
      if (slowThinkTimerRef.current !== null) {
        clearTimeout(slowThinkTimerRef.current);
        slowThinkTimerRef.current = null;
      }
      prevAutoRetryingRef.current = false;
      return;
    }

    const now = nowMs();
    lastActivityMsRef.current = now;
    if (prevKind === "none") {
      if (greetingTimerRef.current !== null) {
        clearTimeout(greetingTimerRef.current);
        greetingTimerRef.current = null;
      }
      applySpeechMemory(onPetThinkingStarted(speechMemRef.current, speechCtx, now));
      if (slowThinkTimerRef.current !== null) {
        clearTimeout(slowThinkTimerRef.current);
      }
      slowThinkTimerRef.current = globalThis.setTimeout(() => {
        slowThinkTimerRef.current = null;
        applySpeechMemory(
          onPetThinkingStillWaiting(speechMemRef.current, speechCtxRef.current, nowMs()),
        );
      }, PET_THINKING_SLOW_MS);
    }
  }, [speechCtx.thinkingKind, speechCtx, applySpeechMemory]);

  useEffect(() => {
    const wasRetrying = prevAutoRetryingRef.current;
    prevAutoRetryingRef.current = speechCtx.autoRetrying;
    if (!wasRetrying && speechCtx.autoRetrying && speechCtx.thinkingKind !== "none") {
      applySpeechMemory(onPetThinkingStillWaiting(speechMemRef.current, speechCtx, nowMs()));
    }
  }, [speechCtx.autoRetrying, speechCtx.thinkingKind, speechCtx, applySpeechMemory]);

  // Layer 3 formal deadline milestone speech
  useEffect(() => {
    if (
      speechCtx.deadlineState === "warning" ||
      speechCtx.deadlineState === "critical" ||
      speechCtx.deadlineState === "expired"
    ) {
      applySpeechMemory(onPetDeadlineTier(speechMemRef.current, speechCtx, nowMs()));
    }
  }, [speechCtx.deadlineState, speechCtx.deadlineSessionKey, speechCtx, applySpeechMemory]);

  // First-entry workspace greeting once per session if still idle
  useEffect(() => {
    if (greetingTimerRef.current !== null) {
      clearTimeout(greetingTimerRef.current);
      greetingTimerRef.current = null;
    }
    if (!sid) return;
    greetingTimerRef.current = globalThis.setTimeout(() => {
      greetingTimerRef.current = null;
      applySpeechMemory(
        onPetWorkspaceGreeting(speechMemRef.current, speechCtxRef.current, sid, nowMs()),
      );
    }, PET_GREETING_DELAY_MS);
    return () => {
      if (greetingTimerRef.current !== null) {
        clearTimeout(greetingTimerRef.current);
        greetingTimerRef.current = null;
      }
    };
  }, [sid, applySpeechMemory]);

  // Semantic success / failure outcome reactions (jump/sweat + Layer 1 speech)
  useEffect(() => {
    if (!reaction || reaction.seq <= lastHandledReactionSeqRef.current) return;
    lastHandledReactionSeqRef.current = reaction.seq;
    const now = nowMs();
    lastActivityMsRef.current = now;

    if (stateRef.current) {
      stateRef.current =
        reaction.kind === "success"
          ? triggerPetReplySuccess(stateRef.current)
          : triggerPetReplyFailure(stateRef.current);
      syncLoop();
    }

    applySpeechMemory(
      reaction.kind === "success"
        ? onPetReplySuccessSpeech(speechMemRef.current, speechCtxRef.current, now)
        : onPetReplyFailureSpeech(speechMemRef.current, now),
    );
  }, [reaction, syncLoop, applySpeechMemory]);

  // Release active pointer drag safely if hidden mid-drag without resetting position or timers
  useEffect(() => {
    if (visible) return;
    gestureRef.current = null;
    if (stateRef.current?.dragging) {
      stateRef.current = endPetDrag(stateRef.current, nowMs(), getViewportBounds());
      syncLoop();
    }
  }, [visible, syncLoop]);

  const handlePointerDown = (event: DivPointerEvent) => {
    if (!visible || unityPlayingRef.current || event.button !== 0 || !stateRef.current) return;
    event.preventDefault();
    const now = nowMs();
    lastActivityMsRef.current = now;
    if (greetingTimerRef.current !== null) {
      clearTimeout(greetingTimerRef.current);
      greetingTimerRef.current = null;
    }
    gestureRef.current = {
      pointerId: event.pointerId,
      startX: event.clientX,
      startY: event.clientY,
      startMs: now,
      maxDist: 0,
      draggingStarted: false,
      dragSpeechChecked: false,
    };
    try {
      event.currentTarget.setPointerCapture?.(event.pointerId);
    } catch {
      // Ignore synthetic PointerEvent environments without active pointer tracking.
    }
  };

  const handlePointerMove = (event: DivPointerEvent) => {
    const gesture = gestureRef.current;
    if (!gesture || event.pointerId !== gesture.pointerId || !stateRef.current) return;
    const now = nowMs();
    lastActivityMsRef.current = now;
    const dist = Math.hypot(event.clientX - gesture.startX, event.clientY - gesture.startY);
    gesture.maxDist = Math.max(gesture.maxDist, dist);

    if (!gesture.draggingStarted) {
      if (gesture.maxDist < PET_CLICK_MAX_DISTANCE_PX) return;
      gesture.draggingStarted = true;
      stateRef.current = startPetDrag(
        stateRef.current,
        gesture.startX,
        gesture.startY,
        gesture.startMs,
      );
      if (!gesture.dragSpeechChecked) {
        gesture.dragSpeechChecked = true;
        applySpeechMemory(onPetDragMoved(speechMemRef.current, now));
      }
    }

    stateRef.current = movePetDrag(
      stateRef.current,
      event.clientX,
      event.clientY,
      now,
      getViewportBounds(),
    );
    applyTransform(stateRef.current);
    syncUi(stateRef.current);
    syncLoop();
  };

  const finishDrag = (event: DivPointerEvent) => {
    const gesture = gestureRef.current;
    if (!gesture || event.pointerId !== gesture.pointerId || !stateRef.current) return;
    gestureRef.current = null;
    const now = nowMs();
    lastActivityMsRef.current = now;

    try {
      if (event.currentTarget.hasPointerCapture?.(event.pointerId)) {
        event.currentTarget.releasePointerCapture?.(event.pointerId);
      }
    } catch {
      // Ignore synthetic PointerEvent environments.
    }

    if (!gesture.draggingStarted) {
      const elapsed = now - gesture.startMs;
      if (
        gesture.maxDist < PET_CLICK_MAX_DISTANCE_PX &&
        elapsed <= PET_CLICK_MAX_DURATION_MS &&
        event.type !== "pointercancel"
      ) {
        applySpeechMemory(onPetClicked(speechMemRef.current, speechCtxRef.current, now));
      }
      return;
    }

    const ended = endPetDrag(stateRef.current, now, getViewportBounds());
    stateRef.current = ended;
    syncLoop();
    const speed = Math.hypot(ended.vx, ended.vy);
    applySpeechMemory(onPetThrown(speechMemRef.current, speed, now));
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
      {activeBubble ? (
        <div
          ref={bubbleRef}
          class="desk-pet-bubble"
          data-testid="desk-pet-bubble"
          data-tone={activeBubble.tone}
          data-source={activeBubble.source}
          data-placement="above"
        >
          <p>{t(lang, activeBubble.textKey)}</p>
        </div>
      ) : null}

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
