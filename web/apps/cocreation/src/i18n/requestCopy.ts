import type { Language, PresetDirection } from "../types";

export interface RequestCopyBundle {
  readonly executeBoundProposal: string;
  readonly challengeRevision: string;
  readonly alternativeRevision: string;
  readonly manualEditSummary: string;
  readonly challengeChoiceAi: string;
  readonly challengeChoiceUser: string;
  /** Player turn shown in the chat when a direction button requests a plan. */
  readonly presetDirections: Readonly<Record<PresetDirection, string>>;
}

/**
 * Protocol-level request text sent to the backend on action clicks.
 * Strictly decoupled from presentation button labels in `en.json` / `zh-CN.json`.
 */
export const REQUEST_COPY: Readonly<Record<Language, RequestCopyBundle>> = Object.freeze({
  en: Object.freeze({
    executeBoundProposal: "Execute the bound proposal.",
    challengeRevision: "Challenge this plan",
    alternativeRevision: "Regenerate proposal",
    manualEditSummary: "Designer-saved map edit",
    challengeChoiceAi: "Yes",
    challengeChoiceUser: "No",
    presetDirections: Object.freeze({
      easier: "Make this level easier",
      harder: "Make this level harder",
      roomier: "Give this level more open space",
      cramped: "Make this level more cramped",
    }),
  }),
  "zh-CN": Object.freeze({
    executeBoundProposal: "执行已绑定的方案。",
    challengeRevision: "质疑这个方案",
    alternativeRevision: "重新生成方案",
    manualEditSummary: "设计者保存的地图修改",
    challengeChoiceAi: "是",
    challengeChoiceUser: "否",
    presetDirections: Object.freeze({
      easier: "让这关变简单一点",
      harder: "让这关变难一点",
      roomier: "让空间更开阔一点",
      cramped: "让空间更逼仄一点",
    }),
  }),
});
