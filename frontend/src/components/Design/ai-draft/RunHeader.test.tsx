import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import RunHeader from './RunHeader';
import type { Snapshot, Stage } from './types';

function makeStage(key: string, status: Stage['status']): Stage {
  return { key, status, duration_ms: 100 };
}

const ALL_STAGES = ['input', 'atomize', 'terms', 'axioms', 'tests', 'generate', 'validate', 'package'].map(
  (key) => makeStage(key, 'finish'),
);

function makeSnapshot(partial: Partial<Snapshot> = {}): Snapshot {
  return {
    run_id: 'run-12345678',
    status: 'succeeded',
    created_at: '2026-12-26T10:00:00',
    finished_at: '2026-12-26T10:05:00',
    topic: '订单可以产生哪些排产任务？',
    provider: 'online',
    model: 'deepseek-flash',
    mode: 'standard',
    base_uri: 'https://example.com/onto/order#',
    stages: ALL_STAGES,
    ...partial,
  };
}

describe('RunHeader', () => {
  it('展示任务标识、状态、参数与操作按钮', async () => {
    const user = userEvent.setup();
    const onRerun = vi.fn();
    const onCancel = vi.fn();
    const onDelete = vi.fn();
    render(
      <RunHeader
        snapshot={makeSnapshot({
          status: 'succeeded',
          delivery_status: 'partial_checks',
          parent_run_id: 'run-parent',
          rerun_of: 'run-source',
          mode: 'fast',
        })}
        busy={false}
        onRerun={onRerun}
        onCancel={onCancel}
        onDelete={onDelete}
      />,
    );
    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('订单可以产生哪些排产任务？');
    expect(screen.queryByText('已生成，部分检查未执行')).toBeNull();
    expect(screen.getByText('修改稿')).toBeVisible();
    expect(screen.getByText('再次生成')).toBeVisible();
    await user.click(screen.getByText(/任务详情 ·/));
    expect(screen.getByText('run-12345678')).toBeVisible();
    expect(screen.getByText('修改稿').tagName).toBe('SPAN');
    expect(screen.getByText('提供方：在线 API')).toBeVisible();
    expect(screen.getByText('deepseek-flash')).toBeVisible();
    expect(screen.getByText('https://example.com/onto/order#')).toBeVisible();
    expect(screen.getByText('run-parent')).toBeVisible();
    expect(screen.getByText('run-source')).toBeVisible();
    expect(screen.getByText('快速')).toBeVisible();

    await user.click(screen.getByRole('button', { name: '重新生成' }));
    expect(onRerun).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole('button', { name: /取消/ })).toBeNull();
    await user.click(screen.getByRole('button', { name: '删除' }));
    expect(onDelete).toHaveBeenCalledTimes(1);
  });

  it('运行中禁用重跑与删除，可取消；正在取消时显示取消中', async () => {
    const user = userEvent.setup();
    const onCancel = vi.fn();
    const { rerender } = render(
      <RunHeader
        snapshot={makeSnapshot({ status: 'running', delivery_status: null })}
        busy={false}
        onRerun={vi.fn()}
        onCancel={onCancel}
        onDelete={vi.fn()}
      />,
    );
    expect(screen.queryByText('运行中')).toBeNull();
    expect(screen.getByRole('button', { name: '重新生成' })).toBeDisabled();
    expect(screen.getByRole('button', { name: '删除' })).toBeDisabled();
    await user.click(screen.getByRole('button', { name: '取消任务' }));
    expect(onCancel).toHaveBeenCalledTimes(1);

    rerender(
      <RunHeader
        snapshot={makeSnapshot({ status: 'running', cancel_requested: true })}
        busy={false}
        onRerun={vi.fn()}
        onCancel={onCancel}
        onDelete={vi.fn()}
      />,
    );
    expect(screen.getByRole('button', { name: '取消中…' })).toBeDisabled();
  });

  it('旧版只读任务禁用重跑，保留删除；无主题时回退到原题或任务 ID', async () => {
    const user = userEvent.setup();
    const onDelete = vi.fn();
    const { rerender } = render(
      <RunHeader
        snapshot={makeSnapshot({
          legacy: true,
          topic: '',
          questions: [{ id: 'CQ1', text: '历史原题' }],
          created_at: '',
          timestamp: Date.UTC(2026, 11, 26, 2, 0, 0),
          finished_at: null,
          provider: '',
          model: '',
          base_uri: '',
        })}
        busy={false}
        onRerun={vi.fn()}
        onCancel={vi.fn()}
        onDelete={onDelete}
      />,
    );
    expect(screen.getByText('旧版只读')).toBeVisible();
    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('历史原题');
    expect(screen.getByRole('button', { name: '重新生成' })).toBeDisabled();
    await user.click(screen.getByRole('button', { name: '删除' }));
    expect(onDelete).toHaveBeenCalledTimes(1);

    rerender(
      <RunHeader
        snapshot={makeSnapshot({
          topic: '',
          questions: [],
          provider: '',
          model: '',
          base_uri: '',
          created_at: '',
        })}
        busy={false}
        onRerun={vi.fn()}
        onCancel={vi.fn()}
        onDelete={vi.fn()}
      />,
    );
    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('run-12345678');
  });
});
