import { describe, expect, it, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import RunProgress, { type RunProgressProps } from './RunProgress';
import type { Check, RunEvent, Stage } from './types';

const STAGES_FIXTURE: Stage[] = [
  {
    key: 'input',
    status: 'finish',
    duration_ms: 120,
    started_at: '2026-12-26T10:00:00',
    finished_at: '2026-12-26T10:00:01',
    detail: '解析 3 条问题',
    outputs: ['cqs.json', 'manifest.json'],
    warnings: ['第 2 行重复已去重'],
    retries: 0,
  },
  { key: 'atomize', status: 'finish', duration_ms: 2100, detail: '拆解 3 条', retries: 1 },
  {
    key: 'terms',
    status: 'finish',
    duration_ms: 3000,
    reused_from: 'run-parent',
    detail: '术语精炼完成',
    retries: 0,
  },
  { key: 'axioms', status: 'finish', duration_ms: 1500 },
  { key: 'tests', status: 'finish', duration_ms: 900 },
  { key: 'generate', status: 'finish', duration_ms: 1100 },
  { key: 'validate', status: 'process', duration_ms: null, detail: '校验闭环中' },
  { key: 'package', status: 'wait', duration_ms: null },
];

const TERM_CALLS = [
  {
    key: 'TermExtraction',
    label: '术语抽取',
    status: 'finish' as const,
    duration_ms: 1200,
    detail: '抽取 5 个类',
  },
  {
    key: 'TermIdentification',
    label: '术语识别',
    status: 'finish' as const,
    duration_ms: 900,
    reused_from: 'run-parent',
  },
];

const CHECKS: Check[] = [
  {
    tool: 'syntax_check',
    kind: 'fail',
    code: 'parse_error',
    summary: '解析失败',
    detail: '第 3 行错误',
    round: 1,
    phase: 'loop',
    attempt: 1,
    duration_ms: 120,
  },
  {
    tool: 'syntax_check',
    kind: 'pass',
    summary: '语法通过',
    detail: '三元组 30',
    round: 1,
    phase: 'verify',
    attempt: 1,
  },
  {
    tool: 'oops_scan',
    kind: 'error',
    summary: '容器未启动',
    detail: '执行超时',
    round: 1,
    phase: 'loop',
    attempt: 1,
    data: { findings: [{ rule: 11, importance: 'minor', title: '命名不一致', resources: ['#Order'] }] },
  },
];

const EVENTS: RunEvent[] = [
  {
    seq: 1,
    ts: '2026-12-26T10:00:00',
    stage: 'input',
    type: 'run.started',
    actor: 'CQInput',
    status: 'ok',
    message: '开始运行',
  },
  {
    seq: 2,
    ts: '2026-12-26T10:00:05',
    stage: 'terms',
    type: 'agent.call',
    actor: 'TermExtraction',
    status: 'warn',
    message: '抽取完成',
    detail: '细节内容',
  },
  {
    seq: 3,
    ts: '2026-12-26T10:00:09',
    stage: 'validate',
    type: 'tool.finished',
    actor: 'syntax_check',
    message: '语法检查通过',
  },
];

function Harness({
  initialStage = null,
  ...props
}: Partial<RunProgressProps> & { initialStage?: string | null }) {
  const [stage, setStage] = useState<string | null>(initialStage);
  return (
    <RunProgress
      stages={STAGES_FIXTURE}
      termCalls={TERM_CALLS}
      checks={CHECKS}
      events={EVENTS}
      mode="standard"
      active
      sseState="open"
      {...props}
      selectedStage={stage}
      onSelectStage={setStage}
    />
  );
}

describe('RunProgress 步骤条与阶段详情', () => {
  it('展示 7 个阶段、状态与耗时，缺失阶段补为等待中', () => {
    render(<Harness stages={STAGES_FIXTURE.slice(0, 2)} checks={[]} active sseState="idle" />);
    expect(screen.getByRole('list', { name: '七阶段进度' })).toBeVisible();
    expect(screen.queryByRole('button', { name: /输入解析|任务初始化/ })).toBeNull();
    expect(screen.getByRole('button', { name: '问题拆解：已完成 2.1s' })).toBeVisible();
    expect(screen.getByRole('button', { name: '术语精炼：等待中' })).toBeVisible();
    expect(screen.getByRole('button', { name: '本体校验：等待中' })).toBeVisible();
    expect(screen.getByText('尚未开始校验')).toBeVisible();
  });

  it('点击阶段展开详情，terms 阶段显示三个独立子调用并可收起', async () => {
    const user = userEvent.setup();
    render(<Harness />);
    await user.click(screen.getByRole('button', { name: '术语精炼：已完成 3.0s' }));
    expect(screen.getByText('复用来源：')).toBeVisible();
    expect(screen.getByText('run-parent（复用已完成阶段产物，未重新执行）')).toBeVisible();
    expect(screen.getByText('详情：')).toBeVisible();
    expect(screen.getByText('术语精炼完成')).toBeVisible();

    expect(screen.queryByText('terms 阶段内三个独立子调用（步骤条只占一格）：')).toBeNull();
    expect(screen.getAllByText('TermExtraction').length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText('TermIdentification')).toBeVisible();
    expect(screen.getByText('TermRefinement')).toBeVisible();
    expect(screen.getByText('抽取 5 个类')).toBeVisible();
    expect(screen.getByText('复用：run-parent')).toBeVisible();
    expect(screen.getAllByText('等待中').length).toBeGreaterThan(0);

    await user.click(screen.getByRole('button', { name: '收起详情' }));
    expect(screen.queryByText('terms 阶段内三个独立子调用（步骤条只占一格）：')).toBeNull();
  });

  it('阶段为空时显示默认状态；选中阶段会过滤事件流', async () => {
    const user = userEvent.setup();
    render(<Harness />);
    const validate = screen.getByRole('button', { name: '本体校验：进行中 进行中' });
    expect(validate).toBeVisible();
    await user.click(validate);
    expect(screen.getByText('仅显示阶段：')).toBeVisible();
    expect(screen.getAllByText('本体校验').length).toBeGreaterThanOrEqual(2);
    expect(screen.queryByText('开始运行')).toBeNull();
    expect(screen.getByText('语法检查通过')).toBeVisible();
    await user.click(screen.getByRole('button', { name: '显示全部 ×' }));
    expect(screen.getByText('开始运行')).toBeVisible();
  });
});

describe('RunProgress 事件流与校验矩阵', () => {
  it('展示事件、严重度样式、详情展开与 SSE 状态', async () => {
    const user = userEvent.setup();
    const { rerender } = render(<Harness sseState="open" />);
    expect(screen.getByText(/^\d+ 条$/)).toBeVisible();
    expect(screen.queryByText('事件流已连接')).toBeNull();
    expect(screen.getByText('开始运行')).toBeVisible();
    expect(screen.queryByText('细节内容')).toBeNull();
    const toggle = screen.getByRole('button', { name: '展开事件详情：抽取完成' });
    await user.click(toggle);
    expect(screen.getByText('细节内容')).toBeVisible();
    expect(screen.getByRole('button', { name: '收起事件详情：抽取完成' })).toHaveAttribute(
      'aria-expanded',
      'true',
    );
    expect(screen.queryByRole('button', { name: /展开事件详情：开始运行/ })).toBeNull();

    rerender(<Harness sseState="error" />);
    expect(screen.getByText('实时日志中断，正在重连')).toBeVisible();
    rerender(<Harness sseState="connecting" />);
    expect(screen.getByText('正在连接…')).toBeVisible();
    rerender(<Harness sseState="idle" />);
    expect(screen.queryByText('未连接/已结束')).toBeNull();
  });

  it('无事件与过滤阶段无事件时给出空态', async () => {
    const user = userEvent.setup();
    render(<Harness events={[]} />);
    expect(screen.getByText('暂无事件')).toBeVisible();
    const termsButton = screen.getByRole('button', { name: '术语精炼：已完成 3.0s' });
    await user.click(termsButton);
    expect(screen.getByRole('button', { name: '显示全部 ×' })).toBeVisible();
  });

  it('校验矩阵按列展示工具结果与统计，点击单元查看报告与发现项', async () => {
    const user = userEvent.setup();
    render(<Harness />);
    expect(screen.getByText('1/6 通过')).toBeVisible();
    expect(screen.getByText('轮次 1·尝试 1')).toBeVisible();
    expect(screen.getByText('Verify 1')).toBeVisible();
    expect(screen.getByText('通过')).toBeVisible();
    expect(screen.queryByText(/必要检查未通过/)).toBeNull();
    expect(screen.getByText(/工具异常或不可用/)).toBeVisible();
    expect(screen.getByText(/^跳过$/)).toBeVisible();

    const cell = screen.getByRole('button', { name: '建模缺陷检查 轮次 1·尝试 1 工具异常/不可用：容器未启动' });
    await user.click(cell);
    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent('建模缺陷检查 · 轮次 1·尝试 1 · ⊘ 工具异常/不可用');
    expect(dialog).toHaveTextContent('容器未启动');
    expect(dialog).toHaveTextContent('执行超时');
    expect(dialog).toHaveTextContent('发现项');
    expect(dialog).toHaveTextContent('P11 [minor] 命名不一致：#Order');
    expect(dialog).toHaveTextContent('校验闭环');

    await user.click(within(dialog).getByRole('button', { name: 'Close' }));
    expect(screen.queryByRole('dialog')).toBeNull();
  });

  it('快速模式不计入 Themis，且矩阵空态与详情空字段有占位', async () => {
    const user = userEvent.setup();
    const { rerender } = render(<Harness mode="fast" />);
    expect(screen.getByText('1/5 通过')).toBeVisible();
    const failCell = screen.getByRole('button', { name: '语法检查 轮次 1·尝试 1 未通过：解析失败' });
    await user.click(failCell);
    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent('第 3 行错误');
    expect(dialog).toHaveTextContent('原因码：parse_error');
    expect(dialog).toHaveTextContent('耗时：120 ms');
    await user.click(within(dialog).getByRole('button', { name: 'Close' }));

    rerender(<Harness checks={[]} active={false} sseState="idle" />);
    expect(screen.getByText('未执行校验')).toBeVisible();
    expect(screen.getByText('暂无检查记录')).toBeVisible();
    rerender(
      <Harness
        checks={[{ tool: 'syntax_check', kind: 'skipped', round: 1, phase: 'loop', attempt: 2 }]}
        active={false}
        sseState="idle"
      />,
    );
    expect(screen.getByRole('button', { name: '语法检查 轮次 1·尝试 2 未启用/跳过：' })).toBeVisible();
    await user.click(screen.getByRole('button', { name: '语法检查 轮次 1·尝试 2 未启用/跳过：' }));
    const skippedDialog = await screen.findByRole('dialog');
    expect(skippedDialog).toHaveTextContent('（无摘要）');
    expect(skippedDialog).toHaveTextContent('（无详细报告）');
  });

  it('无校验记录的空态文本', () => {
    render(
      <Harness
        checks={[]}
        events={[]}
        active={false}
        sseState="idle"
        onSelectStage={vi.fn()}
        selectedStage={null}
      />,
    );
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(screen.getByText('未执行校验')).toBeVisible();
  });
});
