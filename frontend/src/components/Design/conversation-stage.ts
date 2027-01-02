/**
 * 人机定稿阶段派生状态纯函数（不依赖 React / 网络，便于单测与复用）。
 *
 * 阶段顺序与文案一律来自服务端 `stages`，前端不硬编码阶段清单；
 * 服务端 `stage_state` 为唯一阶段事实来源，本模块只做展示派生与交互门禁。
 */
import type { StageDefinition, StageState, ThreadMessage } from '@/api/client';

export type StageStatus = 'current' | 'done' | 'skipped' | 'viewing' | 'invalid' | 'locked';

/** 阶段在 `stages` 中的下标；不存在返回 -1。 */
export function stageIndex(stages: StageDefinition[], stageId: string): number {
  return stages.findIndex((stage) => stage.id === stageId);
}

/** 紧邻下一阶段的 id；最终阶段或不存在返回 null。 */
export function nextStageOf(stages: StageDefinition[], stageId: string): string | null {
  const idx = stageIndex(stages, stageId);
  if (idx < 0 || idx + 1 >= stages.length) return null;
  return stages[idx + 1].id;
}

/** 按 id 查阶段定义；不存在返回 undefined。 */
export function findStage(stages: StageDefinition[], stageId: string): StageDefinition | undefined {
  return stages.find((stage) => stage.id === stageId);
}

/**
 * 阶段条状态（优先级固定）：invalid → viewing → current → skipped/done → locked。
 * skipped ⊆ done（服务端归一保证），已跳过的已完成阶段优先展示「已跳过」。
 */
export function stageStatusOf(
  stage: StageDefinition,
  state: StageState,
  viewingStage: string | null,
  stages: StageDefinition[],
): StageStatus {
  if (state.invalidated_stages.includes(stage.id)) return 'invalid';
  if (viewingStage === stage.id) return 'viewing';
  if (state.current_stage === stage.id) return 'current';
  const currentIdx = stageIndex(stages, state.current_stage);
  const idx = stageIndex(stages, stage.id);
  const beforeCurrent = idx >= 0 && currentIdx >= 0 && idx < currentIdx;
  if (beforeCurrent || state.done_stages.includes(stage.id)) {
    return state.skipped_stages?.includes(stage.id) ? 'skipped' : 'done';
  }
  return 'locked';
}

/** 输入与发送锁定条件：查看态 / 未开始本阶段对话 / 本阶段已导出结束。 */
export function isInputLocked(state: StageState, viewingStage: string | null): boolean {
  return viewingStage !== null || !state.intro_shown || state.exported_current;
}

/** 消息是否可作为选中对象（仅未删除的助手消息）。 */
export function canToggleSelect(msg: ThreadMessage | undefined, viewingStage: string | null): boolean {
  if (!msg || viewingStage !== null) return false;
  return msg.role === 'assistant' && !msg.deleted_at;
}

/** 当前选中下标是否指向有效助手消息（存在、未删除、有正文）。 */
export function isSelectionValid(messages: ThreadMessage[], selectedIndex: number | null): boolean {
  if (selectedIndex === null || selectedIndex < 0 || selectedIndex >= messages.length) return false;
  const msg = messages[selectedIndex];
  return !!msg && msg.role === 'assistant' && !msg.deleted_at && !!msg.content.trim();
}

/** 验证可用：非查看态且存在有效选中（不依赖 intro_shown / 阶段状态）。 */
export function canValidate(
  selectedIndex: number | null,
  messages: ThreadMessage[],
  viewingStage: string | null,
): boolean {
  return viewingStage === null && isSelectionValid(messages, selectedIndex);
}

/** 导出可用：非查看态、已开始本阶段、未导出结束、非提交中、且存在有效选中。 */
export function canExport(
  state: StageState,
  viewingStage: string | null,
  selectedIndex: number | null,
  messages: ThreadMessage[],
  sending: boolean,
  exporting: boolean,
): boolean {
  if (viewingStage !== null || !state.intro_shown || state.exported_current) return false;
  if (sending || exporting) return false;
  return isSelectionValid(messages, selectedIndex);
}

/** 跳过可用：非查看态、非提交中、且存在下一阶段（不要求已开始或已导出——跳过即放弃本阶段确认）。 */
export function canSkip(state: StageState | null, viewingStage: string | null, busy: boolean, stages: StageDefinition[]): boolean {
  if (!state || viewingStage !== null || busy) return false;
  return nextStageOf(stages, state.current_stage) !== null;
}

/** 目标阶段之后的全部阶段定义（修改确认弹窗逐一列出失效阶段）。 */
export function laterStages(stages: StageDefinition[], stageId: string): StageDefinition[] {
  const idx = stageIndex(stages, stageId);
  if (idx < 0) return [];
  return stages.slice(idx + 1);
}
