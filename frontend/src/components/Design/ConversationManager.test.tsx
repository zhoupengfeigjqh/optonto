import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { expect, it, vi } from 'vitest';
import { message } from 'antd';
import ConversationManager from './ConversationManager';

const preview = vi.hoisted(() => vi.fn());
vi.mock('@/api/client', () => ({
  getNextThreadVersion: preview,
  listOntologyRefCandidates: async () => ({ candidates: [] }),
  createThread: async () => ({ id: '1', version: 'v1.11' }),
}));
vi.mock('./ConversationChat', () => ({ default: () => null }));

it.each([true, false])('创建后提示实际版本，预览成功为 %s', async (available) => {
  if (available) preview.mockResolvedValueOnce({ version: 'v1.10' });
  else preview.mockRejectedValueOnce(new Error('offline'));
  const success = vi.spyOn(message, 'success');
  const user = userEvent.setup();
  render(<ConversationManager scenarioName="仓储" ontologyName="入库" />);
  await user.click(screen.getByRole('button', { name: /新建对话/ }));
  await waitFor(() => expect(screen.getByText(available ? 'v1.10' : /创建时自动分配版本号/)).toBeVisible());
  expect(preview).toHaveBeenCalledWith('仓储', '入库');
  await user.click(screen.getByRole('button', { name: /确认创建/ }));
  expect(success).toHaveBeenCalledWith('对话已创建，版本号为 v1.11');
  success.mockRestore();
});
