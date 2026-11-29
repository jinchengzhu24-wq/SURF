import { useMemo, useState } from "preact/hooks";
import type { JSX } from "preact";
import { SokobanMap, type TileCoord } from "@sokoban/ui-core";
import {
  DEMO_PROPOSAL_A_ROWS,
  DEMO_PROPOSAL_B_ROWS,
  DEMO_STAGE1_ROWS,
  DEMO_STAGE2_ROWS,
  PROPOSAL_A_DIFF_COORDS,
  PROPOSAL_B_DIFF_COORDS,
  ROUTE_SHORTCUT_COORDS,
  ROUTE_SOUTH_COORDS,
  UI_COPY,
  type FlowFilter,
  type Lang,
} from "../content/guideCopy";
import { GoalBanner, NextStepBar } from "./GuideBanner";
import { FlowBadge } from "./PixelSprites";

export interface WorkbenchShowcaseProps {
  lang: Lang;
  filter: FlowFilter;
}

type WorkbenchTab = "overview" | "proposal" | "editor";

function replaceCharAt(row: string, x: number, tile: string): string {
  return row.slice(0, x) + tile + row.slice(x + 1);
}

function validateMapRules(rows: readonly string[]): {
  ok: boolean;
  outerOpen: boolean;
  players: number;
  boxes: number;
  targets: number;
} {
  let outerOpen = false;
  let players = 0;
  let boxes = 0;
  let targets = 0;

  rows.forEach((row, y) => {
    for (let x = 0; x < 12; x += 1) {
      const ch = row[x] || ".";
      if ((y === 0 || y === 9 || x === 0 || x === 11) && ch !== "#") {
        outerOpen = true;
      }
      if (ch === "p") players += 1;
      else if (ch === "s") boxes += 1;
      else if (ch === "t") targets += 1;
    }
  });

  const ok = !outerOpen && players === 1 && boxes >= 1 && boxes <= 2 && boxes === targets;
  return { ok, outerOpen, players, boxes, targets };
}

