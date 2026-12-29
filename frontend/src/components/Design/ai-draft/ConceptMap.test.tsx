import { buildGraph } from './graphFixture.test-utils';
import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import ConceptMap from './ConceptMap';

import type { Question } from './types';

const QUESTIONS: Question[] = [
  {
    id: 'CQ1',
    text: '订单可以产生哪些排产任务？',
    terms: {
      classes: [{ local_name: 'Order', label: '订单' }, { local_name: 'SchedTask', label: '排产任务' }],
      object_properties: [
        { local_name: 'drivesScheduling', label: '驱动排产', domain: 'Order', range: 'SchedTask' },
        { local_name: 'missingRange', label: '缺失范围', domain: 'Order' },
      ],
      data_properties: [
        { local_name: 'priority', label: '优先级', domain: 'Order', range: 'string' },
        { local_name: 'orphan', label: '孤立属性' },
      ],
    },
  },
  { id: 'CQ2', text: '排产任务状态如何表示？', terms: { classes: [{ local_name: 'SchedTask', label: '排产任务' }] } },
];

function setup(onSelect = vi.fn()) {
  const graph = buildGraph(QUESTIONS);
  render(
    <ConceptMap graph={graph} questions={QUESTIONS} focusQuestionId="CQ1" onSelectQuestion={onSelect} />,
  );
  return { graph, onSelect };
}

describe('ConceptMap 本体结构图', () => {
  it('展示概念数量、节点、边与关系列表', async () => {
    setup();
    expect(screen.getByText('2 个概念 · 1 条关系')).toBeVisible();
    const orderNode = await screen.findByRole('button', { name: '订单' });
    expect(orderNode).toHaveAttribute('aria-pressed', 'false');
    expect(screen.getByRole('button', { name: '排产任务' })).toBeVisible();
    expect(screen.getByText('驱动排产', { selector: 'text' })).toBeVisible();
    fireEvent.click(screen.getByText("关系列表"));
    const table = screen.getByRole('table');
    expect(within(table).getByText('起点')).toBeVisible();
    expect(within(table).getByText('驱动排产')).toBeVisible();
    expect(within(table).getByText('(drivesScheduling)')).toBeVisible();
    expect(within(table).getByRole('button', { name: '排产任务' })).toBeVisible();
    expect(within(table).getByText('CQ1')).toBeVisible();
    expect(screen.getByText('以下关系缺少起点或终点，暂未绘制。')).toBeVisible();
    expect(screen.getByText('缺失范围（missingRange）· 来源 CQ1')).toBeVisible();
    expect(screen.getByText('未指定定义域的数据属性：孤立属性（orphan）')).toBeVisible();
    expect(screen.queryByText('订单 → 关联 → 客户')).toBeNull();
  });

  it('点击节点查看数据属性、相关关系与来源原题，支持定位与收起', async () => {
    const user = userEvent.setup();
    const { onSelect } = setup();
    const orderNode = await screen.findByRole('button', { name: '订单' });
    await user.click(orderNode);
    expect(orderNode).toHaveAttribute('aria-pressed', 'true');
    const detail = document.querySelector('[aria-live="polite"]') as HTMLElement;
    expect(within(detail).getByText('Order')).toBeVisible();
    expect(within(detail).getByText('数据属性：')).toBeVisible();
    expect(screen.getByText(/优先级（priority · string）/)).toBeVisible();
    expect(screen.getByText(/订单 —驱动排产→ 排产任务/)).toBeVisible();
    const sourceButton = screen.getByRole('button', { name: 'CQ1：订单可以产生哪些排产任务？' });
    expect(sourceButton.className).toContain('font-semibold');
    await user.click(sourceButton);
    expect(onSelect).toHaveBeenCalledWith('CQ1');

    await user.click(screen.getByRole('button', { name: '查看全部' }));
    expect(document.querySelector('[aria-live="polite"]')).toBeNull();
    expect(orderNode).toHaveAttribute('aria-pressed', 'false');
  });

  it('节点无数据属性与相关关系时隐藏空行，表格节点可点击定位', async () => {
    const user = userEvent.setup();
    const ghost = buildGraph([{ id: 'CQ1', text: '原题', terms: {} }]);
    ghost.nodes = [{ id: 'Ghost', label: '幽灵', sources: ['CQ9'], dataProperties: [] }];
    const { unmount } = render(
      <ConceptMap graph={ghost} questions={[]} focusQuestionId={null} onSelectQuestion={vi.fn()} />,
    );
    await user.click(await screen.findByRole('button', { name: '幽灵' }));
    expect(screen.queryByText('未列出')).toBeNull();
    const missing = screen.getByRole('button', { name: 'CQ9：（原题缺失）' });
    expect(missing).toBeVisible();
    unmount();

    setup();
    fireEvent.click(screen.getByText("关系列表"));
    const table = screen.getByRole('table');
    await user.click(within(table).getByRole('button', { name: '订单' }));
    expect(screen.getByText(/优先级（priority · string）/)).toBeVisible();
  });

  it('空图时显示澄清提示并保留关系列表空态', () => {
    render(
      <ConceptMap
        graph={{ nodes: [], edges: [], unplaced: [], unboundData: [] }}
        questions={[]} focusQuestionId={null} onSelectQuestion={vi.fn()}
      />,
    );
    expect(screen.getByText(/暂无可预览的类和关系/)).toBeVisible();
    fireEvent.click(screen.getByText("关系列表"));
    expect(screen.getByText('暂无类间关系')).toBeVisible();
  });

  it('仅声明类没有关系时显示空关系提示', () => {
    const graph = buildGraph([{ id: 'CQ1', text: '订单是什么', terms: { classes: [{ local_name: 'Order', label: '订单' }] } }]);
    render(<ConceptMap graph={graph} questions={[]} focusQuestionId={null} onSelectQuestion={vi.fn()} />);
    expect(screen.getByText('1 个概念 · 0 条关系')).toBeVisible();
    fireEvent.click(screen.getByText("关系列表"));
    expect(screen.getByText('暂无类间关系')).toBeVisible();
  });
});


