import type { JSX } from "preact";
import type { FlowRequirement, Lang } from "../content/guideCopy";

export function FoxSprite({
  size = "md",
  label = "Fox hero",
}: {
  size?: "sm" | "md" | "lg";
  label?: string;
}): JSX.Element {
  return (
    <span
      class={`pixel-sprite pixel-sprite--fox pixel-sprite--${size}`}
      role="img"
      aria-label={label}
    />
  );
}

export function FrogSprite({
  size = "md",
  label = "Frog hero",
}: {
  size?: "sm" | "md" | "lg";
  label?: string;
}): JSX.Element {
  return (
    <span
      class={`pixel-sprite pixel-sprite--frog pixel-sprite--${size}`}
      role="img"
      aria-label={label}
    />
  );
}

export type TileKind = "box" | "target" | "target-green" | "water" | "wall" | "grass";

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
}: {
  name: KeyIconName;
  alt: string;
  pressed?: boolean;
}): JSX.Element {
  return (
    <img
      class={`keycap-img${pressed ? " keycap-img--active" : ""}`}
      src={`/tutorial/assets/keys/${name}.png`}
      alt={alt}
      width={36}
      height={36}
      decoding="async"
    />
  );
}

export function FlowBadge({
  requirement,
  lang,
}: {
  requirement: FlowRequirement;
  lang: Lang;
}): JSX.Element {
  const isReq = requirement === "required";
  const text = isReq
    ? lang === "zh"
      ? "必经"
      : "Required"
    : lang === "zh"
      ? "可选"
      : "Optional";
  return (
    <span class={`flow-badge flow-badge--${requirement}`}>
      {isReq ? "★ " : "✦ "}
      {text}
    </span>
  );
}
