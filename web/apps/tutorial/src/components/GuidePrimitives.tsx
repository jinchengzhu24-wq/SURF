import type { JSX } from "preact";

export function OptionalTip({ text }: { text: string }): JSX.Element {
  return <p class="tip-pill tip-pill--optional">✦ {text}</p>;
}

export function RequiredTip({ text }: { text: string }): JSX.Element {
  return <p class="tip-pill tip-pill--required">★ {text}</p>;
}

export function SectionNextLink({
  label,
  href,
}: {
  label: string;
  href: string;
}): JSX.Element {
  return (
    <div class="section-next-row">
      <a class="section-next-link" href={href}>
        {label}
      </a>
    </div>
  );
}
