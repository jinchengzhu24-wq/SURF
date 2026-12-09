import { act, cleanup, fireEvent, render, screen } from "@testing-library/preact";
import { PROTOCOL_VERSION } from "@sokoban/ui-core";
import { afterEach, describe, expect, it, vi } from "vitest";
import { createCocreationApi, resolveApiPrefix } from "../api/cocreationApi";
import { createUnityBridge } from "../bridge/unityBridge";
import { AssistantBubble } from "../components/Chat/AssistantBubble";
import { ChatPanel } from "../components/Chat/ChatPanel";
import { Composer } from "../components/Chat/Composer";
import { ProgressDrawer } from "../components/Chat/ProgressDrawer";
import { ProposalCard } from "../components/Chat/ProposalCard";
import { TooltipOverlay, hideTooltip } from "../components/Common/Tooltip";
import { DraftPreview } from "../components/Landing/DraftPreview";
import { MapPanel } from "../components/Workspace/MapPanel";
import { StageSidebar } from "../components/Workspace/StageSidebar";
import { TilePalette } from "../components/Workspace/TilePalette";
import { Topbar } from "../components/Workspace/Topbar";
import { REQUEST_COPY, en, formatTechnicalError, localizeError, t, zhCN } from "../i18n";
import { createSafeStorage } from "../storage/safeStorage";
import {
  assessmentFailures,
  chatError,
  chatStatus,
  clearPendingMessage,
  composerText,
  isGenerationPending,
  pendingBinary,
  persistPendingBinary,
  translationFailures,
} from "../store/chatStore";
import { createDeadlineClock } from "../store/deadlineClock";
import {
  activeCoordinateLink,
  draftRows,
  editTile,
  findCoordinateRoute,
  resolveCoordinateLink,
  selectedTile,
  toggleCoordinateLink,
} from "../store/editorStore";
import {
  activeChallengeState,
  applySession,
  busy,
  landingMode,
  language,
  selectedStageHasActiveDisagreement,
  selectedVersionId,
  session,
  sessionId,
} from "../store/sessionStore";
import * as workflows from "../store/workflows";
import { api } from "../store/workflows/shared";
import { clearTranslationRetryTimer } from "../store/workflows/translationQueue";
import {
  MAX_ASSESSMENT_AUTO_RETRIES,
  clearAssessmentTimers,
} from "../store/workflows/versionActions";
import type { CoordinateLink, Session, Turn } from "../types";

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
    sessionId: "sess_1",
    status: "active",
    language: "en",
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

afterEach(() => {
  vi.restoreAllMocks();
  clearTranslationRetryTimer();
  clearPendingMessage();
  persistPendingBinary(null);
  busy.value = false;
  translationFailures.value = new Set();
  hideTooltip();
  cleanup();
  applySession(null);
  sessionId.value = "";
  selectedVersionId.value = "";
  composerText.value = "";
  draftRows.value = [];
  activeCoordinateLink.value = null;
  selectedTile.value = ".";
  language.value = "en";
});

describe("i18n parity and error normalization", () => {
  it("enforces 100% key parity between en.json and zh-CN.json", () => {
    const enKeys = Object.keys(en).sort();
    const zhKeys = Object.keys(zhCN).sort();
    expect(zhKeys).toEqual(enKeys);
    for (const key of enKeys) {
      expect((en as Record<string, string>)[key].trim().length).toBeGreaterThan(0);
      expect((zhCN as Record<string, string>)[key].trim().length).toBeGreaterThan(0);
    }
  });

  it("keeps REQUEST_COPY decoupled from presentation button labels", () => {
    expect(REQUEST_COPY.en.executeBoundProposal).toBe("Execute the bound proposal.");
    expect(REQUEST_COPY["zh-CN"].executeBoundProposal).toBe("执行已绑定的方案。");
    expect(t("en", "draftSuggestedRevision")).not.toBe(REQUEST_COPY.en.executeBoundProposal);
  });

  it("localizes error codes and validation details via unified errors.* keys", () => {
    expect(
      localizeError("en", {
        code: "OPEN_OUTER_WALL",
        details: { row: 1, column: 2, tile: "@" },
      }),
    ).toContain("row 1, column 2");
    expect(
      localizeError("zh-CN", {
        code: "PROPOSAL_PRECONDITION_FAILED",
        details: { reason: "already_satisfied" },
      }),
    ).toBe(t("zh-CN", "proposalAlreadySatisfied"));
  });
});

describe("safeStorage resilience and pruning", () => {
  it("never throws when underlying storage rejects reads and writes", () => {
    const brokenStorage = {
      length: 0,
      clear() {
        throw new Error("blocked");
      },
      key() {
        throw new Error("blocked");
      },
      getItem() {
        throw new Error("SecurityError");
      },
      setItem() {
        throw new Error("QuotaExceededError");
      },
      removeItem() {
        throw new Error("SecurityError");
      },
    } as unknown as Storage;

    const store = createSafeStorage(brokenStorage);
    expect(() => store.set("draft", { text: "hello" })).not.toThrow();
    expect(store.get<{ text: string }>("draft")).toEqual({ text: "hello" });
    store.remove("draft");
    expect(store.get("draft")).toBeNull();
  });

  it("evicts expired and oldest entries according to TTL and maxEntries", () => {
    let now = 1_000;
    const backing = new Map<string, string>();
    const fakeStorage = {
      get length() {
        return backing.size;
      },
      key: (i: number) => Array.from(backing.keys())[i] ?? null,
      getItem: (k: string) => backing.get(k) ?? null,
      setItem: (k: string, v: string) => {
        backing.set(k, v);
      },
      removeItem: (k: string) => {
        backing.delete(k);
      },
      clear: () => backing.clear(),
    } as unknown as Storage;

    const store = createSafeStorage(fakeStorage, {
      maxEntries: 2,
      defaultTtlMs: 500,
      now: () => now,
    });

    store.set("a", 1);
    now += 100;
    store.set("b", 2);
    now += 100;
    store.set("c", 3);

    expect(store.get("a")).toBeNull();
    expect(store.get("b")).toBe(2);
    expect(store.get("c")).toBe(3);

    now += 600;
    expect(store.get("b")).toBeNull();
  });
});

describe("deadlineClock monotonic server anchoring", () => {
  it("tracks normal -> warning -> critical -> expired without re-render drift", () => {
    let mono = 10_000;
    const onExpired = vi.fn();
    const clock = createDeadlineClock({
      nowMono: () => mono,
      onExpired,
    });

    const baseSession = makeSession({
      deadlineAt: "2026-11-26T10:00:00Z",
      remainingSeconds: 305,
    });
    clock.syncFromSession(baseSession);
    expect(clock.presentationState.value).toBe("normal");
    expect(clock.formattedRemaining.value).toBe("05:05");

    // Re-syncing the same session with slightly stale remainingSeconds must not freeze countdown
    mono += 10_000;
    clock.tick();
    expect(clock.remainingSeconds.value).toBe(295);
    expect(clock.presentationState.value).toBe("warning");

    mono += 240_000;
    clock.tick();
    expect(clock.presentationState.value).toBe("critical");

    mono += 60_000;
    clock.tick();
    expect(clock.presentationState.value).toBe("expired");
    expect(clock.expired.value).toBe(true);
    expect(onExpired).toHaveBeenCalledTimes(1);
    clock.destroy();
  });
});

describe("cocreationApi prefixing and encoding", () => {
  it("prefixes /cocreation when mounted under /cocreation and encodes path IDs", async () => {
    expect(resolveApiPrefix("/cocreation/index.html")).toBe("/cocreation");
    expect(resolveApiPrefix("/index.html")).toBe("");

    const fetched: string[] = [];
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      fetched.push(String(input));
      return new Response(JSON.stringify(makeSession()), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    });

    const client = createCocreationApi({
      apiPrefix: "/cocreation",
      fetchImpl: fetchMock as unknown as typeof fetch,
    });

    await client.getSession("sess/with space");
    expect(fetched[0]).toBe("/cocreation/api/sessions/sess%2Fwith%20space");
  });

  it("preserves top-level requestId and X-Request-ID inside error details and marks cancelDraftRegeneration safe to retry", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/cancel")) {
        return new Response("upstream error", {
          status: 502,
          headers: { "X-Request-ID": "req-cancel-502" },
        });
      }
      return new Response(
        JSON.stringify({
          detail: { code: "UPSTREAM_ERROR", message: "Model failed", details: { attemptsUsed: 1 } },
          requestId: "req-body-top",
        }),
        {
          status: 500,
          headers: {
            "Content-Type": "application/json",
            "X-Request-ID": "req-header-500",
          },
        },
      );
    });

    const client = createCocreationApi({
      apiPrefix: "",
      fetchImpl: fetchMock as unknown as typeof fetch,
    });

    await expect(client.getSession("s1")).rejects.toMatchObject({
      code: "UPSTREAM_ERROR",
      details: expect.objectContaining({
        attemptsUsed: 1,
        httpStatus: 500,
        requestId: "req-header-500",
      }),
    });

    // Without X-Request-ID header, top-level requestId from JSON body is still preserved
    fetchMock.mockImplementationOnce(async () =>
      new Response(
        JSON.stringify({
          detail: { code: "UPSTREAM_ERROR", message: "Model failed" },
          requestId: "req-only-body",
        }),
        { status: 500, headers: { "Content-Type": "application/json" } },
      ),
    );
    await expect(client.getSession("s1")).rejects.toMatchObject({
      details: expect.objectContaining({ requestId: "req-only-body" }),
    });

    await expect(client.cancelDraftRegeneration("s1", "req-1")).rejects.toMatchObject({
      retryable: true,
      details: expect.objectContaining({ requestId: "req-cancel-502", httpStatus: 502 }),
    });

    // Unified backend error envelope (top-level string detail + error/details objects)
    fetchMock.mockImplementationOnce(async () =>
      new Response(
        JSON.stringify({
          detail: "Outer wall breach",
          error: {
            code: "OPEN_OUTER_WALL",
            message: "Outer wall breach",
            details: { row: 0, column: 4, tile: "@" },
            retryable: false,
          },
          code: "OPEN_OUTER_WALL",
          message: "Outer wall breach",
          details: { row: 0, column: 4, tile: "@" },
          retryable: false,
          requestId: "req-unified-env",
        }),
        { status: 400, headers: { "Content-Type": "application/json" } },
      ),
    );
    await expect(client.getSession("s1")).rejects.toMatchObject({
      code: "OPEN_OUTER_WALL",
      retryable: false,
      details: expect.objectContaining({
        row: 0,
        column: 4,
        tile: "@",
        httpStatus: 400,
        requestId: "req-unified-env",
      }),
    });
  });
});

