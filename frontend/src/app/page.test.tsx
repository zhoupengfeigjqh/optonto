import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { expect, it, vi } from 'vitest';
import HomePage from './page';
import { getOntologies, getOntologyData, getScenarios } from '@/api/client';

vi.mock('@/api/client', () => ({
  getScenarios: vi.fn(async () => [{ id: '1', name: '仓储' }, { id: '2', name: '采购' }]),
  getOntologies: vi.fn(async () => [
    { id: '8', name: '出库', has_version: false, deployed_version: '' },
    { id: '7', name: '入库', description: '示例', creator: '测试' },
  ]),
  getOntologyData: vi.fn(async () => ({ concepts: [{}] })),
}));

it('待构建本体不加载数据，旧本体仍显示统计和未部署状态', async () => {
  render(<HomePage />);
  expect(await screen.findByText('Concept:1')).toBeVisible();
  expect(screen.getByText('待构建')).toBeVisible();
  expect(screen.getByText('未部署')).toBeVisible();
  expect(screen.queryByText('Concept:0')).toBeNull();
  expect(getOntologyData).toHaveBeenCalledWith('7');
  expect(getOntologyData).not.toHaveBeenCalledWith('8');
});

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

it('新建本体时不再承诺初始版本', async () => {
  const user = userEvent.setup();
  render(<HomePage />);
  await screen.findByRole('link', { name: /入库/ });
  await user.click(screen.getByRole('button', { name: /新建本体/ }));
  expect(await screen.findByRole('dialog')).not.toHaveTextContent(/初始版本|v1\.0/);
});

it('切换业务场景时旧场景卡片立即消失并展示加载态', async () => {
  const user = userEvent.setup();
  const onto = (id: string, name: string) => ({
    id, scenario_id: '1', name, description: '', creator: '',
    has_version: true, active_version: 'v1.0', deployed_version: 'v1.0',
    created_at: '', updated_at: '',
  });
  const scenario = (id: string, name: string) => ({
    id, name, description: '', created_at: '', updated_at: '',
  });
  const data = {
    concepts: [{ name: 'C1', description: '', attributes: [] }],
    object_relations: [], behaviors: [], rules: [], securities: [], data_engines: [],
  };
  let resolveScenario2!: (list: ReturnType<typeof onto>[]) => void;
  let resolveScenario2Data!: (value: typeof data) => void;
  vi.mocked(getScenarios).mockResolvedValueOnce([scenario('1', '生产调度'), scenario('2', '立库')]);
  vi.mocked(getOntologies).mockImplementation((scenarioId: string) => {
    if (scenarioId === '1') return Promise.resolve([onto('2', '订单排程')]);
    return new Promise(resolve => { resolveScenario2 = resolve; });
  });
  vi.mocked(getOntologyData)
    .mockResolvedValueOnce(data)
    .mockImplementation(() => new Promise(resolve => { resolveScenario2Data = resolve; }));

  render(<HomePage />);
  expect(await screen.findByRole('link', { name: /订单排程/ })).toBeInTheDocument();

  await user.click(await screen.findByRole('button', { name: '立库' }));

  // 点击切换后立即进入加载态：旧场景卡片不应残留
  expect(screen.queryByRole('link', { name: /订单排程/ })).not.toBeInTheDocument();
  expect(screen.getByText('加载中...')).toBeInTheDocument();

  resolveScenario2([onto('5', '设备维护')]);
  // 列表返回后卡片立即展示，统计数字后台补齐（先占位）
  expect(await screen.findByRole('link', { name: /设备维护/ })).toBeInTheDocument();
  expect(screen.queryByText('加载中...')).not.toBeInTheDocument();
  expect(screen.getByText('Concept:…')).toBeInTheDocument();
  expect(screen.queryByRole('link', { name: /订单排程/ })).not.toBeInTheDocument();

  resolveScenario2Data(data);
  expect(await screen.findByText('Concept:1')).toBeInTheDocument();
});
