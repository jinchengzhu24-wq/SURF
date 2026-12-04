import type { JSX } from "preact";

export type MemeKind = "cool" | "shock" | "smug" | "sweat" | "star" | "cry";

export interface MemeStickerProps {
  kind: MemeKind;
  tag?: string;
}

/**
 * Transparent-background comedic meme faces designed to paste directly onto the
 * Fox or Frog character sprite with punchy comic animation.
 */
export function MemeSticker({ kind, tag }: MemeStickerProps): JSX.Element {
  return (
    <div
      class={`meme-sticker-wrap meme-sticker-wrap--${kind}`}
      data-testid={`meme-${kind}`}
      aria-hidden="true"
    >
      {tag ? <span class="meme-tag">{tag}</span> : null}

      {kind === "cool" ? (
        <svg class="meme-svg meme-svg--cool" viewBox="0 0 64 36" fill="none">
          {/* Deal-with-it pixel sunglasses */}
          <rect x="4" y="8" width="24" height="12" rx="1" fill="#111318" stroke="#ffffff" stroke-width="1.5" />
          <rect x="36" y="8" width="24" height="12" rx="1" fill="#111318" stroke="#ffffff" stroke-width="1.5" />
          <rect x="28" y="10" width="8" height="4" fill="#111318" />
          <rect x="8" y="10" width="4" height="4" fill="#ffffff" />
          <rect x="12" y="14" width="4" height="3" fill="#ffffff" opacity="0.7" />
          <rect x="40" y="10" width="4" height="4" fill="#ffffff" />
          <rect x="44" y="14" width="4" height="3" fill="#ffffff" opacity="0.7" />
          {/* Cocky smirk */}
          <path d="M24 28 Q34 32 42 25" stroke="#111318" stroke-width="3" stroke-linecap="round" />
        </svg>
      ) : null}

      {kind === "shock" ? (
        <svg class="meme-svg meme-svg--shock" viewBox="0 0 64 56" fill="none">
          {/* Classic white panda-meme oval with giant shocked eyes & O-mouth */}
          <ellipse cx="32" cy="29" rx="25" ry="23" fill="#ffffff" stroke="#18181b" stroke-width="3.2" />
          <ellipse cx="22" cy="22" rx="7" ry="8.5" fill="#ffffff" stroke="#18181b" stroke-width="2.5" />
          <ellipse cx="42" cy="22" rx="7" ry="8.5" fill="#ffffff" stroke="#18181b" stroke-width="2.5" />
          <circle cx="22" cy="22" r="2.3" fill="#18181b" />
          <circle cx="42" cy="22" r="2.3" fill="#18181b" />
          <path d="M15 11 L26 14" stroke="#18181b" stroke-width="2.5" stroke-linecap="round" />
          <path d="M49 11 L38 14" stroke="#18181b" stroke-width="2.5" stroke-linecap="round" />
          <ellipse cx="32" cy="40" rx="6" ry="8" fill="#d93829" stroke="#18181b" stroke-width="2.4" />
          <path d="M9 28 L14 29 M55 28 L50 29" stroke="#ef4444" stroke-width="2.2" stroke-linecap="round" />
        </svg>
      ) : null}

      {kind === "smug" ? (
        <svg class="meme-svg meme-svg--smug" viewBox="0 0 64 56" fill="none">
          {/* Mischievous sideways-glancing huaji-style smug grin */}
          <circle cx="32" cy="29" r="24" fill="#ffe169" stroke="#18181b" stroke-width="3" />
          <ellipse cx="18" cy="33" rx="5" ry="2.8" fill="#ff758f" opacity="0.65" />
          <ellipse cx="46" cy="33" rx="5" ry="2.8" fill="#ff758f" opacity="0.65" />
          <path d="M14 20 Q22 15 28 21" stroke="#18181b" stroke-width="2.6" stroke-linecap="round" />
          <path d="M36 20 Q44 15 50 21" stroke="#18181b" stroke-width="2.6" stroke-linecap="round" />
          {/* Side-eye whites + pupils looking right */}
          <path d="M14 25 Q21 22 27 25 Q21 28 14 25 Z" fill="#ffffff" stroke="#18181b" stroke-width="2" />
          <path d="M37 25 Q44 22 50 25 Q44 28 37 25 Z" fill="#ffffff" stroke="#18181b" stroke-width="2" />
          <circle cx="24" cy="25" r="2.2" fill="#18181b" />
          <circle cx="47" cy="25" r="2.2" fill="#18181b" />
          <path d="M20 38 Q33 46 45 36" stroke="#18181b" stroke-width="2.8" stroke-linecap="round" />
        </svg>
      ) : null}

      {kind === "sweat" ? (
        <svg class="meme-svg meme-svg--sweat" viewBox="0 0 64 56" fill="none">
          {/* Panicked breakdown face + giant dripping blue sweat */}
          <ellipse cx="31" cy="30" rx="23" ry="22" fill="#fff3c4" stroke="#18181b" stroke-width="3" />
          {/* Forehead stress crack */}
          <path d="M20 11 L23 16 L19 19 L23 23" stroke="#7f1d1d" stroke-width="2.2" stroke-linecap="round" />
          <circle cx="23" cy="27" r="5.5" fill="#ffffff" stroke="#18181b" stroke-width="2.2" />
          <circle cx="39" cy="27" r="5.5" fill="#ffffff" stroke="#18181b" stroke-width="2.2" />
          <circle cx="23" cy="27" r="1.6" fill="#18181b" />
          <circle cx="39" cy="27" r="1.6" fill="#18181b" />
          {/* Wobbly shocked mouth */}
          <path d="M22 41 Q26 36 31 41 Q36 45 40 39" stroke="#18181b" stroke-width="2.8" stroke-linecap="round" />
          {/* Giant cartoon sweat drop */}
          <path
            class="meme-sweat-drop"
            d="M52 14 C56 21 58 26 58 29 A6 6 0 1 1 46 29 C46 26 48 21 52 14 Z"
            fill="#38bdf8"
            stroke="#0c4a6e"
            stroke-width="2"
          />
        </svg>
      ) : null}

      {kind === "star" ? (
        <svg class="meme-svg meme-svg--star" viewBox="0 0 64 52" fill="none">
          {/* Twin sparkling golden star eyes + huge grin */}
          <path
            d="M19 6 L22 15 L31 18 L22 21 L19 30 L16 21 L7 18 L16 15 Z"
            fill="#facc15"
            stroke="#713f12"
            stroke-width="2.2"
          />
          <path
            d="M45 6 L48 15 L57 18 L48 21 L45 30 L42 21 L33 18 L42 15 Z"
            fill="#facc15"
            stroke="#713f12"
            stroke-width="2.2"
          />
          <path d="M20 37 Q32 48 44 37 Z" fill="#ef4444" stroke="#18181b" stroke-width="2.4" />
        </svg>
      ) : null}

      {kind === "cry" ? (
        <svg class="meme-svg meme-svg--cry" viewBox="0 0 64 56" fill="none">
          {/* Waterfall crying meme face */}
          <ellipse cx="32" cy="29" rx="24" ry="22" fill="#ffffff" stroke="#18181b" stroke-width="3" />
          {/* Tear waterfalls */}
          <rect class="meme-tear-stream" x="15" y="23" width="8" height="23" rx="3" fill="#60a5fa" />
          <rect class="meme-tear-stream" x="41" y="23" width="8" height="23" rx="3" fill="#60a5fa" />
          {/* Squeezed crying eyes */}
          <path d="M13 19 L25 22 L13 25" stroke="#18181b" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round" />
          <path d="M51 19 L39 22 L51 25" stroke="#18181b" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round" />
          {/* Wailing mouth */}
          <ellipse cx="32" cy="40" rx="8" ry="6.5" fill="#dc2626" stroke="#18181b" stroke-width="2.4" />
        </svg>
      ) : null}
    </div>
  );
}
