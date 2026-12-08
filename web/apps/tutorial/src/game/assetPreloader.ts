export const TUTORIAL_PRELOAD_ASSETS: readonly string[] = [
  "/tutorial/assets/tileset.png",
  "/tutorial/assets/player-idle.png",
  "/tutorial/assets/player-run.png",
  "/tutorial/assets/frog-idle.png",
  "/tutorial/assets/frog-jump.png",
  "/tutorial/assets/water_top_wall.png",
  "/tutorial/assets/water_top_wall_right_shadow.png",
  "/tutorial/assets/memes/fox-cool.png",
  "/tutorial/assets/memes/fox-shock.png",
  "/tutorial/assets/memes/fox-smug.png",
  "/tutorial/assets/memes/fox-sweat.png",
  "/tutorial/assets/memes/fox-cry.png",
  "/tutorial/assets/memes/frog-breakdown.png",
  "/tutorial/assets/memes/frog-hype.png",
  "/tutorial/assets/keys/w.png",
  "/tutorial/assets/keys/a.png",
  "/tutorial/assets/keys/s.png",
  "/tutorial/assets/keys/d.png",
  "/tutorial/assets/keys/r.png",
];

type AssetStatus = "loading" | "ready" | "error";

const assetStatusMap = new Map<string, AssetStatus>();
const retainedImages = new Set<HTMLImageElement>();
const readyListeners = new Map<string, Set<() => void>>();
let preloaded = false;

function notifyReady(src: string): void {
  const listeners = readyListeners.get(src);
  if (!listeners) return;
  for (const cb of [...listeners]) {
    cb();
  }
}

export function isAssetReady(src: string): boolean {
  return assetStatusMap.get(src) === "ready";
}

export function markAssetReady(src: string): void {
  if (assetStatusMap.get(src) === "ready") return;
  assetStatusMap.set(src, "ready");
  notifyReady(src);
}

export function subscribeAssetReady(src: string, cb: () => void): () => void {
  let set = readyListeners.get(src);
  if (!set) {
    set = new Set();
    readyListeners.set(src, set);
  }
  set.add(cb);
  return () => {
    set?.delete(cb);
    if (set && set.size === 0) {
      readyListeners.delete(src);
    }
  };
}

/**
 * Eagerly preloads and decodes all tutorial sprites, memes, and keycap images
 * so frame transitions never flash blank tiles or missing characters.
 */
export function preloadTutorialAssets(): void {
  if (preloaded || typeof Image === "undefined") return;
  preloaded = true;

  for (const src of TUTORIAL_PRELOAD_ASSETS) {
    if (assetStatusMap.has(src)) continue;
    assetStatusMap.set(src, "loading");

    const img = new Image();
    img.decoding = "async";
    retainedImages.add(img);

    const finishReady = () => {
      markAssetReady(src);
    };

    img.onload = () => {
      if (typeof img.decode === "function") {
        img.decode().then(finishReady, finishReady);
      } else {
        finishReady();
      }
    };

    img.onerror = () => {
      assetStatusMap.set(src, "error");
    };

    img.src = src;

    if (img.complete && img.naturalWidth > 0) {
      finishReady();
    }
  }
}
