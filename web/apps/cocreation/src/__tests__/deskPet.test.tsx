import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/preact";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { Topbar } from "../components/Workspace/Topbar";
import { t } from "../i18n";
import { PET_GREETING_DELAY_MS, SPEECH_POOLS } from "../pet/petSpeechRules";
import { localStore, storageKeys } from "../storage/safeStorage";
import {
  assessingVersionIds,
  assessmentFailures,
  chatError,
  chatStatus,
  clearPendingMessage,
  composerText,
  setComposerText,
} from "../store/chatStore";
import { draftRows, validationError } from "../store/editorStore";
import { petVisible, resetPetReaction, setPetVisible } from "../store/petStore";
import {
  applySession,
  busy,
  finalizeModalOpen,
  formalStandaloneBlocked,
  language,
  selectedVersionId,
  sessionId,
} from "../store/sessionStore";
import * as workflows from "../store/workflows";
import { api } from "../store/workflows/shared";
import { clearAssessmentTimers } from "../store/workflows/versionActions";
import type { Session } from "../types";

const SAMPLE_ROWS = [
  "############",
  "#..........#",
  "#.p..s...t.#",
  "#..........#",
  "#....##....#",
  "#..........#",
  "#....@@....#",
  "#..........#",
  "#..........#",
  "############",
];

function makeSession(overrides: Partial<Session> = {}): Session {
  return {
    sessionId: "sess_pet_1",
    status: "active",
    language: "zh-CN",
    languageLocked: true,
    demoMode: true,
    initialDraftMethod: "algorithm_demo",
    currentVersionId: "v1",
    versions: [
      {
        versionId: "v1",
        stageNumber: 1,
        source: "initial",
        rows: SAMPLE_ROWS.slice(),
        diff: [],
        validation: { solutionSteps: 5, solutionPushes: 1, searchedStates: 42 },
        playAttempts: [],
      },
    ],
    turns: [],
    proposals: [],
    assessments: [],
    ...overrides,
  };
}

function setActiveWorkspaceSession(overrides: Partial<Session> = {}): Session {
  const s = makeSession(overrides);
  applySession(s);
  sessionId.value = s.sessionId;
  selectedVersionId.value = s.currentVersionId;
  return s;
}

afterEach(() => {
  vi.restoreAllMocks();
  vi.useRealTimers();
  clearAssessmentTimers();
  clearPendingMessage();
  assessingVersionIds.value = new Set();
  assessmentFailures.value = new Map();
  chatStatus.value = "idle";
  chatError.value = null;
  busy.value = false;
  finalizeModalOpen.value = false;
  formalStandaloneBlocked.value = false;
  validationError.value = null;
  draftRows.value = [];
  resetPetReaction();
  setPetVisible(true);
  localStore.remove(storageKeys.petVisible());
  cleanup();
  applySession(null);
  sessionId.value = "";
  selectedVersionId.value = "";
  composerText.value = "";
  language.value = "zh-CN";
});