describe("unityBridge protocol v5 & safe URL validation", () => {
  it("validates event.source === window.parent, rejects unsafe play URLs, and cleans up on destroy", async () => {
    const parentPost = vi.fn();
    const parentWin = { postMessage: parentPost } as unknown as Window;
    const listeners = new Map<string, Set<EventListener>>();
    const assignMock = vi.fn();

    const fakeWin = {
      parent: parentWin,
      location: {
        href: "https://sokobanaidemo.top/cocreation/",
        origin: "https://sokobanaidemo.top",
        hostname: "sokobanaidemo.top",
        assign: assignMock,
      },
      addEventListener(type: string, fn: EventListener) {
        if (!listeners.has(type)) listeners.set(type, new Set());
        listeners.get(type)!.add(fn);
      },
      removeEventListener(type: string, fn: EventListener) {
        listeners.get(type)?.delete(fn);
      },
    } as unknown as Window;

    const onHostReady = vi.fn();
    const bridge = createUnityBridge(
      {
        getSessionId: () => "sess_1",
        onHostReady,
        onPlayReturn: vi.fn(),
        onDraftRegenerateReturn: vi.fn(),
      },
      fakeWin,
    );

    const dispatch = (event: Partial<MessageEvent>) => {
      listeners.get("message")?.forEach((fn) => fn(event as MessageEvent));
    };

    // Wrong source must be ignored
    dispatch({
      source: {} as MessageEventSource,
      origin: "https://sokobanaidemo.top",
      data: { type: "sokoban:cocreation-host-init", protocolVersion: PROTOCOL_VERSION, sessionId: "sess_1" },
    });
    expect(onHostReady).not.toHaveBeenCalled();

    // Valid host-init completes handshake
    dispatch({
      source: parentWin,
      origin: "https://sokobanaidemo.top",
      data: { type: "sokoban:cocreation-host-init", protocolVersion: PROTOCOL_VERSION, sessionId: "sess_1" },
    });
    expect(onHostReady).toHaveBeenCalledWith("sess_1");
    expect(bridge.hasEmbeddedFormalHost("sess_1")).toBe(true);
    expect(parentPost).toHaveBeenCalledWith(
      {
        type: "sokoban:cocreation-lab-ready",
        protocolVersion: PROTOCOL_VERSION,
        sessionId: "sess_1",
      },
      "https://sokobanaidemo.top",
    );

    // Unsafe javascript: playUrl is rejected
    expect(() => bridge.navigateToPlayUrl("javascript:alert(1)")).toThrow();
    expect(assignMock).not.toHaveBeenCalled();

    // Safe relative URL succeeds
    bridge.navigateToPlayUrl("/play?ticket=abc");
    expect(assignMock).toHaveBeenCalledWith("https://sokobanaidemo.top/play?ticket=abc");

    bridge.destroy();
    expect(listeners.get("message")?.size ?? 0).toBe(0);
    expect(bridge.hasEmbeddedFormalHost("sess_1")).toBe(false);
  });
});

