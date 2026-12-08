import { useEffect, useRef, useState } from "preact/hooks";
import type { JSX } from "preact";
import {
  isAssetReady,
  markAssetReady,
  subscribeAssetReady,
} from "../game/assetPreloader";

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
  fallback?: JSX.Element;
}

/**
 * Renders a native-sprite pixel meme decoration built directly onto the
 * original Fox or Frog sprite so characters never look double-headed.
 * Keeps a base sprite fallback visible until the meme asset finishes loading.
 */
export function MemeSticker({
  kind,
  mode = "board",
  tag,
  fallback,
}: MemeStickerProps): JSX.Element {
  const isFrog = kind.startsWith("frog-");
  const src = `/tutorial/assets/memes/${kind}.png`;
  const imgRef = useRef<HTMLImageElement | null>(null);
  const [loaded, setLoaded] = useState<boolean>(() => isAssetReady(src));

  useEffect(() => {
    if (isAssetReady(src)) {
      setLoaded(true);
      return;
    }
    setLoaded(false);
    const img = imgRef.current;
    if (img && img.complete && img.naturalWidth > 0) {
      markAssetReady(src);
      setLoaded(true);
      return;
    }
    return subscribeAssetReady(src, () => {
      setLoaded(true);
    });
  }, [src]);

  const showFallback = !loaded && Boolean(fallback);

  return (
    <div
      class={`meme-sticker-wrap meme-sticker-wrap--${mode} meme-sticker-wrap--${kind}`}
      data-testid={`meme-${kind}`}
      aria-hidden="true"
    >
      {tag ? <span class="meme-tag">{tag}</span> : null}
      {showFallback ? (
        <span class="meme-sticker-fallback">{fallback}</span>
      ) : null}
      <img
        ref={imgRef}
        class={`meme-char-img meme-char-img--${isFrog ? "frog" : "fox"} meme-char-img--${mode}${
          showFallback ? " is-loading" : ""
        }`}
        src={src}
        alt=""
        loading="eager"
        decoding="sync"
        draggable={false}
        onLoad={() => {
          markAssetReady(src);
          setLoaded(true);
        }}
      />
    </div>
  );
}
