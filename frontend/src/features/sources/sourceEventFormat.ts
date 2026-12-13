import type { SourceBindingEvent } from "../../lib/types";

const ACTION_LABELS: Record<string, string> = {
  CREATE: "创建",
  VALIDATE: "校验",
  BIND: "绑定",
  UNBIND: "解绑",
  PAUSE: "暂停",
  RETIRE: "退役",
  RESUME: "恢复",
};

const UNDOABLE_ACTIONS = new Set([
  "BIND",
  "UNBIND",
  "PAUSE",
  "RETIRE",
]);

export function sourceEventActionLabel(action: string): string {
  return ACTION_LABELS[action] ?? action;
}

export function isUndoableSourceEvent(
  event: SourceBindingEvent,
): boolean {
  return (
    event.actor === "WORKFLOW" &&
    event.domain_id !== null &&
    UNDOABLE_ACTIONS.has(event.action)
  );
}

export function sourceEventUndoPrompt(
  event: SourceBindingEvent,
): string {
  const label = sourceEventActionLabel(event.action);
  const source = event.source_name || "该信源";
  if (event.action === "BIND") {
    return `撤销信源管理对“${source}”的绑定吗？撤销会解除该领域的订阅，并记录一条用户解绑事件。`;
  }
  if (event.action === "UNBIND") {
    return `撤销信源管理对“${source}”的解绑吗？撤销会以用户身份重新绑定该信源，并记录一条用户绑定事件。`;
  }
  if (event.action === "PAUSE") {
    return `撤销信源管理对“${source}”的暂停吗？恢复后信源会重新参与所有已绑定领域的采集。`;
  }
  if (event.action === "RETIRE") {
    return `撤销信源管理对“${source}”的退役吗？恢复后信源会重新启用；若该领域已没有绑定，会同时恢复用户订阅。`;
  }
  return `撤销信源管理的“${label}”操作吗？`;
}