describe("Coordinate route BFS & Chat components", () => {
  it("finds walkable path on 12x10 grid and blocks walls/water", () => {
    const path = findCoordinateRoute(SAMPLE_ROWS, { row: 3, column: 3 }, { row: 3, column: 6 });
    expect(path).not.toBeNull();
    expect(path?.[0]).toEqual({ row: 3, column: 3 });
    expect(path?.[path.length - 1]).toEqual({ row: 3, column: 6 });

    const blocked = findCoordinateRoute(SAMPLE_ROWS, { row: 1, column: 1 }, { row: 3, column: 3 });
    expect(blocked).toBeNull();
  });

  it("shows the design notes a reply relied on as source badges under the bubble", () => {
    applySession(makeSession());
    const turn: Turn = {
      turnId: "t_sources",
      versionId: "v1",
      sequence: 1,
      role: "assistant",
      content: "Keeping the lane open fits what you asked for.",
      language: "en",
      guidance: {
        sourceNotes: [
          {
            noteId: "n1",
            kind: "confirmed_intent",
            stage: 1,
            text: "Keep the lane <b>open</b>",
            relation: "used",
          },
          {
            noteId: "n2",
            kind: "challenge_reason",
            stage: 2,
            text: "The pool slows the start",
            relation: "related",
          },
        ],
      },
    };
    const { container } = render(<AssistantBubble turn={turn} />);
    const items = Array.from(container.querySelectorAll(".source-notes .source-note"));
    expect(items.map((el) => el.textContent)).toEqual([
      "Source: Stage 1Keep the lane <b>open</b>",
      "Related to your Stage 2 ideaThe pool slows the start",
    ]);
    // Note text is rendered as text, never as markup.
    expect(container.querySelector(".source-note b")).toBeNull();

    const plain: Turn = { ...turn, turnId: "t_plain", guidance: {} };
    const { container: plainContainer } = render(<AssistantBubble turn={plain} />);
    expect(plainContainer.querySelector(".source-notes")).toBeNull();
  });

  it("marks the clicked map link as active and clears it on a second click", () => {
    const s = makeSession();
    sessionId.value = s.sessionId;
    selectedVersionId.value = "v1";
    applySession(s);
    draftRows.value = SAMPLE_ROWS.slice();

    const turn: Turn = {
      turnId: "t_links",
      versionId: "v1",
      sequence: 1,
      role: "assistant",
      content: "Walk from P to B1, then push B1 to T1 along the lane.",
      language: "en",
      guidance: {
        coordinateLinks: [
          { text: "P to B1", from: { row: 3, column: 3 }, to: { row: 3, column: 6 } },
          { text: "B1 to T1", from: { row: 3, column: 6 }, to: { row: 3, column: 10 } },
        ],
      },
    };
    const { container } = render(<AssistantBubble turn={turn} />);
    const links = () => Array.from(container.querySelectorAll<HTMLElement>(".coordinate-link"));
    // Only the span between the two map labels is underlined, not the whole sentence.
    expect(links().map((el) => el.textContent)).toEqual(["P to B1", "B1 to T1"]);
    expect(links().every((el) => el.getAttribute("aria-pressed") === "false")).toBe(true);

    fireEvent.click(links()[1]);
    expect(activeCoordinateLink.value).toMatchObject({ turnId: "t_links", linkIndex: 1 });
    expect(links().map((el) => el.classList.contains("active"))).toEqual([false, true]);
    expect(links()[1].getAttribute("aria-pressed")).toBe("true");

    fireEvent.click(links()[0]);
    expect(links().map((el) => el.classList.contains("active"))).toEqual([true, false]);

    fireEvent.click(links()[0]);
    expect(activeCoordinateLink.value).toBeNull();
    expect(links().some((el) => el.classList.contains("active"))).toBe(false);
  });

  // SAMPLE_ROWS row 3: P (3,3), B1 (3,6), T1 (3,10).
  const WALK_LINK: CoordinateLink = {
    text: "P to B1",
    from: { row: 3, column: 3 },
    to: { row: 3, column: 6 },
    kind: "walk",
    path: [
      [3, 3],
      [3, 4],
      [3, 5],
      [3, 6],
    ],
  };
  const PUSH_LINK: CoordinateLink = {
    text: "B1 to T1",
    from: { row: 3, column: 6 },
    to: { row: 3, column: 10 },
    kind: "push",
    path: [
      [3, 6],
      [3, 7],
      [3, 8],
      [3, 9],
      [3, 10],
    ],
  };
  const LOCATE_LINK: CoordinateLink = {
    text: "T1 is far from P",
    from: { row: 3, column: 10 },
    to: { row: 3, column: 3 },
    kind: "locate",
  };

  function withTile(row: number, column: number, tile: string): string[] {
    const rows = SAMPLE_ROWS.slice();
    rows[row - 1] = rows[row - 1].slice(0, column - 1) + tile + rows[row - 1].slice(column);
    return rows;
  }

  it("resolves a link by its kind and drops a route the draft really blocks", () => {
    expect(resolveCoordinateLink(SAMPLE_ROWS, WALK_LINK)).toMatchObject({ kind: "walk" });
    expect(resolveCoordinateLink(SAMPLE_ROWS, WALK_LINK)?.path).toHaveLength(4);
    expect(resolveCoordinateLink(SAMPLE_ROWS, PUSH_LINK)?.path).toHaveLength(5);
    // A locate link only marks its two places.
    expect(resolveCoordinateLink(SAMPLE_ROWS, LOCATE_LINK)).toEqual({
      kind: "locate",
      path: [LOCATE_LINK.from, LOCATE_LINK.to],
    });

    // An edit away from the route changes nothing; a wall or water on it blocks it.
    expect(resolveCoordinateLink(withTile(8, 8, "#"), WALK_LINK)).not.toBeNull();
    expect(resolveCoordinateLink(withTile(3, 4, "#"), WALK_LINK)).toBeNull();
    expect(resolveCoordinateLink(withTile(3, 8, "@"), PUSH_LINK)).toBeNull();
    // A push route needs its box on the first cell and no other box in the way.
    expect(resolveCoordinateLink(withTile(3, 6, "."), PUSH_LINK)).toBeNull();
    expect(resolveCoordinateLink(withTile(3, 8, "s"), PUSH_LINK)).toBeNull();
    // A push route may pass its own start cell again (pushed away, then back through):
    // the box standing there is the box being pushed, not one in the way.
    const backAndForth: CoordinateLink = {
      ...PUSH_LINK,
      path: [
        [3, 6],
        [3, 5],
        [3, 6],
        [3, 7],
        [3, 8],
        [3, 9],
        [3, 10],
      ],
    };
    expect(resolveCoordinateLink(SAMPLE_ROWS, backAndForth)?.path).toHaveLength(7);
    expect(resolveCoordinateLink(withTile(3, 6, "."), backAndForth)).toBeNull();
    // Marking two places never depends on the draft.
    expect(resolveCoordinateLink(withTile(3, 4, "#"), LOCATE_LINK)).not.toBeNull();

    // A route that is not the server's verified one is never drawn.
    const jump: Array<[number, number]> = [
      [3, 3],
      [3, 6],
    ];
    expect(resolveCoordinateLink(SAMPLE_ROWS, { ...WALK_LINK, path: jump })).toBeNull();
    expect(resolveCoordinateLink(SAMPLE_ROWS, { ...WALK_LINK, path: undefined })).toBeNull();
    expect(
      resolveCoordinateLink(SAMPLE_ROWS, { ...WALK_LINK, path: WALK_LINK.path!.slice(0, 3) }),
    ).toBeNull();
    expect(resolveCoordinateLink(SAMPLE_ROWS, { ...LOCATE_LINK, to: LOCATE_LINK.from })).toBeNull();
    // A link without a kind (older data) still falls back to a walking route found here.
    const legacy = { text: "P to B1", from: WALK_LINK.from, to: WALK_LINK.to };
    expect(resolveCoordinateLink(SAMPLE_ROWS, legacy)).toMatchObject({ kind: "walk" });
  });

  it("styles and labels each link kind and turns a blocked route back into plain text", () => {
    const s = makeSession();
    sessionId.value = s.sessionId;
    selectedVersionId.value = "v1";
    applySession(s);
    draftRows.value = SAMPLE_ROWS.slice();

    const turn: Turn = {
      turnId: "t_kinds",
      versionId: "v1",
      sequence: 1,
      role: "assistant",
      content: "Walk from P to B1, push B1 to T1. T1 is far from P though.",
      language: "en",
      guidance: { coordinateLinks: [WALK_LINK, PUSH_LINK, LOCATE_LINK] },
    };
    const { container } = render(
      <div>
        <AssistantBubble turn={turn} />
        <TooltipOverlay />
      </div>,
    );
    const links = () => Array.from(container.querySelectorAll<HTMLElement>(".coordinate-link"));
    expect(links().map((el) => el.dataset.linkKind)).toEqual(["walk", "push", "locate"]);
    expect(links().map((el) => el.className)).toEqual([
      "coordinate-link kind-walk",
      "coordinate-link kind-push",
      "coordinate-link kind-locate",
    ]);
    expect(links()[0].getAttribute("aria-label")).toContain("walking route");
    expect(links()[1].getAttribute("aria-label")).toContain("pushing the box");
    expect(links()[2].getAttribute("aria-label")).toContain("Mark row 3, column 10");

    fireEvent.focus(links()[1]);
    expect(container.textContent).toContain(t("en", "help.pushRouteTitle"));
    fireEvent.blur(links()[1]);
    fireEvent.focus(links()[2]);
    expect(container.textContent).toContain(t("en", "help.locateTitle"));
    fireEvent.blur(links()[2]);

    fireEvent.click(links()[1]);
    expect(activeCoordinateLink.value).toMatchObject({ kind: "push", linkIndex: 1 });
    expect(activeCoordinateLink.value?.path).toHaveLength(5);

    // Editing a tile on the push route clears the arrow and un-links only that sentence.
    act(() => {
      selectedTile.value = "#";
      editTile(7, 2);
    });
    expect(draftRows.value[2]).toBe("#.p..s.#.t.#");
    expect(activeCoordinateLink.value).toBeNull();
    expect(links().map((el) => el.dataset.linkKind)).toEqual(["walk", "locate"]);
    expect(container.textContent).toContain("push B1 to T1");
  });

  it("draws a dashed blue walk arrow, a solid red push arrow and amber place marks", () => {
    const s = makeSession();
    sessionId.value = s.sessionId;
    selectedVersionId.value = "v1";
    applySession(s);
    draftRows.value = SAMPLE_ROWS.slice();
    // happy-dom has no layout: give the board and its cells a 40px grid.
    vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function (
      this: HTMLElement,
    ) {
      const row = Number(this.dataset.row);
      const column = Number(this.dataset.column);
      if (row && column) return new DOMRect((column - 1) * 40, (row - 1) * 40, 40, 40);
      return new DOMRect(0, 0, 480, 400);
    });
    const { container } = render(<MapPanel />);
    const overlay = () => container.querySelector(".map-overlay")!;

    act(() => toggleCoordinateLink("t_kinds", 0, WALK_LINK));
    let lines = overlay().querySelectorAll("polyline");
    expect(overlay().querySelector(".map-overlay-route.kind-walk")).not.toBeNull();
    expect(lines).toHaveLength(2); // white casing + coloured line
    expect(lines[1].getAttribute("stroke")).toBe("#1d4ed8");
    expect(lines[1].getAttribute("stroke-dasharray")).toBe("9 7");
    // Cell centres of (3,3) -> (3,6) on the 40px grid.
    expect(lines[1].getAttribute("points")).toBe("100,100 140,100 180,100 220,100");

    act(() => toggleCoordinateLink("t_kinds", 1, PUSH_LINK));
    lines = overlay().querySelectorAll("polyline");
    expect(overlay().querySelector(".map-overlay-route.kind-push")).not.toBeNull();
    expect(lines[1].getAttribute("stroke")).toBe("#c92a2a");
    expect(lines[1].getAttribute("stroke-dasharray")).toBeNull();
    expect(lines[1].getAttribute("marker-end")).toBe("url(#coordinate-route-arrowhead-push)");

    act(() => toggleCoordinateLink("t_kinds", 2, LOCATE_LINK));
    expect(overlay().querySelectorAll("polyline")).toHaveLength(0);
    const places = overlay().querySelectorAll(".map-overlay-place");
    expect(places).toHaveLength(2);
    expect(places[0].querySelectorAll("rect")[1].getAttribute("stroke")).toBe("#f59f00");
    // (3,10) is the first place: its cell box, inset by the stroke.
    expect(places[0].querySelector("rect")?.getAttribute("x")).toBe("363.5");

    act(() => toggleCoordinateLink("t_kinds", 2, LOCATE_LINK));
    expect(overlay().querySelector(".map-overlay-place, polyline")).toBeNull();
  });

  it("renders clarification cue, v2 revision card, binary choice card, and preserves composer input", () => {
    const s = makeSession({
      proposalFlowState: {
        active: true,
        status: "clarifying",
        interactionMode: "binary_choice",
        topicId: "topic_1",
        pendingQuestion: {
          questionId: "q_1",
          topicId: "topic_1",
          baseVersionId: "v1",
          question: "Prefer tighter walls or wider water?",
          status: "pending",
          choices: [
            { choiceId: "c_a", letter: "A", label: "Tighter walls" },
            { choiceId: "c_b", letter: "B", label: "Wider water" },
          ],
        },
      },
    });
    sessionId.value = s.sessionId;
    selectedVersionId.value = "v1";
    applySession(s);
    draftRows.value = SAMPLE_ROWS.slice();

    const binaryTurn: Turn = {
      turnId: "t_bin",
      versionId: "v1",
      sequence: 1,
      role: "assistant",
      content: "",
      language: "en",
      guidance: {
        proposalQuestion: s.proposalFlowState!.pendingQuestion!,
      },
    };
    const { container: binContainer } = render(<AssistantBubble turn={binaryTurn} />);
    expect(binContainer.textContent).toContain("A: Tighter walls");
    expect(binContainer.textContent).toContain("B: Wider water");

    const clarificationTurn: Turn = {
      turnId: "t_clar",
      versionId: "v1",
      sequence: 2,
      role: "assistant",
      content: "Could you clarify which corner you want changed?",
      language: "en",
      guidance: {
        uiCues: [{ type: "clarification", text: "Top-left or bottom-right?" }],
      },
    };
    const { container: clarContainer } = render(<AssistantBubble turn={clarificationTurn} />);
    expect(clarContainer.querySelector(".guidance-cue-clarification")).not.toBeNull();

    // Test composer typing updates signal cleanly when not in binary mode
    applySession(makeSession());
    render(<Composer />);
    const textarea = screen.getByLabelText(t("en", "messageLabel")) as HTMLTextAreaElement;
    fireEvent.input(textarea, { target: { value: "Add a detour around water" } });
    expect(composerText.value).toBe("Add a detour around water");
  });

  it("re-exports modular workflow functions and computes exponential retryDelay", () => {
    expect(typeof workflows.initializeSession).toBe("function");
    expect(typeof workflows.sendMessage).toBe("function");
    expect(typeof workflows.submitBinaryChoice).toBe("function");
    expect(typeof workflows.decideProposal).toBe("function");
    expect(typeof workflows.saveManualStage).toBe("function");
    expect(typeof workflows.regenerateDraft).toBe("function");
    expect(typeof workflows.ensureVisibleTranslations).toBe("function");
    expect(typeof workflows.destroyWorkflows).toBe("function");
    expect(workflows.retryDelay(0)).toBe(2_000);
    expect(workflows.retryDelay(2)).toBe(8_000);
    expect(workflows.retryDelay(10)).toBe(60_000);
  });

  it("wires map/mini-map tile tooltips with aria-describedby restoration, challengeCard fallback, hypothesisId, and DraftPreview title", async () => {
    vi.useFakeTimers();
    const s = makeSession({
      demoMode: false,
      initialDraftMethod: "description_generation",
      turns: [
        {
          turnId: "t_challenge",
          versionId: "v1",
          sequence: 1,
          role: "assistant",
          content: "Let us compare directions.",
          language: "en",
          guidance: {
            challengeCard: {
              status: "active",
              subject: "ai_revision_challenge",
              phase: "choice_pending",
              challengeId: "ch_fallback_1",
              userPosition: "Keep corridor tight",
              coreDisagreement: "Box placement",
              nextQuestion: "Use original plan?",
            },
          },
        },
      ],
      proposals: [
        {
          proposalId: "prop_1",
          baseVersionId: "v1",
          status: "pending",
          summary: "Move box",
          proposedRows: SAMPLE_ROWS.slice(),
          diff: [{ x: 4, y: 2, before: ".", after: "#" }],
        },
      ],
      progressContexts: [
        {
          versionId: "v1",
          questionRecords: [],
          designNotes: [
            {
              noteId: "note_1",
              kind: "confirmed_intent",
              text: "Keep tight corridor",
              originStageNumber: 1,
              status: "active",
              carried: true,
            },
          ],
        },
      ],
    });
    sessionId.value = s.sessionId;
    selectedVersionId.value = "v1";
    applySession(s);
    draftRows.value = SAMPLE_ROWS.slice();
    landingMode.value = "formal";

    expect(selectedStageHasActiveDisagreement.value).toBe(true);
    expect(activeChallengeState.value).toEqual({
      challengeId: "ch_fallback_1",
      status: "choice_pending",
    });

    const { container } = render(
      <div>
        <StageSidebar />
        <AssistantBubble turn={s.turns[0]} />
        <ProposalCard />
        <ProgressDrawer />
        <MapPanel />
        <DraftPreview />
        <TooltipOverlay />
      </div>,
    );

    expect(container.querySelector(".disagreement-card")?.textContent).toContain("Use original plan?");
    expect(container.querySelector(".progress-item-note")?.textContent).toContain("Keep tight corridor");

    // Focus a tile in MapPanel -> TooltipOverlay opens immediately and sets aria-describedby="uiTooltip"
    const tileBtn = container.querySelector<HTMLButtonElement>('.map-grid button[data-x="2"][data-y="2"]')!;
    fireEvent.focusIn(tileBtn);
    await Promise.resolve();
    expect(tileBtn.getAttribute("aria-describedby")).toContain("uiTooltip");
    expect(document.querySelector("#uiTooltip")?.textContent).toContain("P");

    fireEvent.focusOut(tileBtn, { relatedTarget: document.body });
    await Promise.resolve();
    expect(tileBtn.getAttribute("aria-describedby")).toBeNull();

    // Hover a tile in StageSidebar .mini-map -> stagePreview tooltip
    const stageMiniCell = container.querySelector<HTMLElement>('.stage-card .mini-map i[data-x="2"][data-y="2"]')!;
    const hoverEv1 = new Event("pointerover", { bubbles: true }) as PointerEvent;
    Object.defineProperty(hoverEv1, "pointerType", { value: "mouse" });
    stageMiniCell.dispatchEvent(hoverEv1);
    await vi.advanceTimersByTimeAsync(400);
    expect(document.querySelector("#uiTooltip")?.textContent).toContain(t("en", "help.tileStagePreview"));

    // Hover a tile in ProposalCard .mini-map.proposal-map -> preview tooltip
    const proposalMiniCell = container.querySelector<HTMLElement>('.proposal-map i[data-x="5"][data-y="2"]')!;
    const hoverEv2 = new Event("pointerover", { bubbles: true }) as PointerEvent;
    Object.defineProperty(hoverEv2, "pointerType", { value: "mouse" });
    proposalMiniCell.dispatchEvent(hoverEv2);
    await vi.advanceTimersByTimeAsync(400);
    expect(document.querySelector("#uiTooltip")?.textContent).toContain(t("en", "help.tilePreview"));

    // DraftPreview distinguishes formal vs demo preview titles on landing
    applySession(makeSession({ languageLocked: false, demoMode: false, initialDraftMethod: "description_generation" }));
    landingMode.value = "formal";
    const { container: formalDraftContainer } = render(<DraftPreview />);
    const formalTitle = formalDraftContainer.querySelector("#draftPreviewTitle")?.textContent;
    expect(formalTitle).toContain(t("en", "description_generation"));

    applySession(makeSession({ languageLocked: false, demoMode: true, initialDraftMethod: "algorithm_demo" }));
    landingMode.value = "demo-preview";
    const { container: demoDraftContainer } = render(<DraftPreview />);
    const demoTitle = demoDraftContainer.querySelector("#draftPreviewTitle")?.textContent;
    expect(demoTitle).toContain(t("en", "algorithm_demo"));
    expect(formalTitle).not.toBe(demoTitle);

    vi.useRealTimers();
  });

  it("gates Composer on choice_pending challenge, ProposalCard on active disagreement, and MapPanel/TilePalette during binary flow", async () => {
    vi.useFakeTimers();

    // 1. Challenge choice_pending disables Composer free-text input and ProposalCard accept/reject
    const challengeSession = makeSession({
      turns: [
        {
          turnId: "t_ch",
          versionId: "v1",
          sequence: 1,
          role: "assistant",
          content: "Compare both directions.",
          language: "en",
          guidance: {
            challengeCard: {
              status: "active",
              subject: "ai_revision_challenge",
              phase: "choice_pending",
              challengeId: "ch_gate_1",
              nextQuestion: "Use original plan?",
            },
          },
        },
      ],
      proposals: [
        {
          proposalId: "prop_gate",
          baseVersionId: "v1",
          status: "pending",
          summary: "Add wall",
          proposedRows: SAMPLE_ROWS.slice(),
          diff: [{ x: 4, y: 2, before: ".", after: "#" }],
        },
      ],
      interactionState: {
        versionId: "v1",
        revision: 2,
        proposalBlocked: true,
        recoveries: [],
      },
    });
    sessionId.value = challengeSession.sessionId;
    selectedVersionId.value = "v1";
    applySession(challengeSession);
    draftRows.value = SAMPLE_ROWS.slice();

    const { container: gateContainer } = render(
      <div>
        <Composer />
        <ProposalCard />
      </div>,
    );
    const textarea = gateContainer.querySelector<HTMLTextAreaElement>("#messageInput")!;
    expect(textarea.disabled).toBe(true);
    expect(textarea.getAttribute("placeholder")).toBe(t("en", "challengeChoicePlaceholder"));

    const proposalBtns = gateContainer.querySelectorAll<HTMLButtonElement>(".proposal-actions button");
    expect(proposalBtns).toHaveLength(2);
    expect(proposalBtns[0].disabled).toBe(true);
    expect(proposalBtns[1].disabled).toBe(true);
    expect(gateContainer.querySelector(".proposal-card")?.textContent).toContain(
      t("en", "proposalDisagreementActive"),
    );

    // 2. Binary discovery active + dirty draft blocks MapPanel/TilePalette/editTile and shows explicit reset hint
    const binarySession = makeSession({
      proposalFlowState: {
        active: true,
        status: "clarifying",
        interactionMode: "binary_choice",
        topicId: "topic_gate",
      },
    });
    applySession(binarySession);
    const dirtyRows = SAMPLE_ROWS.slice();
    dirtyRows[1] = "#.#........#";
    draftRows.value = dirtyRows;

    // editTile must be ignored during active binary flow
    editTile(4, 1);
    expect(draftRows.value[1]).toBe("#.#........#");

    const { container: mapContainer } = render(
      <div>
        <MapPanel />
        <TooltipOverlay />
      </div>,
    );
    expect(mapContainer.querySelector("#mapControlHint")?.textContent).toContain(
      t("en", "hint.binaryDraftReset"),
    );
    const saveBtn = mapContainer.querySelector<HTMLButtonElement>(".map-actions .primary-button")!;
    const discardBtn = mapContainer.querySelector<HTMLButtonElement>(".map-actions .secondary-button")!;
    expect(saveBtn.disabled).toBe(true);
    expect(discardBtn.disabled).toBe(false);

    // TilePalette uses aria-disabled="true" so hover/focus still triggers blocked reason tooltip
    const paletteBtn = mapContainer.querySelector<HTMLButtonElement>(".palette-button")!;
    expect(paletteBtn.disabled).toBe(false);
    expect(paletteBtn.getAttribute("aria-disabled")).toBe("true");
    fireEvent.focus(paletteBtn);
    await Promise.resolve();
    expect(document.querySelector("#uiTooltip")?.textContent).toContain(
      t("en", "hint.binaryDraftReset"),
    );
    fireEvent.blur(paletteBtn);

    vi.useRealTimers();
  });

  it("delegates DraftPreview tooltips with aria-hidden cells and restores StageSidebar card tooltip on mini-map exit", async () => {
    vi.useFakeTimers();
    const s = makeSession({ languageLocked: false, demoMode: true });
    sessionId.value = s.sessionId;
    selectedVersionId.value = "v1";
    applySession(s);
    landingMode.value = "demo-preview";

    const { container } = render(
      <div>
        <DraftPreview />
        <StageSidebar />
        <TooltipOverlay />
      </div>,
    );

    const previewCells = container.querySelectorAll<HTMLElement>(".draft-preview-cell");
    expect(previewCells).toHaveLength(120);
    for (const cell of previewCells) {
      expect(cell.getAttribute("aria-hidden")).toBe("true");
    }

    const playerPreviewCell = container.querySelector<HTMLElement>(
      '.draft-preview-cell[data-x="2"][data-y="2"]',
    )!;
    const cellHover = new Event("pointerover", { bubbles: true }) as PointerEvent;
    Object.defineProperty(cellHover, "pointerType", { value: "mouse" });
    playerPreviewCell.dispatchEvent(cellHover);
    await vi.advanceTimersByTimeAsync(400);
    expect(document.querySelector("#uiTooltip")?.textContent).toContain("P");

    // StageSidebar: hover mini-map -> leave mini-map onto stage-card -> outer stage tooltip is restored
    const stageCard = container.querySelector<HTMLButtonElement>(".stage-card")!;
    const miniMap = stageCard.querySelector<HTMLElement>(".mini-map")!;
    const miniCell = miniMap.querySelector<HTMLElement>('i[data-x="2"][data-y="2"]')!;
    const miniHover = new Event("pointerover", { bubbles: true }) as PointerEvent;
    Object.defineProperty(miniHover, "pointerType", { value: "mouse" });
    miniCell.dispatchEvent(miniHover);
    await vi.advanceTimersByTimeAsync(400);
    expect(document.querySelector("#uiTooltip")?.textContent).toContain(
      t("en", "help.tileStagePreview"),
    );

    fireEvent.pointerLeave(miniMap);
    expect(document.querySelector("#uiTooltip")).toBeNull();

    const cardTop = stageCard.querySelector<HTMLElement>(".stage-card-top")!;
    const backToCard = new Event("pointerover", { bubbles: true }) as PointerEvent;
    Object.defineProperty(backToCard, "pointerType", { value: "mouse" });
    cardTop.dispatchEvent(backToCard);
    await vi.advanceTimersByTimeAsync(400);
    expect(document.querySelector("#uiTooltip")?.textContent).toContain(t("en", "help.stageBody"));

    vi.useRealTimers();
  });

  it("maps newly added backend error codes, auto-refreshes stale actions, and retries missing translations on partial 200 OK", async () => {
    const newCodes = [
      "PENDING_PROPOSAL",
      "TURN_NOT_FOUND",
      "STALE_REVISION_BINDING",
      "UNBOUND_REVISION",
      "STALE_PROPOSAL",
      "QUESTION_FEEDBACK_STALE",
      "INTENT_HYPOTHESIS_STALE",
      "DEADLINE_EXCEEDED",
      "MODEL_OUTPUT_TRUNCATED",
      "MODEL_JSON_INVALID",
      "MODEL_SCHEMA_INVALID",
      "MODEL_VALIDATION_FAILED",
      "UPSTREAM_AUTHENTICATION_FAILED",
      "UPSTREAM_REQUEST_REJECTED",
    ];
    for (const code of newCodes) {
      expect(localizeError("en", { code })).not.toBe(t("en", "errors.GENERIC"));
      expect(localizeError("zh-CN", { code })).not.toBe(t("zh-CN", "errors.GENERIC"));
      expect(formatTechnicalError("en", { code })?.message).not.toBe(t("en", "errors.GENERIC"));
      expect(formatTechnicalError("zh-CN", { code })?.message).not.toBe(
        t("zh-CN", "errors.GENERIC"),
      );
    }

    // Auto-refresh on STALE_PROPOSAL in decideProposal
    const s = makeSession({
      proposals: [
        {
          proposalId: "prop_stale",
          baseVersionId: "v1",
          status: "pending",
          summary: "Move box",
          proposedRows: SAMPLE_ROWS.slice(),
          diff: [],
        },
      ],
    });
    sessionId.value = s.sessionId;
    selectedVersionId.value = "v1";
    applySession(s);

    const refreshedSession = makeSession({
      proposals: [{ ...s.proposals[0], status: "superseded" }],
    });
    vi.spyOn(api, "decideProposal").mockRejectedValueOnce({
      code: "STALE_PROPOSAL",
      message: "Stale",
      retryable: false,
    });
    const getSessionSpy = vi.spyOn(api, "getSession").mockResolvedValue(refreshedSession);
    await workflows.decideProposal(s.proposals[0], "accept");
    expect(getSessionSpy).toHaveBeenCalledWith("sess_1");
    expect(session.value?.proposals[0].status).toBe("superseded");

    // Partial 200 OK from translateTurns only clears turns with targetLanguage and schedules bounded retry for missing ones
    vi.useFakeTimers();
    const transSession = makeSession({
      language: "zh-CN",
      turns: [
        {
          turnId: "t1",
          versionId: "v1",
          sequence: 1,
          role: "assistant",
          content: "First",
          language: "en",
        },
        {
          turnId: "t2",
          versionId: "v1",
          sequence: 2,
          role: "assistant",
          content: "Second",
          language: "en",
        },
      ],
    });
    language.value = "zh-CN";
    applySession(transSession);

    const translateSpy = vi
      .spyOn(api, "translateTurns")
      .mockResolvedValueOnce({
        ...transSession,
        turns: [
          {
            ...transSession.turns[0],
            translations: { "zh-CN": { body: "第一条" } },
          },
          transSession.turns[1],
        ],
      })
      .mockResolvedValue({
        ...transSession,
        turns: [
          {
            ...transSession.turns[0],
            translations: { "zh-CN": { body: "第一条" } },
          },
          {
            ...transSession.turns[1],
            translations: { "zh-CN": { body: "第二条" } },
          },
        ],
      });

    await workflows.ensureVisibleTranslations();
    expect(translateSpy).toHaveBeenCalledTimes(1);
    expect(translationFailures.value.has("t1:zh-CN")).toBe(false);
    expect(translationFailures.value.has("t2:zh-CN")).toBe(true);

    await vi.advanceTimersByTimeAsync(5_000);
    expect(translateSpy).toHaveBeenCalledTimes(2);
    expect(translationFailures.value.has("t2:zh-CN")).toBe(false);

    vi.useRealTimers();
  });

  it("localizes binary discovery, LLM validation, in-progress, and lifecycle errors in both localizeError and formatTechnicalError", () => {
    const nonGenericCodes = [
      // Binary discovery grouped & pattern fallback codes
      "BINARY_PROTECTED_STRATEGY",
      "BINARY_METRIC_GOALS_FORBIDDEN",
      "BINARY_STRATEGY_INVALID",
      "BINARY_PLAN_STRATEGY_INVALID",
      "BINARY_UNUSED_FIELDS",
      "BINARY_ENVELOPE_INVALID",
      "BINARY_ACTION_INVALID",
      "BINARY_TEXT_INVALID",
      "BINARY_PROTECTED_ENTITIES_REQUIRED",
      "BINARY_QUESTION_LIMIT",
      "BINARY_TWO_BRANCHES_REQUIRED",
      "BINARY_BRANCH_INVALID",
      "BINARY_LABEL_INVALID",
      "BINARY_DUPLICATE_BRANCHES",
      "BINARY_CORRIDOR_INVALID",
      "BINARY_CORRIDOR_UNEXPECTED",
      "BINARY_METRIC_UNVERIFIED",
      "BINARY_ALREADY_SELECTED_DIRECTION",
      "BINARY_INITIAL_REQUIREMENTS_REQUIRED",
      "BINARY_INITIAL_REQUIREMENTS_INVALID",
      "BINARY_INITIAL_REQUIREMENTS_LOCKED",
      "BINARY_PREFLIGHT_NOT_FOUND",
      "BINARY_FUTURE_UNKNOWN_CODE",
      // LLM validation & translation codes
      "EMPTY_BODY",
      "GROUNDING_MISMATCH",
      "INTERNAL_TOKEN_LEAK",
      "EVIDENCE_SPAN_MISMATCH",
      "CHANGE_EVIDENCE_MISMATCH",
      "ENGAGEMENT_EVIDENCE_MISMATCH",
      "DIRECTION_SLOTS_MISMATCH",
      "CONFLICT_CARD_REQUIRED",
      "CONFLICT_CARD_FORBIDDEN",
      "REVIEW_MUST_BE_DECLARATIVE",
      "CONFLICT_QUESTION_COUNT",
      "REQUIREMENT_PREFLIGHT_CONFLICT",
      "REQUIREMENT_DIRECTION_CONFLICT",
      "MAP_OPERATIONS_INVALID",
      "LEVEL_PLAN_INVALID",
      "DG_GUIDE_INVALID",
      "DG_DIFFICULTY_RULE_VIOLATION",
      "TRANSLATION_GROUNDING_MISMATCH",
      // In-progress conflict codes
      "MESSAGE_IN_PROGRESS",
      "BINARY_CHOICE_IN_PROGRESS",
      "CLARIFICATION_IN_PROGRESS",
      "PROPOSAL_DECISION_IN_PROGRESS",
      "SAVE_IN_PROGRESS",
      "FUTURE_ACTION_IN_PROGRESS",
      // Stale / lifecycle / HTTP / client codes
      "LLM_UNAVAILABLE",
      "STALE_TOPIC",
      "TOPIC_NOT_FOUND",
      "PROPOSAL_NOT_FOUND",
      "CHALLENGE_NOT_FOUND",
      "CHALLENGE_NOT_READY",
      "INVALID_REVISION_BINDING",
      "SESSION_NOT_FOUND",
      "VERSION_NOT_FOUND",
      "INTENT_HYPOTHESIS_NOT_FOUND",
      "LANGUAGE_NOT_SELECTED",
      "LANGUAGE_LOCKED",
      "STAGE_NOT_INITIALIZED",
      "UNSAVED_DRAFT_ROWS",
      "HISTORICAL_FINALIZE_ROWS_NOT_ALLOWED",
      "SESSION_NOT_FINALIZED",
      "DRAFT_PREVIEW_UNAVAILABLE",
      "DRAFT_GENERATION_CONFLICT",
      "DRAFT_REGENERATION_ACTIVE",
      "STALE_DRAFT_REGENERATION",
      "DRAFT_REGENERATION_NOT_ACTIVE",
      "DRAFT_REGENERATION_NOT_CLAIMED",
      "DRAFT_REGENERATION_NOT_PENDING",
      "RECOVERY_TASK_NOT_FOUND",
      "RECOVERY_ATTEMPTS_EXHAUSTED",
      "INVALID_RECOVERY_EVIDENCE",
      "UNSUPPORTED_RECOVERY_COMPONENT",
      "INVALID_REQUEST",
      "INTERNAL_ERROR",
      "INVALID_IDENTIFIER",
      "EMPTY_MESSAGE",
      "MESSAGE_TOO_LONG",
      "INVALID_CHOICE",
      "INVALID_CHALLENGE_CHOICE",
      "INVALID_INTENTION",
      "INVALID_INTENT_SUPERSEDES",
      "MISSING_ASSISTANT_TURN_ID",
      "MISSING_PROPOSAL_ID",
      "REQUEST_FAILED",
      "INVALID_JSON",
      "NETWORK_ERROR",
    ];

    for (const lang of ["en", "zh-CN"] as const) {
      const genericCopy = t(lang, "errors.GENERIC");
      for (const code of nonGenericCodes) {
        expect(localizeError(lang, { code }), `localizeError(${lang}, ${code})`).not.toBe(
          genericCopy,
        );
        const tech = formatTechnicalError(lang, { code });
        expect(tech?.code).toBe(code);
        expect(tech?.message, `formatTechnicalError(${lang}, ${code})`).not.toBe(genericCopy);
      }

      // Specific BINARY_* exact keys must retain priority over errors.BINARY_STEP_FAILED
      const specificBinaryCodes = [
        "BINARY_BUSY",
        "BINARY_PROMISE_NOT_REALIZED",
        "BINARY_DIRECTIONS_UNAVAILABLE",
        "BINARY_PREFLIGHT_BUDGET",
        "BINARY_PLANNING_BUDGET",
        "BINARY_VALIDATION_FAILED",
        "BINARY_SEMANTIC_REJECTED",
      ] as const;
      for (const code of specificBinaryCodes) {
        const expected = t(lang, `errors.${code}`);
        expect(localizeError(lang, { code })).toBe(expected);
        expect(formatTechnicalError(lang, { code })?.message).toBe(expected);
        expect(expected).not.toBe(t(lang, "errors.BINARY_STEP_FAILED"));
      }
    }
  });

  it("handles BINARY_CHOICE_IN_PROGRESS vs STALE_TOPIC in binary discovery and refreshes on sendMessage conflicts", async () => {
    const activeBinarySession = makeSession({
      assessments: [{ versionId: "v1", assistantTurnId: "t_open" }],
      proposalFlowState: {
        active: true,
        status: "clarifying",
        interactionMode: "binary_choice",
        topicId: "topic_live",
        pendingQuestion: {
          questionId: "q_live",
          topicId: "topic_live",
          baseVersionId: "v1",
          question: "Pick a direction",
          status: "pending",
          choices: [
            { choiceId: "c_a", letter: "A", label: "Option A" },
            { choiceId: "c_b", letter: "B", label: "Option B" },
          ],
        },
      },
    });
    sessionId.value = activeBinarySession.sessionId;
    selectedVersionId.value = "v1";
    applySession(activeBinarySession);
    draftRows.value = SAMPLE_ROWS.slice();

    // 1. BINARY_CHOICE_IN_PROGRESS keeps pendingBinary for retry after refresh
    vi.spyOn(api, "submitBinaryChoice").mockRejectedValueOnce({
      code: "BINARY_CHOICE_IN_PROGRESS",
      message: "In progress",
      retryable: false,
    });
    const getSessionSpy = vi.spyOn(api, "getSession").mockResolvedValue(activeBinarySession);
    await workflows.submitBinaryAction({
      kind: "choice",
      baseVersionId: "v1",
      topicId: "topic_live",
      questionId: "q_live",
      choiceId: "c_a",
      displayLanguage: "en",
      idempotencyKey: "bin-busy-1",
    });
    expect(pendingBinary.value?.idempotencyKey).toBe("bin-busy-1");

    // 2. STALE_TOPIC clears pendingBinary even if a new topic is active
    vi.spyOn(api, "submitBinaryChoice").mockRejectedValueOnce({
      code: "STALE_TOPIC",
      message: "Stale topic",
      retryable: true,
    });
    await workflows.submitBinaryAction({
      kind: "choice",
      baseVersionId: "v1",
      topicId: "topic_old",
      questionId: "q_old",
      choiceId: "c_a",
      displayLanguage: "en",
      idempotencyKey: "bin-stale-1",
    });
    expect(pendingBinary.value).toBeNull();

    // 3. sendMessage auto-refreshes on CLARIFICATION_IN_PROGRESS
    const normalSession = makeSession({
      assessments: [{ versionId: "v1", assistantTurnId: "t_open" }],
    });
    applySession(normalSession);
    composerText.value = "Add a wall near the box";
    vi.spyOn(api, "sendMessage").mockRejectedValueOnce({
      code: "CLARIFICATION_IN_PROGRESS",
      message: "Busy",
      retryable: false,
    });
    getSessionSpy.mockClear();
    await workflows.sendMessage();
    expect(getSessionSpy).toHaveBeenCalledWith("sess_1");
  });
});