describe("DeskPet workspace integration", () => {
  it("renders DeskPet only in workspace, never on LandingView", () => {
    vi.spyOn(workflows, "initializeSession").mockResolvedValue();
    applySession(makeSession({ languageLocked: false }));
    sessionId.value = "sess_pet_1";

    const { rerender } = render(<App />);
    expect(screen.queryByTestId("desk-pet-layer")).toBeNull();

    applySession(makeSession({ languageLocked: true }));
    rerender(<App />);
    expect(screen.getByTestId("desk-pet-layer")).toBeTruthy();
  });

  it("toggles visibility via Topbar without resetting position, running pose, or bubble", async () => {
    vi.spyOn(workflows, "initializeSession").mockResolvedValue();
    setActiveWorkspaceSession();
    chatStatus.value = "waiting";

    render(<App />);
    const layer = screen.getByTestId("desk-pet-layer");
    const pet = screen.getByTestId("desk-pet");
    const toggleBtn = screen.getByTestId("pet-toggle-btn");

    await waitFor(() => {
      expect(pet.getAttribute("data-pose")).toBe("run");
      expect(screen.getByTestId("desk-pet-bubble").textContent).toBe(
        t("zh-CN", "petSpeech.thinkChat"),
      );
    });

    expect(toggleBtn.getAttribute("aria-pressed")).toBe("true");
    expect(layer.getAttribute("data-hidden")).toBe("false");

    const beforeTransform = pet.style.transform;
    fireEvent.click(toggleBtn);

    expect(toggleBtn.getAttribute("aria-pressed")).toBe("false");
    expect(petVisible.value).toBe(false);
    expect(localStore.get<boolean>(storageKeys.petVisible())).toBe(false);
    expect(layer.getAttribute("data-hidden")).toBe("true");
    expect(layer.className).toContain("is-hidden");
    expect(pet.getAttribute("data-pose")).toBe("run");
    expect(pet.style.transform).toBe(beforeTransform);

    fireEvent.click(toggleBtn);
    expect(toggleBtn.getAttribute("aria-pressed")).toBe("true");
    expect(layer.getAttribute("data-hidden")).toBe("false");
    expect(pet.getAttribute("data-pose")).toBe("run");
    expect(pet.style.transform).toBe(beforeTransform);
  });

  it("renders bilingual Topbar pet toggle labels", () => {
    setActiveWorkspaceSession({ language: "en" });
    language.value = "en";
    const { rerender } = render(<Topbar />);
    expect(screen.getByTestId("pet-toggle-btn").textContent).toContain("Pet");

    language.value = "zh-CN";
    rerender(<Topbar />);
    expect(screen.getByTestId("pet-toggle-btn").textContent).toContain("桌宠");
  });

  it("links sendMessage thinking, reply jump, and non-retryable failure with speech bubbles", async () => {
    vi.spyOn(workflows, "initializeSession").mockResolvedValue();
    const s = setActiveWorkspaceSession();
    render(<App />);
    const pet = screen.getByTestId("desk-pet");

    let resolveReply!: (value: Session) => void;
    vi.spyOn(api, "sendMessage").mockImplementationOnce(
      () =>
        new Promise<Session>((resolve) => {
          resolveReply = resolve;
        }),
    );

    setComposerText("Make it harder");
    const pendingSend = workflows.sendMessage();
    await waitFor(() => {
      expect(pet.getAttribute("data-pose")).toBe("run");
      expect(screen.getByTestId("desk-pet-bubble").getAttribute("data-tone")).toBe("thinking");
    });

    resolveReply({
      ...s,
      turns: [
        {
          turnId: "t_u1",
          role: "user",
          versionId: "v1",
          sequence: 1,
          content: "Make it harder",
        },
        {
          turnId: "t_a1",
          role: "assistant",
          versionId: "v1",
          sequence: 2,
          content: "Sure!",
        },
      ],
    });
    await pendingSend;
    await waitFor(() => {
      expect(pet.getAttribute("data-pose")).toBe("jump_up");
      expect(screen.getByTestId("desk-pet-bubble").getAttribute("data-tone")).toBe("success");
    });

    // Non-retryable failure triggers sweat pose and warning speech
    vi.spyOn(api, "sendMessage").mockRejectedValueOnce({
      code: "INVALID_REQUEST",
      message: "Bad request",
      retryable: false,
    });
    setComposerText("Fail this turn");
    await workflows.sendMessage();
    await waitFor(() => {
      expect(pet.getAttribute("data-pose")).toBe("failure");
      expect(screen.getByTestId("desk-pet-bubble").textContent).toBe(
        t("zh-CN", "petSpeech.replyFailure"),
      );
    });
  });

  it("links opening assessment start, completion jump, and exhausted retry failure", async () => {
    vi.spyOn(workflows, "initializeSession").mockResolvedValue();
    const s = setActiveWorkspaceSession();
    render(<App />);
    const pet = screen.getByTestId("desk-pet");

    let resolveAssessment!: (value: Session) => void;
    vi.spyOn(api, "createAssessment").mockImplementationOnce(
      () =>
        new Promise<Session>((resolve) => {
          resolveAssessment = resolve;
        }),
    );

    const pendingAssessment = workflows.ensureAssessment("v1");
    await waitFor(() => {
      expect(pet.getAttribute("data-pose")).toBe("run");
      expect(screen.getByTestId("desk-pet-bubble").textContent).toBe(
        t("zh-CN", "petSpeech.thinkAssessment"),
      );
    });

    resolveAssessment({
      ...s,
      assessments: [
        {
          versionId: "v1",
          assistantTurnId: "turn_open_1",
        },
      ],
    });
    await pendingAssessment;
    await waitFor(() => {
      expect(pet.getAttribute("data-pose")).toBe("jump_up");
      expect(screen.getByTestId("desk-pet-bubble").textContent).toBe(
        t("zh-CN", "petSpeech.replyReady"),
      );
    });

    // Non-retryable opening assessment error triggers failure sweat
    const s2 = setActiveWorkspaceSession({
      currentVersionId: "v2",
      versions: [
        ...s.versions,
        {
          versionId: "v2",
          stageNumber: 2,
          source: "human_edit",
          rows: SAMPLE_ROWS.slice(),
          diff: [],
          validation: { solutionSteps: 6, solutionPushes: 1, searchedStates: 45 },
          playAttempts: [],
        },
      ],
    });
    expect(s2.currentVersionId).toBe("v2");
    vi.spyOn(api, "createAssessment").mockRejectedValueOnce({
      code: "INTERNAL_ERROR",
      message: "Unexpected error",
      retryable: false,
    });
    await workflows.ensureAssessment("v2");
    await waitFor(() => {
      expect(pet.getAttribute("data-pose")).toBe("failure");
    });
  });

  it("shows a contextual guide bubble on click without triggering drag", async () => {
    vi.spyOn(workflows, "initializeSession").mockResolvedValue();
    setActiveWorkspaceSession();
    draftRows.value = [SAMPLE_ROWS[0], "#.##.......#", ...SAMPLE_ROWS.slice(2)];

    render(<App />);
    const pet = screen.getByTestId("desk-pet");

    fireEvent.pointerDown(pet, { pointerId: 1, button: 0, clientX: 500, clientY: 500 });
    fireEvent.pointerUp(pet, { pointerId: 1, button: 0, clientX: 502, clientY: 501 });

    await waitFor(() => {
      const bubble = screen.getByTestId("desk-pet-bubble");
      expect(bubble.getAttribute("data-source")).toBe("click");
      expect(bubble.textContent).toBe(t("zh-CN", "petSpeech.guideSaveDraft"));
    });
    expect(pet.getAttribute("data-pose")).toBe("idle");
  });

  it("triggers fixed 30s idle guide only when user is inactive and not typing", async () => {
    vi.useFakeTimers();
    vi.spyOn(workflows, "initializeSession").mockResolvedValue();
    setActiveWorkspaceSession();
    render(<App />);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(0);
    });
    expect(screen.queryByTestId("desk-pet-bubble")).toBeNull();

    // Typing resets activity and suppresses idle guide
    await act(async () => {
      await vi.advanceTimersByTimeAsync(20_000);
    });
    await act(async () => {
      setComposerText("thinking of a wall");
      await vi.advanceTimersByTimeAsync(0);
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(15_000);
    });
    expect(screen.queryByTestId("desk-pet-bubble")).toBeNull();

    // After 30s of true inactivity since typing, idle guide appears
    await act(async () => {
      await vi.advanceTimersByTimeAsync(16_000);
    });
    const bubble = screen.getByTestId("desk-pet-bubble");
    expect(bubble.getAttribute("data-source")).toBe("guide");
    expect(bubble.getAttribute("data-tone")).toBe("guide");
  });

  it("greets once shortly after workspace mount and triggers poke reaction after 3 quick clicks", async () => {
    vi.useFakeTimers();
    vi.spyOn(workflows, "initializeSession").mockResolvedValue();
    setActiveWorkspaceSession();
    render(<App />);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(PET_GREETING_DELAY_MS + 50);
    });
    const greetingBubble = screen.getByTestId("desk-pet-bubble");
    expect(greetingBubble.getAttribute("data-source")).toBe("greeting");

    const pet = screen.getByTestId("desk-pet");
    for (let i = 0; i < 3; i += 1) {
      await act(async () => {
        await vi.advanceTimersByTimeAsync(1_300);
        fireEvent.pointerDown(pet, { pointerId: i + 1, button: 0, clientX: 500, clientY: 500 });
        fireEvent.pointerUp(pet, { pointerId: i + 1, button: 0, clientX: 500, clientY: 500 });
      });
    }

    const pokeBubble = screen.getByTestId("desk-pet-bubble");
    expect(pokeBubble.getAttribute("data-tone")).toBe("fun");
    const pokeTexts = SPEECH_POOLS.clickPoke.map((key) => t("zh-CN", key));
    expect(pokeTexts).toContain(pokeBubble.textContent);
  });
});
