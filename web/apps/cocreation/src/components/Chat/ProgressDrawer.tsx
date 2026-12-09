import type { JSX } from "preact";
import { useEffect, useState } from "preact/hooks";
import { t, type TranslationKey } from "../../i18n";
import { localStore, storageKeys } from "../../storage/safeStorage";
import { questionFeedbackBusyKeys } from "../../store/chatStore";
import {
  busy,
  canEditSelected,
  language,
  selectedProgressContext,
  selectedVersionId,
  sessionId,
  unityPlayActive,
} from "../../store/sessionStore";
import { submitQuestionFeedback } from "../../store/workflows";
import type { DesignNote, QuestionRecord } from "../../types";
import { hideTooltip, tooltipHandlers } from "../Common/Tooltip";

function QuestionList({
  items,
  processed,
}: {
  items: QuestionRecord[];
  processed: boolean;
}): JSX.Element {
  const lang = language.value;
  const editable = canEditSelected.value;
  const interactionBusy = busy.value || unityPlayActive.value;
  const busyKeys = questionFeedbackBusyKeys.value;

  if (items.length === 0) {
    return (
      <div class="progress-items" aria-live="polite">
        <p class="progress-empty">
          {t(lang, processed ? "noAnsweredQuestions" : "noUnresolvedQuestions")}
        </p>
      </div>
    );
  }

  return (
    <div class="progress-items" aria-live="polite">
      {items.map((item) => {
        const ignored = item.status === "ignored";
        const statusClass = ignored ? "ignored" : processed ? "answered" : "unanswered";
        const metaParts = [
          t(lang, ignored ? "ignoredLabel" : processed ? "answeredLabel" : "unresolvedLabel"),
        ];
        if (Number.isInteger(item.askedAtStageNumber)) {
          metaParts.push(t(lang, "askedAtStage", { stage: item.askedAtStageNumber! }));
        }
        if (processed && Number.isInteger(item.answeredAtStageNumber)) {
          metaParts.push(t(lang, "answeredAtStage", { stage: item.answeredAtStageNumber! }));
        }
        if (ignored && Number.isInteger(item.ignoredAtStageNumber)) {
          metaParts.push(t(lang, "ignoredAtStage", { stage: item.ignoredAtStageNumber! }));
        }

        const action: "ignore" | "restore" | null =
          item.questionId && (!processed || ignored) ? (ignored ? "restore" : "ignore") : null;
        const feedbackKey = action ? `${item.questionId}:${action}` : "";
        const itemBusy = Boolean(feedbackKey && busyKeys.has(feedbackKey));
        const disabled = interactionBusy || !editable || itemBusy;

        return (
          <article
            key={item.questionId || item.question}
            class={`progress-item progress-item-question ${statusClass}`}
            aria-busy={itemBusy ? "true" : "false"}
          >
            <p class="progress-item-title progress-item-text">{String(item.question || "").trim()}</p>
            <footer class="progress-item-footer">
              <small class="progress-item-meta">{metaParts.join(" · ")}</small>
              {action ? (
                <button
                  type="button"
                  class="secondary-button guidance-cue-button question-feedback-button"
                  disabled={disabled}
                  aria-disabled={disabled ? "true" : undefined}
                  onClick={() => void submitQuestionFeedback(action, item)}
                  {...tooltipHandlers({
                    kind: "action",
                    helpKey: ignored ? "restoreQuestion" : "ignoreQuestion",
                    titleKey: ignored ? "restoreQuestion" : "ignoreQuestion",
                  })}
                >
                  {t(lang, ignored ? "restoreQuestion" : "ignoreQuestion")}
                </button>
              ) : null}
            </footer>
          </article>
        );
      })}
    </div>
  );
}

const NOTE_KIND_KEYS: Record<string, TranslationKey> = {
  confirmed_intent: "noteKindConfirmedIntent",
  challenge_reason: "noteKindChallengeReason",
  accepted: "noteKindAccepted",
  rejected: "noteKindRejected",
  edit_response: "noteKindEditResponse",
  open_question: "noteKindOpenQuestion",
};

function DesignNotesList({ items }: { items: DesignNote[] }): JSX.Element {
  const lang = language.value;

  if (items.length === 0) {
    return (
      <div class="progress-items" aria-live="polite">
        <p class="progress-empty">{t(lang, "noDesignNotes")}</p>
      </div>
    );
  }

  const stages = [...new Set(items.map((item) => item.originStageNumber))].sort((a, b) => a - b);

  return (
    <div class="progress-items" aria-live="polite">
      {stages.map((stage) => (
        <section key={stage} class="note-stage-group" aria-label={`${t(lang, "stage")} ${stage}`}>
          <h4 class="note-stage-heading">
            <span class="progress-evidence-stage">
              {t(lang, "stage")} {stage}
            </span>
          </h4>
          {items
            .filter((item) => item.originStageNumber === stage)
            .map((item) => (
              <article
                key={item.noteId}
                class={`progress-item progress-item-note note-${item.kind}${item.carried ? "" : " not-carried"}`}
              >
                <span class="note-kind">{t(lang, NOTE_KIND_KEYS[item.kind] ?? "noteKindOther")}</span>
                <p class="progress-item-title progress-item-text">{String(item.text || "").trim()}</p>
                {item.carried ? null : (
                  <footer class="progress-item-footer progress-item-footer-confirmed">
                    <small class="progress-item-meta">{t(lang, "noteNotCarried")}</small>
                  </footer>
                )}
              </article>
            ))}
        </section>
      ))}
    </div>
  );
}