describe("opening assessment failures", () => {
  const unavailable = {
    code: "LLM_PROVIDER_UNAVAILABLE",
    message: "Provider unavailable",
    retryable: true,
  };

  function startOnFreshStage(): void {
    chatStatus.value = "idle";
    chatError.value = null;
    applySession(makeSession());
    sessionId.value = "sess_1";
    selectedVersionId.value = "v1";
  }

  afterEach(() => {
    clearAssessmentTimers();
    chatStatus.value = "idle";
    chatError.value = null;
    vi.useRealTimers();
  });

  it("shows a readable retry notice on the first retryable failure and stops after the retry budget", async () => {
    vi.useFakeTimers();
    startOnFreshStage();
    // A stale chat error from an earlier Stage must not hide the new Stage's review failure.
    chatStatus.value = "error";
    chatError.value = { code: "CLARIFICATION_IN_PROGRESS", message: "Busy", retryable: false };
    const assessSpy = vi.spyOn(api, "createAssessment").mockRejectedValue(unavailable);
    render(<Composer />);

    await workflows.ensureAssessment("v1");
    expect(assessSpy).toHaveBeenCalledTimes(1);
    expect(screen.getByText(t("en", "assessmentRetrying"))).toBeTruthy();
    expect(screen.queryByText(t("en", "assessmentPending"))).toBeNull();
    const retryButton = screen.getByRole("button", { name: t("en", "retry") }) as HTMLButtonElement;
    expect(retryButton.disabled).toBe(false);
    expect(isGenerationPending.value).toBe(true);

    // Background retries back off 2 + 4 + 8 + 16 + 32 seconds, then stop.
    await vi.advanceTimersByTimeAsync(62_000);
    expect(assessSpy).toHaveBeenCalledTimes(1 + MAX_ASSESSMENT_AUTO_RETRIES);
    await vi.advanceTimersByTimeAsync(300_000);
    expect(assessSpy).toHaveBeenCalledTimes(1 + MAX_ASSESSMENT_AUTO_RETRIES);
    expect(screen.getByText(t("en", "assessmentUnavailable"))).toBeTruthy();
    expect(screen.getByRole("button", { name: t("en", "retry") })).toBeTruthy();
    // Final submission is no longer blocked once background retries have stopped.
    expect(isGenerationPending.value).toBe(false);
  });

  it("manual retry cancels the scheduled retry, keeps the idempotency key, and clears the notice on success", async () => {
    vi.useFakeTimers();
    startOnFreshStage();
    const reviewed = makeSession({
      assessments: [{ versionId: "v1", assistantTurnId: "t_open" }],
      turns: [
        {
          turnId: "t_open",
          versionId: "v1",
          sequence: 1,
          role: "assistant",
          content: "Here is my take on the map.",
          language: "en",
        },
      ],
    });
    const assessSpy = vi
      .spyOn(api, "createAssessment")
      .mockRejectedValueOnce(unavailable)
      .mockResolvedValueOnce(reviewed);
    render(<Composer />);

    await workflows.ensureAssessment("v1");
    fireEvent.click(screen.getByRole("button", { name: t("en", "retry") }));
    await vi.advanceTimersByTimeAsync(0);

    expect(assessSpy).toHaveBeenCalledTimes(2);
    expect(assessSpy.mock.calls[1][2]).toBe(assessSpy.mock.calls[0][2]);
    expect(assessmentFailures.value.has("v1")).toBe(false);
    expect(screen.queryByText(t("en", "assessmentRetrying"))).toBeNull();
    expect(screen.queryByRole("button", { name: t("en", "retry") })).toBeNull();
    expect(session.value?.assessments).toHaveLength(1);
    expect(isGenerationPending.value).toBe(false);

    // The cancelled background retry never fires.
    await vi.advanceTimersByTimeAsync(10_000);
    expect(assessSpy).toHaveBeenCalledTimes(2);
  });
});

