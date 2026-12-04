import type { JSX } from "preact";
import { UI_COPY, type Lang } from "../content/guideCopy";
import { FoxSprite } from "./PixelSprites";

export interface TopBarProps {
  lang: Lang;
  muted: boolean;
  onToggleLang: (lang: Lang) => void;
  onToggleMute: () => void;
  onOpenFlowModal: () => void;
}

export function TopBar({
  lang,
  muted,
  onToggleLang,
  onToggleMute,
  onOpenFlowModal,
}: TopBarProps): JSX.Element {
  const copy = UI_COPY[lang];

  return (
    <header class="arcade-topbar wood-sign">
      <span class="wood-bolt" aria-hidden="true" />
      <div class="arcade-topbar-inner">
        <div class="topbar-brand">
          <FoxSprite size="sm" label="Sokoban Fox" />
          <h1 class="topbar-title">{copy.brandTitle}</h1>
        </div>

        <div class="topbar-actions">
          <button
            type="button"
            class="topbar-tool-btn"
            onClick={onOpenFlowModal}
          >
            {copy.flowBtn}
          </button>

          <button
            type="button"
            class="topbar-icon-btn"
            aria-label={muted ? copy.unmuteLabel : copy.muteLabel}
            aria-pressed={muted}
            title={muted ? copy.unmuteLabel : copy.muteLabel}
            onClick={onToggleMute}
          >
            {muted ? "OFF" : "SFX"}
          </button>

          <div class="lang-toggle" role="group" aria-label="Language">
            <button
              type="button"
              class={`lang-btn${lang === "zh" ? " lang-btn--active" : ""}`}
              aria-pressed={lang === "zh"}
              onClick={() => onToggleLang("zh")}
            >
              中文
            </button>
            <button
              type="button"
              class={`lang-btn${lang === "en" ? " lang-btn--active" : ""}`}
              aria-pressed={lang === "en"}
              onClick={() => onToggleLang("en")}
            >
              EN
            </button>
          </div>

          <a class="pixel-btn pixel-btn--play topbar-game-link" href="/game/">
            ▶ {copy.skipToGame}
          </a>
        </div>
      </div>
      <span class="wood-bolt" aria-hidden="true" />
    </header>
  );
}
