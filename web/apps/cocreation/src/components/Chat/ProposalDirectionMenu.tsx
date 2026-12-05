import type { JSX, RefObject } from "preact";
import { useEffect, useRef } from "preact/hooks";
import { t, type TranslationKey } from "../../i18n";
import { PRESET_DIRECTIONS, type Language, type PresetDirection } from "../../types";

export type ProposalDirectionOption = PresetDirection | "other";

const OPTIONS: readonly ProposalDirectionOption[] = [...PRESET_DIRECTIONS, "other"];

const LABEL_KEYS: Record<ProposalDirectionOption, TranslationKey> = {
  easier: "proposalDirection.easier",
  harder: "proposalDirection.harder",
  roomier: "proposalDirection.roomier",
  cramped: "proposalDirection.cramped",
  other: "proposalDirection.other",
};

interface ProposalDirectionMenuProps {
  id: string;
  lang: Language;
  /** Element holding both the trigger button and the menu (clicks inside do not dismiss). */
  containerRef: RefObject<HTMLElement | null>;
  onSelect: (option: ProposalDirectionOption) => void;
  /** `returnFocus`: Escape moves focus back to the trigger; outside clicks and Tab do not. */
  onDismiss: (returnFocus: boolean) => void;
}

/**
 * Phase-4 plan directions: four direction buttons that request a plan at once, plus
 * "Something else" for a typed description. Items pop in one after another (CSS, at most
 * 250ms in total, none under prefers-reduced-motion) and wrap on narrow screens.
 */
export function ProposalDirectionMenu({
  id,
  lang,
  containerRef,
  onSelect,
  onDismiss,
}: ProposalDirectionMenuProps): JSX.Element {
  const itemRefs = useRef<(HTMLButtonElement | null)[]>([]);

  useEffect(() => {
    itemRefs.current[0]?.focus();
  }, []);

  useEffect(() => {
    const onPointerDown = (event: Event) => {
      if (!containerRef.current?.contains(event.target as Node)) onDismiss(false);
    };
    // Escape and arrow keys also work while focus is still on the trigger (mouse users).
    const onDocumentKeyDown = (event: KeyboardEvent) => {
      const inMenu = itemRefs.current.some((item) => item === document.activeElement);
      if (inMenu) return;
      if (event.key === "Escape") {
        event.preventDefault();
        onDismiss(true);
      } else if (
        (event.key === "ArrowDown" || event.key === "ArrowUp") &&
        containerRef.current?.contains(document.activeElement)
      ) {
        event.preventDefault();
        itemRefs.current[event.key === "ArrowDown" ? 0 : OPTIONS.length - 1]?.focus();
      }
    };
    document.addEventListener("pointerdown", onPointerDown);
    document.addEventListener("keydown", onDocumentKeyDown);
    return () => {
      document.removeEventListener("pointerdown", onPointerDown);
      document.removeEventListener("keydown", onDocumentKeyDown);
    };
  }, [containerRef, onDismiss]);

  const focusItem = (index: number) => {
    const count = OPTIONS.length;
    itemRefs.current[((index % count) + count) % count]?.focus();
  };

  const onKeyDown = (event: KeyboardEvent, index: number) => {
    switch (event.key) {
      case "ArrowDown":
      case "ArrowRight":
        event.preventDefault();
        focusItem(index + 1);
        break;
      case "ArrowUp":
      case "ArrowLeft":
        event.preventDefault();
        focusItem(index - 1);
        break;
      case "Home":
        event.preventDefault();
        focusItem(0);
        break;
      case "End":
        event.preventDefault();
        focusItem(OPTIONS.length - 1);
        break;
      case "Escape":
        event.preventDefault();
        onDismiss(true);
        break;
      case "Tab":
        onDismiss(false);
        break;
      default:
        break;
    }
  };

  return (
    <div
      id={id}
      class="proposal-direction-menu"
      role="menu"
      aria-label={t(lang, "proposalDirectionMenu")}
    >
      {OPTIONS.map((option, index) => (
        <button
          key={option}
          ref={(element) => {
            itemRefs.current[index] = element;
          }}
          type="button"
          role="menuitem"
          tabIndex={-1}
          class={`proposal-direction-item is-${option}`}
          style={{ "--item-index": index }}
          title={option === "other" ? t(lang, "proposalDirection.otherHint") : undefined}
          data-direction={option}
          onClick={() => onSelect(option)}
          onKeyDown={(event) => onKeyDown(event, index)}
        >
          {t(lang, LABEL_KEYS[option])}
        </button>
      ))}
    </div>
  );
}
