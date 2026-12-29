/**
 * 人机定稿「引用本体草稿」的纯逻辑（方案 B）—— 无 React 依赖，可穷举单测。
 *
 * 职责边界：候选 → 下拉选项、缺失草稿判定、文案常量；
 * 提取、体量上限与可引用性判定全部以后端为准，前端不写第二套规则。
 */
import type { DraftRefCandidate, DraftRefSnapshot } from '@/api/ontology-refs';
import { formatSnapshotTime } from './conversation-ontology-refs';

export const DRAFT_REF_EMPTY_TEXT = '当前本体暂无可用的 AI 初稿草稿';
export const DRAFT_REF_LOAD_FAILED_TEXT = '加载可引用草稿失败';
export const DRAFT_REF_HINT_TEXT = '草稿（含原始 CQ）仅供本次定稿参考（非硬约束）；创建时定格为快照，草稿后续变化不影响本定稿';

export interface DraftSelectOption {
  value: string;
  label: string;
  disabled: boolean;
  reason?: string;
  delivery_label: string | null;
  created_at: string;
  question_count: number;
}

/** 候选清单 → 单选下拉选项（value = run_id，不可引用项置灰并带原因）。 */
export function toDraftSelectOptions(candidates: readonly DraftRefCandidate[]): DraftSelectOption[] {
  const seen = new Set<string>();
  const options: DraftSelectOption[] = [];
  for (const candidate of candidates) {
    if (!candidate.run_id || seen.has(candidate.run_id)) continue;
    seen.add(candidate.run_id);
    options.push({
      value: candidate.run_id,
      label: candidate.display_name || candidate.name || '（未命名草稿）',
      disabled: !candidate.referenceable,
      reason: candidate.skip_reason ?? undefined,
      delivery_label: candidate.delivery_label,
      created_at: candidate.created_at,
      question_count: candidate.question_count,
    });
  }
  return options;
}

/** 快照中的草稿是否已被删除（候选清单里找不到即视为已删除）。 */
export function isDraftMissing(
  snapshot: DraftRefSnapshot,
  candidateRunIds?: ReadonlySet<string>,
): boolean {
  return Boolean(candidateRunIds) && !candidateRunIds!.has(snapshot.run_id);
}

export const formatDraftSnapshotTime = formatSnapshotTime;
