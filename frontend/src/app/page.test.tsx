import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { expect, it, vi } from 'vitest';
import HomePage from './page';

vi.mock('@/api/client', () => ({
  getScenarios: async () => [{ id: '1', name: '仓储' }, { id: '2', name: '采购' }],
  getOntologies: async () => [{ id: '7', name: '入库', description: '示例', creator: '测试' }],
  getOntologyData: async () => ({}),
}));

it('键盘选择场景后可独立打开本体编辑表单，标签能定位控件', async () => {
  const user = userEvent.setup();
  render(<HomePage />);
  const scenario = await screen.findByRole('button', { name: '采购' });
  scenario.focus();
  await user.keyboard(' ');
  expect(scenario).toHaveAttribute('aria-pressed', 'true');
  const link = await screen.findByRole('link', { name: /入库/ });
  expect(link).toHaveAttribute('href', '/design/7');
  expect(link).toHaveAttribute('target', 'design_7');
  link.focus();
  await user.tab();
  expect(screen.getByRole('button', { name: '编辑本体 入库' })).toHaveFocus();
  await user.keyboard('{Enter}');
  expect(await screen.findByLabelText(/本体名称/)).toBeRequired();
  expect(screen.getByLabelText('本体描述')).toHaveValue('示例');
  expect(screen.getByLabelText('创建人')).toHaveValue('测试');
});

it('用键盘打开新建场景并通过关联标签编辑名称', async () => {
  const user = userEvent.setup();
  render(<HomePage />);
  await screen.findByRole('link', { name: /入库/ });
  screen.getByRole('button', { name: '新建业务场景' }).focus();
  await user.keyboard('{Enter}');
  const name = await screen.findByLabelText(/业务场景名称/);
  await user.click(screen.getByText(/业务场景名称/));
  expect(name).toHaveFocus();
  expect(screen.getByLabelText('业务场景描述')).toBeInTheDocument();
});

it('新建本体时显示初始版本', async () => {
  const user = userEvent.setup();
  render(<HomePage />);
  await screen.findByRole('link', { name: /入库/ });
  await user.click(screen.getByRole('button', { name: /新建本体/ }));
  expect(await screen.findByRole('dialog')).toHaveTextContent('初始版本为 v1.0');
});
