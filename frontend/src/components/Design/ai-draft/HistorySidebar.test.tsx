import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import HistorySidebar, { HealthBadges } from './HistorySidebar';
import type { HealthResponse, HistoryEntry, HistoryResponse } from './types';

const renameMock = vi.hoisted(() => vi.fn());
vi.mock('./api', async (importOriginal) => ({
  ...await importOriginal<typeof import('./api')>(),
  renameRun: renameMock,
}));

function makeHealth(partial: Partial<HealthResponse> = {}): HealthResponse {
  return {
    ready: true,
    engine: { configured: true, ok: true, detail: '引擎正常' },
    model: {
      online: { available: true, model: 'deepseek-flash', detail: '' },
      ollama: { available: false, model: '', detail: '未配置' },
      providers: ['online', 'ollama'],
      labels: { online: '在线 API', ollama: 'Ollama' },
    },
    tools: [
      { key: 'syntax_check', label: '语法检查', available: true },
      { key: 'hermit_consistency', label: '逻辑一致性检查', available: true },
      { key: 'oops_scan', label: '建模缺陷检查', available: false, detail: '容器未启动' },
    ],
    ...partial,
  };
}

function makeRun(partial: Partial<HistoryEntry> = {}): HistoryEntry {
  return {
    run_id: 'run-abcd1234',
    topic: '订单可以产生哪些排产任务？',
    status: 'succeeded',
    delivery_status: 'pending_review',
    mode: 'standard',
    created_at: '2026-12-26T10:00:00',
    question_count: 3,
    provider: 'online',
    model: 'deepseek-flash',
    ...partial,
  };
}

describe('HealthBadges', () => {
  it('加载中显示占位', () => {
    render(<HealthBadges health={null} />);
    expect(screen.getByText('健康检测中…')).toBeVisible();
  });

  it('显示可用模型、引擎与本地工具计数', () => {
    render(<HealthBadges health={makeHealth()} />);
    expect(screen.getByText('● 在线 API deepseek-flash')).toBeVisible();
    expect(screen.getByText('● 引擎就绪')).toBeVisible();
    expect(screen.getByText('● 本地工具 2/3')).toBeVisible();
  });

  it('无可用模型与引擎不可用时给出提示', () => {
    const health = makeHealth({
      engine: { configured: false, ok: false, detail: '未配置 AI_DRAFT_URL' },
      model: {
        online: { available: false, model: '', detail: '缺少密钥' },
        ollama: { available: false, model: '', detail: '' },
        providers: ['online', 'ollama'],
        labels: {},
      },
      tools: [],
    });
    render(<HealthBadges health={health} />);
    expect(screen.getByText('● 模型未配置')).toBeVisible();
    expect(screen.getByText('● 引擎不可用')).toBeVisible();
    expect(screen.getByText('● 本地工具 0/0')).toBeVisible();
  });
});

