import type { JSX } from "preact";

export type MemeKind =
  | "fox-cool"
  | "fox-shock"
  | "fox-smug"
  | "fox-sweat"
  | "frog-breakdown"
  | "frog-hype"
  | "fox-cry";

export interface MemeStickerProps {
  kind: MemeKind;
  mode?: "board" | "card";
  tag?: string;
}

/**
 * Renders a native-sprite pixel meme decoration built directly onto the
 * original Fox or Frog sprite so characters never look double-headed.
 */
export function MemeSticker({
  kind,
  mode = "board",
  tag,
}: MemeStickerProps): JSX.Element {
  const isFrog = kind.startsWith("frog-");

  return (
    <div
      class={`meme-sticker-wrap meme-sticker-wrap--${mode} meme-sticker-wrap--${kind}`}
      data-testid={`meme-${kind}`}
      aria-hidden="true"
    >
      {tag ? <span class="meme-tag">{tag}</span> : null}
      <img
        class={`meme-char-img meme-char-img--${isFrog ? "frog" : "fox"} meme-char-img--${mode}`}
        src={`/tutorial/assets/memes/${kind}.png`}
        alt=""
        draggable={false}
      />
    </div>
  );
}
