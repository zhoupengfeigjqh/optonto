import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, expect, it, vi } from 'vitest';
import { message } from 'antd';
import ConversationManager from './ConversationManager';
import { selectOption } from '@/test/antd';

const preview = vi.hoisted(() => vi.fn());
const draftCandidates = vi.hoisted(() => vi.fn());
const draftPrecheck = vi.hoisted(() => vi.fn());
const createThread = vi.hoisted(() => vi.fn());
vi.mock('@/api/client', () => ({
  getNextThreadVersion: preview,
  getThreads: async () => [],
  deleteThread: async () => ({ message: 'ok' }),
  updateThread: async () => ({}),
  listOntologyRefCandidates: async () => ({ candidates: [], max_count: 20 }),
  precheckOntologyRefs: async () => ({
    allowed: true, max_tokens: 20000, token_estimate: 100, conflicts: [], reason: null,
  }),
  listDraftRefCandidates: draftCandidates,
  precheckDraftRef: draftPrecheck,
  createThread,
}));
vi.mock('./ConversationChat', () => ({ default: () => null }));

const draftCandidate = {
  run_id: 'run-1',
  name: '入库草稿',
  display_name: '入库草稿',
  topic: '入库流程',
  created_at: '2026-12-01T02:03:00.000Z',
  status: 'succeeded',
  delivery_status: 'passed_auto',
  delivery_label: '自动校验通过',
  question_count: 2,
  parent_run_id: null,
  referenceable: true,
  skip_reason: null,
};

beforeEach(() => {
  preview.mockReset().mockResolvedValue({ version: 'v1.11' });
  draftCandidates.mockReset().mockResolvedValue({ candidates: [] });
  draftPrecheck.mockReset();
  createThread.mockReset().mockResolvedValue({ id: '1', version: 'v1.11' });
});

it.each([true, false])('创建后提示实际版本，预览成功为 %s', async (available) => {
  if (available) preview.mockResolvedValueOnce({ version: 'v1.10' });
  else preview.mockRejectedValueOnce(new Error('offline'));
  const success = vi.spyOn(message, 'success');
  const user = userEvent.setup();
  render(<ConversationManager scenarioName="仓储" ontologyName="入库" />);
  await user.click(screen.getByRole('button', { name: /新建定稿/ }));
  await waitFor(() => expect(screen.getByText(available ? 'v1.10' : /创建时自动分配版本号/)).toBeVisible());
  expect(preview).toHaveBeenCalledWith('仓储', '入库');
  await user.click(screen.getByRole('button', { name: /确认创建/ }));
  expect(success).toHaveBeenCalledWith('定稿已创建，版本号为 v1.11');
  success.mockRestore();
});

it('选择当前本体草稿后预检并随创建请求下发 draft_ref', async () => {
  draftCandidates.mockResolvedValue({ candidates: [draftCandidate] });
  draftPrecheck.mockResolvedValue({
    allowed: true, max_tokens: 8000, token_estimate: 512, reason: null,
    name: '入库草稿', display_name: '入库草稿',
    counts: { concepts: 2, attributes: 5, relations: 1, constraints: 1, cqs: 2 },
  });
  const success = vi.spyOn(message, 'success');
  const user = userEvent.setup();
  render(<ConversationManager scenarioName="仓储" ontologyName="入库" ontologyId="oid-1" />);
  await user.click(screen.getByRole('button', { name: /新建定稿/ }));
  await waitFor(() => expect(draftCandidates).toHaveBeenCalledWith('oid-1'));
  await waitFor(() => expect(document.querySelectorAll('.ant-select-selector').length).toBe(2));
  selectOption('入库草稿', 1);
  await waitFor(() => expect(draftPrecheck).toHaveBeenCalledWith('oid-1', 'run-1'));
  expect(await screen.findByText(/512 \/ 8000 tokens/)).toBeInTheDocument();
  expect(screen.getByText(/原始 CQ 2/)).toBeInTheDocument();
  await user.click(screen.getByRole('button', { name: /确认创建/ }));
  await waitFor(() => expect(createThread).toHaveBeenCalledWith(
    '新定稿', '仓储', '入库', undefined, { ontology_id: 'oid-1', run_id: 'run-1' },
  ));
  expect(success).toHaveBeenCalledWith('定稿已创建，版本号为 v1.11');
  success.mockRestore();
});

it('草稿预检超限时阻断创建并提示原因', async () => {
  draftCandidates.mockResolvedValue({ candidates: [draftCandidate] });
  draftPrecheck.mockResolvedValue({
    allowed: false, max_tokens: 100, token_estimate: 500,
    reason: '草稿参考内容约 500 tokens，超过上限 100；请精简草稿或改选其他草稿',
    name: '入库草稿', display_name: '入库草稿',
    counts: { concepts: 2, attributes: 5, relations: 1, constraints: 1, cqs: 2 },
  });
  const error = vi.spyOn(message, 'error');
  const user = userEvent.setup();
  render(<ConversationManager scenarioName="仓储" ontologyName="入库" ontologyId="oid-1" />);
  await user.click(screen.getByRole('button', { name: /新建定稿/ }));
  await waitFor(() => expect(document.querySelectorAll('.ant-select-selector').length).toBe(2));
  await waitFor(() => expect(draftCandidates).toHaveBeenCalledWith('oid-1'));
  selectOption('入库草稿', 1);
  await waitFor(() => expect(screen.getByText(/超过上限 100/)).toBeInTheDocument());
  await user.click(screen.getByRole('button', { name: /确认创建/ }));
  await waitFor(() => expect(error).toHaveBeenCalledWith(expect.stringContaining('超过上限')));
  expect(createThread).not.toHaveBeenCalled();
  expect(screen.getByRole('dialog')).toBeInTheDocument();
  error.mockRestore();
});

it('草稿候选加载失败不阻断创建', async () => {
  draftCandidates.mockRejectedValue(new Error('offline'));
  const error = vi.spyOn(message, 'error');
  const success = vi.spyOn(message, 'success');
  const user = userEvent.setup();
  render(<ConversationManager scenarioName="仓储" ontologyName="入库" ontologyId="oid-1" />);
  await user.click(screen.getByRole('button', { name: /新建定稿/ }));
  await waitFor(() => expect(error).toHaveBeenCalledWith(expect.stringContaining('加载可引用草稿失败')));
  await user.click(screen.getByRole('button', { name: /确认创建/ }));
  await waitFor(() => expect(createThread).toHaveBeenCalledWith(
    '新定稿', '仓储', '入库', undefined, undefined,
  ));
  expect(success).toHaveBeenCalled();
  success.mockRestore();
  error.mockRestore();
});
