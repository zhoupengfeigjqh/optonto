import { describe, expect, it } from 'vitest';
import {
  buildSummaryText, checkGlyph, checkKindLabel, claroLabel, colKey, colLabel, deliveryMeta, durShort, eventMeta,
  eventSeverity, flagLabel, fmtClock, fmtDateTime, fmtDur, formatBytes, isActiveStatus, latestCheck,
  latestChecks, modeLabel, modeTagClass, providerLabel, runBanner, scopeSummary,
  stageLabel, stageStateLabel, statusDotClass, statusShortLabel, toolLabel,
  toolRunsForMatrix,
} from './format';
import type { Check, Snapshot } from './types';


describe('format 基础格式化', () => {
  it('格式化时间、耗时与字节数', () => {
    expect(fmtDateTime(null)).toBe('');
    expect(fmtClock(undefined)).toBe('');
    expect(fmtDateTime('2026-12-26T09:08:07')).toContain('2026-12-26');
    expect(fmtClock('2026-12-26T09:08:07')).toBe('09:08:07');
    expect(fmtDateTime('bad-value')).toBe('bad-value');
    expect(fmtDur(undefined)).toBe('');
    expect(fmtDur(500)).toBe('500 ms');
    expect(fmtDur(1500)).toBe('1.5 s');
    expect(durShort(999)).toBe('999ms');
    expect(durShort(2300)).toBe('2.3s');
    expect(formatBytes(null)).toBe('');
    expect(formatBytes(512)).toBe('512 B');
    expect(formatBytes(2048)).toBe('2.0 KB');
    expect(formatBytes(2 * 1024 * 1024)).toBe('2.0 MB');
  });

  it('映射标签与状态', () => {
    expect(modeLabel(null)).toBe('标准');
    expect(modeLabel('fast')).toBe('快速');
    expect(modeLabel('unknown')).toBe('unknown');
    expect(providerLabel('online')).toBe('在线 API');
    expect(providerLabel('other')).toBe('other');
    expect(providerLabel('')).toBe('');
    expect(stageLabel('terms')).toBe('术语精炼');
    expect(stageLabel('custom')).toBe('custom');
    expect(toolLabel('oops_scan')).toBe('建模缺陷检查');
    expect(toolLabel('x')).toBe('x');
    expect(stageStateLabel('process')).toBe('进行中');
    expect(stageStateLabel('whatever')).toBe('whatever');
    expect(deliveryMeta('passed_auto').label).toBe('自动检查已通过');
    expect(deliveryMeta(null).tone).toBe('gray');
    expect(modeTagClass('fast')).toBe('purple');
    expect(modeTagClass('custom')).toBe('yellow');
    expect(modeTagClass(undefined)).toBe('blue');
    expect(modeTagClass('other')).toBe('gray');
  });

  it('CLaRO 展示：新编号带模板原文，T0 区分跳过/未匹配，历史值原样', () => {
    expect(claroLabel({ claRO: '42', claRO_text: '[EC1] 有哪些主要类型？' })).toBe('#42 · [EC1] 有哪些主要类型？');
    expect(claroLabel({ claRO: '42' })).toBe('#42');
    expect(claroLabel({ claRO: 'T0', claRO_reason: 'none' })).toBe('未匹配');
    expect(claroLabel({ claRO: 'T0', claRO_reason: 'atomic_disabled' })).toBe('跳过原子化');
    expect(claroLabel({ claRO: 'T2' })).toBe('T2');
    expect(claroLabel({ claRO: 'ro-1' })).toBe('ro-1');
    expect(claroLabel({})).toBe('—');
  });

  it('区分任务状态与交付结论标签', () => {
    expect(statusShortLabel({ status: 'queued' })).toBe('排队中');
    expect(statusShortLabel({ status: 'running' })).toBe('运行中');
    expect(statusShortLabel({ status: 'failed' })).toBe('运行失败');
    expect(statusShortLabel({ status: 'cancelled' })).toBe('已取消');
    expect(statusShortLabel({ status: 'succeeded', delivery_status: 'pending_review' })).toBe('待确认');
    expect(statusShortLabel({ status: 'succeeded', delivery_label: '自定义' })).toBe('自定义');
    expect(statusShortLabel({ status: 'succeeded', conclusion: '结论' })).toBe('结论');
    expect(statusShortLabel({ status: 'succeeded' })).toBe('已完成');
    expect(statusDotClass({ status: 'queued' })).toBe('run');
    expect(statusDotClass({ status: 'failed' })).toBe('bad');
    expect(statusDotClass({ status: 'cancelled' })).toBe('cancel');
    expect(statusDotClass({ status: 'succeeded', delivery_status: 'passed_auto' })).toBe('ok');
    expect(statusDotClass({ status: 'succeeded', delivery_status: 'pending_review' })).toBe('warn');
    expect(isActiveStatus('queued')).toBe(true);
    expect(isActiveStatus('running')).toBe(true);
    expect(isActiveStatus('succeeded')).toBe(false);
    expect(isActiveStatus(null)).toBe(false);
  });
});