describe("phase-4 plan direction menu", () => {
  function startEditable(overrides: Partial<Session> = {}): void {
    chatStatus.value = "idle";
    chatError.value = null;
    applySession(makeSession(overrides));
    sessionId.value = "sess_1";
    selectedVersionId.value = "v1";
  }

  function planButton(): HTMLButtonElement {
    return document.querySelector(".proposal-mode-toggle") as HTMLButtonElement;
  }

  afterEach(() => {
    chatStatus.value = "idle";
    chatError.value = null;
  });

  it("opens a keyboard-operable menu with four directions and Something else", () => {
    startEditable();
    render(<Composer />);
    const button = planButton();
    expect(button.getAttribute("aria-haspopup")).toBe("menu");
    expect(button.getAttribute("aria-expanded")).toBe("false");

    fireEvent.click(button);
    const menu = screen.getByRole("menu", { name: t("en", "proposalDirectionMenu") });
    const items = screen.getAllByRole("menuitem");
    expect(items.map((item) => item.textContent)).toEqual([
      t("en", "proposalDirection.easier"),
      t("en", "proposalDirection.harder"),
      t("en", "proposalDirection.roomier"),
      t("en", "proposalDirection.cramped"),
      t("en", "proposalDirection.other"),
    ]);
    expect(button.getAttribute("aria-expanded")).toBe("true");
    expect(button.getAttribute("aria-controls")).toBe(menu.id);
    expect(document.activeElement).toBe(items[0]);

    fireEvent.keyDown(items[0], { key: "ArrowDown" });
    expect(document.activeElement).toBe(items[1]);
    fireEvent.keyDown(items[1], { key: "End" });
    expect(document.activeElement).toBe(items[4]);
    fireEvent.keyDown(items[4], { key: "ArrowRight" });
    expect(document.activeElement).toBe(items[0]);
    fireEvent.keyDown(items[0], { key: "ArrowUp" });
    expect(document.activeElement).toBe(items[4]);

    fireEvent.keyDown(items[4], { key: "Escape" });
    expect(screen.queryByRole("menu")).toBeNull();
    expect(document.activeElement).toBe(button);

    // With focus still on the trigger (mouse open), arrows enter the menu and Escape closes it.
    fireEvent.click(button);
    button.focus();
    fireEvent.keyDown(button, { key: "ArrowUp" });
    expect(document.activeElement).toBe(screen.getAllByRole("menuitem")[4]);
    button.focus();
    fireEvent.keyDown(button, { key: "Escape" });
    expect(screen.queryByRole("menu")).toBeNull();

    // A click outside the control closes it without moving focus back.
    fireEvent.click(button);
    expect(screen.getByRole("menu")).toBeTruthy();
    fireEvent.pointerDown(document.body);
    expect(screen.queryByRole("menu")).toBeNull();
  });

  it("sends a preset direction at once without touching the composer draft", async () => {
    startEditable();
    composerText.value = "half-written idea";
    const sendSpy = vi.spyOn(api, "sendMessage").mockResolvedValue(makeSession());
    render(<Composer />);

    fireEvent.click(planButton());
    fireEvent.click(screen.getByRole("menuitem", { name: t("en", "proposalDirection.harder") }));
    await vi.waitFor(() => expect(sendSpy).toHaveBeenCalledTimes(1));

    const payload = sendSpy.mock.calls[0][1];
    expect(payload).toMatchObject({
      content: REQUEST_COPY.en.presetDirections.harder,
      baseVersionId: "v1",
      requestProposal: true,
      presetDirection: "harder",
    });
    expect(payload.idempotencyKey.startsWith("preset-harder_")).toBe(true);
    await vi.waitFor(() => expect(busy.value).toBe(false));
    expect(composerText.value).toBe("half-written idea");
    expect(screen.queryByRole("menu")).toBeNull();
  });

  it("Something else switches on the typed request and the same button switches it off", () => {
    startEditable();
    const sendSpy = vi.spyOn(api, "sendMessage");
    render(<Composer />);

    fireEvent.click(planButton());
    fireEvent.click(screen.getByRole("menuitem", { name: t("en", "proposalDirection.other") }));
    expect(sendSpy).not.toHaveBeenCalled();
    expect(screen.queryByRole("menu")).toBeNull();
    expect(planButton().classList.contains("is-active")).toBe(true);
    expect(document.activeElement).toBe(screen.getByLabelText(t("en", "messageLabel")));

    fireEvent.click(planButton());
    expect(planButton().classList.contains("is-active")).toBe(false);
    expect(screen.queryByRole("menu")).toBeNull();
  });

  it("stays unavailable under the toggle's rules and retries a preset start with its direction", async () => {
    startEditable({
      proposalFlowState: {
        active: true,
        interactionMode: "binary_choice",
        status: "retry_pending",
        retryable: true,
        retryAction: {
          kind: "start",
          baseVersionId: "v1",
          topicId: "top_1",
          content: REQUEST_COPY.en.presetDirections.roomier,
          requestProposal: true,
          presetDirection: "roomier",
          idempotencyKey: "preset-roomier_abc",
        },
      },
    } as Partial<Session>);
    render(<Composer />);
    // An active proposal topic hides the control (binary mode) and keeps it disabled.
    expect(planButton().disabled).toBe(true);

    const sendSpy = vi.spyOn(api, "sendMessage").mockResolvedValue(makeSession());
    await workflows.retryBinaryProposal();
    expect(sendSpy).toHaveBeenCalledTimes(1);
    expect(sendSpy.mock.calls[0][1]).toMatchObject({
      idempotencyKey: "preset-roomier_abc",
      requestProposal: true,
      presetDirection: "roomier",
    });
  });
});

