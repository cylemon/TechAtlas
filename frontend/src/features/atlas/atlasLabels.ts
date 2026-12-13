export const ATLAS_ACTION_TITLES: Record<string, string> = {
  INTEL_SUBMISSION: "投喂校验（历史）",
  GRAPH_EDIT: "图谱编辑",
  DOMAIN_METADATA_EDIT: "领域元数据修改",
  DOMAIN_REVISION: "领域修订",
  DOMAIN_ENRICHMENT: "领域补全",
  BRIEFING_GENERATION: "简报生成",
};

export function atlasActionTitle(actionType: string): string {
  return ATLAS_ACTION_TITLES[actionType] ?? actionType;
}

export const ATLAS_MESSAGE_KIND_LABELS: Record<string, string> = {
  CHAT: "对话",
  ACTION: "动作",
  PROPOSAL_RESULT: "提案回执",
  SYSTEM_EVENT: "系统事件",
};
