import { describe, expect, it, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import RunView, { type RunViewProps } from './RunView';
import type { EditableInput, Snapshot } from './types';

function makeSnapshot(partial: Partial<Snapshot> = {}): Snapshot {
  return {
    run_id: 'run-1',
    status: 'running',
    topic: '订单可以产生哪些排产任务？',
    provider: 'online',
    model: 'mock-model',
    mode: 'standard',
    created_at: '2026-12-26T10:00:00',
    stages: [{ key: 'input', status: 'process', duration_ms: null }],
    term_calls: [],
    checks: [
      { tool: 'syntax_check', kind: 'pass', summary: '语法通过', round: 1, phase: 'final', attempt: 1 },
    ],
    questions: [],
    artifact_status: { allowed: [], present: [], files: [] },
    ...partial,
  };
}

const INPUT: EditableInput = {
  run_id: 'run-1',
  questions: [
    { id: 'CQ1', original_id: 'Q1', line: 1, text: '订单可以产生哪些排产任务？' },
    { id: 'CQ2', original_id: 'CQ2', line: 2, text: '设备故障有什么影响？' },
  ],
  warnings: ['第 3 行重复，已去重'],
};

function makeProps(partial: Partial<RunViewProps> = {}): RunViewProps {
  return {
    ontologyId: 'demo',
    snapshot: makeSnapshot(),
    snapshotError: '',
    inputInfo: INPUT,
    events: [{ seq: 1, type: 'run.started', message: '开始', stage: 'input', status: 'running' } as never],
    sseState: 'open',
    activeRun: true,
    busy: false,
    selectedStage: null,
    rulesDirty: false,
    onRetrySnapshot: vi.fn(),
    onRerun: vi.fn(),
    onCancel: vi.fn(),
    onDelete: vi.fn(),
    onSelectStage: vi.fn(),
    onRevise: vi.fn().mockResolvedValue(true),
    onEditInput: vi.fn(),
    onCopySummary: vi.fn(),
    onDirtyChange: vi.fn(),
    ...partial,
  };
}

describe('RunView 任务工作区视图', () => {
  it('运行中展示取消请求、未解决项、运行告警与原始输入（含原标识和预检提示）', () => {
    const props = makeProps({
      snapshot: makeSnapshot({
        flags: ['pending_confirmation', 'failed:oops_scan'],
        warnings: ['业务参考资料已截断'],
        cancel_requested: true,
      }),
    });
    render(<RunView {...props} />);
    expect(screen.getByText('正在取消')).toBeVisible();
    expect(screen.getByText('存在待确认项')).toBeInTheDocument();
    expect(screen.getByText('建模缺陷检查未通过')).toBeInTheDocument();
    fireEvent.click(screen.getByText(/运行提示 ·/));
    expect(screen.getByText('业务参考资料已截断')).toBeVisible();
    expect(screen.getByText('业务问题 · 2')).toBeVisible();
    expect(screen.getByText('（原标识 Q1）')).toBeInTheDocument();
    expect(screen.getByText(/第 3 行重复，已去重/)).toBeInTheDocument();
    expect(screen.queryByText('业务规则确认')).not.toBeInTheDocument();
    expect(screen.getByText('生成过程')).toBeVisible();
    fireEvent.click(screen.getByText(/生成日志/));
    expect(screen.getByText(/^1 条$/)).toBeVisible();
    expect(screen.getByRole('button', { name: /取消中/ })).toBeDisabled();
    expect(screen.getByRole('button', { name: /重新生成/ })).toBeDisabled();
  });

  it('快照刷新失败时展示告警并可重试；无输入时隐藏本次输入', () => {
    const props = makeProps({
      snapshot: makeSnapshot({ status: 'failed', flags: [], stages: [], checks: [] }),
      snapshotError: '网络中断',
      inputInfo: null,
      activeRun: false,
    });
    render(<RunView {...props} />);
    expect(screen.getByText('刷新失败，内容可能不是最新。')).toBeVisible();
    expect(screen.getByText('网络中断')).toBeVisible();
    expect(screen.queryByText(/本次输入/)).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '重试' }));
    expect(props.onRetrySnapshot).toHaveBeenCalledTimes(1);
  });

  it('旧版任务只读展示历史问题与报告键值，不展示过程矩阵与审阅', () => {
    const props = makeProps({
      snapshot: makeSnapshot({
        status: 'succeeded',
        legacy: true,
        questions: [{ id: 'CQ1', text: '订单？' }],
        legacy_report: { HermiT: '通过', OOPS: '未发现' },
      }),
      activeRun: false,
    });
    render(<RunView {...props} />);
    expect(screen.getByText('旧版初稿（只读）')).toBeVisible();
    expect(screen.getByText('历史问题')).toBeVisible();
    expect(screen.getByText('HermiT · 通过')).toBeInTheDocument();
    expect(screen.getByText('OOPS · 未发现')).toBeInTheDocument();
    expect(screen.queryByText('生成过程与校验矩阵')).not.toBeInTheDocument();
    expect(screen.queryByText('业务问题 · 2')).not.toBeInTheDocument();
  });

  it('无预检提示与原标识时输入摘要保持精简，取消与重跑按钮按状态工作', () => {
    const props = makeProps({
      snapshot: makeSnapshot({ status: 'running', flags: [], cancel_requested: false }),
      activeRun: true,
      inputInfo: { run_id: 'run-1', questions: [{ id: 'CQ1', text: '订单？' }], warnings: [] },
    });
    render(<RunView {...props} />);
    expect(screen.getByText('业务问题 · 1')).toBeVisible();
    expect(screen.queryByText(/原标识/)).not.toBeInTheDocument();
    expect(screen.queryByText(/预检提示/)).not.toBeInTheDocument();
    expect(screen.queryByText('正在取消')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '取消任务' }));
    expect(props.onCancel).toHaveBeenCalledTimes(1);
    expect(screen.getByRole('button', { name: /重新生成/ })).toBeDisabled();
  });

  it('无冲突时不渲染冲突摘要，质量页保持既有检查内容', () => {
    const props = makeProps({
      snapshot: makeSnapshot({ status: 'succeeded', delivery_status: 'passed_auto' }),
      activeRun: false,
    });
    render(<RunView {...props} />);
    fireEvent.click(screen.getByRole('button', { name: /^质量检查/ }));
    expect(screen.queryByRole('region', { name: '冲突公理定位' })).toBeNull();
  });

  it('质量页展示冲突摘要，跳转业务复核并定位冲突卡片', () => {
    const props = makeProps({
      snapshot: makeSnapshot({
        status: 'succeeded',
        delivery_status: 'not_compliant',
        conflict: {
          code: 'inconsistent',
          complete: true,
          detail: '移除任一公理可解除冲突',
          candidates: [
            {
              signature: 'sig-1',
              text: '订单 ⊑ ∀产生.排产任务（至多一个）',
              sources: ['CQ1'],
              locked: true,
              origin: 'user_question',
            },
          ],
          groups: [],
        },
        actions: [
          {
            action_id: 'exclude_axiom',
            kind: 'exclude_axiom',
            title: '排除冲突公理并生成新稿',
            detail: '同源说明：系统不会替用户选择。',
          },
        ],
      }),
      activeRun: false,
    });
    render(<RunView {...props} />);
    fireEvent.click(screen.getByRole('button', { name: /^质量检查/ }));
    expect(screen.getByRole('region', { name: '冲突公理定位' })).toBeVisible();
    expect(screen.getByText('inconsistent')).toBeVisible();
    fireEvent.click(screen.getByRole('button', { name: '去业务复核处理' }));
    expect(screen.getByRole('region', { name: '冲突公理人工排除' })).toBeVisible();
    expect(screen.getByText('同源说明：系统不会替用户选择。')).toBeVisible();
  });
});
