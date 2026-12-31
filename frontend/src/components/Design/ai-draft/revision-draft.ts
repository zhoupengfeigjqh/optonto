/** 事后修改（人工排除）草稿状态与校验纯逻辑（与 core 校验口径一致，无 React 依赖）。 */
import {
  EXCLUSION_REASON_LABELS,
  LOCKED_ORIGINS,
  MAX_EXCLUSIONS,
  MAX_EXCLUSION_NOTE,
} from './constants';
import type { ExclusionInput } from './api';
import type { Conflict, ConflictCandidate } from './types';

export interface ExclusionDraftState {
  selected: boolean;
  reason: string;
  note: string;
}

export type ExclusionDrafts = Record<string, ExclusionDraftState>;

export const EMPTY_EXCLUSION_DRAFT: ExclusionDraftState = { selected: false, reason: '', note: '' };

/** 冲突候选（单条候选在前，组内公理去重补充）。 */
export function conflictCandidates(conflict?: Conflict | null): ConflictCandidate[] {
  const rows: ConflictCandidate[] = [];
  const seen = new Set<string>();
  const push = (item?: ConflictCandidate | null) => {
    if (!item?.signature || seen.has(item.signature)) return;
    seen.add(item.signature);
    rows.push(item);
  };
  for (const item of conflict?.candidates || []) push(item);
  for (const group of conflict?.groups || []) {
    for (const item of group?.axioms || []) push(item);
  }
  return rows;
}

export function isLockedCandidate(candidate: ConflictCandidate): boolean {
  return candidate.locked === true || LOCKED_ORIGINS.includes(candidate.origin || '');
}

export function draftFor(drafts: ExclusionDrafts, signature: string): ExclusionDraftState {
  return drafts[signature] || EMPTY_EXCLUSION_DRAFT;
}

export function setExclusionSelected(
  drafts: ExclusionDrafts,
  signature: string,
  selected: boolean,
): ExclusionDrafts {
  const current = draftFor(drafts, signature);
  return { ...drafts, [signature]: { ...current, selected } };
}

export function setExclusionReason(
  drafts: ExclusionDrafts,
  signature: string,
  reason: string,
): ExclusionDrafts {
  const current = draftFor(drafts, signature);
  return { ...drafts, [signature]: { ...current, reason } };
}

export function setExclusionNote(
  drafts: ExclusionDrafts,
  signature: string,
  note: string,
): ExclusionDrafts {
  const current = draftFor(drafts, signature);
  return { ...drafts, [signature]: { ...current, note } };
}

export function selectedSignatures(conflict: Conflict | null | undefined, drafts: ExclusionDrafts): string[] {
  return conflictCandidates(conflict)
    .map((item) => item.signature)
    .filter((signature) => draftFor(drafts, signature).selected);
}

export function hasDirtyExclusions(conflict: Conflict | null | undefined, drafts: ExclusionDrafts): boolean {
  return selectedSignatures(conflict, drafts).length > 0;
}

/** 返回首个校验错误文案；无错误返回 null。 */
export function validateExclusionDraft(
  conflict: Conflict | null | undefined,
  drafts: ExclusionDrafts,
): string | null {
  const selected = selectedSignatures(conflict, drafts);
  if (selected.length > MAX_EXCLUSIONS) return `单次最多排除 ${MAX_EXCLUSIONS} 条公理`;
  for (const signature of selected) {
    const draft = draftFor(drafts, signature);
    if (!draft.reason) return '请为已选公理选择排除原因';
    if (draft.note.trim().length > MAX_EXCLUSION_NOTE) {
      return `排除说明不能超过 ${MAX_EXCLUSION_NOTE} 字符`;
    }
    if (draft.reason === 'other' && !draft.note.trim()) return '排除原因为「其他」时请填写说明';
  }
  return null;
}

export function buildExclusionPayload(
  conflict: Conflict | null | undefined,
  drafts: ExclusionDrafts,
): ExclusionInput[] {
  return selectedSignatures(conflict, drafts).map((signature) => {
    const draft = draftFor(drafts, signature);
    const note = draft.note.trim();
    return { signature, reason: draft.reason, ...(note ? { note } : {}) };
  });
}

/** 仅陈述事实：已选数量、剩余候选、将重编译复检与可能仍需继续处理。 */
export function summarizeExclusionImpact(
  conflict: Conflict | null | undefined,
  drafts: ExclusionDrafts,
): string {
  const total = conflictCandidates(conflict).length;
  const selected = selectedSignatures(conflict, drafts).length;
  return `已选 ${selected} 条，剩余候选 ${Math.max(total - selected, 0)} 条；生成新稿将重新编译并复检，可能仍需继续处理。`;
}

/** 合并规则变更与排除项为同一份变更摘要。 */
export function buildChangeSummary(
  ruleChanges: string[],
  conflict: Conflict | null | undefined,
  drafts: ExclusionDrafts,
): string[] {
  const rows = [...ruleChanges];
  for (const candidate of conflictCandidates(conflict)) {
    if (!draftFor(drafts, candidate.signature).selected) continue;
    const draft = draftFor(drafts, candidate.signature);
    const label = EXCLUSION_REASON_LABELS[draft.reason] || draft.reason || '未选原因';
    const note = draft.note.trim() ? `；说明：${draft.note.trim()}` : '';
    rows.push(`排除公理：${candidate.text || candidate.signature}（${label}${note}）`);
  }
  return rows;
}
