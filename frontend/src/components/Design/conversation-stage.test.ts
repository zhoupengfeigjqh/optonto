/**
 * 阶段派生状态纯函数单测（spec 018 / T015）。
 *
 * 覆盖：5 种阶段条状态优先级、输入锁定条件、选中/验证/导出可用条件、后续阶段列表。
 */
import { describe, it, expect } from 'vitest';
import type { StageDefinition, StageState, ThreadMessage } from '@/api/client';
import {
  canExport, canSkip, canToggleSelect, canValidate, findStage, isInputLocked, isSelectionValid,
  laterStages, nextStageOf, stageIndex, stageStatusOf,
} from './conversation-stage';

const stage = (id: string): StageDefinition => ({
  id, name: `${id}名称`, unit: '单元划分', goal: '要做啥', entry: '进入条件', exit: '退出条件',
});
const STAGES = ['阶段0', '阶段1A', '阶段1B', '阶段2A', '阶段2B'].map(stage);

const state = (over: Partial<StageState> = {}): StageState => ({
  current_stage: '阶段1B',
  done_stages: ['阶段0', '阶段1A'],
  invalidated_stages: [],
  intro_shown: true,
  exported_current: false,
  revision: 1,
  ...over,
});

const msg = (over: Partial<ThreadMessage> = {}): ThreadMessage => ({
  role: 'assistant', content: '助手回复', timestamp: '', ...over,
});

describe('阶段定位辅助函数', () => {
  it('stageIndex / findStage / nextStageOf', () => {
    expect(stageIndex(STAGES, '阶段1A')).toBe(1);
    expect(stageIndex(STAGES, '不存在')).toBe(-1);
    expect(findStage(STAGES, '阶段2A')?.name).toBe('阶段2A名称');
    expect(findStage(STAGES, '不存在')).toBeUndefined();
    expect(nextStageOf(STAGES, '阶段1A')).toBe('阶段1B');
    expect(nextStageOf(STAGES, '阶段2B')).toBeNull();
    expect(nextStageOf(STAGES, '不存在')).toBeNull();
    expect(laterStages(STAGES, '阶段1A').map((s) => s.id)).toEqual(['阶段1B', '阶段2A', '阶段2B']);
    expect(laterStages(STAGES, '阶段2B')).toEqual([]);
    expect(laterStages(STAGES, '不存在')).toEqual([]);
  });
});

describe('stageStatusOf 状态优先级', () => {
  const at = (id: string) => STAGES.find((s) => s.id === id) as StageDefinition;

  it('invalid 优先于 viewing / current / done', () => {
    const s = state({ invalidated_stages: ['阶段1A', '阶段1B'] });
    expect(stageStatusOf(at('阶段1A'), s, '阶段1A', STAGES)).toBe('invalid');
    expect(stageStatusOf(at('阶段1B'), s, null, STAGES)).toBe('invalid');
  });

  it('viewing 优先于 current 与 done', () => {
    expect(stageStatusOf(at('阶段1A'), state(), '阶段1A', STAGES)).toBe('viewing');
    expect(stageStatusOf(at('阶段1B'), state(), '阶段1B', STAGES)).toBe('viewing');
  });

  it('current 优先于 done', () => {
    const s = state({ done_stages: ['阶段0', '阶段1A', '阶段1B'] });
    expect(stageStatusOf(at('阶段1B'), s, null, STAGES)).toBe('current');
  });

  it('done：位于当前阶段之前或已登记在 done_stages', () => {
    const s = state({ done_stages: [] });
    expect(stageStatusOf(at('阶段0'), s, null, STAGES)).toBe('done');
    const withDone = state({ done_stages: ['阶段0', '阶段1A', '阶段2A'] });
    expect(stageStatusOf(at('阶段2A'), withDone, null, STAGES)).toBe('done');
  });

  it('skipped：已完成的阶段若登记在 skipped_stages 则展示「已跳过」', () => {
    const s = state({ skipped_stages: ['阶段0', '阶段1A'] });
    expect(stageStatusOf(at('阶段0'), s, null, STAGES)).toBe('skipped');
    expect(stageStatusOf(at('阶段1A'), s, null, STAGES)).toBe('skipped');
    // viewing / current / invalid 仍优先于 skipped
    expect(stageStatusOf(at('阶段0'), s, '阶段0', STAGES)).toBe('viewing');
    const sCurrent = state({
      current_stage: '阶段0', done_stages: ['阶段0', '阶段1A'], skipped_stages: ['阶段0'],
    });
    expect(stageStatusOf(at('阶段0'), sCurrent, null, STAGES)).toBe('current');
    // 无 skipped_stages 字段的存量状态按 done 处理
    expect(stageStatusOf(at('阶段0'), state(), null, STAGES)).toBe('done');
  });

  it('locked：当前阶段之后且未完成', () => {
    expect(stageStatusOf(at('阶段2A'), state(), null, STAGES)).toBe('locked');
    expect(stageStatusOf(at('阶段2B'), state(), null, STAGES)).toBe('locked');
    expect(stageStatusOf(stage('未知阶段'), state(), null, STAGES)).toBe('locked');
  });
});

