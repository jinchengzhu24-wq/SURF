import type { JSX } from "preact";
import type { Lang } from "../content/guideCopy";

export function GoalBanner({
  lang,
  text,
}: {
  lang: Lang;
  text: string;
}): JSX.Element {
  return (
    <div class="goal-banner">
      <span class="goal-banner-tag">
        {lang === "zh" ? "本步目标" : "Goal"}
      </span>
      <p class="goal-banner-text">{text}</p>
    </div>
  );
}

export function NextStepBar({
  summary,
  buttonLabel,
  targetHref,
}: {
  summary: string;
  buttonLabel: string;
  targetHref: string;
}): JSX.Element {
  return (
    <div class="next-step-bar">
      <span class="next-step-summary">{summary}</span>
      <a class="pixel-btn pixel-btn--play" href={targetHref}>
        {buttonLabel}
      </a>
    </div>
  );
}
