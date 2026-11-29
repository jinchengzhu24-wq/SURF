import { useEffect, useState } from "preact/hooks";
import type { JSX } from "preact";
import { UI_COPY, type FlowFilter, type Lang } from "../content/guideCopy";
import { GoalBanner, NextStepBar } from "./GuideBanner";
import { FlowBadge, FrogSprite, KeycapIcon } from "./PixelSprites";

export interface ShowdownAndCheatSheetProps {
  lang: Lang;
  filter: FlowFilter;
}

export function ShowdownAndCheatSheet({
  lang,
  filter,
}: ShowdownAndCheatSheetProps): JSX.Element {
  const [secondsLeft, setSecondsLeft] = useState(30);
  const [running, setRunning] = useState(false);

  const copy = UI_COPY[lang];
  const showCopy = copy.showdownSection;
  const cheatCopy = copy.cheatSection;

  useEffect(() => {
    if (!running) return undefined;
    const id = window.setInterval(() => {
      setSecondsLeft((prev) => {
        if (prev <= 1) {
          setRunning(false);
          return 0;
        }
        return prev - 1;
      });
    }, 300);
    return () => window.clearInterval(id);
  }, [running]);

  const pct = Math.round((secondsLeft / 30) * 100);

  return (
    <>
      <section id="sec-showdown" class="stone-panel">
        <div class="stone-panel-header">
          <div>
            <p class="panel-eyebrow">06 · 30-SECOND SWAP & WRAP-UP</p>
            <h2>{showCopy.title}</h2>
          </div>
          <div class="header-pills-row">
            <span class="header-pill">00:{String(secondsLeft).padStart(2, "0")}</span>
            <FlowBadge requirement="required" lang={lang} />
          </div>
        </div>

        <div class="panel-body">
          <GoalBanner lang={lang} text={showCopy.goal} />
          <p class="section-lead">{showCopy.desc}</p>

          <div class="two-col-grid">
            <div class="sub-card">
              <div class="sub-card-head-row">
                <h3 class="sub-card-title">{showCopy.timerTitle}</h3>
                <FlowBadge requirement="required" lang={lang} />
              </div>

              <div class="showdown-sim-box">
                <div class="showdown-frog-banner">
                  <FrogSprite size="md" label="Frog challenger" />
                  <div class="showdown-dpad-mini">
                    <KeycapIcon name="arrow-up" alt="Up" />
                    <KeycapIcon name="arrow-down" alt="Down" />
                    <KeycapIcon name="arrow-left" alt="Left" />
                    <KeycapIcon name="arrow-right" alt="Right" />
                    <KeycapIcon name="r" alt="R" />
                  </div>
                </div>

                <p class="showdown-controls-line">{showCopy.frogControlsTitle}</p>

                <div class="countdown-bar-track" aria-label="30 second timer preview">
                  <div
                    class={`countdown-bar-fill${secondsLeft <= 8 ? " is-low" : ""}`}
                    style={{ width: `${pct}%` }}
                  />
                </div>

                <div class="countdown-controls">
                  <span class="clock-pill clock-pill--urgent">
                    TIME 00:{String(secondsLeft).padStart(2, "0")}
                  </span>
                  <button
                    type="button"
                    class="pixel-btn pixel-btn--play"
                    onClick={() => {
                      if (secondsLeft === 0) setSecondsLeft(30);
                      setRunning((r) => !r);
                    }}
                  >
                    {running ? showCopy.timerPause : showCopy.timerStart}
                  </button>
                  <button
                    type="button"
                    class="pixel-btn pixel-btn--secondary"
                    onClick={() => {
                      setRunning(false);
                      setSecondsLeft(30);
                    }}
                  >
                    {showCopy.timerReset}
                  </button>
                </div>

                <p class="lab-col-note">{showCopy.timerNote}</p>
              </div>
            </div>

            <div class="sub-card">
              <div class="sub-card-head-row">
                <h3 class="sub-card-title">{showCopy.resultTitle}</h3>
                <FlowBadge requirement="required" lang={lang} />
              </div>

              <div class="results-mockup-grid">
                <div class="result-col-card result-col-card--win">
                  <span class="result-col-tag">{showCopy.resultLeftTag}</span>
                  <strong class="result-stat">{showCopy.resultSolved}</strong>
                  <p class="result-note">{showCopy.resultNoteLeft}</p>
                </div>
                <div class="result-col-card result-col-card--timeout">
                  <span class="result-col-tag">{showCopy.resultRightTag}</span>
                  <strong class="result-stat">{showCopy.resultTimedOut}</strong>
                  <p class="result-note">{showCopy.resultNoteRight}</p>
                </div>
              </div>

              <div class="finish-step-card finish-step-card--required">
                <div class="mini-rule-head">
                  <strong>{showCopy.wrapupTitle}</strong>
                  <FlowBadge requirement="required" lang={lang} />
                </div>
                <p>{showCopy.wrapupBody}</p>
              </div>
            </div>
          </div>
          <NextStepBar
            summary={showCopy.nextSummary}
            buttonLabel={showCopy.nextBtn}
            targetHref="#sec-cheatsheet"
          />
        </div>
      </section>

      <section id="sec-cheatsheet" class="stone-panel">
        <div class="stone-panel-header">
          <div>
            <p class="panel-eyebrow">07 · REQUIRED VS OPTIONAL CHEAT SHEET</p>
            <h2>{cheatCopy.title}</h2>
          </div>
        </div>

        <div class="panel-body">
          <div class="two-col-grid">
            {filter !== "optional" ? (
              <div class="sub-card cheat-card cheat-card--required">
                <div class="sub-card-head-row">
                  <h3 class="sub-card-title">{cheatCopy.requiredTitle}</h3>
                  <FlowBadge requirement="required" lang={lang} />
                </div>
                <ol class="cheat-list">
                  {cheatCopy.requiredList.map((item) => (
                    <li key={item}>{item}</li>
                  ))}
                </ol>
              </div>
            ) : null}

            {filter !== "required" ? (
              <div class="sub-card cheat-card cheat-card--optional">
                <div class="sub-card-head-row">
                  <h3 class="sub-card-title">{cheatCopy.optionalTitle}</h3>
                  <FlowBadge requirement="optional" lang={lang} />
                </div>
                <ul class="cheat-list">
                  {cheatCopy.optionalList.map((item) => (
                    <li key={item}>{item}</li>
                  ))}
                </ul>
              </div>
            ) : null}
          </div>

          <div class="footer-cta-bar">
            <a class="pixel-btn pixel-btn--play" href="/game/">
              ▶ {cheatCopy.ctaGame}
            </a>
            <a class="pixel-btn pixel-btn--gold" href="/cocreation/">
              ★ {cheatCopy.ctaSandbox}
            </a>
          </div>
        </div>
      </section>
    </>
  );
}