describe('HistorySidebar', () => {
  const emptyHistory: HistoryResponse = { runs: [], models: {} };

  it('历史为空时显示空态并可点击新建', async () => {
    const user = userEvent.setup();
    const onNew = vi.fn();
    render(
      <HistorySidebar
        ontologyId="demo"
        history={emptyHistory} health={makeHealth()} selectedRunId={null} composing
        onNew={onNew} onSelect={vi.fn()}
      />,
    );
    fireEvent.click(screen.getByText(/历史初稿 ·/));
    expect(screen.getByText('暂无历史初稿')).toBeVisible();
    await user.click(screen.getByRole('button', { name: '新建 AI 初稿' }));
    expect(onNew).toHaveBeenCalledTimes(1);
  });

  it('列出历史任务的状态、模式、题数与修改稿/旧版标记并支持选择', async () => {
    const user = userEvent.setup();
    const onSelect = vi.fn();
    const runs: HistoryEntry[] = [
      makeRun(),
      makeRun({ run_id: 'run-parent9999', topic: '设备故障影响', status: 'running', mode: 'fast', parent_run_id: 'run-abcd1234', question_count: undefined, delivery_status: null }),
      makeRun({ run_id: 'run-legacy0001', topic: '旧版样例', status: 'succeeded', mode: 'standard', legacy: true, delivery_status: 'passed_auto' }),
      makeRun({ run_id: 'run-failed0002', topic: '失败任务', status: 'failed', mode: 'custom', topic2: undefined } as Partial<HistoryEntry>),
    ];
    render(
      <HistorySidebar
        ontologyId="demo"
        history={{ runs, models: {} }} health={makeHealth()} selectedRunId="run-abcd1234" composing={false}
        onNew={vi.fn()} onSelect={onSelect}
      />,
    );
    fireEvent.click(screen.getByText(/历史初稿 ·/));
    const buttons = screen.getAllByRole('button').filter(button => button.textContent?.includes('run') || button.getAttribute('aria-pressed') !== null);
    const runButtons = buttons.filter(button => button.getAttribute('aria-pressed') !== null);
    expect(runButtons).toHaveLength(4);
    expect(runButtons[0]).toHaveAttribute('aria-pressed', 'true');
    expect(within(runButtons[0]).getByText('订单可以产生哪些排产任务？')).toBeVisible();
    expect(runButtons[0]).toHaveAttribute('title', expect.stringContaining('标准'));
    expect(within(runButtons[0]).getByText('待确认')).toBeVisible();
    expect(runButtons[0]).toHaveAttribute('title', expect.stringContaining('#1234'));
    expect(within(runButtons[0]).getByText('· 3 题')).toBeVisible();
    expect(runButtons[1]).toHaveAttribute('title', expect.stringContaining('快速'));
    expect(within(runButtons[1]).getByText('修改稿')).toBeVisible();
    expect(within(runButtons[1]).getByText('运行中')).toBeVisible();
    expect(within(runButtons[2]).getByText('旧版')).toBeVisible();
    expect(within(runButtons[2]).getByText('自动检查已通过')).toBeVisible();
    expect(runButtons[3]).toHaveAttribute('title', expect.stringContaining('自定义'));
    expect(within(runButtons[3]).getByText('运行失败')).toBeVisible();
    await user.click(runButtons[1]);
    expect(onSelect).toHaveBeenCalledWith('run-parent9999');
  });

  it('新建状态不高亮任何历史任务，无主题时显示占位', () => {
    render(
      <HistorySidebar
        ontologyId="demo"
        history={{ runs: [makeRun({ topic: '', question_count: undefined })], models: {} }}
        health={null} selectedRunId="run-abcd1234" composing
        onNew={vi.fn()} onSelect={vi.fn()}
      />,
    );
    fireEvent.click(screen.getByText(/历史初稿 ·/));
    expect(screen.getByText('（无主题）')).toBeVisible();
    const button = screen.getAllByRole('button').find(item => item.getAttribute('aria-pressed') !== null);
    expect(button).toHaveAttribute('aria-pressed', 'false');
    expect(screen.queryByText(/· \d+ 题/)).toBeNull();
  });

  it('显示草稿展示名并支持重命名', async () => {
    const user = userEvent.setup();
    renameMock.mockReset();
    renameMock.mockResolvedValueOnce({
      run_id: 'run-abcd1234', name: '新草稿名', display_name: '新草稿名',
    });
    const onRenamed = vi.fn();
    render(
      <HistorySidebar
        ontologyId="demo"
        history={{ runs: [makeRun({ name: '订单排程稿', display_name: '订单排程稿' })], models: {} }}
        health={makeHealth()} selectedRunId={null} composing
        onNew={vi.fn()} onSelect={vi.fn()} onRenamed={onRenamed}
      />,
    );
    fireEvent.click(screen.getByText(/历史初稿 ·/));
    const runButton = screen.getByRole('button', { name: /订单排程稿/ });
    expect(within(runButton).getByText('订单排程稿')).toBeVisible();
    await user.click(screen.getByRole('button', { name: /重命名草稿/ }));
    const input = screen.getByLabelText('草稿名');
    await user.clear(input);
    await user.type(input, '新草稿名');
    await user.click(screen.getByRole('button', { name: /保\s*存/ }));
    await waitFor(() => expect(renameMock).toHaveBeenCalledWith('demo', 'run-abcd1234', '新草稿名'));
    expect(onRenamed).toHaveBeenCalledTimes(1);
  });
});