describe('format 事件与检查映射', () => {
  it('映射事件标签、严重度与检查符号', () => {
    expect(eventMeta('run.finished')).toEqual(['完成', 'green']);
    expect(eventMeta('axiom.discarded')).toEqual(['丢弃', 'yellow']);
    expect(eventMeta('axiom.retry')).toEqual(['公理重试', 'yellow']);
    expect(eventMeta('axiom.repaired')).toEqual(['修复', 'green']);
    expect(eventMeta('axiom.repair.failed')).toEqual(['修复失败', 'yellow']);
    expect(eventMeta('unknown')).toEqual(['事件', 'gray']);
    expect(eventMeta(null)).toEqual(['事件', 'gray']);
    expect(eventSeverity('failed')).toBe('fail');
    expect(eventSeverity('fail')).toBe('fail');
    expect(eventSeverity('warn')).toBe('warn');
    expect(eventSeverity('warning')).toBe('warn');
    expect(eventSeverity('passed')).toBe('ok');
    expect(eventSeverity('ok')).toBe('ok');
    expect(eventSeverity('other')).toBe('');
    expect(checkGlyph('pass')).toBe('✓');
    expect(checkGlyph('fail')).toBe('✕');
    expect(checkGlyph('error')).toBe('⊘');
    expect(checkGlyph('skipped')).toBe('—');
    expect(checkGlyph('x')).toBe('·');
    expect(checkKindLabel('pass')).toBe('通过');
    expect(checkKindLabel('fail')).toBe('未通过');
    expect(checkKindLabel('error')).toBe('工具异常/不可用');
    expect(checkKindLabel('skipped')).toBe('未启用/跳过');
    expect(checkKindLabel('other')).toBe('other');
    expect(checkKindLabel(undefined)).toBe('');
  });

  it('计算矩阵列键与详情标签', () => {
    expect(colKey({ phase: 'loop', round: 1, attempt: 2 })).toBe('R1·2');
    expect(colKey({ phase: 'verify', round: 2, attempt: 1 })).toBe('V2');
    expect(colKey({ phase: 'final', round: 1, attempt: 1 })).toBe('F1');
    expect(colLabel('V2')).toBe('Verify 2');
    expect(colLabel('F1')).toBe('发布前复检 1');
    expect(colLabel('R2·1')).toBe('轮次 2·尝试 1');
    expect(colLabel('R1')).toBe('轮次 1·尝试 1');
    expect(colLabel('X')).toBe('X');
  });

  it('取每个工具最新检查并生成矩阵列', () => {
    const first: Check = { tool: 'syntax_check', kind: 'fail', round: 1, phase: 'loop', attempt: 1 };
    const second: Check = { tool: 'syntax_check', kind: 'pass', round: 2, phase: 'verify', attempt: 1 };
    const skipped: Check = { tool: 'themis_test', kind: 'skipped', round: 1, phase: 'loop', attempt: 1 };
    expect(latestChecks(null)).toEqual({});
    expect(Object.keys(latestChecks([first, skipped, second])).sort()).toEqual(['syntax_check', 'themis_test']);
    expect(latestCheck([first, second], 'syntax_check')?.kind).toBe('pass');
    expect(latestCheck(undefined, 'syntax_check')).toBeNull();
    expect(latestCheck([{ ...skipped, tool: '' } as unknown as Check], 'syntax_check')).toBeNull();
    const { keys, tools } = toolRunsForMatrix([first, second, skipped]);
    expect(keys).toEqual(['R1·1', 'V2']);
    expect(tools).toHaveLength(6);
    expect(toolRunsForMatrix(undefined).keys).toEqual([]);
  });

  it('把未解决标记转为中文说明', () => {
    expect(flagLabel('pending_confirmation')).toBe('存在待确认项');
    expect(flagLabel('missing_coverage')).toBe('部分问题覆盖不足');
    expect(flagLabel('test_failed')).toBe('存在未通过的测试');
    expect(flagLabel('no_valid_tests')).toBe('无有效测试');
    expect(flagLabel('needs_clarification')).toBe('需要澄清');
    expect(flagLabel('not_compliant')).toBe('未生成合规文件');
    expect(flagLabel('failed:oops_scan')).toBe('建模缺陷检查未通过');
    expect(flagLabel('missing:hermit_consistency')).toBe('逻辑一致性检查缺失');
    expect(flagLabel('tool_unavailable:themis_test')).toBe('本体测试不可用');
    expect(flagLabel('not_executed:themis_test')).toBe('本体测试未执行/跳过');
    expect(flagLabel('custom_flag')).toBe('custom_flag');
  });
});

