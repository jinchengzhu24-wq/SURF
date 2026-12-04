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
} from "../content/guideCopy";
import { solveMapBfs, validateEditorMap } from "../game/sokobanEngine";
import {
  createRowsAutoTileContext,
  resolveTileSprites,
  TILESET_WALL_DEFAULT,
  TILESET_WALL_INTERNAL,
} from "../game/tileAutoTiler";
import {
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

function findWaterBelowWall(rows: readonly string[]): Array<[number, number]> {
  const bad: Array<[number, number]> = [];
  for (let y = 1; y < rows.length; y += 1) {
    for (let x = 0; x < rows[y].length; x += 1) {
      if (rows[y][x] === "@" && rows[y - 1][x] === "#") {
        bad.push([x, y]);
      }
    }
  }
  return bad;
}

describe("theater maps, autotiling, and storyboard invariants", () => {
  it("ensures every theater map is solvable and has zero water tiles directly below walls", () => {
    const maps = [
      MAP_DRAFT_1,
      MAP_DRAFT_2,
      MAP_AI_UPGRADED,
      MAP_PLAYER_TWEAKED,
      MAP_PARTNER_SHOWDOWN,
    ];
    for (const rows of maps) {
      expect(findWaterBelowWall(rows)).toEqual([]);
      expect(validateEditorMap(rows).ok).toBe(true);
      expect(solveMapBfs(rows).solvable).toBe(true);
    }

    // RuleTile keeps top border uniform even directly above an internal pillar
    const ctx = createRowsAutoTileContext(MAP_PARTNER_SHOWDOWN);
    expect(resolveTileSprites(3, 0, ctx)).toEqual({
      base: TILESET_WALL_DEFAULT,
    });
    expect(resolveTileSprites(3, 1, ctx).upper).toEqual(TILESET_WALL_INTERNAL);
  });

  it("resolves meme faces, VFX modes, and freeze-frame beats deterministically", () => {
    const intro = THEATER_CHAPTERS[0];
    expect(resolveFrameAt(intro, 2500).frame.meme).toBe("cool");

    const cocreate = THEATER_CHAPTERS[1];
    const aiStrike = resolveFrameAt(cocreate, 800).frame;
    expect(aiStrike.vfx).toBe("lightning");
    expect(aiStrike.meme).toBe("shock");
    expect(resolveFrameAt(cocreate, 2700).frame.meme).toBe("smug");
    expect(resolveFrameAt(cocreate, 4300).frame.actionPillKey).toBe(
      "waterNopeBtn",
    );

    const showdown = THEATER_CHAPTERS[2];
    const freezeBeat = resolveFrameAt(showdown, 3600).frame;
    expect(freezeBeat.vfx).toBe("freeze");
    expect(freezeBeat.meme).toBe("sweat");
    expect(resolveFrameAt(showdown, 4800).frame.vfx).toBe("rewind");
    expect(resolveFrameAt(showdown, 8000).frame.meme).toBe("star");
  });
});

describe("@sokoban/tutorial 30s comedy pixel theater", () => {
  afterEach(() => {
    vi.useRealTimers();
    cleanup();
  });

  it("autoplays from Chapter 1 in Chinese, switches to English, and avoids academic jargon", () => {
    const { container } = render(<App initialLang="zh" />);

    expect(screen.getByText("30 秒爆笑新手剧场")).toBeTruthy();
    expect(
      screen.getByText(/点 Join game 填完小档案/),
    ).toBeTruthy();

    for (const pat of FORBIDDEN_ACADEMIC_PATTERNS) {
      expect(container.textContent || "").not.toMatch(pat);
    }

    fireEvent.click(screen.getByRole("button", { name: "EN" }));
    expect(screen.getByText("30s Comedy Theater")).toBeTruthy();
    expect(
      screen.getByText(/Click Join game, finish the quick check-in/),
    ).toBeTruthy();

    for (const pat of FORBIDDEN_ACADEMIC_PATTERNS) {
      expect(container.textContent || "").not.toMatch(pat);
    }
  });

  it("supports jumping to any chapter, replaying a chapter, and playing through to Finale CTAs", () => {
    vi.useFakeTimers();
    const { container } = render(<App initialLang="zh" />);

    // Jump straight to Chapter 3 (Frog showdown)
    fireEvent.click(
      screen.getByRole("button", { name: /③ 青蛙 30s 逆袭/ }),
    );
    expect(
      screen.getByText(/双方定稿后立刻互换关卡/),
    ).toBeTruthy();

    // Advance into freeze-frame gag -> verify sweat meme sticker appears
    act(() => {
      vi.advanceTimersByTime(3600);
    });
    expect(screen.getByTestId("meme-sweat")).toBeTruthy();
    expect(screen.getByText("寄了!")).toBeTruthy();

    // Replay current chapter resets to t=0
    fireEvent.click(screen.getByRole("button", { name: /重播本段/ }));
    expect(
      screen.getByText(/双方定稿后立刻互换关卡/),
    ).toBeTruthy();

    // Jump to Finale chapter -> shows cry + cool meme cards and links
    fireEvent.click(screen.getByRole("button", { name: /④ 战绩收尾/ }));
    expect(screen.getByTestId("meme-cry")).toBeTruthy();
    expect(screen.getByTestId("meme-cool")).toBeTruthy();
    expect(
      screen.getByRole("link", { name: /懂了！回到游戏开玩/ }).getAttribute("href"),
    ).toBe("/game/");
    expect(
      screen.getByRole("link", { name: /去真实工作台练手/ }).getAttribute("href"),
    ).toBe("/cocreation/");

    // Toggle Play/Pause & Mute & 6-Step Flow modal
    fireEvent.click(screen.getByRole("button", { name: "暂停" }));
    expect(screen.getByRole("button", { name: "播放" })).toBeTruthy();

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
