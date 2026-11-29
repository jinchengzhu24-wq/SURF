import { useEffect, useState } from "preact/hooks";
import type { JSX } from "preact";
import { ControlsAndCast } from "./components/ControlsAndCast";
import {
  CoreLoopStrip,
  HeroHeader,
  QuickNav,
  RoadmapSection,
} from "./components/HeroAndRoadmap";
import { PreMatchShowcase } from "./components/PreMatchShowcase";
import { ShowdownAndCheatSheet } from "./components/ShowdownAndCheatSheet";
import { WorkbenchShowcase } from "./components/WorkbenchShowcase";
import type { FlowFilter, Lang } from "./content/guideCopy";

function getInitialLang(): Lang {
  if (typeof window === "undefined") return "zh";
  const raw = new URLSearchParams(window.location.search).get("lang");
  if (raw && raw.toLowerCase().startsWith("en")) return "en";
  return "zh";
}

export function App({ initialLang }: { initialLang?: Lang }): JSX.Element {
  const [lang, setLang] = useState<Lang>(initialLang ?? getInitialLang());
  const [filter, setFilter] = useState<FlowFilter>("all");

  useEffect(() => {
    document.documentElement.lang = lang === "zh" ? "zh-CN" : "en";
  }, [lang]);

  return (
    <div class="tutorial-app">
      <div class="tutorial-shell">
        <HeroHeader
          lang={lang}
          filter={filter}
          onChangeLang={setLang}
          onChangeFilter={setFilter}
        />

        <QuickNav lang={lang} />
        <CoreLoopStrip lang={lang} />

        <main class="tutorial-main">
          <ControlsAndCast lang={lang} filter={filter} />
          <RoadmapSection lang={lang} filter={filter} />
          <PreMatchShowcase lang={lang} filter={filter} />
          <WorkbenchShowcase lang={lang} filter={filter} />
          <ShowdownAndCheatSheet lang={lang} filter={filter} />
        </main>
      </div>
    </div>
  );
}
