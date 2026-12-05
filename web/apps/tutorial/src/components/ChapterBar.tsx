import type { JSX } from "preact";
import { UI_COPY, type Lang } from "../content/guideCopy";
import {
  getChapterBeats,
  THEATER_CHAPTERS,
  type ChapterId,
} from "../theater/theaterTimeline";

export type PlaybackSpeed = 0.75 | 1 | 1.25;

export interface ChapterBarProps {
  lang: Lang;
  activeChapterId: ChapterId;
  activeChapterIdx: number;
  progressPct: number;
  playing: boolean;
  speed: PlaybackSpeed;
  canPrevBeat: boolean;
  canNextBeat: boolean;
  onTogglePlay: () => void;
  onPrevBeat: () => void;
  onNextBeat: () => void;
  onCycleSpeed: () => void;
  onReplayChapter: () => void;
  onSelectChapter: (idx: number) => void;
}

export function ChapterBar({
  lang,
  activeChapterId,
  activeChapterIdx,
  progressPct,
  playing,
  speed,
  canPrevBeat,
  canNextBeat,
  onTogglePlay,
  onPrevBeat,
  onNextBeat,
  onCycleSpeed,
  onReplayChapter,
  onSelectChapter,
}: ChapterBarProps): JSX.Element {
  const copy = UI_COPY[lang];

  return (
    <nav class="chapter-bar" aria-label={copy.brandTitle}>
      <div class="chapter-controls-left">
        <button
          type="button"
          class="pixel-btn pixel-btn--gold chapter-play-btn"
          aria-label={playing ? copy.pauseBtn : copy.playBtn}
          onClick={onTogglePlay}
        >
          {playing ? `⏸ ${copy.pauseBtn}` : `▶ ${copy.playBtn}`}
        </button>

        <button
          type="button"
          class="pixel-btn pixel-btn--secondary chapter-step-btn"
          disabled={!canPrevBeat}
          onClick={onPrevBeat}
        >
          ‹ {copy.prevBeatBtn}
        </button>

        <button
          type="button"
          class="pixel-btn pixel-btn--secondary chapter-step-btn"
          disabled={!canNextBeat}
          onClick={onNextBeat}
        >
          {copy.nextBeatBtn} ›
        </button>

        <button
          type="button"
          class="pixel-btn pixel-btn--secondary chapter-speed-btn"
          aria-label={`${copy.speedLabel} ${speed}x`}
          onClick={onCycleSpeed}
        >
          {speed}x
        </button>

        <button
          type="button"
          class="pixel-btn pixel-btn--secondary chapter-replay-btn"
          onClick={onReplayChapter}
        >
          ↺ {copy.replayChapterBtn}
        </button>
      </div>

      <div class="chapter-pills-track">
        {THEATER_CHAPTERS.map((ch, idx) => {
          const isCurrent = ch.id === activeChapterId;
          const isDone = idx < activeChapterIdx;
          const fillPct = isCurrent ? progressPct : isDone ? 100 : 0;
          const beats = getChapterBeats(ch);

          return (
            <button
              key={ch.id}
              type="button"
              class={`chapter-pill${isCurrent ? " is-current" : ""}${
                isDone ? " is-done" : ""
              }`}
              aria-current={isCurrent ? "step" : undefined}
              onClick={() => onSelectChapter(idx)}
            >
              <span class="chapter-pill-label">
                {isDone ? "✓ " : ""}
                {copy.chapters[ch.id]}
              </span>
              <span class="chapter-pill-progress" aria-hidden="true">
                <span
                  class="chapter-pill-fill"
                  style={{ width: `${fillPct}%` }}
                />
                {beats.slice(1).map((beat) => (
                  <span
                    key={beat.id}
                    class="chapter-beat-tick"
                    style={{
                      left: `${Math.round((beat.atMs / ch.durationMs) * 100)}%`,
                    }}
                  />
                ))}
              </span>
            </button>
          );
        })}
      </div>
    </nav>
  );
}
