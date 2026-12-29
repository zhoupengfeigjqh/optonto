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
