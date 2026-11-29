import type { JSX } from "preact";
import {
  ROADMAP_STEPS,
  UI_COPY,
  type FlowFilter,
  type Lang,
} from "../content/guideCopy";
import { GoalBanner, NextStepBar } from "./GuideBanner";
import { FlowBadge, FoxSprite, FrogSprite } from "./PixelSprites";

export interface HeroAndRoadmapProps {
  lang: Lang;
  filter: FlowFilter;
  onChangeLang: (lang: Lang) => void;
  onChangeFilter: (filter: FlowFilter) => void;
}

export function HeroHeader({
  lang,
  filter,
  onChangeLang,
  onChangeFilter,
}: HeroAndRoadmapProps): JSX.Element {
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

          <div class="filter-bar" role="group" aria-label={copy.filterLabel}>
            <span class="filter-label">{copy.filterLabel}</span>
            {(
              [
                { id: "all", label: copy.filterAll },
                { id: "required", label: copy.filterRequired },
                { id: "optional", label: copy.filterOptional },
              ] as const
            ).map((opt) => (
              <button
                key={opt.id}
                type="button"
                class={`filter-pill${filter === opt.id ? " filter-pill--active" : ""}`}
                aria-pressed={filter === opt.id}
                onClick={() => onChangeFilter(opt.id)}
              >
                {opt.label}
              </button>
            ))}
          </div>

          <div class="hero-links">
            <a class="pixel-btn pixel-btn--play" href="/game/">
              ▶ {copy.backToGame}
            </a>
            <a class="pixel-btn pixel-btn--gold" href="/cocreation/">
              ★ {copy.openSandbox}
            </a>
          </div>
        </div>
      </div>
      <span class="wood-bolt" aria-hidden="true" />
    </header>
  );
}

export function QuickNav({ lang }: { lang: Lang }): JSX.Element {
  const copy = UI_COPY[lang];
  return (
    <nav class="quick-nav" aria-label="Tutorial sections">
      {copy.navItems.map((item) => (
        <a key={item.id} class="quick-nav-link" href={`#${item.id}`}>
          {item.label}
        </a>
      ))}
    </nav>
  );
}

export function CoreLoopStrip({ lang }: { lang: Lang }): JSX.Element {
  const loop = UI_COPY[lang].coreLoop;
  return (
    <section class="core-loop-strip" aria-label={loop.heading}>
      <div class="core-loop-head">
        <strong>{loop.heading}</strong>
        <span>{loop.lead}</span>
      </div>
      <div class="core-loop-grid">
        {loop.steps.map((st, idx) => (
          <div key={st.num} class="core-loop-item">
            <div class="core-loop-card">
              <span class="core-loop-num">{st.num}</span>
              <strong>{st.title}</strong>
              <p>{st.desc}</p>
            </div>
            {idx < loop.steps.length - 1 ? (
              <span class="core-loop-arrow" aria-hidden="true">→</span>
            ) : null}
          </div>
        ))}
      </div>
    </section>
  );
}

export function RoadmapSection({
  lang,
  filter,
}: {
  lang: Lang;
  filter: FlowFilter;
}): JSX.Element {
  const copy = UI_COPY[lang];
  const visibleSteps = ROADMAP_STEPS.filter((step) => {
    if (filter === "all") return true;
    if (filter === "required") return step.requirement === "required";
    return Boolean(step.optionalTip) || step.requirement === "optional";
  });

  return (
    <section id="sec-roadmap" class="stone-panel">
      <div class="stone-panel-header">
        <div>
          <p class="panel-eyebrow">02 · ADVENTURE ROADMAP</p>
          <h2>{copy.roadmapSection.title}</h2>
        </div>
        <span class="header-pill">
          {visibleSteps.length} / {ROADMAP_STEPS.length}
        </span>
      </div>

      <div class="panel-body">
        <GoalBanner lang={lang} text={copy.roadmapSection.goal} />
        <p class="section-lead">{copy.roadmapSection.desc}</p>
        <ol class="roadmap-grid">
          {visibleSteps.map((step) => (
            <li key={step.id} class="roadmap-card">
              <a class="roadmap-card-link" href={`#${step.anchor}`}>
                <div class="roadmap-card-top">
                  <span class="step-chip">{step.stepNum}</span>
                  <FlowBadge requirement={step.requirement} lang={lang} />
                </div>
                <h3 class="roadmap-card-title">{step.title[lang]}</h3>
                <p class="roadmap-card-body">{step.blurb[lang]}</p>
                {step.optionalTip && filter !== "required" ? (
                  <p class="roadmap-optional-tip">✦ {step.optionalTip[lang]}</p>
                ) : null}
                <span class="roadmap-jump-hint">{copy.roadmapSection.clickHint}</span>
              </a>
            </li>
          ))}
        </ol>
        <NextStepBar
          summary={copy.roadmapSection.nextSummary}
          buttonLabel={copy.roadmapSection.nextBtn}
          targetHref="#sec-prematch"
        />
      </div>
    </section>
  );
}