describe("chat auto-retry after retryable failures", () => {
  const rateLimited = {
    code: "UPSTREAM_RATE_LIMIT",
    message: "Rate limited",
    retryable: true,
  };

  function startEditable(): void {
    vi.useFakeTimers();
    chatStatus.value = "idle";
    chatError.value = null;
    applySession(makeSession());
    sessionId.value = "sess_1";
    selectedVersionId.value = "v1";
  }

  afterEach(() => {
    chatStatus.value = "idle";
    chatError.value = null;
    composerText.value = "";
    vi.useRealTimers();
  });

  it("resends with the same idempotency key after a read-only check and delivers the reply", async () => {
    startEditable();
    const getSessionSpy = vi.spyOn(api, "getSession").mockResolvedValue(makeSession());
    let deliver: (value: Session) => void = () => undefined;
    const sendSpy = vi
      .spyOn(api, "sendMessage")
      .mockRejectedValueOnce(rateLimited)
      .mockImplementationOnce(() => new Promise<Session>((resolve) => { deliver = resolve; }));
    render(<Composer />);
    composerText.value = "I like the center";

    const sending = workflows.sendMessage();
    await vi.advanceTimersByTimeAsync(0);
    expect(sendSpy).toHaveBeenCalledTimes(1);
    expect(screen.getByText(t("en", "chatAutoRetrying", { elapsed: "0:00" }))).toBeTruthy();
    expect(screen.getByRole("button", { name: t("en", "chatAutoRetryCancel") })).toBeTruthy();

    getSessionSpy.mockClear();
    await vi.advanceTimersByTimeAsync(workflows.CHAT_AUTO_RETRY_DELAYS_MS[0]);
    // While the resend is in flight it cannot be cancelled.
    expect(sendSpy).toHaveBeenCalledTimes(2);
    expect(screen.getByText(t("en", "chatAutoRetrying", { elapsed: "0:03" }))).toBeTruthy();
    expect(screen.queryByRole("button", { name: t("en", "chatAutoRetryCancel") })).toBeNull();
    deliver(makeSession());
    await sending;
    expect(getSessionSpy).toHaveBeenCalledWith("sess_1");
    expect(sendSpy).toHaveBeenCalledTimes(2);
    expect(sendSpy.mock.calls[1][1].idempotencyKey).toBe(sendSpy.mock.calls[0][1].idempotencyKey);
    expect(chatStatus.value).toBe("idle");
    expect(busy.value).toBe(false);
    expect(composerText.value).toBe("");
    expect(screen.queryByRole("button", { name: t("en", "chatAutoRetryCancel") })).toBeNull();
  });

  it("stops resending when the window ends and offers a manual retry", async () => {
    startEditable();
    vi.spyOn(api, "getSession").mockResolvedValue(makeSession());
    const sendSpy = vi.spyOn(api, "sendMessage").mockRejectedValue(rateLimited);
    render(<Composer />);
    composerText.value = "I like the center";

    const sending = workflows.sendMessage();
    await vi.advanceTimersByTimeAsync(workflows.CHAT_AUTO_RETRY_WINDOW_MS + 60_000);
    await sending;

    // Resends start at 3, 9, 21, 41, ... 161 s; the next would start after 180 s.
    expect(sendSpy).toHaveBeenCalledTimes(11);
    const keys = new Set(sendSpy.mock.calls.map((call) => call[1].idempotencyKey));
    expect(keys.size).toBe(1);
    expect(chatStatus.value).toBe("error");
    expect(screen.getByText(t("en", "chatAutoRetryExhausted"))).toBeTruthy();
    expect(screen.getByRole("button", { name: t("en", "retry") })).toBeTruthy();
    expect(screen.queryByRole("button", { name: t("en", "chatAutoRetryCancel") })).toBeNull();
  });

  it("cancel stops the automatic retry and puts the message back into the composer", async () => {
    startEditable();
    vi.spyOn(api, "getSession").mockResolvedValue(makeSession());
    const sendSpy = vi.spyOn(api, "sendMessage").mockRejectedValue(rateLimited);
    render(<Composer />);
    composerText.value = "I like the center";

    const sending = workflows.sendMessage();
    await vi.advanceTimersByTimeAsync(0);
    fireEvent.click(screen.getByRole("button", { name: t("en", "chatAutoRetryCancel") }));
    await sending;
    await vi.advanceTimersByTimeAsync(60_000);

    expect(sendSpy).toHaveBeenCalledTimes(1);
    expect(composerText.value).toBe("I like the center");
    expect(chatStatus.value).toBe("idle");
    expect(busy.value).toBe(false);
    expect(screen.queryByRole("button", { name: t("en", "retry") })).toBeNull();
  });

  it("does not resend plan requests or direction buttons automatically", async () => {
    startEditable();
    vi.spyOn(api, "getSession").mockResolvedValue(makeSession());
    const sendSpy = vi.spyOn(api, "sendMessage").mockRejectedValue(rateLimited);
    render(<Composer />);

    const preset = workflows.sendPresetProposal("harder");
    await vi.advanceTimersByTimeAsync(30_000);
    await preset;
    expect(sendSpy).toHaveBeenCalledTimes(1);
    expect(chatStatus.value).toBe("error");
    expect(screen.queryByText(t("en", "chatAutoRetryExhausted"))).toBeNull();
  });
});

