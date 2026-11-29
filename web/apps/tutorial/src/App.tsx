import { useEffect, useState } from "preact/hooks";
import type { JSX } from "preact";
import { ControlsAndCast } from "./components/ControlsAndCast";
import { AdventureStepper, HeroHeader } from "./components/HeroAndRoadmap";
import { PreMatchShowcase } from "./components/PreMatchShowcase";
import { ShowdownAndCheatSheet } from "./components/ShowdownAndCheatSheet";
import { WorkbenchShowcase } from "./components/WorkbenchShowcase";
import type { Lang } from "./content/guideCopy";

function getInitialLang(): Lang {
  if (typeof window === "undefined") return "zh";
  const raw = new URLSearchParams(window.location.search).get("lang");
  if (raw && raw.toLowerCase().startsWith("en")) return "en";
  return "zh";
}

export function App({ initialLang }: { initialLang?: Lang }): JSX.Element {
  const [lang, setLang] = useState<Lang>(initialLang ?? getInitialLang());

  useEffect(() => {
    document.documentElement.lang = lang === "zh" ? "zh-CN" : "en";
  }, [lang]);

  return (
    <div class="tutorial-app">
      <div class="tutorial-shell">
        <HeroHeader lang={lang} onChangeLang={setLang} />

        <AdventureStepper lang={lang} />

        <main class="tutorial-main">
          <ControlsAndCast lang={lang} />
          <PreMatchShowcase lang={lang} />
          <WorkbenchShowcase lang={lang} />
          <ShowdownAndCheatSheet lang={lang} />
        </main>
      </div>
    </div>
  );
}
