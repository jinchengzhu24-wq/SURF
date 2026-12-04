import { useCallback, useEffect, useRef, useState } from "preact/hooks";
import type { JSX } from "preact";
import { ChapterBar } from "./components/ChapterBar";
import { CinemaStage } from "./components/CinemaStage";
import { FlowOverviewModal } from "./components/FlowOverviewModal";
import { TopBar } from "./components/TopBar";
import type { Lang } from "./content/guideCopy";
import { sfx } from "./game/retroSfx";
import {
  resolveFrameAt,
  THEATER_CHAPTERS,
  type SfxCue,
} from "./theater/theaterTimeline";

function getInitialLang(): Lang {
  if (typeof window === "undefined") return "zh";
  const raw = new URLSearchParams(window.location.search).get("lang");
  if (raw && raw.toLowerCase().startsWith("en")) return "en";
  return "zh";
}

function playCue(cue: SfxCue): void {
  switch (cue) {
    case "step":
      sfx.step();
      break;
    case "push":
      sfx.push();
      break;
    case "bump":
      sfx.bump();
      break;
    case "targetLock":
      sfx.targetLock();
      break;
    case "aiSparkle":
      sfx.aiSparkle();
      break;
    case "swapWhoosh":
      sfx.swapWhoosh();
      break;
    case "win":
      sfx.win();
      break;
    case "zap":
      sfx.zap();
      break;
    case "recordScratch":
      sfx.recordScratch();
      break;
    case "rewind":
      sfx.rewind();
      break;
    case "dealWithIt":
      sfx.dealWithIt();
      break;
    case "nope":
      sfx.nope();
      break;
    case "cry":
      sfx.cry();
      break;
  }
}

export function App({ initialLang }: { initialLang?: Lang }): JSX.Element {
  const [lang, setLang] = useState<Lang>(initialLang ?? getInitialLang());
  const [muted, setMuted] = useState(false);
  const [flowModalOpen, setFlowModalOpen] = useState(false);

  const [chapterIdx, setChapterIdx] = useState(0);
  const [elapsedMs, setElapsedMs] = useState(0);
  const [playing, setPlaying] = useState(true);
  const [finishedAll, setFinishedAll] = useState(false);

  const lastCueRef = useRef<string | null>(null);

  useEffect(() => {
    document.documentElement.lang = lang === "zh" ? "zh-CN" : "en";
  }, [lang]);

  const chapter = THEATER_CHAPTERS[chapterIdx];
  const { frame, frameIndex, progressPct } = resolveFrameAt(chapter, elapsedMs);

  // Trigger comedic SFX once per keyframe entry while playing
  useEffect(() => {
    if (!playing || !frame.sfxCue) return;
    const cueKey = `${chapter.id}-${frameIndex}`;
    if (lastCueRef.current === cueKey) return;
    lastCueRef.current = cueKey;
    playCue(frame.sfxCue);
  }, [chapter.id, frame.sfxCue, frameIndex, playing]);

  // Playback tick loop
  useEffect(() => {
    if (!playing || flowModalOpen) return undefined;
    const TICK_MS = 100;
    const id = window.setInterval(() => {
      setElapsedMs((prev) => {
        const next = prev + TICK_MS;
        if (next >= chapter.durationMs) {
          if (chapterIdx < THEATER_CHAPTERS.length - 1) {
            lastCueRef.current = null;
            setChapterIdx((c) => c + 1);
            return 0;
          }
          setPlaying(false);
          setFinishedAll(true);
          return chapter.durationMs;
        }
        return next;
      });
    }, TICK_MS);
    return () => window.clearInterval(id);
  }, [chapter.durationMs, chapterIdx, flowModalOpen, playing]);

  const handleToggleMute = useCallback(() => {
    setMuted((prev) => {
      const next = !prev;
      sfx.setMuted(next);
      return next;
    });
  }, []);

  const handleSelectChapter = useCallback((idx: number) => {
    lastCueRef.current = null;
    setChapterIdx(idx);
    setElapsedMs(0);
    setFinishedAll(idx === THEATER_CHAPTERS.length - 1);
    setPlaying(true);
  }, []);

  const handleReplayChapter = useCallback(() => {
    lastCueRef.current = null;
    setElapsedMs(0);
    setFinishedAll(false);
    setPlaying(true);
  }, []);

  const handleReplayAll = useCallback(() => {
    lastCueRef.current = null;
    setChapterIdx(0);
    setElapsedMs(0);
    setFinishedAll(false);
    setPlaying(true);
  }, []);

  const handleTogglePlay = useCallback(() => {
    if (
      !playing &&
      chapterIdx === THEATER_CHAPTERS.length - 1 &&
      elapsedMs >= chapter.durationMs
    ) {
      handleReplayAll();
      return;
    }
    setPlaying((p) => !p);
  }, [chapter.durationMs, chapterIdx, elapsedMs, handleReplayAll, playing]);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape" && flowModalOpen) {
        event.preventDefault();
        setFlowModalOpen(false);
        return;
      }
      if (flowModalOpen) return;

      if (event.key === " ") {
        event.preventDefault();
        handleTogglePlay();
      } else if (event.key === "r" || event.key === "R") {
        event.preventDefault();
        handleReplayChapter();
      } else if (event.key === "ArrowRight") {
        event.preventDefault();
        handleSelectChapter(
          Math.min(THEATER_CHAPTERS.length - 1, chapterIdx + 1),
        );
      } else if (event.key === "ArrowLeft") {
        event.preventDefault();
        handleSelectChapter(Math.max(0, chapterIdx - 1));
      }
    };

    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [
    chapterIdx,
    flowModalOpen,
    handleReplayChapter,
    handleSelectChapter,
    handleTogglePlay,
  ]);

  return (
    <div class="tutorial-app">
      <div class="cinema-shell">
        <TopBar
          lang={lang}
          muted={muted}
          onToggleLang={setLang}
          onToggleMute={handleToggleMute}
          onOpenFlowModal={() => setFlowModalOpen(true)}
        />

        <main class="cinema-main">
          <CinemaStage
            lang={lang}
            chapterId={chapter.id}
            frame={frame}
            frameIndex={frameIndex}
            finishedAll={finishedAll || chapter.id === "finale"}
            onReplayAll={handleReplayAll}
          />

          <ChapterBar
            lang={lang}
            activeChapterId={chapter.id}
            activeChapterIdx={chapterIdx}
            progressPct={progressPct}
            playing={playing}
            onTogglePlay={handleTogglePlay}
            onReplayChapter={handleReplayChapter}
            onSelectChapter={handleSelectChapter}
          />
        </main>
      </div>

      <FlowOverviewModal
        lang={lang}
        open={flowModalOpen}
        onClose={() => setFlowModalOpen(false)}
      />
    </div>
  );
}
