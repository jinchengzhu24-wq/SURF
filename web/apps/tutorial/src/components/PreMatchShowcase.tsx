import { useState } from "preact/hooks";
import type { JSX } from "preact";
import {
  DG_DIFFICULTIES,
  DG_LAYOUTS,
  DG_SIM_QUESTIONS,
  MENU_BUTTONS,
  UI_COPY,
  type FlowFilter,
  type Lang,
} from "../content/guideCopy";
import { GoalBanner, NextStepBar } from "./GuideBanner";
import { FlowBadge, FoxSprite, FrogSprite, TilesetSprite } from "./PixelSprites";

export interface PreMatchShowcaseProps {
  lang: Lang;
  filter: FlowFilter;
}

const SAMPLE_CODES = ["K7M9P2", "B4X8Q5", "N3R6T9", "H2W5Z8"] as const;

export function PreMatchShowcase({
  lang,
  filter,
}: PreMatchShowcaseProps): JSX.Element {
  const [selectedMenu, setSelectedMenu] = useState<"join" | "howto" | "try">("join");
  const [codeIdx, setCodeIdx] = useState(0);
  const [roomCreated, setRoomCreated] = useState(false);
  const [readyDone, setReadyDone] = useState(false);

  const [dgStep, setDgStep] = useState(0);
  const [dgAnswers, setDgAnswers] = useState<string[]>([]);
  const [diffIdx, setDiffIdx] = useState(1);
  const [layoutIdx, setLayoutIdx] = useState(1);
  const [rerollCount, setRerollCount] = useState(0);
  const [entryLang, setEntryLang] = useState<Lang>(lang);
  const [startedLab, setStartedLab] = useState(false);

  const copy = UI_COPY[lang];
  const preCopy = copy.prematchSection;
  const draftCopy = copy.draftSection;
  const activeMenuInfo =
    MENU_BUTTONS.find((btn) => btn.id === selectedMenu) || MENU_BUTTONS[0];
  const sampleCode = SAMPLE_CODES[codeIdx];
  const currentQ = DG_SIM_QUESTIONS[dgStep];
  const allAnswered = dgAnswers.length === DG_SIM_QUESTIONS.length;

  const chooseDgOption = (tag: string) => {
    const next = [...dgAnswers];
    next[dgStep] = tag;
    setDgAnswers(next);
    if (tag === "fast") setDiffIdx(0);
    else if (tag === "think") setDiffIdx(2);
    if (tag === "compact") setLayoutIdx(0);
    else if (tag === "open") setLayoutIdx(2);
    if (dgStep < DG_SIM_QUESTIONS.length - 1) {
      setDgStep(dgStep + 1);
    }
  };

  const aiSummaryText = allAnswered
    ? lang === "zh"
      ? "收到！你想让玩家先观察整体节奏，箱子之间带一点顺序配合，路径保持明快——推荐从 Medium / Balanced 起步（下面还能手动微调）。"
      : "Got it! You want a quick read with connected pushes and clean paths — starting at Medium / Balanced works great (feel free to tweak below)."
    : lang === "zh"
      ? "选完 4 道小问题后，这里会立刻出现 AI 对关卡手感的总结和推荐参数！"
      : "Finish all 4 quick picks to unlock AI's summary and recommended settings!";

  return (
    <>
      <section id="sec-prematch" class="stone-panel">
        <div class="stone-panel-header">
          <div>
            <p class="panel-eyebrow">03 · MENU, CHECK-IN & ROOM LOBBY</p>
            <h2>{preCopy.title}</h2>
          </div>
          <FlowBadge requirement="required" lang={lang} />
        </div>

        <div class="panel-body">
          <GoalBanner lang={lang} text={preCopy.goal} />
          <p class="section-lead">{preCopy.desc}</p>

          <div class="two-col-grid">
            <div class="sub-card">
              <h3 class="sub-card-title">{preCopy.menuCardTitle}</h3>
              <div class="pixel-unity-frame">
                <div class="pixel-unity-board">
                  <div class="unity-board-header">
                    <span class="unity-board-title">Sokoban AI Demo</span>
                    <div class="unity-board-sprites">
                      <FrogSprite size="sm" label="Frog" />
                      <FoxSprite size="sm" label="Fox" />
                      <TilesetSprite kind="box" label="Box" />
                    </div>
                  </div>
                  <div class="unity-menu-buttons">
                    {MENU_BUTTONS.map((btn) => (
                      <button
                        key={btn.id}
                        type="button"
                        class={`unity-menu-btn unity-menu-btn--${btn.accent}${
                          selectedMenu === btn.id ? " is-inspected" : ""
                        }`}
                        onClick={() => setSelectedMenu(btn.id)}
                      >
                        <span>{btn.label}</span>
                        <span class="unity-btn-tag">{btn.badge[lang]}</span>
                      </button>
                    ))}
                  </div>
                  <p class="unity-board-disclaimer">{preCopy.menuDisclaimer}</p>
                </div>

                <div class="inspect-callout">
                  <div class="inspect-callout-head">
                    <strong>{activeMenuInfo.title[lang]}</strong>
                    <FlowBadge requirement={activeMenuInfo.requirement} lang={lang} />
                  </div>
                  <p>{activeMenuInfo.body[lang]}</p>
                </div>
              </div>
            </div>

            <div class="sub-card">
              <h3 class="sub-card-title">{preCopy.checkinTitle}</h3>
              <div class="checkin-stack">
                {preCopy.checkinSteps.map((st) => (
                  <div key={st.title} class="mini-rule-box">
                    <div class="mini-rule-head">
                      <strong>{st.title}</strong>
                      <FlowBadge requirement={st.req} lang={lang} />
                    </div>
                    <p>{st.body}</p>
                  </div>
                ))}
              </div>

              <div class="lobby-sim-box">
                <div class="lobby-sim-head">
                  <strong>{preCopy.lobbySimTitle}</strong>
                  <FlowBadge requirement="required" lang={lang} />
                </div>
                <div class="lobby-sim-grid">
                  <div class="lobby-panel">
                    <span class="lobby-tag lobby-tag--create">01 CREATE</span>
                    <div class="room-code-display">
                      {roomCreated ? sampleCode : "------"}
                    </div>
                    <button
                      type="button"
                      class="pixel-btn pixel-btn--gold"
                      onClick={() => {
                        setCodeIdx((prev) => (roomCreated ? (prev + 1) % SAMPLE_CODES.length : prev));
                        setRoomCreated(true);
                      }}
                    >
                      {preCopy.createRoomBtn}
                    </button>
                  </div>

                  <div class="lobby-panel">
                    <span class="lobby-tag lobby-tag--join">02 JOIN</span>
                    <div class="room-code-display room-code-display--input">
                      {roomCreated ? sampleCode : "K7M9P2"}
                    </div>
                    <button
                      type="button"
                      class="pixel-btn"
                      onClick={() => setRoomCreated(true)}
                    >
                      {preCopy.joinRoomBtn}
                    </button>
                  </div>
                </div>

                <div class="lobby-ready-row">
                  <span class="lobby-status-text">
                    {roomCreated
                      ? preCopy.joinSuccess.replace("{code}", sampleCode)
                      : preCopy.copiedTag}
                  </span>
                  <button
                    type="button"
                    class={`pixel-btn ${readyDone ? "pixel-btn--play" : "pixel-btn--secondary"}`}
                    onClick={() => setReadyDone((prev) => !prev)}
                  >
                    {readyDone ? preCopy.readyBtnDone : preCopy.readyBtnIdle}
                  </button>
                </div>
              </div>
            </div>
          </div>
          <NextStepBar
            summary={preCopy.nextSummary}
            buttonLabel={preCopy.nextBtn}
            targetHref="#sec-draft"
          />
        </div>
      </section>

      <section id="sec-draft" class="stone-panel">
        <div class="stone-panel-header">
          <div>
            <p class="panel-eyebrow">04 · STYLE PICKS & ENTRY GATE</p>
            <h2>{draftCopy.title}</h2>
          </div>
          <FlowBadge requirement="required" lang={lang} />
        </div>

        <div class="panel-body">
          <GoalBanner lang={lang} text={draftCopy.goal} />
          <p class="section-lead">{draftCopy.desc}</p>

          <div class="two-col-grid">
            <div class="sub-card">
              <div class="sub-card-head-row">
                <h3 class="sub-card-title">{draftCopy.dgTitle}</h3>
                <span class="step-chip">
                  {draftCopy.dgProgress.replace("{n}", String(dgStep + 1))}
                </span>
              </div>

              <div class="dg-sim-card">
                <div class="dg-step-dots">
                  {DG_SIM_QUESTIONS.map((_, idx) => (
                    <button
                      key={idx}
                      type="button"
                      class={`dg-dot${idx === dgStep ? " is-current" : ""}${
                        dgAnswers[idx] ? " is-answered" : ""
                      }`}
                      aria-label={`Question ${idx + 1}`}
                      onClick={() => setDgStep(idx)}
                    >
                      {idx + 1}
                    </button>
                  ))}
                </div>

                <p class="dg-question-prompt">{currentQ.prompt}</p>

                <div class="dg-options-list">
                  {currentQ.options.map((opt) => {
                    const selected = dgAnswers[dgStep] === opt.tag;
                    return (
                      <button
                        key={opt.label}
                        type="button"
                        class={`dg-option-btn${selected ? " is-selected" : ""}`}
                        onClick={() => chooseDgOption(opt.tag)}
                      >
                        <span>{opt.label}</span>
                        {opt.isNoPref && filter !== "required" ? (
                          <FlowBadge requirement="optional" lang={lang} />
                        ) : null}
                      </button>
                    );
                  })}
                </div>

                <div class="dg-ai-box">
                  <strong>{draftCopy.dgAiHeading}</strong>
                  <p>{aiSummaryText}</p>
                </div>

                <div class="dg-params-row">
                  <div class="dg-stepper">
                    <span class="dg-param-label">DIFFICULTY</span>
                    <div class="dg-stepper-controls">
                      <button
                        type="button"
                        class="pixel-btn pixel-btn--secondary"
                        aria-label="Previous difficulty"
                        onClick={() =>
                          setDiffIdx((d) => (d - 1 + DG_DIFFICULTIES.length) % DG_DIFFICULTIES.length)
                        }
                      >
                        &lt;
                      </button>
                      <span class="dg-param-value">{DG_DIFFICULTIES[diffIdx]}</span>
                      <button
                        type="button"
                        class="pixel-btn pixel-btn--secondary"
                        aria-label="Next difficulty"
                        onClick={() => setDiffIdx((d) => (d + 1) % DG_DIFFICULTIES.length)}
                      >
                        &gt;
                      </button>
                    </div>
                  </div>

                  <div class="dg-stepper">
                    <span class="dg-param-label">MAP</span>
                    <div class="dg-stepper-controls">
                      <button
                        type="button"
                        class="pixel-btn pixel-btn--secondary"
                        aria-label="Previous map layout"
                        onClick={() =>
                          setLayoutIdx((l) => (l - 1 + DG_LAYOUTS.length) % DG_LAYOUTS.length)
                        }
                      >
                        &lt;
                      </button>
                      <span class="dg-param-value">{DG_LAYOUTS[layoutIdx]}</span>
                      <button
                        type="button"
                        class="pixel-btn pixel-btn--secondary"
                        aria-label="Next map layout"
                        onClick={() => setLayoutIdx((l) => (l + 1) % DG_LAYOUTS.length)}
                      >
                        &gt;
                      </button>
                    </div>
                  </div>

                  <span class="pixel-btn pixel-btn--play dg-confirm-pill">
                    {draftCopy.dgConfirmBtn}
                  </span>
                </div>
                <p class="dg-confirm-note">{draftCopy.dgConfirmNote}</p>
              </div>
            </div>

            <div class="sub-card">
              <h3 class="sub-card-title">{draftCopy.entryTitle}</h3>
              <ul class="bullet-badge-list">
                {draftCopy.entryBullets
                  .filter((b) => filter === "all" || b.req === filter)
                  .map((b) => (
                    <li key={b.text} class="bullet-badge-item">
                      <FlowBadge requirement={b.req} lang={lang} />
                      <span>{b.text}</span>
                    </li>
                  ))}
              </ul>

              <div class="entry-sim-card">
                <div class="entry-sim-top">
                  <strong>{draftCopy.entryPreviewLabel}</strong>
                  <span class="clock-pill">
                    {startedLab ? "19:59 ●" : "20:00 (Paused)"}
                  </span>
                </div>

                <div class="entry-lang-row">
                  <span>{draftCopy.entryLangLabel}</span>
                  <div class="lang-toggle">
                    <button
                      type="button"
                      class={`lang-btn${entryLang === "zh" ? " lang-btn--active" : ""}`}
                      onClick={() => setEntryLang("zh")}
                    >
                      中文
                    </button>
                    <button
                      type="button"
                      class={`lang-btn${entryLang === "en" ? " lang-btn--active" : ""}`}
                      onClick={() => setEntryLang("en")}
                    >
                      English
                    </button>
                  </div>
                </div>

                <div class="entry-sim-actions">
                  <button
                    type="button"
                    class="pixel-btn pixel-btn--secondary"
                    onClick={() => setRerollCount((n) => n + 1)}
                  >
                    {draftCopy.entryRegenBtn}
                  </button>
                  <button
                    type="button"
                    class="pixel-btn pixel-btn--play"
                    onClick={() => setStartedLab(true)}
                  >
                    {draftCopy.entryStartBtn}
                  </button>
                </div>

                {rerollCount > 0 ? (
                  <p class="entry-sim-feedback">
                    {draftCopy.entryRegenCount.replace("{n}", String(rerollCount))}
                  </p>
                ) : null}
                {startedLab ? (
                  <p class="entry-sim-feedback entry-sim-feedback--started">
                    {draftCopy.entryStartedMsg}
                  </p>
                ) : null}
              </div>
            </div>
          </div>
          <NextStepBar
            summary={draftCopy.nextSummary}
            buttonLabel={draftCopy.nextBtn}
            targetHref="#sec-workbench"
          />
        </div>
      </section>
    </>
  );
}
