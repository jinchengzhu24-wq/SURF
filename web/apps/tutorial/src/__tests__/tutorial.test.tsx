import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
} from "@testing-library/preact";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import {
  MAP_AI_UPGRADED,
  MAP_DRAFT_1,
  MAP_DRAFT_2,
  MAP_PARTNER_SHOWDOWN,
  MAP_PLAYER_TWEAKED,
  UI_COPY,
} from "../content/guideCopy";
import {
  parseMap,
  solveMapBfs,
  stepGame,
  validateEditorMap,
} from "../game/sokobanEngine";
import {
  createRowsAutoTileContext,
  resolveTileSprites,
  TILESET_WALL_DEFAULT,
  TILESET_WALL_INTERNAL,
  TILESET_WATER_TOP_WALL,
  TILESET_WATER_TOP_WALL_RIGHT_WALL,
} from "../game/tileAutoTiler";
import {
  CH2_PLAYTEST_MOVES,
  CH3_BLUNDER_MOVES,
  CH3_CLUTCH_PART1_MOVES,
  CH3_CLUTCH_PART2_MOVES,
  getAllBeats,
  resolveFrameAt,
  THEATER_CHAPTERS,
} from "../theater/theaterTimeline";

const FORBIDDEN_ACADEMIC_PATTERNS = [
  /学术/,
  /论文/,
  /被试/,
  /参与者编号/,
  /数据采集/,
  /Likert/i,
  /\bresearch\b/i,
  /\bexperiment\b/i,
  /\bparticipant id\b/i,
];