export function WorkbenchShowcase({
  lang,
  filter,
}: WorkbenchShowcaseProps): JSX.Element {
  const [tab, setTab] = useState<WorkbenchTab>("overview");

  // Tab 1: Overview & Route Hints
  const [selectedStage, setSelectedStage] = useState<1 | 2>(1);
  const [switchedToStage2, setSwitchedToStage2] = useState(false);
  const [activeRoute, setActiveRoute] = useState<"shortcut" | "south" | null>("shortcut");
  const [toggledRoute, setToggledRoute] = useState(false);
  const [progressOpen, setProgressOpen] = useState(false);

  // Tab 2: Plan Switch & A/B Proposals
  const [planSwitchOn, setPlanSwitchOn] = useState(true);
  const [selectedChoice, setSelectedChoice] = useState<"A" | "B">("A");
  const [pickedPlanOption, setPickedPlanOption] = useState(false);
  const [proposalOutcome, setProposalOutcome] = useState<"pending" | "accepted" | "rejected">(
    "pending",
  );

  // Tab 3: Live Brush Editor
  const [brushTile, setBrushTile] = useState<string>("#");
  const [editorRows, setEditorRows] = useState<string[]>([...DEMO_STAGE2_ROWS]);
  const [editedTile, setEditedTile] = useState(false);

  const copy = UI_COPY[lang].workbenchSection;

  const overviewDiff: readonly TileCoord[] =
    activeRoute === "shortcut"
      ? ROUTE_SHORTCUT_COORDS
      : activeRoute === "south"
        ? ROUTE_SOUTH_COORDS
        : [];

  const proposalRows = selectedChoice === "A" ? DEMO_PROPOSAL_A_ROWS : DEMO_PROPOSAL_B_ROWS;
  const proposalDiff =
    selectedChoice === "A" ? PROPOSAL_A_DIFF_COORDS : PROPOSAL_B_DIFF_COORDS;

  const editorStatus = useMemo(() => validateMapRules(editorRows), [editorRows]);

  const handleEditTile = (coord: TileCoord) => {
    setEditedTile(true);
    setEditorRows((prev) =>
      prev.map((row, y) => (y === coord.y ? replaceCharAt(row, coord.x, brushTile) : row)),
    );
  };

  let ruleBannerText = copy.editor.ruleOk.replace("{n}", String(editorStatus.boxes));
  if (editorStatus.outerOpen) {
    ruleBannerText = copy.editor.ruleWarnOpenWall;
  } else if (editorStatus.players !== 1) {
    ruleBannerText = copy.editor.ruleWarnPlayer.replace("{n}", String(editorStatus.players));
  } else if (
    editorStatus.boxes < 1 ||
    editorStatus.boxes > 2 ||
    editorStatus.boxes !== editorStatus.targets
  ) {
    ruleBannerText = copy.editor.ruleWarnBox
      .replace("{b}", String(editorStatus.boxes))
      .replace("{t}", String(editorStatus.targets));
  }

  return (
    <section id="sec-workbench" class="stone-panel">
      <div class="stone-panel-header">
        <div>
          <p class="panel-eyebrow">05 · EMBEDDED CO-CREATION LAB</p>
          <h2>{copy.title}</h2>
        </div>
        <div class="header-pills-row">
          <span class="header-pill">20:00</span>
          <FlowBadge requirement="required" lang={lang} />
        </div>
      </div>

      <div class="panel-body">
        <GoalBanner lang={lang} text={copy.goal} />
        <p class="section-lead">{copy.desc}</p>

        <div class="workbench-tabs" role="tablist" aria-label="Co-creation demos">
          {copy.tabs.map((item) => (
            <button
              key={item.id}
              type="button"
              role="tab"
              aria-selected={tab === item.id}
              class={`workbench-tab-btn${tab === item.id ? " is-active" : ""}`}
              onClick={() => setTab(item.id)}
            >
              {item.label}
            </button>
          ))}
        </div>

        {tab === "overview" ? (
          <div class="workbench-tab-wrap" role="tabpanel">
            <div class="mission-strip">
              <div class="mission-checklist">
                <strong>{copy.overview.missionTitle}</strong>
                <div class="mission-tasks">
                  <span class={`mission-task${switchedToStage2 ? " is-done" : ""}`}>
                    {switchedToStage2 ? "✓ " : "○ "}
                    {copy.overview.mission1}
                  </span>
                  <span class={`mission-task${toggledRoute ? " is-done" : ""}`}>
                    {toggledRoute ? "✓ " : "○ "}
                    {copy.overview.mission2}
                  </span>
                </div>
              </div>
              <button
                type="button"
                class="pixel-btn pixel-btn--gold"
                onClick={() => setTab("proposal")}
              >
                {copy.overview.nextTabBtn}
              </button>
            </div>

            <div class="workbench-pane workbench-pane--3col">
              <div class="lab-column lab-column--history">
                <div class="lab-col-head">
                  <strong>{copy.overview.historyTitle}</strong>
                  {filter !== "required" ? (
                    <FlowBadge requirement="optional" lang={lang} />
                  ) : null}
                </div>
                <p class="lab-col-note">{copy.overview.historyNote}</p>

                <div class="stage-cards-list">
                  <button
                    type="button"
                    class={`stage-mini-card${selectedStage === 1 ? " is-selected" : ""}`}
                    onClick={() => setSelectedStage(1)}
                  >
                    <div class="stage-mini-top">
                      <strong>Stage 1</strong>
                      <span>24 steps</span>
                    </div>
                    <div class="stage-mini-map-wrap">
                      <SokobanMap rows={DEMO_STAGE1_ROWS} mini label="Stage 1 preview" />
                    </div>
                  </button>

                  <button
                    type="button"
                    class={`stage-mini-card${selectedStage === 2 ? " is-selected" : ""}`}
                    onClick={() => {
                      setSelectedStage(2);
                      setSwitchedToStage2(true);
                    }}
                  >
                    <div class="stage-mini-top">
                      <strong>Stage 2</strong>
                      <span>18 steps</span>
                    </div>
                    <div class="stage-mini-map-wrap">
                      <SokobanMap rows={DEMO_STAGE2_ROWS} mini label="Stage 2 preview" />
                    </div>
                  </button>
                </div>
              </div>

              <div class="lab-column lab-column--chat">
                <div class="lab-col-head">
                  <strong>{copy.overview.chatTitle}</strong>
                  {filter !== "required" ? (
                    <FlowBadge requirement="optional" lang={lang} />
                  ) : null}
                </div>
                <p class="lab-col-note">{copy.overview.chatPromptHint}</p>

                <div class="ai-chat-bubble">
                  <span class="ai-avatar-badge">AI</span>
                  <p>
                    {copy.overview.chatBefore}
                    <button
                      type="button"
                      class={`route-link-btn${activeRoute === "shortcut" ? " is-active" : ""}`}
                      onClick={() => {
                        setToggledRoute(true);
                        setActiveRoute((cur) => (cur === "shortcut" ? null : "shortcut"));
                      }}
                    >
                      {copy.overview.chatLink1}
                    </button>
                    {copy.overview.chatMid}
                    <button
                      type="button"
                      class={`route-link-btn${activeRoute === "south" ? " is-active" : ""}`}
                      onClick={() => {
                        setToggledRoute(true);
                        setActiveRoute((cur) => (cur === "south" ? null : "south"));
                      }}
                    >
                      {copy.overview.chatLink2}
                    </button>
                    {copy.overview.chatAfter}
                  </p>
                </div>

                {activeRoute ? (
                  <p class="route-active-pill">{copy.overview.routeActiveHint}</p>
                ) : null}

                <div class="progress-drawer-sim">
                  <button
                    type="button"
                    class="pixel-btn pixel-btn--secondary"
                    aria-expanded={progressOpen}
                    onClick={() => setProgressOpen((o) => !o)}
                  >
                    {progressOpen ? "▼ " : "▶ "}
                    {copy.overview.progressBtn}
                  </button>
                  {progressOpen ? (
                    <p class="progress-drawer-body">{copy.overview.progressBody}</p>
                  ) : null}
                </div>
              </div>

              <div class="lab-column lab-column--map">
                <div class="lab-col-head">
                  <strong>{copy.overview.mapTitle}</strong>
                  <span class="header-pill">Stage {selectedStage}</span>
                </div>
                <div class="sokoban-map-frame">
                  <SokobanMap
                    rows={selectedStage === 1 ? DEMO_STAGE1_ROWS : DEMO_STAGE2_ROWS}
                    diff={overviewDiff}
                    label="Interactive co-creation map preview"
                  />
                </div>
                <p class="map-legend-footer">{copy.overview.mapLegend}</p>
                <div class="sokoban-notice">
                  {selectedStage === 1 ? "24 steps · 13 pushes" : "18 steps · 9 pushes"}
                </div>
              </div>
            </div>
          </div>
        ) : null}

        {tab === "proposal" ? (
          <div class="workbench-tab-wrap" role="tabpanel">
            <div class="mission-strip">
              <div class="mission-checklist">
                <strong>{copy.proposal.missionTitle}</strong>
                <div class="mission-tasks">
                  <span class={`mission-task${pickedPlanOption ? " is-done" : ""}`}>
                    {pickedPlanOption ? "✓ " : "○ "}
                    {copy.proposal.mission1}
                  </span>
                  <span
                    class={`mission-task${proposalOutcome !== "pending" ? " is-done" : ""}`}
                  >
                    {proposalOutcome !== "pending" ? "✓ " : "○ "}
                    {copy.proposal.mission2}
                  </span>
                </div>
              </div>
              <button
                type="button"
                class="pixel-btn pixel-btn--gold"
                onClick={() => setTab("editor")}
              >
                {copy.proposal.nextTabBtn}
              </button>
            </div>

            <div class="workbench-pane workbench-pane--2col">
              <div class="lab-column">
                <div class="lab-col-head">
                  <strong>{copy.proposal.switchLabel}</strong>
                  <FlowBadge requirement="optional" lang={lang} />
                </div>

                <div class="plan-switch-row">
                  <button
                    type="button"
                    class={`plan-switch-toggle${planSwitchOn ? " is-on" : ""}`}
                    aria-pressed={planSwitchOn}
                    onClick={() => setPlanSwitchOn((v) => !v)}
                  >
                    <span class="switch-knob" />
                    <span>{planSwitchOn ? copy.proposal.switchOn : copy.proposal.switchOff}</span>
                  </button>
                  <p class="lab-col-note">{copy.proposal.switchTip}</p>
                </div>

                <div class="binary-card-sim">
                  <p class="binary-card-prompt">{copy.proposal.binaryPrompt}</p>
                  <div class="binary-btn-stack">
                    <button
                      type="button"
                      class={`binary-sim-btn${selectedChoice === "A" ? " is-selected" : ""}`}
                      onClick={() => {
                        setSelectedChoice("A");
                        setPickedPlanOption(true);
                        setProposalOutcome("pending");
                      }}
                    >
                      {copy.proposal.optionA}
                    </button>
                    <button
                      type="button"
                      class={`binary-sim-btn${selectedChoice === "B" ? " is-selected" : ""}`}
                      onClick={() => {
                        setSelectedChoice("B");
                        setPickedPlanOption(true);
                        setProposalOutcome("pending");
                      }}
                    >
                      {copy.proposal.optionB}
                    </button>
                  </div>
                </div>

                <div class="boundary-callout">
                  <strong>{copy.proposal.boundaryTitle}</strong>
                  <p class="boundary-ok">✓ {copy.proposal.boundaryAi}</p>
                  <p class="boundary-warn">✎ {copy.proposal.boundaryHuman}</p>
                </div>
              </div>

              <div class="lab-column">
                <div class="lab-col-head">
                  <strong>{copy.proposal.previewTitle} ({selectedChoice})</strong>
                  <span class="header-pill">18 steps · 9 pushes</span>
                </div>
                <p class="lab-col-note">{copy.proposal.previewDiffNote}</p>

                <div class="sokoban-map-frame">
                  <SokobanMap
                    rows={
                      proposalOutcome === "rejected" ? DEMO_STAGE2_ROWS : proposalRows
                    }
                    diff={proposalOutcome === "rejected" ? [] : proposalDiff}
                    label="AI proposal preview map"
                  />
                </div>

                <div class="proposal-actions-row">
                  <button
                    type="button"
                    class="pixel-btn pixel-btn--play"
                    onClick={() => setProposalOutcome("accepted")}
                  >
                    {copy.proposal.acceptBtn}
                  </button>
                  <button
                    type="button"
                    class="pixel-btn pixel-btn--secondary"
                    onClick={() => setProposalOutcome("rejected")}
                  >
                    {copy.proposal.rejectBtn}
                  </button>
                </div>

                {proposalOutcome === "accepted" ? (
                  <div class="sokoban-notice">{copy.proposal.acceptedMsg}</div>
                ) : null}
                {proposalOutcome === "rejected" ? (
                  <div class="sokoban-notice sokoban-notice--warning">
                    {copy.proposal.rejectedMsg}
                  </div>
                ) : null}
              </div>
            </div>
          </div>
        ) : null}

        {tab === "editor" ? (
          <div class="workbench-tab-wrap" role="tabpanel">
            <div class="mission-strip">
              <div class="mission-checklist">
                <strong>{copy.editor.missionTitle}</strong>
                <div class="mission-tasks">
                  <span class={`mission-task${editedTile ? " is-done" : ""}`}>
                    {editedTile ? "✓ " : "○ "}
                    {copy.editor.mission1}
                  </span>
                  <span class="mission-task">
                    ★ {copy.editor.mission2}
                  </span>
                </div>
              </div>
            </div>

            <div class="workbench-pane workbench-pane--2col">
              <div class="lab-column">
                <div class="lab-col-head">
                  <strong>{copy.editor.paletteTitle}</strong>
                  <FlowBadge requirement="optional" lang={lang} />
                </div>

                <div class="brush-palette">
                  {copy.editor.brushes.map((b) => (
                    <button
                      key={b.tile}
                      type="button"
                      class={`brush-btn${brushTile === b.tile ? " is-selected" : ""}`}
                      aria-pressed={brushTile === b.tile}
                      onClick={() => setBrushTile(b.tile)}
                    >
                      <span class={`tile brush-swatch tile-${
                        b.tile === "#"
                          ? "wall"
                          : b.tile === "@"
                            ? "water"
                            : b.tile === "p"
                              ? "player"
                              : b.tile === "s"
                                ? "box"
                                : b.tile === "t"
                                  ? "target"
                                  : "floor"
                      }`} />
                      <span>{b.label}</span>
                    </button>
                  ))}
                  <button
                    type="button"
                    class="pixel-btn pixel-btn--secondary"
                    onClick={() => setEditorRows([...DEMO_STAGE2_ROWS])}
                  >
                    {copy.editor.resetBtn}
                  </button>
                </div>

                <div class="sokoban-map-frame">
                  <SokobanMap
                    rows={editorRows}
                    mode="editor"
                    onTileClick={handleEditTile}
                    label="Playable tutorial brush editor"
                  />
                </div>

                <div
                  class={`sokoban-notice${editorStatus.ok ? "" : " sokoban-notice--warning"}`}
                  role="status"
                >
                  {ruleBannerText}
                </div>
              </div>

              <div class="lab-column">
                <div class="lab-col-head">
                  <strong>{copy.editor.actionsTitle}</strong>
                </div>

                <div class="finish-step-card">
                  <div class="mini-rule-head">
                    <strong>{copy.editor.saveStepTitle}</strong>
                    <FlowBadge requirement="optional" lang={lang} />
                  </div>
                  <p>{copy.editor.saveStepDesc}</p>
                </div>

                <div class="finish-step-card">
                  <div class="mini-rule-head">
                    <strong>{copy.editor.playtestTitle}</strong>
                    <FlowBadge requirement="optional" lang={lang} />
                  </div>
                  <p>{copy.editor.playtestDesc}</p>
                </div>

                <div class="finish-step-card finish-step-card--required">
                  <div class="mini-rule-head">
                    <strong>{copy.editor.finalizeTitle}</strong>
                    <FlowBadge requirement="required" lang={lang} />
                  </div>
                  <p>{copy.editor.finalizeDesc}</p>
                </div>
              </div>
            </div>
          </div>
        ) : null}

        <NextStepBar
          summary={copy.nextSummary}
          buttonLabel={copy.nextBtn}
          targetHref="#sec-showdown"
        />
      </div>
    </section>
  );
}
