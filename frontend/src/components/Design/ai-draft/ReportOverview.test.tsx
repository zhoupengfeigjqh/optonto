import { render, screen, fireEvent } from '@testing-library/react';
import { it, expect, vi } from 'vitest';
import ReportOverview from './ReportOverview';
import type { Snapshot } from './types';

const snapshot: Snapshot = {
  run_id: 'r1',
  status: 'succeeded',
  delivery_status: 'pending_review',
  artifact_status: { present: ['report.md', 'draft.owl', 'draft.ttl'] },
  downloadable: true,
  preview: { nodes: [], edges: [], unplaced: [], unboundData: [], objectCount: 0, dataCount: 0 },
  questions: [
    { id: 'Q1', text: '设备在哪？', coverage: { state: 'covered' } },
    { id: 'Q2', text: '费用？', coverage: { state: 'partial', summary: '缺少费用' } },
    { id: 'Q3', text: '时间？' },
  ],
};
it('使用交付统计，区分未知和部分覆盖，跳转到具体问题', () => {
  const go = vi.fn();
  render(<ReportOverview snapshot={snapshot} go={go} />);
  expect(screen.getByText(/完整覆盖 1 .*3 题/)).toBeVisible();
  expect(screen.getByText(/未知 1/)).toBeVisible();
  fireEvent.click(screen.getByRole('button', { name: /查看原题/ }));
  expect(go).toHaveBeenCalledWith('matrix', 'Q2');
  expect(screen.queryByRole('link')).toBeNull();
});
it('失败任务仅提供诊断，不伪造交付信息', () => {
  render(<ReportOverview snapshot={{ run_id: 'failed', status: 'failed' }} go={vi.fn()} />);
  expect(screen.getByText(/查看生成日志/)).toBeVisible();
  expect(screen.queryByText('本体类')).toBeNull();
});

it('同题的覆盖、测试与规则合并展示，保留两个处理入口', () => {
  const go = vi.fn();
  render(
    <ReportOverview
      snapshot={{
        ...snapshot,
        questions: [
          {
            id: 'Q2',
            text: '费用？',
            coverage: { state: 'partial' },
            effective_tests: { state: 'failed' },
            rules: [
              {
                rule_id: 'r2',
                kind: 'clarify',
                question_id: 'Q2',
                status: 'pending',
                question: '是否收费？',
              },
            ],
          },
        ],
      }}
      go={go}
    />,
  );
  expect(screen.getByText(/待处理事项 · 1 题/)).toBeVisible();
  expect(screen.getByText(/问题未完整覆盖 · 业务测试未通过/)).toBeVisible();
  fireEvent.click(screen.getByText(/确认规则/));
  expect(go).toHaveBeenCalledWith('review', 'r2');
  fireEvent.click(screen.getByText(/查看原题/));
  expect(go).toHaveBeenCalledWith('matrix', 'Q2');
});

