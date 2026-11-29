import { useState } from "preact/hooks";
import type { JSX } from "preact";
import {
  DG_DIFFICULTIES,
  DG_LAYOUTS,
  DG_SIM_QUESTIONS,
  MENU_BUTTONS,
  UI_COPY,
  type Lang,
} from "../content/guideCopy";
import { OptionalTip, SectionNextLink } from "./GuidePrimitives";

export interface PreMatchShowcaseProps {
  lang: Lang;
}

const SAMPLE_CODES = ["K7M9P2", "B4X8Q5", "N3R6T9", "H2W5Z8"] as const;

export function PreMatchShowcase({ lang }: PreMatchShowcaseProps): JSX.Element {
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

  const copy = UI_COPY[lang].startSection;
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

  return (
    <section id="sec-start" class="stone-panel">
      <div class="stone-panel-header">
        <div>
          <p class="panel-eyebrow">02 · JOIN ROOM &amp; STARTING MAP</p>
          <h2>{copy.title}</h2>
        </div>
      </div>

      <div class="panel-body">
        <p class="section-subtitle">{copy.subtitle}</p>

        <div class="start-flow-grid">
          {/* Step 01: Main Menu */}
          <article class="clean-card flow-step-card">
            <div class="flow-step-head">
              <span class="step-chip">{copy.step1.num}</span>
              <h3>{copy.step1.title}</h3>
            </div>
            <p class="flow-step-desc">{copy.step1.body}</p>

            <div class="menu-strip-buttons">
              {MENU_BUTTONS.map((btn) => (
                <button
                  key={btn.id}
                  type="button"
                  class={`unity-menu-chip unity-menu-chip--${btn.accent}${
                    selectedMenu === btn.id ? " is-selected" : ""
                  }`}
                  aria-pressed={selectedMenu === btn.id}
                  onClick={() => setSelectedMenu(btn.id)}
                >
                  {btn.label}
                </button>
              ))}
            </div>

            <p class="menu-inspect-note">
              <strong>{activeMenuInfo.label}：</strong>
              {activeMenuInfo.note[lang]}
            </p>
            <p class="flow-step-footnote">{copy.step1.disclaimer}</p>
            <OptionalTip text={copy.step1.optionalTip} />
          </article>

          {/* Step 02: Check-in + Room Code + Ready */}
          <article class="clean-card flow-step-card">
            <div class="flow-step-head">
              <span class="step-chip">{copy.step2.num}</span>
              <h3>{copy.step2.title}</h3>
            </div>
            <p class="flow-step-desc">{copy.step2.body}</p>

            <div class="lobby-inline-bar">
              <span class="room-code-display">
                {roomCreated ? sampleCode : "K7M9P2"}
              </span>
              <button
                type="button"
                class="pixel-btn pixel-btn--gold"
                onClick={() => {
                  setCodeIdx((prev) =>
                    roomCreated ? (prev + 1) % SAMPLE_CODES.length : prev,
                  );
                  setRoomCreated(true);
                }}
              >
                {copy.step2.createBtn}
              </button>
              <button
                type="button"
                class={`pixel-btn ${readyDone ? "pixel-btn--play" : "pixel-btn--secondary"}`}
                onClick={() => setReadyDone((prev) => !prev)}
              >
                {readyDone ? copy.step2.readyDone : copy.step2.readyIdle}
              </button>
            </div>

            <p class="lobby-status-line">
              {roomCreated
                ? copy.step2.statusJoined.replace("{code}", sampleCode)
                : copy.step2.statusIdle}
            </p>
          </article>

          {/* Step 03: 4 Style Questions */}
          <article class="clean-card flow-step-card">
            <div class="flow-step-head">
              <span class="step-chip">{copy.step3.num}</span>
              <h3>{copy.step3.title}</h3>
              <span class="dg-progress-pill">
                {copy.step3.progress.replace("{n}", String(dgStep + 1))}
              </span>
            </div>
            <p class="flow-step-desc">{copy.step3.body}</p>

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
                    {opt.label}
                  </button>
                );
              })}
            </div>

            <p class="dg-ai-line">
              {allAnswered ? copy.step3.aiReady : copy.step3.aiPending}
            </p>

            <div class="dg-params-row">
              <div class="dg-stepper">
                <span class="dg-param-label">DIFFICULTY</span>
                <div class="dg-stepper-controls">
                  <button
                    type="button"
                    class="pixel-btn pixel-btn--secondary"
                    aria-label="Previous difficulty"
                    onClick={() =>
                      setDiffIdx(
                        (d) => (d - 1 + DG_DIFFICULTIES.length) % DG_DIFFICULTIES.length,
                      )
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
                {copy.step3.confirmBtn}
              </span>
            </div>

            <OptionalTip text={copy.step3.optionalTip} />
          </article>

          {/* Step 04: Pre-Lab Language & Untimed Preview */}
          <article class="clean-card flow-step-card">
            <div class="flow-step-head">
              <span class="step-chip">{copy.step4.num}</span>
              <h3>{copy.step4.title}</h3>
              <span class="clock-pill">
                {startedLab ? copy.step4.timerStarted : copy.step4.timerIdle}
              </span>
            </div>
            <p class="flow-step-desc">{copy.step4.body}</p>

            <div class="entry-lang-row">
              <span>{copy.step4.langLabel}</span>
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
                {copy.step4.regenBtn}
              </button>
              <button
                type="button"
                class="pixel-btn pixel-btn--play"
                onClick={() => setStartedLab(true)}
              >
                {copy.step4.startBtn}
              </button>
            </div>

            {rerollCount > 0 ? (
              <p class="entry-sim-feedback">
                {copy.step4.regenFeedback.replace("{n}", String(rerollCount))}
              </p>
            ) : null}
            {startedLab ? (
              <p class="entry-sim-feedback entry-sim-feedback--started">
                {copy.step4.startedFeedback}
              </p>
            ) : null}

            <OptionalTip text={copy.step4.optionalTip} />
          </article>
        </div>

        <SectionNextLink label={copy.nextLink} href="#sec-workbench" />
      </div>
    </section>
  );
}
