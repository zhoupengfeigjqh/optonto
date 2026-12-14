import { render, screen, fireEvent, waitFor } from '@testing-library/react';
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
  Select: ({ options, onChange, placeholder }: any) =>
    <button onClick={() => onChange(options[0].value)}>{placeholder}</button>,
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
  fireEvent.click(screen.getByRole('button', { name: /查\s*询$/ }));
  async function add() {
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
