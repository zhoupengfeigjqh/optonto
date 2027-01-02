import { render, screen, fireEvent, waitFor, within } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import InstanceGraph from './InstanceGraph';

const { call, load } = vi.hoisted(() => ({ call: vi.fn(), load: vi.fn() }));
vi.mock('@/api/client', () => ({
  callBehavior: call, getOntologyData: load, getConcepts: async () => [],
  effectiveAttributes: () => [],
}));
vi.mock('echarts-for-react/lib/core', async () => ({
  default: (await import('react')).forwardRef(() => null),
}));
vi.mock('antd', async importOriginal => ({
  ...await importOriginal<typeof import('antd')>(),
  Select: ({ options, onChange, placeholder, value, 'aria-label': ariaLabel }: any) =>
    placeholder
      ? <button onClick={() => onChange(options[0].value)}>{placeholder}</button>
      : <select aria-label={ariaLabel} value={value} onChange={e => onChange(Number(e.target.value))}>
          {options.map((o: any) => <option key={o.value} value={o.value}>{o.label}</option>)}
        </select>,
  Table: ({ rowSelection, rowKey, dataSource }: any) =>
    <button onClick={() => rowSelection.onChange(dataSource.map(rowKey))}>选择结果</button>,
}));

it('同层只查询一次，失败的深层关系可沿已有节点重试，成功后复用', async () => {
  const names = ['a', 'b', 'c'];
  load.mockResolvedValue({
    concepts: names.map(name => ({ name })),
    behaviors: names.map(name => ({ name, op_type: 'query', related_concept: name, params: name === 'a' ? {} : { id: {} } })),
    object_relations: ['a', 'b'].map((source, i) => ({
      name: source, source, target: names[i + 1], source_attr: 'id', target_attr: 'id',
    })),
  });
  let attempts = 0;
  call.mockImplementation(async (_, name) => {
    if (name === 'c' && ++attempts === 1) throw Error('首次失败');
    if (name === 'c' && attempts === 2) return { success: false, error: { message: '再次失败' } };
    return { success: true, data: name === 'a' ? [{ id: 1, x: 1 }, { id: 1, x: 2 }] : [{ id: 1 }] };
  });
  const { rerender } = render(<InstanceGraph ontologyId="1" />);
  fireEvent.click(await screen.findByText('选择概念'));
  fireEvent.click(screen.getByText('查询行为'));
  fireEvent.change(screen.getByLabelText('查询范围'), { target: { value: '3' } });
  async function add() {
    // 每次查询都在弹窗内展示结果列表，加入后弹窗关闭，下次加入需重新查询打开
    fireEvent.click(screen.getByRole('button', { name: /查\s*询$/ }));
    fireEvent.click(await screen.findByText('选择结果'));
    fireEvent.click(screen.getByRole('button', { name: /加入视图/ }));
  }
  await add();
  await screen.findByText(/首次失败/);
  await add();
  await screen.findByText(/再次失败/);
  await add();
  await waitFor(() => expect(screen.queryByText(/再次失败/)).toBeNull());
  await add();
  await waitFor(() => expect(screen.getByRole('button', { name: /清空视图/ })).toBeEnabled());
  expect(attempts).toBe(3);
  expect(call.mock.calls.filter(([, name]) => name === 'b')).toHaveLength(1);
  rerender(<InstanceGraph ontologyId="1" active={false} />);
  load.mockResolvedValue({ concepts: [] });
  rerender(<InstanceGraph ontologyId="1" active />);
  await waitFor(() => expect(screen.queryByText('选择结果')).toBeNull());
});

