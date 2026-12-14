import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { it, vi, expect } from 'vitest';
import SecurityTable from './SecurityTable';

const { update } = vi.hoisted(() => ({ update: vi.fn() }));
vi.mock('@/api/client', () => ({
  getBehaviors: async () => [{ name: 'lookup', op_type: 'query' }],
  getSecurities: async () => [{ action_name: 'lookup', scope: ['disable'] }],
  updateSecurity: update,
}));

it('保存查询配置保留原有范围，区分配置已保存和运行时生效', async () => {
  render(<SecurityTable ontologyId="1" activeTab="securities" />);
  expect(screen.getByText(/securities\.yaml/)).toBeVisible();
  expect(screen.getByText(/会限制实例视图/)).toBeVisible();
  fireEvent.click(await screen.findByLabelText('编辑权限'));
  fireEvent.click(screen.getByLabelText('保存权限'));
  await waitFor(() => expect(update).toHaveBeenCalledWith('1', 'lookup', {
    action_name: 'lookup', scope: ['disable'], confirm: false, confirm_content: '',
  }));
  expect(await screen.findByText(/行为配置已保存/)).toBeVisible();
});
