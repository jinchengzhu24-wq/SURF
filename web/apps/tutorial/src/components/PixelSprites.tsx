import type { JSX } from "preact";

export function FoxSprite({
  size = "md",
  anim = "idle",
  label = "Fox hero",
}: {
  size?: "sm" | "md" | "lg" | "board";
  anim?: "idle" | "run" | "jump";
  label?: string;
}): JSX.Element {
  return (
    <span
      class={`pixel-sprite pixel-sprite--fox pixel-sprite--${size}${
        anim !== "idle" ? ` is-${anim}` : ""
      }`}
      role="img"
      aria-label={label}
    />
  );
}

export function FrogSprite({
  size = "md",
  anim = "idle",
  label = "Frog hero",
}: {
  size?: "sm" | "md" | "lg" | "board";
  anim?: "idle" | "run" | "jump" | "hop";
  label?: string;
}): JSX.Element {
  return (
    <span
      class={`pixel-sprite pixel-sprite--frog pixel-sprite--${size}${
        anim !== "idle" ? ` is-${anim}` : ""
      }`}
      role="img"
      aria-label={label}
    />
  );
}

export type TileKind =
  | "box"
  | "target"
  | "target-green"
  | "water"
  | "wall"
  | "grass";

export function TilesetSprite({
  kind,
  label,
}: {
  kind: TileKind;
  label?: string;
}): JSX.Element {
  return (
    <span
      class={`tileset-icon tileset-icon--${kind}`}
      role={label ? "img" : undefined}
      aria-label={label}
      aria-hidden={label ? undefined : "true"}
    />
  );
}

export type KeyIconName =
  | "w"
  | "a"
  | "s"
  | "d"
  | "r"
  | "arrow-up"
  | "arrow-down"
  | "arrow-left"
  | "arrow-right";

export function KeycapIcon({
  name,
  alt,
  pressed = false,
  highlight = false,
  mash = false,
}: {
  name: KeyIconName;
  alt: string;
  pressed?: boolean;
  highlight?: boolean;
  mash?: boolean;
}): JSX.Element {
  return (
    <img
      class={`keycap-img${pressed ? " keycap-img--active" : ""}${
        highlight ? " keycap-img--highlight" : ""
      }${mash ? " keycap-img--mash" : ""}`}
      src={`/tutorial/assets/keys/${name}.png`}
      alt={alt}
      width={34}
      height={34}
      decoding="async"
    />
  );
}