it('数字参数保留零值，缺少定义的字段按文本输入', async () => {
  load.mockResolvedValue({
    concepts: [{ name: 'stock' }],
    behaviors: [{ name: 'queryStock', op_type: 'query', related_concept: 'stock',
      params: { count: { type: 'number', title: '数量' }, code: null } }],
    object_relations: [],
  });
  call.mockResolvedValue({ success: true, data: [] });
  render(<InstanceGraph ontologyId="2" />);
  fireEvent.click(await screen.findByText('选择概念'));
  fireEvent.click(screen.getByText('查询行为'));
  fireEvent.change(screen.getByPlaceholderText('数量'), { target: { value: '0' } });
  fireEvent.change(screen.getByPlaceholderText('code'), { target: { value: 'A01' } });
  fireEvent.click(screen.getByRole('button', { name: /查\s*询$/ }));
  await waitFor(() => expect(call).toHaveBeenCalledWith('2', 'queryStock', { count: 0, code: 'A01' }));
});

it('查询结果在弹窗中展示，右上角关闭按钮可关闭弹窗', async () => {
  load.mockResolvedValue({
    concepts: [{ name: 'stock' }],
    behaviors: [{ name: 'queryStock', op_type: 'query', related_concept: 'stock', params: {} }],
    object_relations: [],
  });
  call.mockResolvedValue({ success: true, data: [{ id: 1, code: 'A01' }] });
  render(<InstanceGraph ontologyId="3" />);
  fireEvent.click(await screen.findByText('选择概念'));
  fireEvent.click(screen.getByText('查询行为'));
  fireEvent.click(screen.getByRole('button', { name: /查\s*询$/ }));
  const dialog = await screen.findByRole('dialog');
  expect(await within(dialog).findByText('选择结果')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'Close' }));
  await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
});

it('查询范围默认 1 阶，选项为 1/2/3 阶，默认只展开 1 阶', async () => {
  const names = ['a', 'b', 'c'];
  load.mockResolvedValue({
    concepts: names.map(name => ({ name })),
    behaviors: names.map(name => ({ name, op_type: 'query', related_concept: name, params: name === 'a' ? {} : { id: {} } })),
    object_relations: ['a', 'b'].map((source, i) => ({
      name: source, source, target: names[i + 1], source_attr: 'id', target_attr: 'id',
    })),
  });
  call.mockImplementation(async () => ({ success: true, data: [{ id: 1 }] }));
  render(<InstanceGraph ontologyId="4" />);
  fireEvent.click(await screen.findByText('选择概念'));
  fireEvent.click(screen.getByText('查询行为'));
  const depth = screen.getByLabelText('查询范围') as HTMLSelectElement;
  expect(depth.value).toBe('1');
  expect([...depth.options].map(o => o.text)).toEqual(['1阶', '2阶', '3阶']);
  fireEvent.click(screen.getByRole('button', { name: /查\s*询$/ }));
  fireEvent.click(await screen.findByText('选择结果'));
  fireEvent.click(screen.getByRole('button', { name: /加入视图/ }));
  await waitFor(() => expect(screen.getByRole('button', { name: /清空视图/ })).toBeEnabled());
  expect(call.mock.calls.filter(([, name]) => name === 'b')).toHaveLength(1);
  expect(call.mock.calls.filter(([, name]) => name === 'c')).toHaveLength(0);
  expect(await screen.findByText(/已到达 1 阶边界/)).toBeInTheDocument();
});

it('未显式声明 op_type 的历史查询行为按 query 处理（与后端推导一致）', async () => {
  load.mockResolvedValue({
    concepts: [{ name: 'stock', title: '库存' }],
    behaviors: [{ name: 'legacyQuery', related_concept: 'stock', params: {} }],
    object_relations: [],
  });
  call.mockResolvedValue({ success: true, data: [{ id: 1 }] });
  render(<InstanceGraph ontologyId="5" />);
  fireEvent.click(await screen.findByText('选择概念'));
  fireEvent.click(screen.getByText('查询行为'));
  fireEvent.click(screen.getByRole('button', { name: /查\s*询$/ }));
  await waitFor(() => expect(call).toHaveBeenCalledWith('5', 'legacyQuery', {}));
});
