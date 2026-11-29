import { useEffect, useState } from "preact/hooks";
import type { JSX } from "preact";
import { UI_COPY, type Lang } from "../content/guideCopy";
import { SectionNextLink } from "./GuidePrimitives";
import { FrogSprite, KeycapIcon } from "./PixelSprites";

export interface ShowdownAndCheatSheetProps {
  lang: Lang;
}

export function ShowdownAndCheatSheet({
  lang,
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
            <p class="panel-eyebrow">04 · 30-SECOND SWAP &amp; WRAP-UP</p>
            <h2>{showCopy.title}</h2>
          </div>
          <span class="header-pill">00:{String(secondsLeft).padStart(2, "0")}</span>
        </div>

        <div class="panel-body">
          <p class="section-subtitle">{showCopy.subtitle}</p>

          <div class="two-col-grid">
            <div class="clean-card showdown-card">
              <h3 class="sub-card-title">{showCopy.timerTitle}</h3>

              <div class="showdown-frog-strip">
                <FrogSprite size="md" label="Frog challenger" />
                <div class="key-cluster">
                  <div class="dpad-grid" aria-label="Arrow keys">
                    <span />
                    <KeycapIcon name="arrow-up" alt="Up" />
                    <span />
                    <KeycapIcon name="arrow-left" alt="Left" />
                    <KeycapIcon name="arrow-down" alt="Down" />
                    <KeycapIcon name="arrow-right" alt="Right" />
                  </div>
                  <div class="restart-key-box">
                    <KeycapIcon name="r" alt="R" />
                    <span>Restart</span>
                  </div>
                </div>
              </div>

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

            <div class="clean-card showdown-card">
              <h3 class="sub-card-title">{showCopy.resultTitle}</h3>

              <div class="results-mockup-grid">
                <div class="result-col-item result-col-item--win">
                  <div class="result-col-head">
                    <span class="result-col-tag">{showCopy.resultLeftTag}</span>
                    <span class="result-status-pill result-status-pill--win">
                      {showCopy.resultLeftBadge}
                    </span>
                  </div>
                  <strong class="result-stat">{showCopy.resultSolved}</strong>
                  <p class="result-note">{showCopy.resultNoteLeft}</p>
                </div>
                <div class="result-col-item result-col-item--timeout">
                  <div class="result-col-head">
                    <span class="result-col-tag">{showCopy.resultRightTag}</span>
                    <span class="result-status-pill result-status-pill--timeout">
                      {showCopy.resultRightBadge}
                    </span>
                  </div>
                  <strong class="result-stat">{showCopy.resultTimedOut}</strong>
                  <p class="result-note">{showCopy.resultNoteRight}</p>
                </div>
              </div>

              <p class="wrapup-highlight-line">{showCopy.wrapupText}</p>
            </div>
          </div>

          <SectionNextLink label={showCopy.nextLink} href="#sec-cheatsheet" />
        </div>
      </section>

      <section id="sec-cheatsheet" class="stone-panel">
        <div class="stone-panel-header">
          <div>
            <p class="panel-eyebrow">05 · QUICK CHEAT SHEET</p>
            <h2>{cheatCopy.title}</h2>
          </div>
        </div>

        <div class="panel-body">
          <p class="section-subtitle">{cheatCopy.subtitle}</p>

          <div class="two-col-grid">
            <div class="clean-card cheat-card cheat-card--required">
              <h3 class="sub-card-title">{cheatCopy.requiredTitle}</h3>
              <ol class="cheat-list">
                {cheatCopy.requiredList.map((item) => (
                  <li key={item}>{item}</li>
                ))}
              </ol>
            </div>

            <div class="clean-card cheat-card cheat-card--optional">
              <h3 class="sub-card-title">{cheatCopy.optionalTitle}</h3>
              <ul class="cheat-list">
                {cheatCopy.optionalList.map((item) => (
                  <li key={item}>{item}</li>
                ))}
              </ul>
            </div>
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