it('新快照渲染统一动作、诊断信息、事后修改记录与确定性修订标签', () => {
  const go = vi.fn();
  const actions = [
    { action_id: 'exclude_axiom', kind: 'exclude_axiom', title: '排除冲突公理并生成新稿', detail: '检测到冲突；系统不会替用户选择。', signatures: ['sig-1'] },
    { action_id: 'decide:r1', kind: 'decide', title: '确认待定规则', detail: '每张订单是否必须产生排产任务？', rule_id: 'r1' },
    { action_id: 'edit_question', kind: 'edit_question', title: '修改 specification 问题', detail: '请改写为领域问题', question_ids: ['CQ2'] },
  ];
  render(
    <ReportOverview
      snapshot={{
        ...snapshot,
        delivery_status: 'not_compliant',
        actions,
        revision: { kind: 'exclusions', source_run_id: 'run-parent' },
        exclusions: [
          {
            signature: 'sig-1',
            text: '订单 ⊑ ∀产生.排产任务（至多一个）',
            reason: 'wrong_source',
            note: '来源已废弃',
            applied: true,
            source_run_id: 'run-1',
          },
          {
            signature: 'sig-2',
            text: '订单 ⊑ ∃产生.排产任务',
            reason: 'other',
            note: '未匹配',
            applied: false,
          },
        ],
        warnings: ['运行提示一'],
        flags: ['pending_confirmation'],
        error: { message: '未生成合规文件' },
        checks: [
          { tool: 'hermit_consistency', kind: 'fail', code: 'inconsistent', round: 1, phase: 'final', attempt: 1 },
        ],
      }}
      go={go}
    />,
  );
  expect(screen.getByText(/确定性修订：复用原稿产物与零模型调用（来源 run-parent）/)).toBeVisible();
  expect(screen.getByText('未决问题与下一步 · 3')).toBeVisible();
  expect(screen.getByText('检测到冲突；系统不会替用户选择。')).toBeVisible();
  fireEvent.click(screen.getByRole('button', { name: '去处理冲突 ›' }));
  expect(go).toHaveBeenCalledWith('review', 'conflict');
  fireEvent.click(screen.getByRole('button', { name: '去确认 ›' }));
  expect(go).toHaveBeenCalledWith('review', 'r1');
  fireEvent.click(screen.getByRole('button', { name: '查看原题 ›' }));
  expect(go).toHaveBeenCalledWith('matrix', 'CQ2');
  expect(screen.queryByText(/待处理事项/)).toBeNull();

  expect(screen.getByText('事后修改记录')).toBeVisible();
  expect(screen.getByText('订单 ⊑ ∀产生.排产任务（至多一个）')).toBeVisible();
  expect(screen.getByText('依据有误')).toBeVisible();
  expect(screen.getByText('来源已废弃')).toBeVisible();
  expect(screen.getByText('已生效')).toBeVisible();
  expect(screen.getByText('未生效')).toBeVisible();
  expect(screen.getByText('其他')).toBeVisible();
  expect(screen.getByText('—')).toBeVisible();

  expect(screen.getByText('诊断信息')).toBeVisible();
  const body = document.body.textContent || '';
  expect(body).toContain('覆盖：完整 1 · 部分 1 · 未覆盖 0 · 未评估 1');
  expect(body).toContain('检查：逻辑一致性检查 未通过');
  expect(screen.getByText('运行提示：运行提示一')).toBeInTheDocument();
  expect(screen.getByText('标记：pending_confirmation')).toBeInTheDocument();
  expect(screen.getByText('失败原因：未生成合规文件')).toBeInTheDocument();
});

it('旧快照无 actions/exclusions/revision 时保持现行展示且不显示修订标签', () => {
  render(
    <ReportOverview
      snapshot={{
        ...snapshot,
        questions: [
          {
            id: 'Q1',
            text: '订单？',
            rules: [{ rule_id: 'r1', kind: 'cardinality', question_id: 'Q1', status: 'pending', question: '是否必须？' }],
          },
        ],
      }}
      go={vi.fn()}
    />,
  );
  expect(screen.getByText(/待处理事项 · 1 题/)).toBeVisible();
  expect(screen.queryByText(/确定性修订/)).toBeNull();
  expect(screen.queryByText('事后修改记录')).toBeNull();
  expect(screen.getByText('诊断信息')).toBeVisible();
});

it('actions 为空数组时不回退旧待处理列表也不渲染未决区', () => {
  render(
    <ReportOverview
      snapshot={{
        ...snapshot,
        actions: [],
        questions: [
          {
            id: 'Q1',
            text: '订单？',
            rules: [{ rule_id: 'r1', kind: 'cardinality', question_id: 'Q1', status: 'pending', question: '是否必须？' }],
          },
        ],
      }}
      go={vi.fn()}
    />,
  );
  expect(screen.queryByText(/待处理事项/)).toBeNull();
  expect(screen.queryByText(/未决问题与下一步/)).toBeNull();
});

it('edit_question 缺少题号时跳转矩阵页，未知动作不渲染按钮', () => {
  const go = vi.fn();
  render(
    <ReportOverview
      snapshot={{
        ...snapshot,
        actions: [
          { action_id: 'edit_question', kind: 'edit_question', title: '修改 specification 问题' },
          { action_id: 'other', kind: 'unknown', title: '未知动作', detail: '无跳转' },
          { action_id: 'decide', kind: 'decide', title: '无规则标识动作' },
        ],
      }}
      go={go}
    />,
  );
  fireEvent.click(screen.getByRole('button', { name: '查看原题 ›' }));
  expect(go).toHaveBeenCalledWith('matrix', undefined);
  expect(screen.getByText('无跳转')).toBeVisible();
  expect(screen.queryByRole('button', { name: '前往处理 ›' })).toBeNull();
});