describe("guide maps, engine choreography, and 5-chapter storyboard", () => {
  it("ensures every guide map is solvable and supports water directly below walls", () => {
    const maps = [
      MAP_DRAFT_1,
      MAP_DRAFT_2,
      MAP_AI_UPGRADED,
      MAP_PLAYER_TWEAKED,
      MAP_PARTNER_SHOWDOWN,
    ];
    for (const rows of maps) {
      expect(validateEditorMap(rows).ok).toBe(true);
      expect(solveMapBfs(rows).solvable).toBe(true);
    }

    const ctx = createRowsAutoTileContext(MAP_PARTNER_SHOWDOWN);
    expect(resolveTileSprites(3, 0, ctx)).toEqual({
      base: TILESET_WALL_DEFAULT,
    });
    expect(resolveTileSprites(3, 1, ctx).upper).toEqual(TILESET_WALL_INTERNAL);

    const waterBelowWallMap = [
      "#########",
      "#@@#....#",
      "#.......#",
      "#.p.s.t.#",
      "#...#...#",
      "#...@...#",
      "#########",
    ];
    expect(validateEditorMap(waterBelowWallMap)).toMatchObject({ ok: true, reason: "ok" });

    const breachedOuterWallMap = [
      "###@#####",
      "#.......#",
      "#.p.s.t.#",
      "#.......#",
      "#########",
    ];
    expect(validateEditorMap(breachedOuterWallMap)).toMatchObject({
      ok: false,
      reason: "outer_open",
    });

    const waterCtx = createRowsAutoTileContext(waterBelowWallMap);
    expect(resolveTileSprites(1, 1, waterCtx)).toEqual({
      base: TILESET_WATER_TOP_WALL,
    });
    expect(resolveTileSprites(2, 1, waterCtx)).toEqual({
      base: TILESET_WATER_TOP_WALL_RIGHT_WALL,
    });
    expect(resolveTileSprites(4, 4, waterCtx)).toEqual({
      base: TILESET_WALL_DEFAULT,
    });
    expect(resolveTileSprites(4, 5, waterCtx)).toEqual({
      base: TILESET_WATER_TOP_WALL,
    });
  });

  it("verifies all staged playtest, blunder, and clutch sequences via the Sokoban engine", () => {
    let ch2State = parseMap(MAP_PLAYER_TWEAKED);
    for (const dir of CH2_PLAYTEST_MOVES) {
      ch2State = stepGame(ch2State, dir).next;
    }
    expect(ch2State.won).toBe(true);

    let blunderState = parseMap(MAP_PARTNER_SHOWDOWN);
    let lastOutcome = "";
    for (const dir of CH3_BLUNDER_MOVES) {
      const res = stepGame(blunderState, dir);
      blunderState = res.next;
      lastOutcome = res.outcome;
    }
    expect(blunderState.stuck).toBe(true);
    expect(lastOutcome).toBe("bumped_wall");

    let clutchState = parseMap(MAP_PARTNER_SHOWDOWN);
    for (const dir of [
      ...CH3_CLUTCH_PART1_MOVES,
      ...CH3_CLUTCH_PART2_MOVES,
    ]) {
      clutchState = stepGame(clutchState, dir).next;
    }
    expect(clutchState.won).toBe(true);
  });

  it("uses 5 complete chapters (15 beats) with restrained VFX and native-sprite memes", () => {
    const totalMs = THEATER_CHAPTERS.reduce((sum, ch) => sum + ch.durationMs, 0);
    expect(THEATER_CHAPTERS.length).toBe(5);
    expect(totalMs).toBeGreaterThanOrEqual(65000);
    expect(totalMs).toBeLessThanOrEqual(85000);
    expect(getAllBeats().length).toBe(15);

    const onboarding = THEATER_CHAPTERS[0];
    expect(resolveFrameAt(onboarding, 3500).frame.overlay).toBe("survey_flow");
    expect(resolveFrameAt(onboarding, 6000).frame.overlay).toBe("lobby_flow");

    const drafting = THEATER_CHAPTERS[1];
    expect(resolveFrameAt(drafting, 1200).frame.stageProp).toBe("dg_quiz");
    expect(resolveFrameAt(drafting, 5800).frame.meme).toBe("fox-cool");

    const cocreate = THEATER_CHAPTERS[2];
    expect(resolveFrameAt(cocreate, 1700).frame.vfx).toBe("scan_beam");
    expect(resolveFrameAt(cocreate, 1700).frame.meme).toBe("fox-shock");
    const playerMoveBeat = resolveFrameAt(cocreate, 6800).frame;
    expect(playerMoveBeat.meme).toBe("fox-smug");
    expect(playerMoveBeat.diffCoords).toEqual([
      { x: 6, y: 3 },
      { x: 6, y: 4 },
    ]);
    const waterBlock = resolveFrameAt(cocreate, 11100).frame;
    expect(waterBlock.tileMarker).toEqual({
      x: 8,
      y: 3,
      kind: "forbidden",
    });
    expect(waterBlock.diffCoords).toEqual([{ x: 8, y: 3 }]);
    expect(waterBlock.meme).toBe("fox-sweat");
    expect(UI_COPY.zh.subtitles.cocreateWaterRule).toContain("外墙");
    expect(UI_COPY.zh.subtitles.cocreateWaterRule).toContain("内部墙体下方现已允许放水");
    expect(UI_COPY.en.subtitles.cocreateWaterRule).toContain("outer border");
    expect(UI_COPY.en.subtitles.cocreateWaterRule).toContain("water below inner walls is allowed");
    expect(resolveFrameAt(cocreate, 17000).frame.vfx).toBe("clear_glint");

    const showdown = THEATER_CHAPTERS[3];
    const freezeBeat = resolveFrameAt(showdown, 6000).frame;
    expect(freezeBeat.vfx).toBe("freeze");
    expect(freezeBeat.camera?.zoom).toBeGreaterThan(1.05);
    expect(freezeBeat.meme).toBe("frog-breakdown");
    expect(resolveFrameAt(showdown, 10220).frame.vfx).toBe("rewind");
    expect(resolveFrameAt(showdown, 10800).frame.vfx).toBe("rewind");
    expect(resolveFrameAt(showdown, 17500).frame.meme).toBe("frog-hype");
  });
});

