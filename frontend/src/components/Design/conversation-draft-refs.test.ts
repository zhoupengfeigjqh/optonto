/**
 * 引用本体现有 AI 初稿草稿的纯逻辑单测（方案 B，章程 III：抽出即须进门禁）。
 *
 * 锁住三条约定：
 * 1. 单选下拉 value = run_id，label 按 display_name → name → 占位兜底；
 * 2. 不可引用项置灰且带后端原因，空 run_id 与重复项被剔除；
 * 3. 「原草稿已不存在」只有在候选清单可判定时才成立（缺省不误判）。
 */
import { describe, it, expect } from 'vitest';
import type { DraftRefCandidate, DraftRefSnapshot } from '@/api/ontology-refs';
import { formatSnapshotTime } from './conversation-ontology-refs';
import {
  DRAFT_REF_EMPTY_TEXT, DRAFT_REF_HINT_TEXT, DRAFT_REF_LOAD_FAILED_TEXT,
  formatDraftSnapshotTime, isDraftMissing, toDraftSelectOptions,
} from './conversation-draft-refs';

const candidate = (over: Partial<DraftRefCandidate> = {}): DraftRefCandidate => ({
  run_id: 'run-1',
  name: '入库草稿',
  display_name: '入库草稿',
  topic: '入库流程',
  created_at: '2026-12-01T02:03:00.000Z',
  status: 'succeeded',
  delivery_status: 'passed_auto',
  delivery_label: '自动校验通过',
  question_count: 3,
  parent_run_id: null,
  referenceable: true,
  skip_reason: null,
  ...over,
});

const snapshot = (over: Partial<DraftRefSnapshot> = {}): DraftRefSnapshot => ({
  snapshot_at: '2026-12-29T06:00:00.000Z',
  max_tokens: 8000,
  token_estimate: 512,
  run_id: 'run-1',
  name: '入库草稿',
  display_name: '入库草稿',
  created_at: '2026-12-01T02:03:00.000Z',
  counts: { concepts: 2, attributes: 5, relations: 1, constraints: 1, cqs: 2 },
  prompt_text: '=== 本体草稿参考（参考建议，非硬约束）===',
  ...over,
});

describe('toDraftSelectOptions', () => {
  it('uses run_id as value and display_name as label, carrying render data', () => {
    const [option] = toDraftSelectOptions([candidate()]);
    expect(option).toEqual({
      value: 'run-1',
      label: '入库草稿',
      disabled: false,
      reason: undefined,
      delivery_label: '自动校验通过',
      created_at: '2026-12-01T02:03:00.000Z',
      question_count: 3,
    });
  });

  it('falls back to name then placeholder when display_name is empty', () => {
    const options = toDraftSelectOptions([
      candidate({ display_name: '', name: '显式名' }),
      candidate({ run_id: 'run-2', display_name: '', name: '' }),
    ]);
    expect(options.map(o => o.label)).toEqual(['显式名', '（未命名草稿）']);
  });

  it('marks unreferenceable options disabled with backend reason', () => {
    const [option] = toDraftSelectOptions([
      candidate({ referenceable: false, skip_reason: '草稿尚未生成完成' }),
    ]);
    expect(option.disabled).toBe(true);
    expect(option.reason).toBe('草稿尚未生成完成');
  });

  it('drops entries without run_id and deduplicates repeated run_id', () => {
    const options = toDraftSelectOptions([
      candidate({ run_id: '' }),
      candidate(),
      candidate({ display_name: '重复项' }),
      candidate({ run_id: 'run-2', display_name: '第二份' }),
    ]);
    expect(options.map(o => o.value)).toEqual(['run-1', 'run-2']);
    expect(options[0].label).toBe('入库草稿');
  });

  it('treats null skip_reason as undefined', () => {
    const [option] = toDraftSelectOptions([candidate({ referenceable: false, skip_reason: null })]);
    expect(option.disabled).toBe(true);
    expect(option.reason).toBeUndefined();
  });
});

describe('isDraftMissing', () => {
  it('does not judge when candidate run ids are unknown', () => {
    expect(isDraftMissing(snapshot(), undefined)).toBe(false);
  });

  it('reports missing when snapshot run_id is absent from candidates', () => {
    expect(isDraftMissing(snapshot(), new Set(['run-2']))).toBe(true);
  });

  it('is not missing when snapshot run_id still exists', () => {
    expect(isDraftMissing(snapshot(), new Set(['run-1', 'run-2']))).toBe(false);
  });
});

describe('copy and time formatting', () => {
  it('exposes hint / empty / failure copy', () => {
    expect(DRAFT_REF_HINT_TEXT).toContain('非硬约束');
    expect(DRAFT_REF_HINT_TEXT).toContain('原始 CQ');
    expect(DRAFT_REF_EMPTY_TEXT).toContain('暂无可用');
    expect(DRAFT_REF_LOAD_FAILED_TEXT).toContain('失败');
  });

  it('reuses the shared snapshot time formatter', () => {
    expect(formatDraftSnapshotTime).toBe(formatSnapshotTime);
    const iso = new Date(2026, 11, 29, 9, 7).toISOString();
    expect(formatDraftSnapshotTime(iso)).toBe('2026-12-29 09:07');
  });
});
