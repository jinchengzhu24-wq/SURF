import { useCallback, useEffect, useRef, useState } from "preact/hooks";
import type { JSX } from "preact";
import { ChapterBar, type PlaybackSpeed } from "./components/ChapterBar";
import { CinemaStage } from "./components/CinemaStage";
import { FlowOverviewModal } from "./components/FlowOverviewModal";
import { TopBar } from "./components/TopBar";
import type { Lang } from "./content/guideCopy";
import { preloadTutorialAssets } from "./game/assetPreloader";
import { sfx } from "./game/retroSfx";
import {
  getAllBeats,
  resolveFrameAt,
  THEATER_CHAPTERS,
  type SfxCue,
} from "./theater/theaterTimeline";

const SPEED_CYCLE: readonly PlaybackSpeed[] = [0.75, 1, 1.25];
const ALL_BEATS = getAllBeats();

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
  const [speed, setSpeed] = useState<PlaybackSpeed>(1);
  const [finishedAll, setFinishedAll] = useState(false);

  const lastCueRef = useRef<string | null>(null);

  useEffect(() => {
    preloadTutorialAssets();
  }, []);

  useEffect(() => {
    document.documentElement.lang = lang === "zh" ? "zh-CN" : "en";
  }, [lang]);

  const chapter = THEATER_CHAPTERS[chapterIdx];
  const { frame, frameIndex, progressPct } = resolveFrameAt(chapter, elapsedMs);

  const currentBeatGlobalIdx = Math.max(
    0,
    ALL_BEATS.findIndex(
      (b) => b.chapterIdx === chapterIdx && b.beatId === frame.beatId,
    ),
  );
  const canPrevBeat = currentBeatGlobalIdx > 0;
  const canNextBeat = currentBeatGlobalIdx < ALL_BEATS.length - 1;

  // Trigger comedic SFX once per keyframe entry while playing
  useEffect(() => {
    if (!playing || !frame.sfxCue) return;
    const cueKey = `${chapter.id}-${frameIndex}`;
    if (lastCueRef.current === cueKey) return;
    lastCueRef.current = cueKey;
    playCue(frame.sfxCue);
  }, [chapter.id, frame.sfxCue, frameIndex, playing]);

  // Playback tick loop honoring selected speed multiplier
  useEffect(() => {
    if (!playing || flowModalOpen) return undefined;
    const TICK_MS = 100;
    const id = window.setInterval(() => {
      setElapsedMs((prev) => {
        const next = prev + TICK_MS * speed;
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
  }, [chapter.durationMs, chapterIdx, flowModalOpen, playing, speed]);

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
    setFinishedAll(false);
    setPlaying(true);
  }, []);

  const handleJumpBeat = useCallback((targetGlobalIdx: number) => {
    const entry = ALL_BEATS[targetGlobalIdx];
    if (!entry) return;
    lastCueRef.current = null;
    setChapterIdx(entry.chapterIdx);
    setElapsedMs(entry.atMs);
    setFinishedAll(false);
  }, []);

  const handlePrevBeat = useCallback(() => {
    if (currentBeatGlobalIdx <= 0) return;
    handleJumpBeat(currentBeatGlobalIdx - 1);
  }, [currentBeatGlobalIdx, handleJumpBeat]);

  const handleNextBeat = useCallback(() => {
    if (currentBeatGlobalIdx >= ALL_BEATS.length - 1) return;
    handleJumpBeat(currentBeatGlobalIdx + 1);
  }, [currentBeatGlobalIdx, handleJumpBeat]);

  const handleCycleSpeed = useCallback(() => {
    setSpeed((prev) => {
      const idx = SPEED_CYCLE.indexOf(prev);
      return SPEED_CYCLE[(idx + 1) % SPEED_CYCLE.length];
    });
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
        handleNextBeat();
      } else if (event.key === "ArrowLeft") {
        event.preventDefault();
        handlePrevBeat();
      } else if (
        event.key === "1" ||
        event.key === "2" ||
        event.key === "3" ||
        event.key === "4" ||
        event.key === "5"
      ) {
        event.preventDefault();
        handleSelectChapter(Number(event.key) - 1);
      }
    };

    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [
    flowModalOpen,
    handleNextBeat,
    handlePrevBeat,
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
            finishedAll={finishedAll}
            paused={!playing || flowModalOpen}
            onReplayAll={handleReplayAll}
          />

          <ChapterBar
            lang={lang}
            activeChapterId={chapter.id}
            activeChapterIdx={chapterIdx}
            progressPct={progressPct}
            playing={playing}
            speed={speed}
            canPrevBeat={canPrevBeat}
            canNextBeat={canNextBeat}
            onTogglePlay={handleTogglePlay}
            onPrevBeat={handlePrevBeat}
            onNextBeat={handleNextBeat}
            onCycleSpeed={handleCycleSpeed}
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