describe('isInputLocked', () => {
  it('查看态 / 未开始本阶段 / 本阶段已导出时锁定，否则解锁', () => {
    expect(isInputLocked(state(), null)).toBe(false);
    expect(isInputLocked(state(), '阶段1A')).toBe(true);
    expect(isInputLocked(state({ intro_shown: false }), null)).toBe(true);
    expect(isInputLocked(state({ exported_current: true }), null)).toBe(true);
  });
});

describe('canToggleSelect', () => {
  it('仅未删除的助手消息可在非查看态选中', () => {
    expect(canToggleSelect(msg(), null)).toBe(true);
    expect(canToggleSelect(msg(), '阶段1A')).toBe(false);
    expect(canToggleSelect(undefined, null)).toBe(false);
    expect(canToggleSelect(msg({ role: 'user' }), null)).toBe(false);
    expect(canToggleSelect(msg({ deleted_at: '2026-12-01T00:00:00Z' }), null)).toBe(false);
  });
});

describe('isSelectionValid', () => {
  it('只接受存在的未删除且有正文的助手消息', () => {
    const messages = [
      msg({ role: 'user', content: '问题' }),
      msg(),
      msg({ deleted_at: '2026-12-01T00:00:00Z' }),
      msg({ content: '   ' }),
    ];
    expect(isSelectionValid(messages, null)).toBe(false);
    expect(isSelectionValid(messages, -1)).toBe(false);
    expect(isSelectionValid(messages, messages.length)).toBe(false);
    expect(isSelectionValid(messages, 0)).toBe(false);
    expect(isSelectionValid(messages, 1)).toBe(true);
    expect(isSelectionValid(messages, 2)).toBe(false);
    expect(isSelectionValid(messages, 3)).toBe(false);
  });
});

describe('canValidate', () => {
  it('只看有效选中且非查看态，不依赖阶段状态', () => {
    const messages = [msg()];
    expect(canValidate(0, messages, null)).toBe(true);
    expect(canValidate(0, messages, '阶段1A')).toBe(false);
    expect(canValidate(null, messages, null)).toBe(false);
    expect(canValidate(3, messages, null)).toBe(false);
  });
});

describe('canExport', () => {
  const messages = [msg()];

  it('需要非查看态、已开始本阶段、未导出、非提交中且有有效选中', () => {
    expect(canExport(state(), null, 0, messages, false, false)).toBe(true);
    expect(canExport(state(), '阶段1A', 0, messages, false, false)).toBe(false);
    expect(canExport(state({ intro_shown: false }), null, 0, messages, false, false)).toBe(false);
    expect(canExport(state({ exported_current: true }), null, 0, messages, false, false)).toBe(false);
    expect(canExport(state(), null, 0, messages, true, false)).toBe(false);
    expect(canExport(state(), null, 0, messages, false, true)).toBe(false);
    expect(canExport(state(), null, null, messages, false, false)).toBe(false);
    expect(canExport(state(), null, 5, messages, false, false)).toBe(false);
  });
});

describe('canSkip', () => {
  it('需要非查看态、非提交中且存在下一阶段；不要求已开始或已导出', () => {
    expect(canSkip(state(), null, false, STAGES)).toBe(true);
    expect(canSkip(state({ intro_shown: false }), null, false, STAGES)).toBe(true);
    expect(canSkip(state({ exported_current: true }), null, false, STAGES)).toBe(true);
    expect(canSkip(state(), '阶段1A', false, STAGES)).toBe(false);
    expect(canSkip(state(), null, true, STAGES)).toBe(false);
    expect(canSkip(null, null, false, STAGES)).toBe(false);
    // 最终阶段无下一阶段 → 不可跳过
    const finalState = state({
      current_stage: '阶段2B', done_stages: ['阶段0', '阶段1A', '阶段1B', '阶段2A', '阶段2B'],
    });
    expect(canSkip(finalState, null, false, STAGES)).toBe(false);
  });
});
