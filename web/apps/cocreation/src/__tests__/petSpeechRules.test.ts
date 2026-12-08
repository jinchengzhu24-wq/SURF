import { describe, expect, it } from "vitest";
import {
  PET_CLICK_DEBOUNCE_MS,
  PET_FUN_COOLDOWN_MS,
  PET_IDLE_GUIDE_INTERVAL_MS,
  PET_RAPID_CLICK_THRESHOLD,
  SPEECH_POOLS,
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
} from "../pet/petSpeechRules";

function makeCtx(overrides: Partial<PetWorkspaceContext> = {}): PetWorkspaceContext {
  return {
    thinkingKind: "none",
    autoRetrying: false,
    isDirty: false,
    hasValidationError: false,
    isHistoricalStage: false,
    hasPendingProposal: false,
    isBinaryClarifying: false,
    hasBlockingCard: false,
    canEditSelected: true,
    hasPlayAttemptsOnSelected: false,
    stageCount: 1,
    isDeadlineExpired: false,
    deadlineState: "",
    deadlineSessionKey: "",
    finalizeModalOpen: false,
    unityPlayActive: false,
    ...overrides,
  };
}

describe("petSpeechRules", () => {
  it("covers Layer 1 AI thinking, slow-wait once, success variants, and failure", () => {
    let mem = createPetSpeechMemory();

    mem = onPetThinkingStarted(mem, makeCtx({ thinkingKind: "assessment" }), 1_000);
    expect(mem.active?.textKey).toBe("petSpeech.thinkAssessment");
    expect(mem.active?.tone).toBe("thinking");

    mem = onPetThinkingStarted(mem, makeCtx({ thinkingKind: "proposal" }), 2_000);
    expect(mem.active?.textKey).toBe("petSpeech.thinkProposal");

    mem = onPetThinkingStillWaiting(mem, makeCtx({ thinkingKind: "proposal" }), 12_000);
    expect(mem.active?.textKey).toBe("petSpeech.thinkSlow");

    // Second slow-wait call for the same thinking run is a no-op
    const sameId = mem.active?.id;
    mem = onPetThinkingStillWaiting(mem, makeCtx({ thinkingKind: "proposal" }), 15_000);
    expect(mem.active?.id).toBe(sameId);

    mem = onPetReplySuccessSpeech(mem, makeCtx({ hasPendingProposal: true }), 16_000);
    expect(mem.active?.textKey).toBe("petSpeech.replyProposal");
    expect(mem.active?.tone).toBe("success");

    mem = onPetReplySuccessSpeech(mem, makeCtx({ isBinaryClarifying: true }), 17_000);
    expect(mem.active?.textKey).toBe("petSpeech.replyBinary");

    mem = onPetReplySuccessSpeech(mem, makeCtx(), 18_000);
    expect(mem.active?.textKey).toBe("petSpeech.replyReady");

    mem = onPetReplyFailureSpeech(mem, 19_000);
    expect(mem.active?.textKey).toBe("petSpeech.replyFailure");
    expect(mem.active?.tone).toBe("warning");
  });

  it("enforces Layer 2 fixed 30s idle guide priority and typing/modal suppression", () => {
    const baseCtx = makeCtx({ isDirty: true });
    let mem = createPetSpeechMemory();

    // Too early (< 30s)
    mem = onPetIdleGuideTick(mem, baseCtx, 25_000, 0, -Infinity);
    expect(mem.active).toBeNull();

    // Suppressed while typing recently (< 15s)
    mem = onPetIdleGuideTick(mem, baseCtx, 35_000, 0, 25_000);
    expect(mem.active).toBeNull();

    // Suppressed when FinalizeModal is open or Unity is playing
    mem = onPetIdleGuideTick(
      mem,
      makeCtx({ isDirty: true, finalizeModalOpen: true }),
      35_000,
      0,
      -Infinity,
    );
    expect(mem.active).toBeNull();

    // Fires after 30s with highest priority contextual cue (unsaved draft)
    mem = onPetIdleGuideTick(mem, baseCtx, PET_IDLE_GUIDE_INTERVAL_MS, 0, -Infinity);
    expect(mem.active?.textKey).toBe("petSpeech.guideSaveDraft");
    expect(mem.active?.tone).toBe("guide");

    // Rotates free-state suggestions across every capability without immediate repetition
    const freeCtx = makeCtx({ stageCount: 2, hasPlayAttemptsOnSelected: false });
    const seenKeys: string[] = [];
    for (let i = 1; i <= 15; i += 1) {
      const t = i * 40_000;
      mem = onPetIdleGuideTick(mem, freeCtx, t, t - PET_IDLE_GUIDE_INTERVAL_MS, -Infinity);
      seenKeys.push(mem.active!.textKey);
    }
    expect(new Set(seenKeys).size).toBe(15);
    expect(seenKeys).toContain("petSpeech.guideChatOrProposal");
    expect(seenKeys).toContain("petSpeech.guideManualEdit");
    expect(seenKeys).toContain("petSpeech.guidePlaytest");
    expect(seenKeys).toContain("petSpeech.guideHistory");
    expect(seenKeys).toContain("petSpeech.guideFinalize");
    expect(seenKeys).toContain("petSpeech.guideChill");
  });

  it("announces Layer 3 deadline milestones once per tier per session deadline", () => {
    let mem = createPetSpeechMemory();
    const warnCtx = makeCtx({ deadlineState: "warning", deadlineSessionKey: "s1:t1" });

    mem = onPetDeadlineTier(mem, warnCtx, 1_000);
    expect(mem.active?.textKey).toBe("petSpeech.deadlineWarning");
    const firstId = mem.active?.id;

    // Duplicate call for same tier does not re-announce
    mem = onPetDeadlineTier(mem, warnCtx, 8_000);
    expect(mem.active?.id).toBe(firstId);

    // Critical and expired fire once each
    mem = onPetDeadlineTier(
      mem,
      makeCtx({ deadlineState: "critical", deadlineSessionKey: "s1:t1" }),
      10_000,
    );
    expect(mem.active?.textKey).toBe("petSpeech.deadlineCritical");

    mem = onPetDeadlineTier(
      mem,
      makeCtx({ deadlineState: "expired", deadlineSessionKey: "s1:t1" }),
      20_000,
    );
    expect(mem.active?.textKey).toBe("petSpeech.deadlineExpired");
  });

  it("handles click guide debounce and playful drag/throw cooldowns + yielding", () => {
    let mem = createPetSpeechMemory();
    const ctx = makeCtx({ hasPendingProposal: true });

    mem = onPetClicked(mem, ctx, 5_000);
    expect(mem.active?.textKey).toBe("petSpeech.guidePendingProposal");
    expect(mem.active?.source).toBe("click");
    const firstClickId = mem.active?.id;

    // Debounced within 1.2s
    mem = onPetClicked(mem, ctx, 5_000 + PET_CLICK_DEBOUNCE_MS - 100);
    expect(mem.active?.id).toBe(firstClickId);

    // Click while thinking shows wait line
    mem = onPetClicked(mem, makeCtx({ thinkingKind: "chat" }), 7_000);
    expect(mem.active?.textKey).toBe("petSpeech.clickWhileThinking");

    // Drag start yields to active high-priority bubble
    mem = onPetReplySuccessSpeech(mem, makeCtx(), 10_000);
    mem = onPetDragMoved(mem, 10_500);
    expect(mem.active?.source).toBe("success");

    // Once high-priority bubble expires, drag speaks and fast throw replaces it within same gesture
    mem = pruneExpiredSpeech(mem, 30_000);
    mem = onPetDragMoved(mem, 30_000);
    expect(mem.active?.source).toBe("drag");

    mem = onPetThrown(mem, 900, 30_200);
    expect(mem.active?.source).toBe("throw");

    // Next drag within 18s cooldown is quiet
    mem = onPetDragMoved(mem, 30_200 + PET_FUN_COOLDOWN_MS - 500);
    expect(mem.active?.source).toBe("throw");

    // Gentle drop after cooldown stays quiet
    mem = pruneExpiredSpeech(mem, 60_000);
    mem = onPetThrown(mem, 400, 60_000);
    expect(mem.active).toBeNull();
  });

  it("rotates through every phrase in a pool before repeating any line", () => {
    let mem = createPetSpeechMemory();
    const firstCycleKeys: string[] = [];
    for (let i = 0; i < SPEECH_POOLS.thinkChat.length; i += 1) {
      mem = onPetThinkingStarted(mem, makeCtx({ thinkingKind: "chat" }), (i + 1) * 5_000);
      firstCycleKeys.push(mem.active!.textKey);
    }
    expect(new Set(firstCycleKeys).size).toBe(SPEECH_POOLS.thinkChat.length);

    mem = onPetThinkingStarted(mem, makeCtx({ thinkingKind: "chat" }), 30_000);
    expect(mem.active!.textKey).not.toBe(firstCycleKeys[firstCycleKeys.length - 1]);
  });

  it("triggers rapid-click poke easter egg on 3rd quick click and one-time workspace greeting", () => {
    let mem = createPetSpeechMemory();
    const idleCtx = makeCtx();

    // Workspace greeting fires once when idle, skips if already thinking or greeted
    const skippedWhileThinking = onPetWorkspaceGreeting(
      mem,
      makeCtx({ thinkingKind: "assessment" }),
      "sess_1",
      600,
    );
    expect(skippedWhileThinking.active).toBeNull();

    mem = onPetWorkspaceGreeting(mem, idleCtx, "sess_1", 600);
    expect(mem.active?.source).toBe("greeting");
    expect(SPEECH_POOLS.greeting).toContain(mem.active?.textKey);

    const greetedAgain = onPetWorkspaceGreeting(mem, idleCtx, "sess_1", 20_000);
    expect(greetedAgain.active?.id).toBe(mem.active?.id);

    // 3 quick clicks (>= 1.2s apart, within 20s) trigger poke easter egg on the 3rd
    mem = onPetClicked(mem, idleCtx, 25_000);
    expect(mem.active?.tone).toBe("guide");
    mem = onPetClicked(mem, idleCtx, 26_500);
    expect(mem.active?.tone).toBe("guide");
    mem = onPetClicked(mem, idleCtx, 28_000);
    expect(mem.active?.tone).toBe("fun");
    expect(SPEECH_POOLS.clickPoke).toContain(mem.active?.textKey);
    expect(PET_RAPID_CLICK_THRESHOLD).toBe(3);

    // 4th click resumes contextual guide
    mem = onPetClicked(mem, idleCtx, 29_500);
    expect(mem.active?.tone).toBe("guide");
  });
});
