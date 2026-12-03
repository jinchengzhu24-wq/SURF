import { cleanup, fireEvent, render, screen } from "@testing-library/preact";
import { afterEach, describe, expect, it } from "vitest";
import { App } from "../App";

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

describe("@sokoban/tutorial 5-station player guide", () => {
  afterEach(() => {
    cleanup();
  });

  it("renders Chinese by default with 5-step progress stepper, toggles to English, and avoids academic jargon", () => {
    const { container } = render(<App initialLang="zh" />);

    expect(screen.getByText(/推箱子共创大冒险：5 步上手指南/)).toBeTruthy();
    expect(screen.getByRole("navigation", { name: "5 步冒险进度条" })).toBeTruthy();
    expect(screen.getByText("认搭档")).toBeTruthy();
    expect(screen.getByText("速查卡")).toBeTruthy();

    const zhText = container.textContent || "";
    for (const pat of FORBIDDEN_ACADEMIC_PATTERNS) {
      expect(zhText).not.toMatch(pat);
    }

    fireEvent.click(screen.getAllByRole("button", { name: "English" })[0]);
    expect(screen.getByText(/Sokoban Co-Create & Swap: 5-Step Guide/)).toBeTruthy();
    expect(screen.getByText("Cast & Keys")).toBeTruthy();
    expect(screen.getByText(/WASD or Arrow keys ↑ ↓ ← → · R restart · BACK TO LAB \/ Esc exit/)).toBeTruthy();
    expect(screen.getByText(/WASD or Arrow keys ↑ ↓ ← → · R instant restart/)).toBeTruthy();

    const enText = container.textContent || "";
    for (const pat of FORBIDDEN_ACADEMIC_PATTERNS) {
      expect(enText).not.toMatch(pat);
    }
  });

  it("displays Fox and Frog side-by-side simultaneously alongside 5 tiles and timer strips", () => {
    render(<App initialLang="zh" />);

    expect(screen.getByText("小狐狸 · 试玩自己关")).toBeTruthy();
    expect(screen.getByText("小青蛙 · 30秒拆对手关")).toBeTruthy();
    expect(screen.getByText(/可选技巧：试玩自己关卡随时用小狐狸/)).toBeTruthy();
    expect(screen.getByText(/必经规则：进入对手关卡拿到控制权后立刻开启 30 秒倒数/)).toBeTruthy();
    expect(screen.getByText(/WASD 或方向键 ↑ ↓ ← → 移动 · R 重开 · 点 BACK TO LAB \/ 按 Esc 返回/)).toBeTruthy();
    expect(screen.getByText(/WASD 或方向键 ↑ ↓ ← → 移动 · R 极速重开/)).toBeTruthy();
    expect(screen.getByText("箱子 B1/B2")).toBeTruthy();
    expect(screen.getByText("共创工作台")).toBeTruthy();
    expect(screen.getByText("挑战对手关")).toBeTruthy();
  });

  it("runs Station 2 4-step pre-match flow: menu inspect, room ready, 4 style picks, and untimed entry gate", () => {
    render(<App initialLang="zh" />);

    fireEvent.click(screen.getByRole("button", { name: "Try it" }));
    expect(screen.getByText(/单人推箱子热身房/)).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "CREATE ROOM" }));
    expect(screen.getByText(/房间 .* 已会合/)).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: /Let's go! Start right away\./ }));
    expect(screen.getByText("第 2 / 4 题")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "换一张地图" }));
    expect(screen.getByText(/已免费换图 1 次/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "开始共创（20:00）" }));
    expect(screen.getByText(/19:59 已启动/)).toBeTruthy();
  });

  it("guides through workbench steps 1 -> 2 -> 3 with route hints, A/B plans, and brush editing", () => {
    render(<App initialLang="zh" />);

    // Step 1: Stage switch + route highlight + Next Step
    fireEvent.click(screen.getByRole("button", { name: /Stage 2/ }));
    const routeBtn = screen.getByRole("button", { name: /打通上路走廊 \(3,5\)→\(3,10\)/ });
    expect(routeBtn.className).toContain("is-active");
    fireEvent.click(routeBtn);
    expect(routeBtn.className).not.toContain("is-active");

    fireEvent.click(screen.getByRole("button", { name: "下一步 →" }));

    // Step 2: AI A/B plans
    fireEvent.click(screen.getByRole("button", { name: /B：拆右下角两块墙/ }));
    fireEvent.click(screen.getByRole("button", { name: "就用这个，存成新版本" }));
    expect(screen.getByText(/已采纳并存成新 Stage/)).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "下一步 →" }));

    // Step 3: Live Brush Editor
    expect(screen.getByText(/选画笔点左侧地图试试规则体检/)).toBeTruthy();
    expect(screen.getByText("当前画笔：石墙")).toBeTruthy();
    expect(screen.getByText(/地图体检通过/)).toBeTruthy();
    const mapGrid = screen.getByRole("group", { name: "Playable tutorial brush editor" });
    const firstTile = mapGrid.querySelector("button.tile");
    expect(firstTile).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "地面" }));
    expect(screen.getByText("当前画笔：地面")).toBeTruthy();
    if (firstTile) fireEvent.click(firstTile);
    expect(screen.getByText(/最外圈必须全是石墙/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "还原示例地图" }));
    expect(screen.getByText(/地图体检通过/)).toBeTruthy();
  });

  it("renders Station 4 30s countdown and Station 5 cheat sheet with 6 mainline steps", () => {
    render(<App initialLang="zh" />);

    expect(screen.getByText("✓ 已通关")).toBeTruthy();
    expect(screen.getByText("⏱ 超时")).toBeTruthy();
    expect(screen.getByText("必经主线 6 步")).toBeTruthy();
    expect(screen.getByText("可选探索 & 省心技巧")).toBeTruthy();
    expect(screen.getByRole("link", { name: /回到游戏开玩/ }).getAttribute("href")).toBe("/game/");
    expect(screen.getByRole("link", { name: /无倒计时自由练手/ }).getAttribute("href")).toBe(
      "/cocreation/",
    );
  });
});
