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

describe("@sokoban/tutorial interactive player guide", () => {
  afterEach(() => {
    cleanup();
  });

  it("renders Chinese by default with 10s core loop, toggles to English, and avoids academic jargon", () => {
    const { container } = render(<App initialLang="zh" />);

    expect(screen.getByText(/推箱子共创大冒险/)).toBeTruthy();
    expect(screen.getByText(/10 秒看懂：这一局到底怎么玩/)).toBeTruthy();
    expect(screen.getAllByText(/小狐狸/).length).toBeGreaterThan(0);

    const zhText = container.textContent || "";
    for (const pat of FORBIDDEN_ACADEMIC_PATTERNS) {
      expect(zhText).not.toMatch(pat);
    }

    fireEvent.click(screen.getAllByRole("button", { name: "English" })[0]);
    expect(screen.getByText(/Sokoban Co-Create & Swap/)).toBeTruthy();
    expect(screen.getByText(/Learn the whole game in 10 seconds/)).toBeTruthy();

    const enText = container.textContent || "";
    for (const pat of FORBIDDEN_ACADEMIC_PATTERNS) {
      expect(enText).not.toMatch(pat);
    }
  });

  it("filters roadmap and cheat sheet between required and optional", () => {
    render(<App initialLang="zh" />);

    expect(screen.getByText("必经主线（缺一不可）")).toBeTruthy();
    expect(screen.getByText("可选玩法 & 省心小妙招")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "只看必经流程" }));
    expect(screen.getByText("必经主线（缺一不可）")).toBeTruthy();
    expect(screen.queryByText("可选玩法 & 省心小妙招")).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "只看可选技巧" }));
    expect(screen.queryByText("必经主线（缺一不可）")).toBeNull();
    expect(screen.getByText("可选玩法 & 省心小妙招")).toBeTruthy();
  });

  it("switches Fox and Frog controls and runs the DG 4-question mini-simulator", () => {
    render(<App initialLang="zh" />);

    expect(screen.getByText(/W \/ A \/ S \/ D 移动/)).toBeTruthy();
    fireEvent.click(screen.getByRole("tab", { name: /小青蛙/ }));
    expect(screen.getByText(/方向键 ↑ ↓ ← → 移动/)).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: /Let's go! Start right away\./ }));
    expect(screen.getByText("第 2 / 4 题")).toBeTruthy();
  });

  it("guides through workbench steps 1 -> 2 -> 3 with live checklist, route hints, A/B plans, and brush editing", () => {
    render(<App initialLang="zh" />);

    // Step 1: Stage switch + route highlight (1-based coordinates 3,5 -> 3,10) + Next Step CTA
    fireEvent.click(screen.getByRole("button", { name: /Stage 2/ }));
    const routeBtn = screen.getByRole("button", { name: /打通上路走廊 \(3,5\)→\(3,10\)/ });
    expect(routeBtn.className).toContain("is-active");
    fireEvent.click(routeBtn);
    expect(routeBtn.className).not.toContain("is-active");

    // Advance from Step 1 to Step 2 via guided Next button
    fireEvent.click(screen.getByRole("button", { name: /下一步：去试「请 AI 出方案」/ }));
    fireEvent.click(screen.getByRole("button", { name: /B：拆掉右下角两块石墙/ }));
    fireEvent.click(screen.getByRole("button", { name: "就用这个，存成新版本" }));
    expect(screen.getByText(/已采纳并保存为新 Stage|已采纳并存成新 Stage/)).toBeTruthy();

    // Advance from Step 2 to Step 3 via guided Next button
    fireEvent.click(screen.getByRole("button", { name: /下一步：去手动画笔与定稿/ }));
    expect(screen.getByText(/地图体检通过/)).toBeTruthy();
    const mapGrid = screen.getByRole("group", { name: "Playable tutorial brush editor" });
    const firstTile = mapGrid.querySelector("button.tile");
    expect(firstTile).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "地面" }));
    if (firstTile) fireEvent.click(firstTile);
    expect(screen.getByText(/最外圈必须全是石墙/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "还原示例地图" }));
    expect(screen.getByText(/地图体检通过/)).toBeTruthy();
  });
});
