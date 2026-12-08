import { computed, signal } from "@preact/signals";
import type { PetWorkspaceContext } from "../pet/petSpeechRules";
import { localStore, storageKeys } from "../storage/safeStorage";
import {
  assessingVersionIds,
  assessmentRetryingVersionIds,
  chatAutoRetry,
  chatStatus,
  isGenerationPending,
  pendingBinary,
  pendingMessage,
  proposalMode,
} from "./chatStore";
import { deadlineClock } from "./deadlineClock";
import { isDirty, validationError } from "./editorStore";
import {
  binaryFlowActive,
  canEditSelected,
  currentPendingProposal,
  finalizeModalOpen,
  isDeadlineExpired,
  isHistoricalStage,
  selectedStageHasActiveDisagreement,
  selectedStageHasPendingIntentConflict,
  selectedVersion,
  session,
  unityPlayActive,
} from "./sessionStore";

export interface PetReactionEvent {
  seq: number;
  kind: "success" | "failure";
}

function readInitialPetVisible(): boolean {
  const stored = localStore.get<boolean>(storageKeys.petVisible());
  return typeof stored === "boolean" ? stored : true;
}

let reactionSeq = 0;

export const petVisible = signal<boolean>(readInitialPetVisible());
export const petReaction = signal<PetReactionEvent | null>(null);

/** True while any player-visible AI generation (chat, proposal, binary, assessment) is running. */
export const isPetThinking = computed<boolean>(
  () =>
    isGenerationPending.value ||
    (binaryFlowActive.value && session.value?.proposalFlowState?.status === "planning"),
);

/** Snapshot of current workspace signals consumed by pure pet speech rules. */
export const petWorkspaceContext = computed<PetWorkspaceContext>(() => {
  const s = session.value;
  const flowStatus = s?.proposalFlowState?.status;
  const assessing =
    assessingVersionIds.value.size > 0 || assessmentRetryingVersionIds.value.size > 0;
  const proposalWaiting =
    (chatStatus.value === "waiting" &&
      (proposalMode.value ||
        Boolean(pendingMessage.value?.requestProposal) ||
        Boolean(pendingBinary.value))) ||
    (binaryFlowActive.value && flowStatus === "planning");

  const thinkingKind: PetWorkspaceContext["thinkingKind"] = assessing
    ? "assessment"
    : proposalWaiting
      ? "proposal"
      : chatStatus.value === "waiting"
        ? "chat"
        : "none";

  const selected = selectedVersion.value;
  return {
    thinkingKind,
    autoRetrying: Boolean(chatAutoRetry.value) || assessmentRetryingVersionIds.value.size > 0,
    isDirty: isDirty.value,
    hasValidationError: Boolean(validationError.value),
    isHistoricalStage: isHistoricalStage.value,
    hasPendingProposal: Boolean(currentPendingProposal.value),
    isBinaryClarifying: binaryFlowActive.value && flowStatus === "clarifying",
    hasBlockingCard:
      selectedStageHasActiveDisagreement.value || selectedStageHasPendingIntentConflict.value,
    canEditSelected: canEditSelected.value,
    hasPlayAttemptsOnSelected: Boolean(selected && (selected.playAttempts?.length ?? 0) > 0),
    stageCount: s?.versions?.length ?? 0,
    isDeadlineExpired: isDeadlineExpired.value,
    deadlineState: deadlineClock.visible.value ? deadlineClock.presentationState.value : "",
    deadlineSessionKey: s?.deadlineAt ? `${s.sessionId}:${s.deadlineAt}` : "",
    finalizeModalOpen: finalizeModalOpen.value,
    unityPlayActive: unityPlayActive.value,
  };
});

export function setPetVisible(visible: boolean): void {
  const next = Boolean(visible);
  petVisible.value = next;
  localStore.set(storageKeys.petVisible(), next);
}

export function togglePetVisible(): void {
  setPetVisible(!petVisible.value);
}

export function notifyPetReplySuccess(): void {
  reactionSeq += 1;
  petReaction.value = { seq: reactionSeq, kind: "success" };
}

export function notifyPetReplyFailure(): void {
  reactionSeq += 1;
  petReaction.value = { seq: reactionSeq, kind: "failure" };
}

export function resetPetReaction(): void {
  petReaction.value = null;
}
