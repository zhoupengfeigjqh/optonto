/**
 * ConversationChat 单测（章程 III：属性传递 / 事件触发 / 边界条件）。
 *
 * 本组件在本轮新增的职责是**消费压缩相关 SSE 事件**：
 * - `status` → 归档进度提示（不进消息正文）
 * - `error`  → 错误横幅（不再伪装成助手回复落 messages）
 * - `archived_rounds` → 刷新「前 N 轮已归档」徽标
 * 因此测试手段是「喂一段可控的 SSE 事件流，断言界面落到正确状态」。
 */
import userEvent from '@testing-library/user-event';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';

vi.mock('@/api/client', () => ({
  getThread: vi.fn(),
  chatStream: vi.fn(),
  clearChat: vi.fn(),
  deleteRound: vi.fn(),
  exportThread: vi.fn(),
  validateAnalysis: vi.fn(),
  listOntologyRefCandidates: vi.fn(),
  listDraftRefCandidates: vi.fn(),
}));
vi.mock('@/lib/markdown', () => ({ renderMarkdown: (text: string) => text }));

import ConversationChat from './ConversationChat';
import * as api from '@/api/client';

const encoder = new TextEncoder();

/** 手动可控的 SSE 流：用于在「流未结束」时断言中间态（status 提示）。 */
function controlledStream() {
  let controller!: ReadableStreamDefaultController<Uint8Array>;
  const stream = new ReadableStream<Uint8Array>({ start(c) { controller = c; } });
  return {
    stream,
    push(event: object) {
      controller.enqueue(encoder.encode(`data: ${JSON.stringify(event)}\n`));
    },
    close() { controller.close(); },
  };
}

const okResponse = (stream: ReadableStream<Uint8Array>) => ({ ok: true, body: stream }) as unknown as Response;

function thread(over: Record<string, unknown> = {}) {
  return {
    id: 't1',
    title: '人机定稿',
    status: 'exploring',
    created_at: '',
    updated_at: '',
    messages: [{ role: 'user', content: '我们做供应链', timestamp: '' }],
    ...over,
  } as any;
}

function setup() {
  const props = { threadId: 't1', onBack: vi.fn(), scenarioName: '生产调度', ontologyName: '原材料采购和库存' };
  render(<ConversationChat {...props} />);
  return props;
}

/** 输入并发送一条消息（antd 对「图标+2 个汉字」不插空格，用正则匹配） */
async function send(text: string) {
  const textarea = await screen.findByPlaceholderText('输入您的需求或问题... (Shift+Enter 换行)');
  fireEvent.change(textarea, { target: { value: text } });
  fireEvent.click(screen.getByRole('button', { name: /发\s*送/ }));
}

beforeEach(() => {
  vi.mocked(api.getThread).mockResolvedValue(thread());
  vi.mocked(api.listDraftRefCandidates).mockResolvedValue({ candidates: [] } as any);
});

describe('ConversationChat 上下文归档展示', () => {
  it('无 context 时不显示归档徽标', async () => {
    setup();
    await screen.findByText('人机定稿');
    expect(screen.queryByText(/轮已归档/)).toBeNull();
  });

  it('有 context 时显示「前 N 轮已归档」，点击可查看摘要', async () => {
    vi.mocked(api.getThread).mockResolvedValue(thread({
      context: { summary: '【业务对象与概念】订单', covered_until: 60, archived_rounds: 30, summary_tokens: 120 },
    }));
    setup();

    const badge = await screen.findByText(/前 30 轮已归档/);
    fireEvent.click(badge);

    expect(await screen.findByText('已归档的历史摘要')).toBeTruthy();
    expect(await screen.findByText('【业务对象与概念】订单')).toBeTruthy();
  });

  it('covered_until 为 0 时不显示徽标（空摘要不算归档）', async () => {
    vi.mocked(api.getThread).mockResolvedValue(thread({
      context: { summary: '', covered_until: 0, archived_rounds: 0 },
    }));
    setup();
    await screen.findByText('人机定稿');
    expect(screen.queryByText(/轮已归档/)).toBeNull();
  });
});

