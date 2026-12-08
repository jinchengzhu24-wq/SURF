import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/preact";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { Topbar } from "../components/Workspace/Topbar";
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
import { petVisible, resetPetReaction, setPetVisible } from "../store/petStore";
import {
  applySession,
  busy,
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
  formalStandaloneBlocked.value = false;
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

  it("toggles visibility via Topbar without resetting position or ongoing run state", () => {
    vi.spyOn(workflows, "initializeSession").mockResolvedValue();
    setActiveWorkspaceSession();
    chatStatus.value = "waiting";

    render(<App />);
    const layer = screen.getByTestId("desk-pet-layer");
    const pet = screen.getByTestId("desk-pet");
    const toggleBtn = screen.getByTestId("pet-toggle-btn");

    expect(toggleBtn.getAttribute("aria-pressed")).toBe("true");
    expect(layer.getAttribute("data-hidden")).toBe("false");
    expect(pet.getAttribute("data-pose")).toBe("run");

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

  it("links sendMessage thinking, reply jump, and non-retryable failure", async () => {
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
    });

    // Non-retryable failure triggers sweat pose
    vi.spyOn(api, "sendMessage").mockRejectedValueOnce({
      code: "INVALID_REQUEST",
      message: "Bad request",
      retryable: false,
    });
    setComposerText("Fail this turn");
    await workflows.sendMessage();
    await waitFor(() => {
      expect(pet.getAttribute("data-pose")).toBe("failure");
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
});
