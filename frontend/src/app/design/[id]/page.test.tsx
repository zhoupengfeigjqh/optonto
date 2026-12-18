import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import DesignPage from './page';

const { getOntology, versionChild, save } = vi.hoisted(() => ({
  getOntology: vi.fn(), versionChild: vi.fn(() => null), save: vi.fn(),
}));
vi.mock('next/navigation', () => ({ useParams: () => ({ id: '7' }), useRouter: () => ({}) }));
vi.mock('@uiw/react-codemirror', () => ({ default: () => null }));
vi.mock('@/api/client', () => ({
  getOntology,
  getDeployVersions: async () => ({ versions: [{ version: 'v2', docs: [], count: 1, health: { exists: !!save.mock.calls.length } }] }),
  getDeployedVersion: async () => ({ deployed_version: save.mock.calls.length ? 'v2' : '' }),
  getDeployPreview: async () => ({ merged: { concepts: [] }, stats: {} }),
  getDeployedOntology: async () => ({ content: 'concepts: []' }),
  saveVersionToDisk: save,
}));
vi.mock('@/components/Design/ConversationManager', () => ({ default: () => <div>对话内容</div> }));
vi.mock('@/components/Design/DatabaseConfig', () => ({ default: () => <div>连接配置</div> }));
vi.mock('@/components/Design/RequirementSummary', () => ({ default: () => null }));
vi.mock('@/components/Design/ConceptTable', () => ({ default: versionChild }));
vi.mock('@/components/Design/RelationTable', () => ({ default: versionChild }));
vi.mock('@/components/Design/BehaviorTable', () => ({ default: versionChild }));
vi.mock('@/components/Design/RuleTable', () => ({ default: versionChild }));
vi.mock('@/components/Design/FunctionTable', () => ({ default: versionChild }));
vi.mock('@/components/Design/SecurityTable', () => ({ default: versionChild }));
vi.mock('@/components/Design/SkillManagement', () => ({ default: versionChild }));
vi.mock('@/components/Design/DataEngineTable', () => ({ default: versionChild }));
vi.mock('@/components/Design/MCPPublish', () => ({ default: versionChild }));
vi.mock('@/components/View/OntologyGraph', () => ({ default: versionChild }));
vi.mock('@/components/View/InstanceGraph', () => ({ default: versionChild }));

const button = (name: string) => screen.getByRole('button', { name });
const restricted = ['本体明细', '权限控制', '本体展示', '智能体'];

beforeEach(() => {
  vi.clearAllMocks();
  window.history.replaceState(null, '', '/design/7');
  getOntology.mockResolvedValue({ name: '入库', has_version: false, deployed_version: '' });
});

it.each(['', '?section=design&tab=concepts', '?section=security&tab=securities', '?section=view&tab=instance', '?section=agent&tab=agent-app'])('待构建入口 %s 回到对话且不挂载版本组件', async query => {
  window.history.replaceState(null, '', `/design/7${query}`);
  render(<DesignPage />);
  expect(await screen.findByText('对话内容')).toBeVisible();
  expect(window.location.search).toBe('?section=requirements&tab=requirements');
  for (const name of restricted) expect(button(name)).toBeDisabled();
  fireEvent.click(button('折叠侧栏'));
  for (const name of restricted) {
    expect(button(name)).toBeDisabled();
    expect(button(name).title).toContain('合并首个完整版本');
  }
  expect(versionChild).not.toHaveBeenCalled();
});

it('数据库配置可用，其余数据引擎页签不请求本体', async () => {
  getOntology.mockResolvedValueOnce({ name: '入库', active_version: null });
  window.history.replaceState(null, '', '?section=data-engine&tab=database-config');
  render(<DesignPage />);
  expect(await screen.findByText('连接配置')).toBeVisible();
  for (const name of ['接口映射', 'MCP发布', '实例集合']) {
    fireEvent.click(button(name));
    expect(screen.getByText(/本体待构建/)).toBeVisible();
  }
  expect(versionChild).not.toHaveBeenCalled();
});

it('旧本体默认打开明细', async () => {
  getOntology.mockResolvedValueOnce({ name: '入库' });
  render(<DesignPage />);
  expect(await screen.findByRole('button', { name: '概念' })).toBeEnabled();
  expect(versionChild).toHaveBeenCalled();
});

it('首次合并自动激活后刷新徽标并解锁栏目，停留在部署页', async () => {
  window.history.replaceState(null, '', '?section=requirements&tab=deployment');
  render(<DesignPage />);
  expect(await screen.findByText('待构建')).toBeVisible();
  expect(screen.getByText(/自动激活/)).toBeVisible();
  expect(versionChild).not.toHaveBeenCalled();
  const merge = screen.getByRole('button', { name: /本体合并/ });
  await waitFor(() => expect(merge).toBeEnabled());
  fireEvent.click(merge);
  save.mockResolvedValue({ message: '合并完成' });
  getOntology.mockResolvedValue({ name: '入库', has_version: true, deployed_version: 'v2' });
  fireEvent.click(await screen.findByText('确认合并'));
  expect(await screen.findByText('已部署: v2')).toBeVisible();
  for (const name of restricted) expect(button(name)).toBeEnabled();
  expect(versionChild).toHaveBeenCalled();
  expect(merge).toBeDisabled();
  expect(screen.getByRole('button', { name: /\s部\s*署$/ })).toBeDisabled();
});