describe('format 结论横幅与摘要', () => {
  const base: Snapshot = { run_id: 'run-1', status: 'succeeded' };

  it('按任务与交付状态生成横幅', () => {
    expect(runBanner({ ...base, status: 'queued', queue_position: 2 })?.title).toBe('排队中（队列第 2 位）');
    expect(runBanner({ ...base, status: 'queued' })?.title).toBe('排队中');
    expect(runBanner({ ...base, status: 'running' })?.title).toBe('生成中');
    const failed = runBanner({ ...base, status: 'failed', error: { message: '模型超时' } });
    expect(failed?.title).toBe('运行失败：模型超时');
    const failedByStage = runBanner({ ...base, status: 'failed', stages: [{ key: 'terms', status: 'error', detail: '抽取失败' }] });
    expect(failedByStage?.title).toBe('运行失败：抽取失败');
    expect(runBanner({ ...base, status: 'failed' })?.title).toBe('运行失败：流程异常中断');
    expect(runBanner({ ...base, status: 'cancelled' })?.title).toBe('已取消');
    expect(runBanner({ ...base, delivery_status: 'passed_auto' })?.tone).toBe('green');
    expect(runBanner({ ...base, delivery_status: 'pending_review' })?.title).toBe('初稿有待处理事项');
    expect(runBanner({ ...base, delivery_status: 'partial_checks' })?.title).toBe('已生成，部分检查未执行');
    expect(runBanner({ ...base, delivery_status: 'needs_clarification' })?.title).toBe('需要澄清');
    expect(runBanner({ ...base, delivery_status: 'not_compliant' })?.title).toBe('未生成合规文件');
    expect(runBanner(base)).toBeNull();
  });

  it('生成验证范围摘要', () => {
    const checks: Check[] = [
      { tool: 'syntax_check', kind: 'pass', round: 1, phase: 'final', attempt: 1 },
      { tool: 'tbox_guard', kind: 'pass', round: 1, phase: 'final', attempt: 1 },
      { tool: 'cq_coverage', kind: 'pass', round: 1, phase: 'final', attempt: 1 },
      { tool: 'hermit_consistency', kind: 'fail', summary: '不一致', round: 1, phase: 'final', attempt: 1 },
      { tool: 'oops_scan', kind: 'error', code: 'timeout', round: 1, phase: 'final', attempt: 1 },
    ];
    expect(scopeSummary(null)).toBe('技术检查通过：无；未执行/未验证：语法检查（未执行）、本体结构检查（未执行）、业务问题覆盖（未执行）、建模缺陷检查（未执行）、逻辑一致性检查（未执行）、本体测试（未执行）');
    const text = scopeSummary(checks);
    expect(text).toContain('技术检查通过：语法检查、本体结构检查、业务问题覆盖');
    expect(text).toContain('未通过：逻辑一致性检查');
    expect(text).toContain('未执行/未验证：建模缺陷检查（timeout）');
    expect(text).toContain('本体测试（未执行）');
    expect(scopeSummary([{ tool: 'oops_scan', kind: 'error', round: 1, phase: 'loop', attempt: 1 }])).toContain('建模缺陷检查（未执行）');
  });

  it('优先返回后端摘要，否则按题拼装摘要', () => {
    expect(buildSummaryText({ ...base, summary: '后端摘要' })).toBe('后端摘要');
    const text = buildSummaryText({
      ...base,
      status: 'succeeded',
      delivery_status: 'pending_review',
      provider: 'online',
      model: 'demo-model',
      checks: [{ tool: 'syntax_check', kind: 'pass', round: 1, phase: 'final', attempt: 1 }],
      questions: [
        {
          id: 'CQ1',
          text: '订单可以产生哪些排产任务？',
          decision_text: '允许暂时没有',
          pending_items: ['是否每张订单都必须产生排产任务'],
          coverage: { summary: '部分覆盖' },
          effective_tests: { summary: '1/1 通过' },
        },
        { id: '', text: '缺少编号的问题' },
      ],
    });
    expect(text).toContain('# AI 初稿摘要（仅供人机定稿参考，未部署）');
    expect(text).toContain('结论：待确认');
    expect(text).toContain('模型：demo-model（在线 API）');
    expect(text).toContain('验证范围：技术检查通过：语法检查');
    expect(text).toContain('CQ1：订单可以产生哪些排产任务？');
    expect(text).toContain('业务确认：允许暂时没有');
    expect(text).toContain('待确认：是否每张订单都必须产生排产任务');
    expect(text).toContain('覆盖：部分覆盖');
    expect(text).toContain('测试：1/1 通过');
    expect(text).toContain('CQ2：缺少编号的问题');
    expect(text).toContain('业务确认：无用户确认的变更');
    expect(text).toContain('覆盖：未评估');
    expect(text).toContain('测试：未执行');
  });
});


