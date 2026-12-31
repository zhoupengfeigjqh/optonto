import { describe, expect, it } from 'vitest';
import {
  buildChangeSummary,
  buildExclusionPayload,
  conflictCandidates,
  draftFor,
  hasDirtyExclusions,
  isLockedCandidate,
  selectedSignatures,
  setExclusionNote,
  setExclusionReason,
  setExclusionSelected,
  summarizeExclusionImpact,
  validateExclusionDraft,
} from './revision-draft';
import type { Conflict } from './types';

const CONFLICT: Conflict = {
  code: 'inconsistent',
  complete: true,
  detail: '',
  candidates: [
    { signature: 'sig-1', text: '订单 ⊑ ∀产生.排产任务', locked: true, origin: 'user_question' },
    { signature: 'sig-2', text: '订单 ⊑ ∃产生.排产任务', origin: 'ai_inferred' },
  ],
  groups: [
    { group_id: 'g-1', axioms: [{ signature: 'sig-2', text: '重复候选' }, { signature: 'sig-3', text: '第三条' }] },
  ],
};

describe('revision-draft 纯逻辑', () => {
  it('候选按签名去重并保持候选在前、组内补充在后', () => {
    expect(conflictCandidates(CONFLICT).map((item) => item.signature)).toEqual([
      'sig-1',
      'sig-2',
      'sig-3',
    ]);
    expect(conflictCandidates(null)).toEqual([]);
    expect(conflictCandidates({ groups: [{ axioms: [{ signature: '' }] }] })).toEqual([]);
  });

  it('锁定判定覆盖 locked 与来源标签', () => {
    expect(isLockedCandidate({ signature: 'a', locked: true })).toBe(true);
    expect(isLockedCandidate({ signature: 'a', origin: 'user_question' })).toBe(true);
    expect(isLockedCandidate({ signature: 'a', origin: 'user_confirmed' })).toBe(true);
    expect(isLockedCandidate({ signature: 'a', origin: 'ai_inferred' })).toBe(false);
  });

  it('草稿选择/原因/说明相互独立且不修改原对象', () => {
    const base = {};
    const selected = setExclusionSelected(base, 'sig-1', true);
    expect(base).toEqual({});
    expect(selected).toEqual({ 'sig-1': { selected: true, reason: '', note: '' } });
    const withReason = setExclusionReason(selected, 'sig-1', 'wrong_source');
    expect(withReason['sig-1']).toEqual({ selected: true, reason: 'wrong_source', note: '' });
    const withNote = setExclusionNote(withReason, 'sig-1', '来源文档过期');
    expect(withNote['sig-1'].note).toBe('来源文档过期');
    expect(draftFor(withNote, 'missing')).toEqual({ selected: false, reason: '', note: '' });
    expect(selectedSignatures(CONFLICT, withNote)).toEqual(['sig-1']);
    expect(hasDirtyExclusions(CONFLICT, withNote)).toBe(true);
    expect(hasDirtyExclusions(CONFLICT, {})).toBe(false);
    expect(selectedSignatures(null, withNote)).toEqual([]);
  });

  it('校验未选原因、other 无说明、超长与超量', () => {
    let drafts = setExclusionSelected({}, 'sig-1', true);
    expect(validateExclusionDraft(CONFLICT, drafts)).toBe('请为已选公理选择排除原因');
    drafts = setExclusionReason(drafts, 'sig-1', 'other');
    expect(validateExclusionDraft(CONFLICT, drafts)).toBe('排除原因为「其他」时请填写说明');
    drafts = setExclusionNote(drafts, 'sig-1', '   ');
    expect(validateExclusionDraft(CONFLICT, drafts)).toBe('排除原因为「其他」时请填写说明');
    drafts = setExclusionNote(drafts, 'sig-1', 'x'.repeat(501));
    expect(validateExclusionDraft(CONFLICT, drafts)).toBe('排除说明不能超过 500 字符');
    drafts = setExclusionNote(drafts, 'sig-1', '保留评估');
    expect(validateExclusionDraft(CONFLICT, drafts)).toBeNull();
    const over: Record<string, { selected: boolean; reason: string; note: string }> = {};
    const many: Conflict = {
      candidates: Array.from({ length: 21 }, (_, i) => ({
        signature: `s${i}`,
        text: `公理 ${i}`,
        locked: false,
      })),
    };
    for (let i = 0; i < 21; i += 1) {
      over[`s${i}`] = { selected: true, reason: 'wrong_source', note: '' };
    }
    expect(validateExclusionDraft(many, over)).toBe('单次最多排除 20 条公理');
    expect(validateExclusionDraft(null, over)).toBeNull();
  });

  it('载荷按候选顺序生成并裁剪说明；摘要合并规则与排除', () => {
    let drafts = setExclusionSelected({}, 'sig-2', true);
    drafts = setExclusionReason(drafts, 'sig-2', 'modeling_error');
    drafts = setExclusionNote(drafts, 'sig-2', '  关系建反  ');
    drafts = setExclusionSelected(drafts, 'sig-1', true);
    drafts = setExclusionReason(drafts, 'sig-1', 'business_changed');
    expect(buildExclusionPayload(CONFLICT, drafts)).toEqual([
      { signature: 'sig-1', reason: 'business_changed' },
      { signature: 'sig-2', reason: 'modeling_error', note: '关系建反' },
    ]);
    expect(buildExclusionPayload(null, drafts)).toEqual([]);
    expect(summarizeExclusionImpact(CONFLICT, drafts)).toBe(
      '已选 2 条，剩余候选 1 条；生成新稿将重新编译并复检，可能仍需继续处理。',
    );
    expect(summarizeExclusionImpact(null, {})).toBe(
      '已选 0 条，剩余候选 0 条；生成新稿将重新编译并复检，可能仍需继续处理。',
    );
    expect(buildChangeSummary(['CQ1：规则变更'], CONFLICT, drafts)).toEqual([
      'CQ1：规则变更',
      '排除公理：订单 ⊑ ∀产生.排产任务（业务已变更）',
      '排除公理：订单 ⊑ ∃产生.排产任务（建模错误；说明：关系建反）',
    ]);
    const noReason = { 'sig-1': { selected: true, reason: '', note: '' } };
    expect(buildChangeSummary([], { candidates: CONFLICT.candidates }, noReason)).toEqual([
      '排除公理：订单 ⊑ ∀产生.排产任务（未选原因）',
    ]);
  });
});
