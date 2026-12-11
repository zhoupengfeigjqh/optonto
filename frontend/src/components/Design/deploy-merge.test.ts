/**
 * 部署体检文案单测（章程 III：纯逻辑抽出即须覆盖）。
 *
 * 锁住三条：
 * 1. 没有丢弃/问题时返回空串（调用方据此决定是否渲染提示）；
 * 2. 总数必须等于各项之和（曾出现「明细正确但总数取错索引」的写法）；
 * 3. 未知 section 回退原始 key，不吞掉信息。
 */
import { describe, it, expect } from 'vitest';
import { formatMergeSkipped, formatValidationIssues } from './deploy-merge';

describe('formatMergeSkipped', () => {
  it('无统计或全为 0 时返回空串', () => {
    expect(formatMergeSkipped(undefined)).toBe('');
    expect(formatMergeSkipped(null)).toBe('');
    expect(formatMergeSkipped({})).toBe('');
    expect(formatMergeSkipped({ concepts: 0, behaviors: 0 })).toBe('');
  });

  it('单项丢弃：总额与明细一致', () => {
    const text = formatMergeSkipped({ concepts: 2 });
    expect(text).toContain('丢弃了 2 个同名条目');
    expect(text).toContain('概念 2');
  });

  it('多项丢弃：总额为各项之和（不是取错索引的值）', () => {
    const text = formatMergeSkipped({ concepts: 2, behaviors: 3 });
    expect(text).toContain('丢弃了 5 个同名条目');
    expect(text).toContain('概念 2');
    expect(text).toContain('行为 3');
  });

  it('0 值项不出现在明细里，也不影响总额', () => {
    const text = formatMergeSkipped({ concepts: 0, rules: 1 });
    expect(text).toContain('丢弃了 1 个同名条目');
    expect(text).not.toContain('概念');
    expect(text).toContain('规则 1');
  });

  it('未知 section 回退原始 key', () => {
    expect(formatMergeSkipped({ unknown_section: 1 })).toContain('unknown_section 1');
  });
});

describe('formatValidationIssues', () => {
  it('无问题时返回空串', () => {
    expect(formatValidationIssues(undefined)).toBe('');
    expect(formatValidationIssues(null)).toBe('');
    expect(formatValidationIssues([])).toBe('');
  });

  it('列出条数与明细', () => {
    const text = formatValidationIssues([
      { section: 'behaviors', name: 'CreateOrder', message: '引用的概念不存在' },
    ]);
    expect(text).toContain('存在 1 处校验问题');
    expect(text).toContain('行为「CreateOrder」引用的概念不存在');
  });

  it('超过 3 条折叠为「等 N 处」', () => {
    const issues = Array.from({ length: 5 }, (_, i) => ({
      section: 'concepts',
      name: `C${i}`,
      message: '命名不合规',
    }));
    const text = formatValidationIssues(issues);
    expect(text).toContain('存在 5 处校验问题');
    expect(text).toContain('等 5 处');
  });
});
