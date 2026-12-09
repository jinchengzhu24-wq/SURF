import type { JSX } from "preact";
import playerIdleImg from "../../assets/pet/player-idle.png";
import { t } from "../../i18n";
import { petVisible, togglePetVisible } from "../../store/petStore";
import { headerStatus, language } from "../../store/sessionStore";
import { DeadlineBadge } from "./DeadlineBadge";
import { tooltipHandlers } from "../Common/Tooltip";

export function Topbar(): JSX.Element {
  const lang = language.value;
  const status = headerStatus.value;
  const showPet = petVisible.value;
  const petToggleTitle = t(lang, showPet ? "petToggleHide" : "petToggleShow");

  return (
    <header class="topbar">
      <div class="brand">
        <div class="brand-mark" aria-hidden="true">
          S
        </div>
        <div>
          <h1>{t(lang, "title")}</h1>
          <p class="subtitle">{t(lang, "subtitle")}</p>
        </div>
      </div>
      <div class="topbar-actions">
        <button
          type="button"
          class={`pet-toggle-btn${showPet ? " is-on" : ""}`}
          data-testid="pet-toggle-btn"
          aria-pressed={showPet}
          aria-label={petToggleTitle}
          onClick={togglePetVisible}
          {...tooltipHandlers({
            kind: "action",
            helpKey: "petToggle",
            titleKey: "petToggleLabel",
            status: petToggleTitle,
          })}
        >
          <span
            class="pet-toggle-icon"
            style={{ backgroundImage: `url(${playerIdleImg})` }}
            aria-hidden="true"
          />
          <span>{t(lang, "petToggleLabel")}</span>
        </button>
        <DeadlineBadge />
        <div
          class={`prototype-status ${status.state}`}
          tabIndex={0}
          {...tooltipHandlers({
            kind: "action",
            helpKey: "serviceStatus",
            titleKey: status.labelKey,
          })}
        >
          <span class="status-dot" aria-hidden="true" />
          <span>{t(lang, status.labelKey)}</span>
        </div>
      </div>
    </header>
  );
}