describe("Co-creation hover tooltips and ProgressDrawer", () => {
  it("supports hover tooltips on native disabled buttons and newly covered workspace sections", async () => {
    vi.useFakeTimers();
    const s = makeSession({
      progressContexts: [
        {
          versionId: "v1",
          questionRecords: [
            {
              questionId: "q1",
              question: "Should the route stay narrow?",
              status: "unanswered",
              askedAtStageNumber: 1,
            },
          ],
          designNotes: [
            {
              noteId: "n1",
              kind: "confirmed_intent",
              text: "Keep challenge moderately tight",
              originStageNumber: 1,
              status: "active",
              carried: true,
            },
            {
              noteId: "n2",
              kind: "accepted",
              text: "Widen the middle lane",
              originStageNumber: 2,
              status: "active",
              carried: false,
            },
            {
              noteId: "n3",
              kind: "edit_response",
              text: "I opened it to shorten the route",
              originStageNumber: 1,
              status: "active",
              carried: true,
            },
          ],
        },
      ],
    });
    sessionId.value = s.sessionId;
    selectedVersionId.value = "v1";
    applySession(s);

    const { container } = render(
      <div>
        <Topbar />
        <StageSidebar />
        <ChatPanel />
        <MapPanel />
        <TooltipOverlay />
      </div>,
    );

    // ProgressDrawer shows count badges and omits the old static introduction paragraph
    expect(container.querySelector(".progress-introduction")).toBeNull();
    expect(container.querySelector(".progress-summary-badge.is-questions")?.textContent).toContain("1");
    expect(container.querySelector(".progress-summary-badge.is-ideas")?.textContent).toContain("2");

    // Design notes are grouped by origin Stage; a note from a map this Stage was not built from
    // is shown as not carried over.
    const groups = [...container.querySelectorAll(".note-stage-group")];
    expect(groups.map((g) => g.querySelector(".note-stage-heading")?.textContent?.trim())).toEqual([
      "Stage 1",
      "Stage 2",
    ]);
    const notCarried = container.querySelector(".progress-item-note.not-carried");
    expect(notCarried?.textContent).toContain("Widen the middle lane");
    expect(notCarried?.textContent).toContain("Not carried over");
    expect(container.querySelector(".progress-item-note.note-confirmed_intent .note-kind")?.textContent).toBe(
      "Your confirmed idea",
    );
    expect(container.querySelector(".progress-item-note.note-edit_response .note-kind")?.textContent).toBe(
      "Your reply on a manual edit",
    );

    // Disabled save button triggers tooltip on pointermove hit-test without losing disabled state
    const saveBtn = container.querySelector<HTMLButtonElement>(".map-actions .primary-button")!;
    expect(saveBtn.disabled).toBe(true);
    vi.spyOn(saveBtn, "getBoundingClientRect").mockReturnValue({
      left: 100,
      top: 200,
      right: 240,
      bottom: 240,
      width: 140,
      height: 40,
      x: 100,
      y: 200,
      toJSON: () => ({}),
    });

    const moveInside = new Event("pointermove", { bubbles: true }) as PointerEvent;
    Object.defineProperty(moveInside, "pointerType", { value: "mouse" });
    Object.defineProperty(moveInside, "clientX", { value: 150 });
    Object.defineProperty(moveInside, "clientY", { value: 220 });
    fireEvent(container.querySelector(".map-actions")!, moveInside);
    await vi.advanceTimersByTimeAsync(200);
    expect(document.querySelector("#uiTooltip")?.textContent).toContain(t("en", "hint.noChanges"));

    const moveOutside = new Event("pointermove", { bubbles: true }) as PointerEvent;
    Object.defineProperty(moveOutside, "pointerType", { value: "mouse" });
    Object.defineProperty(moveOutside, "clientX", { value: 10 });
    Object.defineProperty(moveOutside, "clientY", { value: 10 });
    fireEvent(document, moveOutside);
    expect(document.querySelector("#uiTooltip")).toBeNull();

    // Newly covered workspace targets show bilingual tooltips on pointerenter
    const hoverTargets: Array<[Element | null, string]> = [
      [container.querySelector(".pet-toggle-btn"), t("en", "help.petToggle")],
      [container.querySelector(".prototype-status"), t("en", "help.serviceStatus")],
      [container.querySelector(".method-pill"), t("en", "help.methodBadge")],
      [container.querySelector(".progress-panel > summary"), t("en", "help.progressDrawer")],
      [container.querySelector(".version-help > summary"), t("en", "help.versionHelp")],
    ];

    for (const [el, expectedText] of hoverTargets) {
      expect(el).toBeTruthy();
      const enterEv = new Event("pointerenter", { bubbles: false }) as PointerEvent;
      Object.defineProperty(enterEv, "pointerType", { value: "mouse" });
      fireEvent(el!, enterEv);
      await vi.advanceTimersByTimeAsync(200);
      expect(document.querySelector("#uiTooltip")?.textContent).toContain(expectedText);
      const leaveEv = new Event("pointerleave", { bubbles: false }) as PointerEvent;
      fireEvent(el!, leaveEv);
      expect(document.querySelector("#uiTooltip")).toBeNull();
    }

    vi.useRealTimers();
  });
});
