import type { JSX } from "preact";
import { UI_COPY, type Lang } from "../content/guideCopy";

export interface FlowOverviewModalProps {
  lang: Lang;
  open: boolean;
  onClose: () => void;
}

export function FlowOverviewModal({
  lang,
  open,
  onClose,
}: FlowOverviewModalProps): JSX.Element | null {
  if (!open) return null;
  const copy = UI_COPY[lang];

  return (
    <div
      class="flow-modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label={copy.modal.title}
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div class="stone-panel flow-modal-card">
        <div class="stone-panel-header">
          <h2>{copy.modal.title}</h2>
          <button
            type="button"
            class="pixel-btn pixel-btn--secondary"
            aria-label={copy.modal.closeLabel}
            onClick={onClose}
          >
            ×
          </button>
        </div>
        <div class="panel-body">
          <ol class="flow-modal-list">
            {copy.modal.formalFlowSteps.map((step) => (
              <li key={step.num}>
                <strong>{step.label}：</strong>
                <span>{step.detail}</span>
              </li>
            ))}
          </ol>

          <div class="clean-card modal-key-tip">
            <strong>{copy.modal.keyRuleTitle}</strong>
            <p>{copy.modal.keyRuleBody}</p>
          </div>
        </div>
      </div>
    </div>
  );
}
