import type { ComponentChildren, JSX } from "preact";
import { t, type TranslationKey } from "../../i18n";
import {
  activeCoordinateLink,
  draftRows,
  resolveCoordinateLink,
  toggleCoordinateLink,
} from "../../store/editorStore";
import { language, selectedVersionId } from "../../store/sessionStore";
import type { CoordinateLink, CoordinateLinkKind } from "../../types";
import { tooltipHandlers } from "../Common/Tooltip";

export interface CoordinateRouteTextProps {
  turnId: string;
  body: string;
  links?: CoordinateLink[];
}

const ARIA_LABEL_KEYS: Record<CoordinateLinkKind, TranslationKey> = {
  walk: "routeAriaLabel",
  push: "pushRouteAriaLabel",
  locate: "locateAriaLabel",
};

interface MatchCandidate {
  link: CoordinateLink;
  kind: CoordinateLinkKind;
  linkIndex: number;
  start: number;
  end: number;
  text: string;
}

export function CoordinateRouteText({
  turnId,
  body,
  links,
}: CoordinateRouteTextProps): JSX.Element {
  const lang = language.value;
  const rows = draftRows.value;
  const active = activeCoordinateLink.value;
  const versionId = selectedVersionId.value;
  const text = String(body || "");

  const candidates: MatchCandidate[] = [];
  const occupied: Array<{ start: number; end: number }> = [];

  (Array.isArray(links) ? links : []).forEach((link, linkIndex) => {
    const linkText = String(link?.text || "").trim();
    if (!linkText) return;
    // A route the current draft blocks is shown as plain text, not as a broken link.
    const resolved = resolveCoordinateLink(rows, link);
    if (!resolved) return;

    let start = text.indexOf(linkText);
    while (
      start >= 0 &&
      occupied.some((range) => start < range.end && start + linkText.length > range.start)
    ) {
      start = text.indexOf(linkText, start + 1);
    }
    if (start < 0) return;

    const end = start + linkText.length;
    occupied.push({ start, end });
    candidates.push({ link, kind: resolved.kind, linkIndex, start, end, text: linkText });
  });

  if (candidates.length === 0) {
    return <div class="message-body">{text}</div>;
  }

  candidates.sort((a, b) => a.start - b.start);

  const nodes: ComponentChildren[] = [];
  let cursor = 0;
  for (const candidate of candidates) {
    if (candidate.start > cursor) {
      nodes.push(text.slice(cursor, candidate.start));
    }
    const ariaLabel = t(lang, ARIA_LABEL_KEYS[candidate.kind], {
      fromRow: candidate.link.from.row,
      fromColumn: candidate.link.from.column,
      toRow: candidate.link.to.row,
      toColumn: candidate.link.to.column,
    });
    const isActive = Boolean(
      active &&
        active.versionId === versionId &&
        active.turnId === turnId &&
        active.linkIndex === candidate.linkIndex,
    );
    nodes.push(
      <span
        key={`${turnId}:${candidate.linkIndex}:${candidate.start}`}
        class={`coordinate-link kind-${candidate.kind}${isActive ? " active" : ""}`}
        data-link-kind={candidate.kind}
        role="button"
        tabIndex={0}
        aria-label={ariaLabel}
        aria-pressed={isActive}
        onClick={() => toggleCoordinateLink(turnId, candidate.linkIndex, candidate.link)}
        onKeyDown={(event) => {
          if (event.key !== "Enter" && event.key !== " ") return;
          event.preventDefault();
          toggleCoordinateLink(turnId, candidate.linkIndex, candidate.link);
        }}
        {...tooltipHandlers({ kind: "route", linkKind: candidate.kind })}
      >
        {candidate.text}
      </span>,
    );
    cursor = candidate.end;
  }
  if (cursor < text.length) {
    nodes.push(text.slice(cursor));
  }

  return <div class="message-body">{nodes}</div>;
}