describe('ConversationChat 压缩相关 SSE 事件', () => {
  it('status 事件显示整理提示，结束后清除且不进入消息正文', async () => {
    const s = controlledStream();
    vi.mocked(api.chatStream).mockResolvedValue(okResponse(s.stream));
    setup();
    await screen.findByText('人机定稿');

    await send('继续');
    s.push({ status: '正在整理更早的对话…', done: false });

    expect(await screen.findByText('正在整理更早的对话…')).toBeTruthy();

    s.push({ token: '好的', done: false });
    s.close();

    await waitFor(() => expect(screen.queryByText('正在整理更早的对话…')).toBeNull());
    expect(screen.queryByText(/正在整理更早的对话…/)).toBeNull();
  });

  it('error 事件走错误横幅，不伪装成助手回复', async () => {
    const s = controlledStream();
    vi.mocked(api.chatStream).mockResolvedValue(okResponse(s.stream));
    setup();
    await screen.findByText('人机定稿');

    await send('继续');
    s.push({ error: 'context length exceeded', done: false });
    s.close();

    expect(await screen.findByText(/调用出错：context length exceeded/)).toBeTruthy();
    // 错误文本不得进入消息气泡
    expect(screen.queryByText(/\[错误:/)).toBeNull();
  });

  it('archived_rounds 事件触发归档状态刷新', async () => {
    vi.mocked(api.getThread)
      .mockResolvedValueOnce(thread())
      .mockResolvedValue(thread({
        context: { summary: '【规则与约束】无', covered_until: 62, archived_rounds: 31, summary_tokens: 80 },
      }));
    const s = controlledStream();
    vi.mocked(api.chatStream).mockResolvedValue(okResponse(s.stream));
    setup();
    await screen.findByText('人机定稿');

    await send('继续');
    s.push({ status: '已归档前 31 轮对话', archived_rounds: 31, done: false });
    s.push({ token: '继续', done: false });
    s.close();

    expect(await screen.findByText(/前 31 轮已归档/)).toBeTruthy();
  });
});

it('可以用空格选中、用回车取消助手回复并同步导出状态', async () => {
  const user = userEvent.setup();
  vi.mocked(api.getThread).mockResolvedValue(thread({ messages: [{ role: 'assistant', content: '库存分析' }] }));
  setup();
  const reply = await screen.findByRole('button', { name: /助手回复/ });
  const exportButton = screen.getByRole('button', { name: /导出需求/ });
  reply.focus();
  await user.keyboard(' ');
  expect(reply).toHaveAttribute('aria-pressed', 'true');
  expect(exportButton).toBeEnabled();
  await user.keyboard('{Enter}');
  expect(reply).toHaveAttribute('aria-pressed', 'false');
  expect(exportButton).toBeDisabled();
});

describe('ConversationChat 删除对话轮次', () => {
  const twoRounds = () => thread({
    messages: [
      { id: 'u1', role: 'user', content: '第一问', timestamp: '' },
      { id: 'a1', role: 'assistant', content: '第一答', timestamp: '' },
      { id: 'u2', role: 'user', content: '第二问', timestamp: '' },
      { id: 'a2', role: 'assistant', content: '第二答', timestamp: '' },
    ],
  });

  it('点击删除按钮二次确认后调用接口，并隐藏整轮消息、清空选中态', async () => {
    vi.mocked(api.getThread).mockResolvedValue(twoRounds());
    const updated = twoRounds();
    updated.messages[0].deleted_at = '2026-12-18T00:00:00+00:00';
    updated.messages[1].deleted_at = '2026-12-18T00:00:00+00:00';
    vi.mocked(api.deleteRound).mockResolvedValue(updated);
    setup();

    const selectFirst = await screen.findByRole('button', { name: /选择第 2 条消息中的助手回复/ });
    fireEvent.click(selectFirst);
    expect(screen.getByRole('button', { name: /导出需求/ })).toBeEnabled();

    fireEvent.click(screen.getByRole('button', { name: '删除第 1 轮对话' }));
    // Modal.confirm 的标题 span 会与父容器文本重复，沿用仓库惯例用 findAllByText
    expect((await screen.findAllByText('确认删除本轮对话')).length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole('button', { name: /确认删除/ }));

    await waitFor(() => expect(api.deleteRound).toHaveBeenCalledWith('t1', 'u1'));
    await waitFor(() => expect(screen.queryByText('第一问')).toBeNull());
    expect(screen.queryByText('第一答')).toBeNull();
    expect(screen.getByText('第二问')).toBeTruthy();
    expect(screen.getByText('第二答')).toBeTruthy();
    expect(screen.getByRole('button', { name: /导出需求/ })).toBeDisabled();
  });

  it('已归档轮次的删除按钮禁用，未归档轮次可删除', async () => {
    vi.mocked(api.getThread).mockResolvedValue(thread({
      messages: [
        { id: 'u1', role: 'user', content: '第一问', timestamp: '' },
        { id: 'a1', role: 'assistant', content: '第一答', timestamp: '' },
        { id: 'u2', role: 'user', content: '第二问', timestamp: '' },
        { id: 'a2', role: 'assistant', content: '第二答', timestamp: '' },
      ],
      context: { summary: '【已归档】第一轮', covered_until: 2, archived_rounds: 1, summary_tokens: 10 },
    }));
    setup();
    await screen.findByText('第二问');
    expect(screen.getByRole('button', { name: '删除第 1 轮对话' })).toBeDisabled();
    expect(screen.getByRole('button', { name: '删除第 2 轮对话' })).toBeEnabled();
  });
});

describe('ConversationChat 本体草稿参考标签', () => {
  const draftSnapshot = {
    snapshot_at: new Date(2026, 11, 29, 14, 5).toISOString(),
    max_tokens: 8000,
    token_estimate: 512,
    run_id: 'run-1',
    name: '入库草稿',
    display_name: '入库流程草稿',
    created_at: '2026-12-01T02:03:00.000Z',
    counts: { concepts: 2, attributes: 5, relations: 1, constraints: 1, cqs: 2 },
    prompt_text: '=== 本体草稿参考（参考建议，非硬约束）===',
  };

  it('展示草稿名与快照时间；候选里已无该草稿时标注缺失', async () => {
    vi.mocked(api.getThread).mockResolvedValue(thread({ draft_refs: draftSnapshot }));
    vi.mocked(api.listDraftRefCandidates).mockResolvedValue({ candidates: [] } as any);
    render(<ConversationChat threadId="t1" onBack={vi.fn()} ontologyId="oid-1" />);
    expect(await screen.findByText('草稿：入库流程草稿')).toBeInTheDocument();
    expect(screen.getByText(/快照 2026-12-29 14:05/)).toBeInTheDocument();
    await waitFor(() => expect(api.listDraftRefCandidates).toHaveBeenCalledWith('oid-1'));
    expect(await screen.findByText(/原草稿已不存在/)).toBeInTheDocument();
  });

  it('草稿仍在时不标注缺失；未传本体 id 时不做判定', async () => {
    vi.mocked(api.getThread).mockResolvedValue(thread({ draft_refs: draftSnapshot }));
    vi.mocked(api.listDraftRefCandidates).mockResolvedValue({
      candidates: [{ run_id: 'run-1' }],
    } as any);
    const { unmount } = render(
      <ConversationChat threadId="t1" onBack={vi.fn()} ontologyId="oid-1" />,
    );
    await waitFor(() => expect(api.listDraftRefCandidates).toHaveBeenCalledWith('oid-1'));
    expect(screen.queryByText(/原草稿已不存在/)).toBeNull();
    unmount();

    render(<ConversationChat threadId="t1" onBack={vi.fn()} />);
    expect(await screen.findByText('草稿：入库流程草稿')).toBeInTheDocument();
    expect(screen.queryByText(/原草稿已不存在/)).toBeNull();
  });
});
