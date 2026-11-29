import { useState } from "preact/hooks";
import type { JSX } from "preact";
import { UI_COPY, type FlowFilter, type Lang } from "../content/guideCopy";
import { GoalBanner, NextStepBar } from "./GuideBanner";
import {
  FlowBadge,
  FoxSprite,
  FrogSprite,
  KeycapIcon,
  TilesetSprite,
} from "./PixelSprites";

export interface ControlsAndCastProps {
  lang: Lang;
  filter: FlowFilter;
}

export function ControlsAndCast({
  lang,
  filter,
}: ControlsAndCastProps): JSX.Element {
  const [activeHero, setActiveHero] = useState<"fox" | "frog">("fox");
  const copy = UI_COPY[lang].castSection;
  const isFox = activeHero === "fox";

  return (
    <section id="sec-cast" class="stone-panel">
      <div class="stone-panel-header">
        <div>
          <p class="panel-eyebrow">01 · CAST, KEYS & TIMERS</p>
          <h2>{copy.title}</h2>
        </div>
        <div class="header-pills-row">
          <FlowBadge requirement="required" lang={lang} />
        </div>
      </div>

      <div class="panel-body cast-layout">
        <GoalBanner lang={lang} text={copy.goal} />
        <p class="section-lead">{copy.desc}</p>

        <div class="cast-switcher-grid">
          <div class="hero-tabs" role="tablist" aria-label="Character controls">
            <button
              type="button"
              role="tab"
              aria-selected={isFox}
              class={`hero-tab-card${isFox ? " hero-tab-card--active" : ""}`}
              onClick={() => setActiveHero("fox")}
            >
              <FoxSprite size="md" label={copy.foxName} />
              <div>
                <strong>{copy.foxName}</strong>
                <span class="hero-tab-keys">WASD + R</span>
              </div>
              {filter !== "required" ? (
                <FlowBadge requirement="optional" lang={lang} />
              ) : null}
            </button>

            <button
              type="button"
              role="tab"
              aria-selected={!isFox}
              class={`hero-tab-card${!isFox ? " hero-tab-card--active" : ""}`}
              onClick={() => setActiveHero("frog")}
            >
              <FrogSprite size="md" label={copy.frogName} />
              <div>
                <strong>{copy.frogName}</strong>
                <span class="hero-tab-keys">↑ ↓ ← → + R</span>
              </div>
              <FlowBadge requirement="required" lang={lang} />
            </button>
          </div>

          <div class="hero-stage-card" role="tabpanel">
            <div class="hero-stage-sprite">
              {isFox ? (
                <FoxSprite size="lg" label={copy.foxName} />
              ) : (
                <FrogSprite size="lg" label={copy.frogName} />
              )}
              <FlowBadge
                requirement={isFox ? "optional" : "required"}
                lang={lang}
              />
            </div>

            <div class="hero-stage-copy">
              <h3>{isFox ? copy.foxName : copy.frogName}</h3>
              <p class="hero-stage-role">{isFox ? copy.foxRole : copy.frogRole}</p>
              <p class="hero-stage-joke">{isFox ? copy.foxJoke : copy.frogJoke}</p>

              <div class="key-cluster-wrap">
                {isFox ? (
                  <div class="key-cluster">
                    <div class="dpad-grid" aria-label="WASD keys">
                      <span />
                      <KeycapIcon name="w" alt="W" />
                      <span />
                      <KeycapIcon name="a" alt="A" />
                      <KeycapIcon name="s" alt="S" />
                      <KeycapIcon name="d" alt="D" />
                    </div>
                    <div class="restart-key-box">
                      <KeycapIcon name="r" alt="R" />
                      <span>Restart</span>
                    </div>
                  </div>
                ) : (
                  <div class="key-cluster">
                    <div class="dpad-grid" aria-label="Arrow keys">
                      <span />
                      <KeycapIcon name="arrow-up" alt="Up arrow" />
                      <span />
                      <KeycapIcon name="arrow-left" alt="Left arrow" />
                      <KeycapIcon name="arrow-down" alt="Down arrow" />
                      <KeycapIcon name="arrow-right" alt="Right arrow" />
                    </div>
                    <div class="restart-key-box">
                      <KeycapIcon name="r" alt="R" />
                      <span>Restart</span>
                    </div>
                  </div>
                )}
                <p class="key-hint-line">
                  {isFox ? copy.foxKeysHint : copy.frogKeysHint}
                </p>
              </div>
            </div>
          </div>
        </div>

        <div class="tiles-and-timers">
          <div class="sub-card">
            <h3 class="sub-card-title">{copy.tilesTitle}</h3>
            <ul class="tile-legend-list">
              {copy.tiles.map((tile) => (
                <li key={tile.kind} class="tile-legend-item">
                  <TilesetSprite kind={tile.kind} label={tile.name} />
                  <div>
                    <strong>{tile.name}</strong>
                    <p>{tile.rule}</p>
                  </div>
                </li>
              ))}
            </ul>
          </div>

          <div class="sub-card">
            <h3 class="sub-card-title">{copy.timersTitle}</h3>
            <div class="timer-cards-stack">
              <div class="timer-rule-card timer-rule-card--lab">
                <div class="timer-rule-head">
                  <span class="clock-pill">20:00</span>
                  <strong>{copy.timer20Title}</strong>
                </div>
                <span class="timer-trigger-pill">{copy.timer20Badge}</span>
                <p>{copy.timer20Body}</p>
              </div>

              <div class="timer-rule-card timer-rule-card--battle">
                <div class="timer-rule-head">
                  <span class="clock-pill clock-pill--urgent">00:30</span>
                  <strong>{copy.timer30Title}</strong>
                </div>
                <span class="timer-trigger-pill">{copy.timer30Badge}</span>
                <p>{copy.timer30Body}</p>
              </div>
            </div>
          </div>
        </div>
        <NextStepBar
          summary={copy.nextSummary}
          buttonLabel={copy.nextBtn}
          targetHref="#sec-roadmap"
        />
      </div>
    </section>
  );
}
