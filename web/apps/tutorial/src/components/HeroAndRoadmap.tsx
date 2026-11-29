import { useEffect, useRef, useState } from "preact/hooks";
import type { JSX } from "preact";
import { UI_COPY, type Lang } from "../content/guideCopy";
import { FoxSprite, FrogSprite } from "./PixelSprites";

export interface HeroHeaderProps {
  lang: Lang;
  onChangeLang: (lang: Lang) => void;
}

export function HeroHeader({ lang, onChangeLang }: HeroHeaderProps): JSX.Element {
  const copy = UI_COPY[lang];

  return (
    <header class="wood-sign tutorial-hero">
      <span class="wood-bolt" aria-hidden="true" />
      <div class="tutorial-hero-inner">
        <div class="tutorial-hero-cast">
          <FoxSprite size="md" label={copy.castSection.foxName} />
          <div class="tutorial-hero-titles">
            <p class="tutorial-eyebrow">{copy.eyebrow}</p>
            <h1 class="tutorial-title">{copy.title}</h1>
            <p class="tutorial-subtitle">{copy.subtitle}</p>
          </div>
          <FrogSprite size="md" label={copy.castSection.frogName} />
        </div>

        <div class="tutorial-toolbar">
          <div class="lang-toggle" role="group" aria-label="Language">
            <button
              type="button"
              class={`lang-btn${lang === "zh" ? " lang-btn--active" : ""}`}
              aria-pressed={lang === "zh"}
              onClick={() => onChangeLang("zh")}
            >
              {copy.langZh}
            </button>
            <button
              type="button"
              class={`lang-btn${lang === "en" ? " lang-btn--active" : ""}`}
              aria-pressed={lang === "en"}
              onClick={() => onChangeLang("en")}
            >
              {copy.langEn}
            </button>
          </div>

          <a class="pixel-btn pixel-btn--play" href="/game/">
            ▶ {copy.backToGame}
          </a>
        </div>
      </div>
      <span class="wood-bolt" aria-hidden="true" />
    </header>
  );
}

export function AdventureStepper({ lang }: { lang: Lang }): JSX.Element {
  const copy = UI_COPY[lang];
  const [activeId, setActiveId] = useState<string>(copy.stepper[0].id);
  const navRef = useRef<HTMLElement | null>(null);

  useEffect(() => {
    const ids = UI_COPY[lang].stepper.map((item) => item.id);
    let rafId = 0;

    const computeActive = () => {
      rafId = 0;
      const scrollY = window.scrollY || window.pageYOffset || 0;
      if (scrollY < 80) {
        setActiveId(ids[0]);
        return;
      }

      const docHeight = document.documentElement.scrollHeight;
      if (window.innerHeight + scrollY >= docHeight - 24) {
        setActiveId(ids[ids.length - 1]);
        return;
      }

      const stickyHeight = navRef.current
        ? navRef.current.getBoundingClientRect().height
        : 52;
      const threshold = stickyHeight + 36;

      let matched = ids[0];
      for (const id of ids) {
        const el = document.getElementById(id);
        if (!el) continue;
        if (el.getBoundingClientRect().top <= threshold) {
          matched = id;
        }
      }
      setActiveId(matched);
    };

    const scheduleUpdate = () => {
      if (rafId) return;
      rafId = window.requestAnimationFrame(computeActive);
    };

    computeActive();
    window.addEventListener("scroll", scheduleUpdate, { passive: true });
    window.addEventListener("resize", scheduleUpdate, { passive: true });

    return () => {
      if (rafId) window.cancelAnimationFrame(rafId);
      window.removeEventListener("scroll", scheduleUpdate);
      window.removeEventListener("resize", scheduleUpdate);
    };
  }, [lang]);

  return (
    <nav ref={navRef} class="adventure-stepper" aria-label={copy.stepperLabel}>
      {copy.stepper.map((step, idx) => {
        const isActive = activeId === step.id;
        return (
          <div key={step.id} class="stepper-item">
            <a
              href={`#${step.id}`}
              class={`stepper-pill${isActive ? " is-active" : ""}`}
              aria-current={isActive ? "step" : undefined}
              onClick={() => setActiveId(step.id)}
            >
              <span class="stepper-num">{step.num}</span>
              <span>{step.label}</span>
            </a>
            {idx < copy.stepper.length - 1 ? (
              <span class="stepper-arrow" aria-hidden="true">→</span>
            ) : null}
          </div>
        );
      })}
    </nav>
  );
}