export function ProgressDrawer(): JSX.Element | null {
  const context = selectedProgressContext.value;
  const sid = sessionId.value;
  const vid = selectedVersionId.value;
  const lang = language.value;

  const storageKey = sid && vid ? storageKeys.progressPanel(sid, vid) : "";
  const [open, setOpen] = useState<boolean>(() =>
    storageKey ? localStore.get<string>(storageKey) === "open" : false,
  );
  const [processedOpen, setProcessedOpen] = useState<boolean>(false);

  useEffect(() => {
    if (!storageKey) return;
    setOpen(localStore.get<string>(storageKey) === "open");
  }, [storageKey]);

  if (!context) return null;

  const questions = Array.isArray(context.questionRecords) ? context.questionRecords : [];
  const unresolved = questions.filter((item) => item?.status === "unanswered");
  const processed = questions.filter(
    (item) => item?.status === "answered" || item?.status === "ignored",
  );
  const notes = Array.isArray(context.designNotes) ? context.designNotes : [];
  const carriedNotes = notes.filter((item) => item?.carried);

  return (
    <details
      class="progress-panel"
      open={open}
      onToggle={(event) => {
        const nextOpen = (event.currentTarget as HTMLDetailsElement).open;
        setOpen(nextOpen);
        if (storageKey) {
          localStore.set(storageKey, nextOpen ? "open" : "closed");
        }
      }}
    >
      <summary
        aria-controls="progressPanelBody"
        aria-expanded={open ? "true" : "false"}
        {...tooltipHandlers({
          kind: "action",
          helpKey: "progressDrawer",
          titleKey: "progressTitle",
        })}
      >
        <span class="progress-summary-title">{t(lang, "progressTitle")}</span>
        <span class="progress-summary-badges">
          <span class={`progress-summary-badge is-questions${unresolved.length > 0 ? " has-items" : ""}`}>
            {t(lang, "progressBadgeQuestions", { count: unresolved.length })}
          </span>
          <span class={`progress-summary-badge is-ideas${carriedNotes.length > 0 ? " has-items" : ""}`}>
            {t(lang, "progressBadgeIdeas", { count: carriedNotes.length })}
          </span>
          <span class="progress-help-chip" aria-hidden="true">
            ?
          </span>
        </span>
      </summary>
      <div class="progress-panel-body" id="progressPanelBody">
        <section class="progress-section progress-section-questions" aria-labelledby="progressQuestionsTitle">
          <h3
            id="progressQuestionsTitle"
            tabIndex={0}
            {...tooltipHandlers({
              kind: "action",
              helpKey: "unresolvedQuestions",
              titleKey: "unresolvedQuestions",
            })}
          >
            <span>{t(lang, "unresolvedQuestions")}</span>
            <span class="progress-section-count">{unresolved.length}</span>
          </h3>
          <QuestionList items={unresolved} processed={false} />
          {processed.length > 0 ? (
            <details
              class="answered-questions"
              open={processedOpen}
              onToggle={(event) => {
                setProcessedOpen((event.currentTarget as HTMLDetailsElement).open);
                hideTooltip();
              }}
            >
              <summary
                aria-controls="answeredQuestionsList"
                aria-expanded={processedOpen ? "true" : "false"}
                {...tooltipHandlers({
                  kind: "action",
                  helpKey: "answeredQuestions",
                  titleKey: "answeredQuestions",
                })}
              >
                <span>{t(lang, "answeredQuestions")}</span>
                <span class="progress-section-count">{processed.length}</span>
              </summary>
              <div id="answeredQuestionsList">
                <QuestionList items={processed} processed={true} />
              </div>
            </details>
          ) : null}
        </section>

        <section class="progress-section progress-section-notes" aria-labelledby="designNotesTitle">
          <h3
            id="designNotesTitle"
            tabIndex={0}
            {...tooltipHandlers({
              kind: "action",
              helpKey: "designNotes",
              titleKey: "designNotes",
            })}
          >
            <span>{t(lang, "designNotes")}</span>
            <span class="progress-section-count">{carriedNotes.length}</span>
          </h3>
          <DesignNotesList items={notes} />
        </section>
      </div>
    </details>
  );
}
