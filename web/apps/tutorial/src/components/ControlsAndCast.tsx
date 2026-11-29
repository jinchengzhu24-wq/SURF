import type { JSX } from "preact";
import { UI_COPY, type Lang } from "../content/guideCopy";
import { OptionalTip, RequiredTip, SectionNextLink } from "./GuidePrimitives";
import {
  FoxSprite,
  FrogSprite,
  KeycapIcon,
  TilesetSprite,
} from "./PixelSprites";

export interface ControlsAndCastProps {
  lang: Lang;
}

export function ControlsAndCast({ lang }: ControlsAndCastProps): JSX.Element {
  const copy = UI_COPY[lang].castSection;

  return (
    <section id="sec-cast" class="stone-panel">
      <div class="stone-panel-header">
        <div>
          <p class="panel-eyebrow">01 · CAST &amp; CONTROLS</p>
          <h2>{copy.title}</h2>
        </div>
      </div>

      <div class="panel-body">
        <p class="section-subtitle">{copy.subtitle}</p>

        <div class="hero-compare-grid">
          <article class="clean-card hero-card hero-card--fox">
            <div class="hero-card-head">
              <FoxSprite size="md" label={copy.foxName} />
              <div>
                <h3>{copy.foxName}</h3>
                <p class="hero-card-role">{copy.foxRole}</p>
              </div>
            </div>

            <div class="hero-card-keys">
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
              <p class="key-hint-line">{copy.foxKeysHint}</p>
            </div>

            <OptionalTip text={copy.foxOptionalTip} />
          </article>

          <article class="clean-card hero-card hero-card--frog">
            <div class="hero-card-head">
              <FrogSprite size="md" label={copy.frogName} />
              <div>
                <h3>{copy.frogName}</h3>
                <p class="hero-card-role">{copy.frogRole}</p>
              </div>
            </div>

            <div class="hero-card-keys">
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
              <p class="key-hint-line">{copy.frogKeysHint}</p>
            </div>

            <RequiredTip text={copy.frogRequiredTip} />
          </article>
        </div>

        <ul class="tile-strip">
          {copy.tiles.map((tile) => (
            <li key={tile.kind} class="tile-strip-item">
              <TilesetSprite kind={tile.kind} label={tile.name} />
              <div>
                <strong>{tile.name}</strong>
                <span>{tile.rule}</span>
              </div>
            </li>
          ))}
        </ul>

        <div class="timer-strip-row">
          {copy.timers.map((tm) => (
            <div key={tm.id} class={`timer-strip timer-strip--${tm.id}`}>
              <span
                class={`clock-pill${tm.id === "battle" ? " clock-pill--urgent" : ""}`}
              >
                {tm.clock}
              </span>
              <div class="timer-strip-text">
                <strong>{tm.title}</strong>
                <span>{tm.rule}</span>
              </div>
            </div>
          ))}
        </div>

        <SectionNextLink label={copy.nextLink} href="#sec-start" />
      </div>
    </section>
  );
}