describe("@sokoban/tutorial official quick guide", () => {
  afterEach(() => {
    vi.useRealTimers();
    cleanup();
  });

  it("renders formal title in Chinese, toggles English cleanly, and supports beat stepping & speed", () => {
    const { container } = render(<App initialLang="zh" />);

    expect(screen.getByText("玩法快速上手指南")).toBeTruthy();
    expect(screen.getByText(/填完开局问卷/)).toBeTruthy();

    // Speed toggle cycles 1x -> 1.25x -> 0.75x
    const speedBtn = screen.getByRole("button", { name: /倍速/ });
    expect(speedBtn.textContent).toBe("1x");
    fireEvent.click(speedBtn);
    expect(speedBtn.textContent).toBe("1.25x");
    fireEvent.click(speedBtn);
    expect(speedBtn.textContent).toBe("0.75x");

    // Step Next Beat -> lobby -> Previous Beat -> survey
    fireEvent.click(screen.getByRole("button", { name: /下一步/ }));
    expect(screen.getByText(/一人建房发 6 位码/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /上一步/ }));
    expect(screen.getByText(/填完开局问卷/)).toBeTruthy();

    for (const pat of FORBIDDEN_ACADEMIC_PATTERNS) {
      expect(container.textContent || "").not.toMatch(pat);
    }

    fireEvent.click(screen.getByRole("button", { name: "EN" }));
    expect(screen.getByText("Co-Creation Quick Guide")).toBeTruthy();
    expect(screen.getByText(/submit the opening survey/)).toBeTruthy();

    for (const pat of FORBIDDEN_ACADEMIC_PATTERNS) {
      expect(container.textContent || "").not.toMatch(pat);
    }
  });

  it("jumps across all 5 chapters, displays in-place decorated sprites, and handles modal/controls", () => {
    vi.useFakeTimers();
    const { container } = render(<App initialLang="zh" />);

    // Jump to Chapter 3 (Co-create), verify clipped scan beam & meme fallback while loading
    fireEvent.click(
      screen.getByRole("button", { name: /③ AI 共创造关/ }),
    );
    act(() => {
      vi.advanceTimersByTime(1700);
    });
    expect(container.querySelector(".board-vfx-clip .vfx-scan-beam")).toBeTruthy();
    const shockMeme = screen.getByTestId("meme-fox-shock");
    expect(shockMeme.querySelector(".meme-sticker-fallback .pixel-sprite--fox")).toBeTruthy();
    const shockImg = shockMeme.querySelector("img") as HTMLImageElement;
    expect(shockImg.classList.contains("is-loading")).toBe(true);
    fireEvent.load(shockImg);
    expect(shockImg.classList.contains("is-loading")).toBe(false);
    expect(shockMeme.querySelector(".meme-sticker-fallback")).toBeNull();

    // Jump to Chapter 4 (Frog showdown), check single-step hop class, then freeze frame
    fireEvent.click(
      screen.getByRole("button", { name: /④ 30s 青蛙拆关/ }),
    );
    expect(screen.getByText(/双方定稿后互换关卡/)).toBeTruthy();

    act(() => {
      vi.advanceTimersByTime(4000);
    });
    expect(container.querySelector(".pixel-sprite--frog.is-hop")).toBeTruthy();

    act(() => {
      vi.advanceTimersByTime(2000);
    });
    const breakdown = screen.getByTestId("meme-frog-breakdown");
    expect(breakdown.querySelector("img")?.getAttribute("src")).toBe(
      "/tutorial/assets/memes/frog-breakdown.png",
    );
    expect(screen.getByText("寄了!")).toBeTruthy();

    // Replay resets chapter cleanly
    fireEvent.click(screen.getByRole("button", { name: /重播本段/ }));
    expect(screen.getByText(/双方定稿后互换关卡/)).toBeTruthy();

    // Jump to Chapter 5 (Results & End) and verify 3-stage progressive reveal
    fireEvent.click(
      screen.getByRole("button", { name: /⑤ 战绩与收尾/ }),
    );
    expect(
      screen
        .getByTestId("meme-fox-cry")
        .querySelector("img")
        ?.getAttribute("src"),
    ).toBe("/tutorial/assets/memes/fox-cry.png");
    expect(screen.queryByTestId("meme-frog-hype")).toBeNull();
    expect(screen.queryByRole("link", { name: /懂了！回到游戏开玩/ })).toBeNull();

    act(() => {
      vi.advanceTimersByTime(1800);
    });
    expect(
      screen
        .getByTestId("meme-frog-hype")
        .querySelector("img")
        ?.getAttribute("src"),
    ).toBe("/tutorial/assets/memes/frog-hype.png");
    expect(screen.queryByRole("link", { name: /懂了！回到游戏开玩/ })).toBeNull();

    act(() => {
      vi.advanceTimersByTime(2400);
    });
    expect(
      screen.getByRole("link", { name: /懂了！回到游戏开玩/ }).getAttribute("href"),
    ).toBe("/game/");
    expect(
      screen.getByRole("link", { name: /去真实工作台练手/ }).getAttribute("href"),
    ).toBe("/cocreation/");

    fireEvent.click(screen.getByRole("button", { name: "暂停" }));
    expect(screen.getByRole("button", { name: "播放" })).toBeTruthy();
    expect(container.querySelector(".cinema-stage-panel.is-paused")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "静音" }));
    expect(screen.getByRole("button", { name: "开启音效" })).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "6 步流程" }));
    expect(
      screen.getByRole("dialog", { name: "正式对局 6 步速览" }),
    ).toBeTruthy();
    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();

    for (const pat of FORBIDDEN_ACADEMIC_PATTERNS) {
      expect(container.textContent || "").not.toMatch(pat);
    }
  });
});
