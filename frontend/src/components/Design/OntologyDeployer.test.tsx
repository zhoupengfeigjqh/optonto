import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { it, expect, vi } from 'vitest';
import OntologyDeployer from './OntologyDeployer';

const { save, archived } = vi.hoisted(() => ({ save: vi.fn(), archived: vi.fn() }));
vi.mock('@uiw/react-codemirror', () => ({ default: () => null }));
vi.mock('@/api/client', () => ({
  getDeployVersions: async () => ({ versions: [{
    version: '2', docs: [], count: 1, health: { exists: true, stale: !save.mock.calls.length },
  }] }),
  getDeployedVersion: async () => ({ deployed_version: '1' }),
  getDeployPreview: async () => ({ merged: { concepts: [] }, stats: {} }),
  getVersionPreview: archived,
  saveVersionToDisk: save,
  deployOntology: async () => ({ message: '部署成功', deployed_version: '2' }),
  getDeployedOntology: async () => ({ content: 'concepts: []' }),
}));

it('异常存档只允许重新合并，恢复后才允许部署', async () => {
  save.mockResolvedValue({ message: '完成' });
  archived.mockResolvedValue({ merged: { concepts: [] }, stats: {} });
  const refresh = vi.fn();
  render(<OntologyDeployer ontologyId="1" activeTab="deployment" onVersionChange={refresh} />);
  const merge = screen.getByRole('button', { name: /本体合并/ });
  const deploy = screen.getByRole('button', { name: /部\s*署/ });
  await waitFor(() => expect(merge).toBeEnabled());
  expect(deploy).toBeDisabled();
  expect(archived).not.toHaveBeenCalled();
  fireEvent.click(merge);
  fireEvent.click(await screen.findByText('确认合并'));
  await waitFor(() => expect(deploy).toBeEnabled());
  expect(merge).toBeDisabled();
  expect(archived).toHaveBeenCalledTimes(1);
  expect(refresh).toHaveBeenCalledTimes(1);
  expect(screen.queryByText(/自动激活/)).toBeNull();
  fireEvent.click(deploy);
  fireEvent.click(await screen.findByRole('button', { name: '确认部署' }));
  await waitFor(() => expect(refresh).toHaveBeenCalledTimes(2));
  expect(deploy).toBeDisabled();
});
