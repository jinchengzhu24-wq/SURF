import { computed, signal } from "@preact/signals";
import { localStore, storageKeys } from "../storage/safeStorage";
import { isGenerationPending } from "./chatStore";
import { binaryFlowActive, session } from "./sessionStore";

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
