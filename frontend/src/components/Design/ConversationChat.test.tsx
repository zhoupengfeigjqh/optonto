/**
 * ConversationChat 单测（章程 III：属性传递 / 事件触发 / 边界条件；spec 018：阶段分片）。
 *
 * 覆盖：
 * - 上下文归档展示与压缩相关 SSE 事件（既有能力回归）
 * - 选中助手回复、删除轮次、草稿参考标签（既有能力回归）
 * - US1 阶段说明前置 / 输入锁定 / 开始解锁 / 刷新恢复
 * - US2 严格顺序推进 / 导出结束阶段 / 下一阶段确认与手动推进 / 最终阶段结束
 * - US3 已完成阶段回退查看 / 修改失效 / 失效消息不可选
 * - US5 409 冲突刷新 / 提交防重 / 重新加载清空瞬态
 */
import userEvent from '@testing-library/user-event';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { message } from 'antd';
import { ApiError } from '@/api/http-error';
import type {
  ExportThreadResult, StageActionResult, StageDefinition, StageState, Thread,
} from '@/api/client';

vi.mock('@/api/client', () => ({
  getThread: vi.fn(),
  chatStream: vi.fn(),
  clearChat: vi.fn(),
  deleteRound: vi.fn(),
  exportThread: vi.fn(),
  validateAnalysis: vi.fn(),
  stageAction: vi.fn(),
  listOntologyRefCandidates: vi.fn(),
  listDraftRefCandidates: vi.fn(),
}));
const markdownMock = vi.hoisted(() => ({ renderMarkdown: vi.fn((text: string) => text) }));
vi.mock('@/lib/markdown', () => ({ renderMarkdown: markdownMock.renderMarkdown }));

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
      controller.enqueue(encoder.encode(`data: ${JSON.stringify(event)}\n\n`));
    },
    close() { controller.close(); },
  };
}

const okResponse = (stream: ReadableStream<Uint8Array>) => ({ ok: true, body: stream }) as unknown as Response;

const STAGE_IDS = ['阶段0', '阶段1A', '阶段1B', '阶段2A', '阶段2B', '阶段3', '阶段4A', '阶段4B', '阶段5A', '阶段5B', '阶段6'];
const STAGE_NAMES = [
  '领域聚焦', '概念清单确认', '属性确认', '概念关系确认（类级）', '对象关系确认（实例级）',
  '行为确认', '候选函数清单', '函数确认', '候选规则清单', '规则确认', '全局检查与汇总',
];
const STAGES: StageDefinition[] = STAGE_IDS.map((id, idx) => ({
  id,
  name: STAGE_NAMES[idx],
  unit: `${id}单元划分`,
  goal: `${id}要做啥`,
  entry: `${id}进入条件`,
  exit: `${id}退出条件`,
}));

const stateOf = (over: Partial<StageState> = {}): StageState => ({
  current_stage: '阶段0',
  done_stages: [],
  invalidated_stages: [],
  intro_shown: true,
  exported_current: false,
  revision: 1,
  ...over,
});

function thread(over: Partial<Thread> = {}): Thread {
  return {
    id: 't1',
    title: '人机定稿',
    status: 'exploring',
    created_at: '',
    updated_at: '',
    messages: [{ role: 'user', content: '我们做供应链', timestamp: '' }],
    stage_state: stateOf(),
    stages: STAGES,
    ...over,
  };
}

interface ChatProps {
  threadId: string;
  onBack: () => void;
  ontologyId?: string;
  scenarioName?: string;
  ontologyName?: string;
}

function setup(over: Partial<ChatProps> = {}) {
  const props: ChatProps = {
    threadId: 't1', onBack: vi.fn(), scenarioName: '生产调度', ontologyName: '原材料采购和库存', ...over,
  };
  const { unmount } = render(<ConversationChat {...props} />);
  return { ...props, unmount };
}

async function ready() {
  await screen.findByText('人机定稿');
}

/** 输入并发送一条消息（antd 对「图标+2 个汉字」不插空格，用正则匹配） */
async function send(text: string) {
  const textarea = await screen.findByPlaceholderText('输入您的需求或问题... (Shift+Enter 换行)');
  fireEvent.change(textarea, { target: { value: text } });
  fireEvent.click(screen.getByRole('button', { name: /发\s*送/ }));
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => { resolve = res; reject = rej; });
  return { promise, resolve, reject };
}

const input = () => screen.getByLabelText('需求或问题');
const exportButton = () => screen.getByRole('button', { name: /导出需求/ });
const validateButton = () => screen.getByRole('button', { name: /验\s*证/ });
const stageButton = (id: string) => screen.getByRole('button', { name: new RegExp(`^${id} `) });
const selectReply = (idx = 0) => fireEvent.click(
  screen.getByRole('button', { name: `选择第 ${idx + 1} 条消息中的助手回复` }),
);

beforeEach(() => {
  vi.mocked(api.getThread).mockReset().mockResolvedValue(thread());
  vi.mocked(api.chatStream).mockReset();
  vi.mocked(api.clearChat).mockReset();
  vi.mocked(api.deleteRound).mockReset();
  vi.mocked(api.exportThread).mockReset();
  vi.mocked(api.validateAnalysis).mockReset();
  vi.mocked(api.stageAction).mockReset();
  vi.mocked(api.listOntologyRefCandidates).mockReset();
  vi.mocked(api.listDraftRefCandidates).mockReset().mockResolvedValue({ candidates: [] });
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
  vi.mocked(api.getThread).mockResolvedValue(thread({
    messages: [{ role: 'assistant', content: '库存分析', timestamp: '' }],
  }));
  setup();
  const reply = await screen.findByRole('button', { name: /助手回复/ });
  const exportBtn = screen.getByRole('button', { name: /导出需求/ });
  reply.focus();
  await user.keyboard(' ');
  expect(reply).toHaveAttribute('aria-pressed', 'true');
  expect(exportBtn).toBeEnabled();
  await user.keyboard('{Enter}');
  expect(reply).toHaveAttribute('aria-pressed', 'false');
  expect(exportBtn).toBeDisabled();
});

describe('ConversationChat 错误处理与中断', () => {
  it('SSE 请求返回非 2xx 时解析服务端 message 展示错误横幅', async () => {
    vi.mocked(api.chatStream).mockResolvedValue({
      ok: false, status: 409,
      json: async () => ({ code: 409, message: '对话生成中，请稍候重试', detail: null }),
    } as unknown as Response);
    setup();
    await ready();

    await send('继续');
    expect(await screen.findByText(/调用出错：对话生成中，请稍候重试/)).toBeTruthy();
  });

  it('非 JSON 错误体回退到状态码文案', async () => {
    vi.mocked(api.chatStream).mockResolvedValue({
      ok: false, status: 502,
      json: async () => { throw new Error('not json'); },
    } as unknown as Response);
    setup();
    await ready();

    await send('继续');
    expect(await screen.findByText(/调用出错：请求失败（HTTP 502）/)).toBeTruthy();
  });

  it('加载线程时展示服务端持久化的上次错误，并可手动关闭', async () => {
    vi.mocked(api.getThread).mockResolvedValue(thread({
      last_error: { message: '上游模型超时', at: '2026-12-31T00:00:00Z' },
    }));
    setup();
    expect(await screen.findByText(/调用出错：上游模型超时/)).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: '关闭' }));
    expect(screen.queryByText(/调用出错：上游模型超时/)).toBeNull();
  });

  it('离开页面时中断仍在进行的对话请求', async () => {
    const s = controlledStream();
    vi.mocked(api.chatStream).mockResolvedValue(okResponse(s.stream));
    const { unmount } = setup();
    await ready();

    await send('继续');
    await waitFor(() => expect(api.chatStream).toHaveBeenCalled());
    const signal = vi.mocked(api.chatStream).mock.calls[0][3] as AbortSignal;
    expect(signal.aborted).toBe(false);

    unmount();
    expect(signal.aborted).toBe(true);
    s.close();
  });

  it('清空对话同时清除已保存的验证结果', async () => {
    vi.mocked(api.getThread).mockResolvedValue(thread({
      messages: [{ id: 'a1', role: 'assistant', content: '内容', timestamp: '' }],
      validate_result: { result: '验证通过', updated_at: '2026-12-30T00:00:00Z' },
    }));
    vi.mocked(api.clearChat).mockResolvedValue({} as never);
    setup();
    await ready();
    expect(screen.getByRole('button', { name: /分析结果/ })).toBeEnabled();

    fireEvent.click(screen.getByRole('button', { name: /清空对话/ }));
    expect((await screen.findAllByText('确认清空')).length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole('button', { name: /确认清空/ }));

    await waitFor(() => expect(api.clearChat).toHaveBeenCalledWith('t1'));
    await waitFor(() => expect(screen.getByRole('button', { name: /分析结果/ })).toBeDisabled());
  });
});

describe('ConversationChat 输入性能', () => {
  it('连续输入与删除文字不重新解析历史消息 Markdown', async () => {
    vi.mocked(api.getThread).mockResolvedValue(thread({
      messages: [
        { id: 'u1', role: 'user', content: '问题', timestamp: '', stage: '阶段0' },
        { id: 'a1', role: 'assistant', content: '# 长回复\n\n正文内容', timestamp: '', stage: '阶段0' },
        { id: 'u2', role: 'user', content: '追问', timestamp: '', stage: '阶段0' },
        { id: 'a2', role: 'assistant', content: '**补充**说明', timestamp: '', stage: '阶段0' },
      ],
    }));
    setup();
    await ready();
    const callsAfterReady = markdownMock.renderMarkdown.mock.calls.length;
    expect(callsAfterReady).toBeGreaterThan(0);

    const textarea = screen.getByLabelText('需求或问题');
    fireEvent.change(textarea, { target: { value: '测' } });
    fireEvent.change(textarea, { target: { value: '测试' } });
    fireEvent.change(textarea, { target: { value: '测' } });
    fireEvent.change(textarea, { target: { value: '' } });
    expect(textarea).toHaveValue('');
    expect(markdownMock.renderMarkdown).toHaveBeenCalledTimes(callsAfterReady);
  });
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
    vi.mocked(api.listDraftRefCandidates).mockResolvedValue({ candidates: [] });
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
    } as unknown as Awaited<ReturnType<typeof api.listDraftRefCandidates>>);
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

describe('ConversationChat US1 阶段说明前置与开始对话', () => {
  it('未开始本阶段：输入锁定、导出禁用、验证在有有效选中时仍可用，说明文案来自服务端 stages', async () => {
    const customStages = STAGES.map((s, idx) => (idx === 0
      ? { ...s, goal: '服务端目标文案', entry: '服务端进入条件', unit: '服务端单元划分', exit: '服务端退出条件' }
      : s));
    vi.mocked(api.getThread).mockResolvedValue(thread({
      stage_state: stateOf({ intro_shown: false }),
      stages: customStages,
      messages: [{ id: 'a1', role: 'assistant', content: '上一阶段结论', timestamp: '' }],
    }));
    vi.mocked(api.validateAnalysis).mockResolvedValue({ result: '验证通过' });
    setup();
    await ready();

    const intro = screen.getByRole('region', { name: '阶段说明 阶段0 领域聚焦' });
    expect(intro).toBeInTheDocument();
    expect(screen.getByText('阶段说明 · 阶段0 领域聚焦')).toBeInTheDocument();
    expect(screen.getByText('服务端目标文案')).toBeInTheDocument();
    expect(screen.getByText('服务端进入条件')).toBeInTheDocument();
    expect(screen.getByText('服务端单元划分')).toBeInTheDocument();
    expect(screen.getByText('服务端退出条件')).toBeInTheDocument();

    expect(screen.getByPlaceholderText('当前阶段已锁定输入，请先按提示操作')).toBeDisabled();
    expect(screen.getByRole('button', { name: /发\s*送/ })).toBeDisabled();
    expect(screen.getByText('点击「开始本阶段对话」或进入下一阶段后继续')).toBeInTheDocument();
    expect(validateButton()).toBeDisabled();
    expect(exportButton()).toBeDisabled();

    selectReply(0);
    expect(validateButton()).toBeEnabled();
    // 导出仍受「未开始本阶段」约束
    expect(exportButton()).toBeDisabled();

    fireEvent.click(validateButton());
    await waitFor(() => expect(api.validateAnalysis).toHaveBeenCalledWith('t1', [0]));
    expect((await screen.findAllByText('定稿验证结果')).length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole('button', { name: /关\s*闭/ }));
  });

  it('点击开始本阶段：提交中 loading 防重，成功后解锁输入并可发送', async () => {
    vi.mocked(api.getThread).mockResolvedValue(thread({ stage_state: stateOf({ intro_shown: false }) }));
    const start = deferred<StageActionResult>();
    vi.mocked(api.stageAction).mockReturnValue(start.promise);
    const s = controlledStream();
    vi.mocked(api.chatStream).mockResolvedValue(okResponse(s.stream));
    setup();
    await ready();

    const startBtn = screen.getByRole('button', { name: '开始本阶段对话' });
    fireEvent.click(startBtn);
    fireEvent.click(startBtn);
    expect(api.stageAction).toHaveBeenCalledTimes(1);
    expect(api.stageAction).toHaveBeenCalledWith('t1', { action: 'start', revision: 1 });
    expect(screen.getByRole('button', { name: /开始本阶段对话/ })).toBeDisabled();

    start.resolve({ stage_state: stateOf({ intro_shown: true, revision: 2 }), next_stage: null });
    await waitFor(() => expect(screen.queryByRole('region', { name: /阶段说明/ })).toBeNull());
    expect(screen.getByPlaceholderText('输入您的需求或问题... (Shift+Enter 换行)')).toBeEnabled();

    await send('继续本阶段');
    await waitFor(() => expect(api.chatStream).toHaveBeenCalledWith(
      't1', '继续本阶段', true, expect.any(AbortSignal),
    ));
    s.push({ token: '收到', done: false });
    s.close();
  });

  it('开始失败展示服务端 message 且不改阶段状态，按钮恢复可用', async () => {
    vi.mocked(api.getThread).mockResolvedValue(thread({ stage_state: stateOf({ intro_shown: false }) }));
    vi.mocked(api.stageAction).mockRejectedValue(new ApiError('阶段状态不合法', 400));
    const err = vi.spyOn(message, 'error');
    setup();
    await ready();

    fireEvent.click(screen.getByRole('button', { name: '开始本阶段对话' }));
    await waitFor(() => expect(err).toHaveBeenCalledWith('阶段状态不合法'));
    expect(screen.getByRole('region', { name: '阶段说明 阶段0 领域聚焦' })).toBeInTheDocument();
    expect(screen.getByPlaceholderText('当前阶段已锁定输入，请先按提示操作')).toBeDisabled();
    await waitFor(() => expect(screen.getByRole('button', { name: '开始本阶段对话' })).toBeEnabled());
  });

  it('刷新后按服务端 intro_shown 恢复：已开始阶段不再展示说明', async () => {
    vi.mocked(api.getThread).mockResolvedValue(thread({ stage_state: stateOf({ intro_shown: false }) }));
    const first = setup();
    await ready();
    expect(screen.getByRole('region', { name: '阶段说明 阶段0 领域聚焦' })).toBeInTheDocument();
    first.unmount();

    vi.mocked(api.getThread).mockResolvedValue(thread({ stage_state: stateOf({ intro_shown: true, revision: 2 }) }));
    setup();
    await ready();
    expect(screen.queryByRole('region', { name: /阶段说明/ })).toBeNull();
    expect(screen.getByPlaceholderText('输入您的需求或问题... (Shift+Enter 换行)')).toBeEnabled();
  });
});

describe('ConversationChat US2 导出结束阶段与顺序推进', () => {
  const exportResult = (over: Partial<ExportThreadResult> = {}): ExportThreadResult => ({
    message: '文档已生成',
    path: '/tmp/行为_需求.md',
    filename: '行为_需求.md',
    stage_state: stateOf({ exported_current: true, revision: 3 }),
    next_stage: '阶段1A',
    ...over,
  });

  async function openExportAndConfirm(content = '需求') {
    selectReply(0);
    fireEvent.click(exportButton());
    expect((await screen.findAllByText('导出需求文档')).length).toBeGreaterThan(0);
    fireEvent.change(screen.getByPlaceholderText('例如：行为'), { target: { value: content } });
    fireEvent.click(screen.getByRole('button', { name: '确认导出' }));
  }

  it('未选中时导出与验证禁用并给出提示；选择/取消切换可用性', async () => {
    vi.mocked(api.getThread).mockResolvedValue(thread({
      messages: [{ id: 'a1', role: 'assistant', content: '需求正文', timestamp: '' }],
    }));
    setup();
    await ready();

    expect(exportButton()).toBeDisabled();
    expect(validateButton()).toBeDisabled();
    expect(screen.getByText('点击助手回复右下角的 ○ 选中内容，然后点击「导出需求」')).toBeInTheDocument();

    selectReply(0);
    expect(exportButton()).toBeEnabled();
    expect(validateButton()).toBeEnabled();
    expect(screen.queryByText(/点击助手回复右下角/)).toBeNull();

    selectReply(0);
    expect(exportButton()).toBeDisabled();
    expect(validateButton()).toBeDisabled();
  });

  it('导出弹窗校验与成功 toast；导出后弹出下一阶段确认，确认后调用 advance', async () => {
    vi.mocked(api.getThread).mockResolvedValue(thread({
      version: 'v1.00',
      stage_state: stateOf({ revision: 2 }),
      messages: [{ id: 'a1', role: 'assistant', content: '阶段总结', timestamp: '' }],
    }));
    vi.mocked(api.exportThread).mockResolvedValue(exportResult());
    vi.mocked(api.stageAction).mockResolvedValue({
      stage_state: stateOf({ current_stage: '阶段1A', done_stages: ['阶段0'], intro_shown: false, revision: 4 }),
      next_stage: '阶段1B',
    });
    const warn = vi.spyOn(message, 'warning');
    const success = vi.spyOn(message, 'success');
    setup();
    await ready();

    selectReply(0);
    fireEvent.click(exportButton());
    expect((await screen.findAllByText('导出需求文档')).length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole('button', { name: '确认导出' }));
    expect(warn).toHaveBeenCalledWith('请输入内容');
    expect(api.exportThread).not.toHaveBeenCalled();

    fireEvent.change(screen.getByPlaceholderText('例如：行为'), { target: { value: '需求' } });
    fireEvent.click(screen.getByRole('button', { name: '确认导出' }));
    await waitFor(() => expect(api.exportThread).toHaveBeenCalledWith(
      't1', '原材料采购和库存', '需求', [0], 2,
    ));
    await waitFor(() => expect(success).toHaveBeenCalledWith('文档已生成: 行为_需求.md'));
    expect((await screen.findAllByText('需求已导出 · 是否进入下一阶段？')).length).toBeGreaterThan(0);
    expect(screen.getByText('下一阶段：阶段1A 概念清单确认。取消则留在当前阶段，可稍后手动进入。')).toBeInTheDocument();
    for (const node of screen.queryAllByText('导出需求文档')) expect(node).not.toBeVisible();

    fireEvent.click(screen.getByRole('button', { name: '进入下一阶段' }));
    await waitFor(() => expect(api.stageAction).toHaveBeenCalledWith('t1', {
      action: 'advance', revision: 3, from_stage: '阶段0',
    }));
    expect(await screen.findByRole('region', { name: '阶段说明 阶段1A 概念清单确认' })).toBeInTheDocument();
    expect(screen.queryByRole('region', { name: '已导出待推进' })).toBeNull();
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
  });

  it('导出后取消：停留当前阶段并锁定输入；已完成阶段点击提示先进入下一阶段', async () => {
    vi.mocked(api.getThread).mockResolvedValue(thread({
      version: 'v1.00',
      stage_state: stateOf({ current_stage: '阶段1B', done_stages: ['阶段0', '阶段1A', '阶段1B'], revision: 3 }),
      messages: [{ id: 'a1', role: 'assistant', content: '属性总结', timestamp: '', stage: '阶段1B' }],
    }));
    vi.mocked(api.exportThread).mockResolvedValue(exportResult({
      stage_state: stateOf({
        current_stage: '阶段1B', done_stages: ['阶段0', '阶段1A', '阶段1B'],
        exported_current: true, revision: 4,
      }),
      next_stage: '阶段2A',
    }));
    const warn = vi.spyOn(message, 'warning');
    setup();
    await ready();

    await openExportAndConfirm('属性');
    await waitFor(() => expect(api.exportThread).toHaveBeenCalled());
    expect((await screen.findAllByText('需求已导出 · 是否进入下一阶段？')).length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole('button', { name: '留在当前阶段' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());

    expect(screen.getByRole('region', { name: '已导出待推进' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /进入下一阶段 · 阶段2A/ })).toBeInTheDocument();
    expect(screen.getByPlaceholderText('当前阶段已锁定输入，请先按提示操作')).toBeDisabled();
    expect(screen.getByRole('button', { name: /发\s*送/ })).toBeDisabled();
    expect(exportButton()).toBeDisabled();

    fireEvent.click(stageButton('阶段0'));
    expect(warn).toHaveBeenCalledWith('当前阶段已导出结束，请先进入下一阶段');
    expect(screen.queryByText('选择阶段操作')).toBeNull();
    expect(api.stageAction).not.toHaveBeenCalled();
  });

  it('已导出待推进：手动进入下一阶段，提交中防重并推进', async () => {
    vi.mocked(api.getThread).mockResolvedValue(thread({
      stage_state: stateOf({
        current_stage: '阶段1B', done_stages: ['阶段0', '阶段1A', '阶段1B'],
        exported_current: true, revision: 4,
      }),
    }));
    const advance = deferred<StageActionResult>();
    vi.mocked(api.stageAction).mockReturnValue(advance.promise);
    setup();
    await ready();

    const cardBtn = screen.getByRole('button', { name: /进入下一阶段 · 阶段2A/ });
    fireEvent.click(cardBtn);
    fireEvent.click(cardBtn);
    expect(api.stageAction).toHaveBeenCalledTimes(1);
    expect(api.stageAction).toHaveBeenCalledWith('t1', {
      action: 'advance', revision: 4, from_stage: '阶段1B',
    });
    expect(screen.getByRole('button', { name: /进入下一阶段 · 阶段2A/ })).toBeDisabled();

    advance.resolve({
      stage_state: stateOf({
        current_stage: '阶段2A', done_stages: ['阶段0', '阶段1A', '阶段1B', '阶段2A'],
        intro_shown: false, revision: 5,
      }),
      next_stage: '阶段2B',
    });
    expect(await screen.findByRole('region', { name: '阶段说明 阶段2A 概念关系确认（类级）' })).toBeInTheDocument();
    expect(screen.queryByRole('region', { name: '已导出待推进' })).toBeNull();
  });

  it('阶段6 导出后全流程结束，无下一阶段确认', async () => {
    vi.mocked(api.getThread).mockResolvedValue(thread({
      version: 'v1.00',
      stage_state: stateOf({ current_stage: '阶段6', done_stages: STAGE_IDS, revision: 5 }),
      messages: [{ id: 'a1', role: 'assistant', content: '全局汇总', timestamp: '' }],
    }));
    vi.mocked(api.exportThread).mockResolvedValue(exportResult({
      filename: '行为_汇总.md',
      stage_state: stateOf({ current_stage: '阶段6', done_stages: STAGE_IDS, exported_current: true, revision: 6 }),
      next_stage: null,
    }));
    const success = vi.spyOn(message, 'success');
    setup();
    await ready();

    await openExportAndConfirm('汇总');
    await waitFor(() => expect(success).toHaveBeenCalledWith('需求已导出，全流程结束'));
    expect(success).toHaveBeenCalledWith('文档已生成: 行为_汇总.md');
    expect(screen.getByRole('region', { name: '全流程结束' })).toBeInTheDocument();
    expect(screen.getByText('需求已导出 · 全流程结束')).toBeInTheDocument();
    expect(screen.queryByRole('region', { name: '已导出待推进' })).toBeNull();
    expect(screen.queryByText('需求已导出 · 是否进入下一阶段？')).toBeNull();
  });

  it('导出失败提示服务端 message，不结束阶段且弹窗保留可重试', async () => {
    vi.mocked(api.getThread).mockResolvedValue(thread({
      version: 'v1.00',
      stage_state: stateOf({ revision: 1 }),
      messages: [{ id: 'a1', role: 'assistant', content: '阶段总结', timestamp: '' }],
    }));
    vi.mocked(api.exportThread).mockRejectedValue(new ApiError('选中的内容为空，无法导出', 400));
    const err = vi.spyOn(message, 'error');
    setup();
    await ready();

    await openExportAndConfirm('需求');
    await waitFor(() => expect(err).toHaveBeenCalledWith('选中的内容为空，无法导出'));
    expect((await screen.findAllByText('导出需求文档')).length).toBeGreaterThan(0);
    expect(screen.queryByRole('region', { name: '已导出待推进' })).toBeNull();
    expect(screen.queryByRole('region', { name: '全流程结束' })).toBeNull();
    expect(exportButton()).toBeEnabled();
  });

  it('导出提交中重复点击不重复请求', async () => {
    vi.mocked(api.getThread).mockResolvedValue(thread({
      version: 'v1.00',
      stage_state: stateOf({ revision: 2 }),
      messages: [{ id: 'a1', role: 'assistant', content: '阶段总结', timestamp: '' }],
    }));
    const exp = deferred<ExportThreadResult>();
    vi.mocked(api.exportThread).mockReturnValue(exp.promise);
    setup();
    await ready();

    selectReply(0);
    fireEvent.click(exportButton());
    fireEvent.change(await screen.findByPlaceholderText('例如：行为'), { target: { value: '需求' } });
    const ok = screen.getByRole('button', { name: '确认导出' });
    fireEvent.click(ok);
    fireEvent.click(ok);
    expect(api.exportThread).toHaveBeenCalledTimes(1);

    exp.resolve(exportResult({ next_stage: null, stage_state: stateOf({ exported_current: true, revision: 3 }) }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
  });
});

describe('ConversationChat US3 回退查看与修改失效', () => {
  const baseState = stateOf({
    current_stage: '阶段1B', done_stages: ['阶段0', '阶段1A', '阶段1B'], revision: 2,
  });

  it('点击已完成阶段弹出二选一弹窗，取消不产生请求', async () => {
    vi.mocked(api.getThread).mockResolvedValue(thread({ stage_state: baseState }));
    setup();
    await ready();

    fireEvent.click(stageButton('阶段1A'));
    expect((await screen.findAllByText('选择阶段操作')).length).toBeGreaterThan(0);
    expect(screen.getByText('阶段 阶段1A 概念清单确认')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '仅查看' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '修改（后续阶段失效）' })).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /取\s*消/ }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(api.stageAction).not.toHaveBeenCalled();
  });

  it('仅查看为只读瞬态：不改阶段状态、锁定输入与选择，返回后回到当前阶段；新加载不保留', async () => {
    vi.mocked(api.getThread).mockResolvedValue(thread({
      stage_state: baseState,
      messages: [
        { id: 'u1', role: 'user', content: '问题', timestamp: '' },
        { id: 'a1', role: 'assistant', content: '已有结论', timestamp: '' },
      ],
    }));
    const first = setup();
    await ready();

    fireEvent.click(stageButton('阶段1A'));
    fireEvent.click(await screen.findByRole('button', { name: '仅查看' }));
    expect(screen.getByRole('region', { name: '只读查看中' })).toBeInTheDocument();
    expect(screen.getByText('只读查看中 · 阶段1A 概念清单确认')).toBeInTheDocument();
    expect(api.stageAction).not.toHaveBeenCalled();
    expect(screen.getByPlaceholderText('当前阶段已锁定输入，请先按提示操作')).toBeDisabled();
    expect(exportButton()).toBeDisabled();
    expect(validateButton()).toBeDisabled();
    expect(screen.getByRole('button', { name: '选择第 2 条消息中的助手回复' })).toBeDisabled();
    expect(screen.getByRole('button', { name: '删除第 1 轮对话' })).toBeDisabled();
    expect(screen.getByText('只读查看中：可返回当前阶段后选择助手回复')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: '返回当前阶段' }));
    expect(screen.queryByRole('region', { name: '只读查看中' })).toBeNull();
    expect(screen.getByRole('button', { name: /^阶段1B 属性确认（当前）/ })).toHaveAttribute('aria-current', 'step');
    expect(screen.getByPlaceholderText('输入您的需求或问题... (Shift+Enter 换行)')).toBeEnabled();

    // 再次进入仅查看后重新挂载（模拟刷新）：查看态为瞬态不恢复
    fireEvent.click(stageButton('阶段1A'));
    fireEvent.click(await screen.findByRole('button', { name: '仅查看' }));
    expect(screen.getByRole('region', { name: '只读查看中' })).toBeInTheDocument();
    first.unmount();
    setup();
    await ready();
    expect(screen.queryByRole('region', { name: '只读查看中' })).toBeNull();
    expect(screen.getByRole('button', { name: /^阶段1B 属性确认（当前）/ })).toHaveAttribute('aria-current', 'step');
  });

  it('查看态下点击当前阶段直接退出查看', async () => {
    vi.mocked(api.getThread).mockResolvedValue(thread({ stage_state: baseState }));
    setup();
    await ready();

    fireEvent.click(stageButton('阶段1A'));
    fireEvent.click(await screen.findByRole('button', { name: '仅查看' }));
    expect(screen.getByRole('region', { name: '只读查看中' })).toBeInTheDocument();

    fireEvent.click(stageButton('阶段1B'));
    expect(screen.queryByRole('region', { name: '只读查看中' })).toBeNull();
    expect(api.stageAction).not.toHaveBeenCalled();
  });

  it('修改确认逐一列出后续阶段；确认后调用 modify、重新加载并进入目标阶段说明', async () => {
    const modifiedState = stateOf({
      current_stage: '阶段1A', done_stages: ['阶段0', '阶段1A'],
      invalidated_stages: STAGE_IDS.slice(2), intro_shown: false, revision: 3,
    });
    vi.mocked(api.getThread)
      .mockResolvedValueOnce(thread({
        stage_state: baseState,
        messages: [{ id: 'a1', role: 'assistant', content: '属性结论', timestamp: '' }],
      }))
      .mockResolvedValue(thread({
        stage_state: modifiedState,
        messages: [{ id: 'a1', role: 'assistant', content: '属性结论', timestamp: '' }],
      }));
    vi.mocked(api.stageAction).mockResolvedValue({
      stage_state: modifiedState,
      next_stage: '阶段1B',
    });
    const success = vi.spyOn(message, 'success');
    setup();
    await ready();

    fireEvent.click(stageButton('阶段1A'));
    fireEvent.click(await screen.findByRole('button', { name: '修改（后续阶段失效）' }));
    expect((await screen.findAllByText('确认修改阶段 阶段1A 概念清单确认')).length).toBeGreaterThan(0);
    expect(screen.getByText('阶段1B 属性确认')).toBeInTheDocument();
    expect(screen.getByText('阶段2A 概念关系确认（类级）')).toBeInTheDocument();
    expect(screen.getByText('阶段6 全局检查与汇总')).toBeInTheDocument();
    expect(document.querySelectorAll('.ant-modal-confirm li')).toHaveLength(9);

    fireEvent.click(screen.getByRole('button', { name: '确认修改' }));
    await waitFor(() => expect(api.stageAction).toHaveBeenCalledWith('t1', {
      action: 'modify', revision: 2, stage: '阶段1A',
    }));
    await waitFor(() => expect(success).toHaveBeenCalledWith('已进入修改：阶段 阶段1A'));
    await waitFor(() => expect(api.getThread).toHaveBeenCalledTimes(2));
    expect(await screen.findByRole('region', { name: '阶段说明 阶段1A 概念清单确认' })).toBeInTheDocument();
    expect(screen.queryByRole('region', { name: '只读查看中' })).toBeNull();
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
  });

  it('修改成功后重新加载线程：失效阶段旧消息从聊天区消失，选中新下标可正常验证', async () => {
    const modifiedState = stateOf({
      current_stage: '阶段0', done_stages: ['阶段0'],
      invalidated_stages: STAGE_IDS.slice(1), intro_shown: false, revision: 3,
    });
    vi.mocked(api.getThread)
      .mockResolvedValueOnce(thread({
        stage_state: stateOf({
          current_stage: '阶段1B', done_stages: ['阶段0', '阶段1A'], intro_shown: true, revision: 2,
        }),
        messages: [
          { id: 'u0', role: 'user', content: '阶段0问题', timestamp: '', stage: '阶段0' },
          { id: 'a0', role: 'assistant', content: '阶段0回答', timestamp: '', stage: '阶段0' },
          { id: 'u1', role: 'user', content: '阶段1B问题', timestamp: '', stage: '阶段1B' },
          { id: 'a1', role: 'assistant', content: '阶段1B回答', timestamp: '', stage: '阶段1B' },
        ],
      }))
      .mockResolvedValue(thread({
        stage_state: modifiedState,
        messages: [
          { id: 'u0', role: 'user', content: '阶段0问题', timestamp: '', stage: '阶段0' },
          { id: 'a0', role: 'assistant', content: '阶段0回答', timestamp: '', stage: '阶段0' },
        ],
      }));
    vi.mocked(api.stageAction).mockResolvedValue({
      stage_state: modifiedState,
      next_stage: '阶段1A',
    });
    vi.mocked(api.validateAnalysis).mockResolvedValue({ result: '验证通过' });
    setup();
    await ready();

    expect(screen.getByText('阶段1B回答')).toBeInTheDocument();
    fireEvent.click(stageButton('阶段0'));
    fireEvent.click(await screen.findByRole('button', { name: '修改（后续阶段失效）' }));
    fireEvent.click(await screen.findByRole('button', { name: '确认修改' }));

    await waitFor(() => expect(api.getThread).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(screen.queryByText('阶段1B回答')).toBeNull());
    expect(screen.queryByText('阶段1B问题')).toBeNull();
    expect(screen.getByText('阶段0回答')).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());

    selectReply(1);
    expect(validateButton()).toBeEnabled();
    fireEvent.click(validateButton());
    await waitFor(() => expect(api.validateAnalysis).toHaveBeenCalledWith('t1', [1]));
  });

  it('查看态下点击「修改本阶段」弹出修改确认，取消后仍停留查看态', async () => {
    vi.mocked(api.getThread).mockResolvedValue(thread({ stage_state: baseState }));
    vi.mocked(api.stageAction).mockResolvedValue({
      stage_state: stateOf({
        current_stage: '阶段1A', done_stages: ['阶段0', '阶段1A'], invalidated_stages: STAGE_IDS.slice(2),
        intro_shown: false, revision: 3,
      }),
      next_stage: '阶段1B',
    });
    setup();
    await ready();

    fireEvent.click(stageButton('阶段1A'));
    fireEvent.click(await screen.findByRole('button', { name: '仅查看' }));
    fireEvent.click(screen.getByRole('button', { name: '修改本阶段（后续阶段失效）' }));
    expect(await screen.findByRole('button', { name: '确认修改' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /取\s*消/ }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    // 取消修改后仍停留在查看态
    expect(screen.getByRole('region', { name: '只读查看中' })).toBeInTheDocument();
  });

  it('修改生效后失效阶段不可点击提示重做，未解锁阶段提示不能跳跃', async () => {
    vi.mocked(api.getThread).mockResolvedValue(thread({
      stage_state: stateOf({
        current_stage: '阶段1A', done_stages: ['阶段0', '阶段1A'],
        invalidated_stages: STAGE_IDS.slice(2), revision: 3,
      }),
      messages: [
        { id: 'a1', role: 'assistant', content: '阶段1A回答', timestamp: '', stage: '阶段1A' },
        { id: 'a2', role: 'assistant', content: '当前阶段回答', timestamp: '', stage: '阶段1A' },
      ],
    }));
    const warn = vi.spyOn(message, 'warning');
    const { unmount } = render(<ConversationChat threadId="t1" onBack={vi.fn()} />);
    await ready();

    const invalidBtn = stageButton('阶段1B');
    expect(invalidBtn).toHaveAccessibleName('阶段1B 属性确认（已失效）');
    expect(invalidBtn).toHaveAttribute('aria-disabled', 'true');
    fireEvent.click(invalidBtn);
    expect(warn).toHaveBeenCalledWith('该阶段已失效，需按顺序重做');
    expect(screen.queryByText('选择阶段操作')).toBeNull();

    expect(screen.getByRole('button', { name: '选择第 1 条消息中的助手回复' })).toBeEnabled();
    expect(screen.getByRole('button', { name: '选择第 2 条消息中的助手回复' })).toBeEnabled();
    unmount();

    // 未解锁阶段：提示不可跳跃（当前阶段之前无失效时的下一阶段）
    vi.mocked(api.getThread).mockResolvedValue(thread({
      stage_state: stateOf({ current_stage: '阶段1A', done_stages: ['阶段0', '阶段1A'], revision: 1 }),
    }));
    render(<ConversationChat threadId="t1" onBack={vi.fn()} />);
    await ready();
    const lockedBtn = stageButton('阶段2A');
    expect(lockedBtn).toHaveAccessibleName('阶段2A 概念关系确认（类级）（未解锁）');
    expect(lockedBtn).toHaveAttribute('aria-disabled', 'true');
    fireEvent.click(lockedBtn);
    expect(warn).toHaveBeenCalledWith('该阶段尚未解锁，不可跳跃，请按顺序推进');
    expect(screen.queryByText('选择阶段操作')).toBeNull();
  });

  it('修改请求 400 失败展示服务端 message 且不改阶段状态', async () => {
    vi.mocked(api.getThread).mockResolvedValue(thread({ stage_state: baseState }));
    vi.mocked(api.stageAction).mockRejectedValue(new ApiError('已失效阶段需按顺序重做', 400));
    const err = vi.spyOn(message, 'error');
    setup();
    await ready();

    fireEvent.click(stageButton('阶段1A'));
    fireEvent.click(await screen.findByRole('button', { name: '修改（后续阶段失效）' }));
    fireEvent.click(await screen.findByRole('button', { name: '确认修改' }));
    await waitFor(() => expect(err).toHaveBeenCalledWith('已失效阶段需按顺序重做'));
    expect(screen.getByRole('button', { name: /^阶段1B 属性确认（当前）/ })).toBeInTheDocument();
    expect(screen.queryByRole('region', { name: /阶段说明/ })).toBeNull();
  });
});

describe('ConversationChat 阶段跳过与查看定位', () => {
  it('点击「跳过阶段」弹确认（含代价提示），确认后调用 skip 并提示成功', async () => {
    vi.mocked(api.getThread).mockResolvedValue(thread({ stage_state: stateOf({ revision: 2 }) }));
    vi.mocked(api.stageAction).mockResolvedValue({
      stage_state: stateOf({
        current_stage: '阶段1A', done_stages: ['阶段0'], skipped_stages: ['阶段0'],
        intro_shown: false, revision: 3,
      }),
      next_stage: '阶段1B',
    });
    const success = vi.spyOn(message, 'success');
    setup();
    await ready();

    fireEvent.click(screen.getByRole('button', { name: /跳过阶段/ }));
    expect((await screen.findAllByText('确认跳过阶段 阶段0 领域聚焦')).length).toBeGreaterThan(0);
    expect(screen.getByText(/不做确认、不生成需求文档/)).toBeInTheDocument();
    expect(screen.getByText(/后续阶段与最终汇总会缺少该阶段的产出/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: '确认跳过' }));
    await waitFor(() => expect(api.stageAction).toHaveBeenCalledWith('t1', {
      action: 'skip', revision: 2, from_stage: '阶段0',
    }));
    await waitFor(() => expect(success).toHaveBeenCalledWith('已跳过阶段 阶段0，进入下一阶段'));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
  });

  it('跳过请求 400 失败展示服务端 message 且不改阶段状态', async () => {
    vi.mocked(api.getThread).mockResolvedValue(thread({ stage_state: stateOf({ revision: 2 }) }));
    vi.mocked(api.stageAction).mockRejectedValue(new ApiError('只能跳过当前阶段', 400));
    const err = vi.spyOn(message, 'error');
    setup();
    await ready();

    fireEvent.click(screen.getByRole('button', { name: /跳过阶段/ }));
    fireEvent.click(await screen.findByRole('button', { name: '确认跳过' }));
    await waitFor(() => expect(err).toHaveBeenCalledWith('只能跳过当前阶段'));
    expect(screen.getByRole('button', { name: /^阶段0 领域聚焦（当前）/ })).toBeInTheDocument();
  });

  it('最终阶段无可跳过：按钮禁用', async () => {
    vi.mocked(api.getThread).mockResolvedValue(thread({
      stage_state: stateOf({ current_stage: '阶段6', done_stages: STAGE_IDS, revision: 5 }),
    }));
    setup();
    await ready();
    expect(screen.getByRole('button', { name: /跳过阶段/ })).toBeDisabled();
  });

  it('进入仅查看态滚动到该阶段第一条消息，返回当前阶段滚回底部', async () => {
    vi.mocked(api.getThread).mockResolvedValue(thread({
      stage_state: stateOf({
        current_stage: '阶段1B', done_stages: ['阶段0', '阶段1A', '阶段1B'], revision: 2,
      }),
      messages: [
        { id: 'u0', role: 'user', content: '阶段0问题', timestamp: '', stage: '阶段0' },
        { id: 'a0', role: 'assistant', content: '阶段0回答', timestamp: '', stage: '阶段0' },
        { id: 'u1', role: 'user', content: '阶段1B问题', timestamp: '', stage: '阶段1B' },
      ],
    }));
    const scrollSpy = vi.spyOn(Element.prototype, 'scrollIntoView');
    setup();
    await ready();
    scrollSpy.mockClear();

    fireEvent.click(stageButton('阶段0'));
    fireEvent.click(await screen.findByRole('button', { name: '仅查看' }));
    expect(document.querySelector('[data-msg-stage="阶段0"]')).not.toBeNull();
    await waitFor(() => expect(scrollSpy).toHaveBeenCalledTimes(1));

    fireEvent.click(screen.getByRole('button', { name: '返回当前阶段' }));
    await waitFor(() => expect(scrollSpy).toHaveBeenCalledTimes(2));
  });
});

describe('ConversationChat US5 冲突恢复与防重', () => {
  it('advance 409 冲突：提示并重新加载线程恢复服务端状态', async () => {
    vi.mocked(api.getThread)
      .mockResolvedValueOnce(thread({
        stage_state: stateOf({
          current_stage: '阶段1B', done_stages: ['阶段0', '阶段1A', '阶段1B'],
          exported_current: true, revision: 4,
        }),
      }))
      .mockResolvedValue(thread({
        stage_state: stateOf({
          current_stage: '阶段2A', done_stages: ['阶段0', '阶段1A', '阶段1B', '阶段2A'],
          intro_shown: false, revision: 5,
        }),
      }));
    vi.mocked(api.stageAction).mockRejectedValue(new ApiError('线程阶段状态已变化，请刷新后重试', 409));
    const err = vi.spyOn(message, 'error');
    setup();
    await ready();

    fireEvent.click(screen.getByRole('button', { name: /进入下一阶段 · 阶段2A/ }));
    await waitFor(() => expect(err).toHaveBeenCalledWith('线程阶段状态已变化，请刷新后重试'));
    await waitFor(() => expect(api.getThread).toHaveBeenCalledTimes(2));
    expect(await screen.findByRole('region', { name: '阶段说明 阶段2A 概念关系确认（类级）' })).toBeInTheDocument();
    expect(screen.queryByRole('region', { name: '已导出待推进' })).toBeNull();
  });

  it('导出 409 冲突：关闭导出弹窗、提示并重新加载线程', async () => {
    vi.mocked(api.getThread)
      .mockResolvedValueOnce(thread({
        version: 'v1.00',
        stage_state: stateOf({ current_stage: '阶段1A', done_stages: ['阶段0', '阶段1A'], revision: 2 }),
        messages: [{ id: 'a1', role: 'assistant', content: '阶段总结', timestamp: '' }],
      }))
      .mockResolvedValue(thread({
        version: 'v1.00',
        stage_state: stateOf({
          current_stage: '阶段1A', done_stages: ['阶段0', '阶段1A'],
          exported_current: true, revision: 3,
        }),
        messages: [{ id: 'a1', role: 'assistant', content: '阶段总结', timestamp: '' }],
      }));
    vi.mocked(api.exportThread).mockRejectedValue(new ApiError('线程阶段状态已变化，请刷新后重试', 409));
    const err = vi.spyOn(message, 'error');
    setup();
    await ready();

    selectReply(0);
    fireEvent.click(exportButton());
    fireEvent.change(await screen.findByPlaceholderText('例如：行为'), { target: { value: '需求' } });
    fireEvent.click(screen.getByRole('button', { name: '确认导出' }));
    await waitFor(() => expect(err).toHaveBeenCalledWith('线程阶段状态已变化，请刷新后重试'));
    await waitFor(() => expect(screen.queryByText('导出需求文档')).toBeNull());
    await waitFor(() => expect(api.getThread).toHaveBeenCalledTimes(2));
    expect(await screen.findByRole('region', { name: '已导出待推进' })).toBeInTheDocument();
  });

  it('重新加载清空查看态与选中（查看态下修改遇 409 触发刷新）', async () => {
    vi.mocked(api.getThread)
      .mockResolvedValueOnce(thread({
        stage_state: stateOf({
          current_stage: '阶段1B', done_stages: ['阶段0', '阶段1A', '阶段1B'], revision: 2,
        }),
        messages: [{ id: 'a1', role: 'assistant', content: '结论', timestamp: '' }],
      }))
      .mockResolvedValue(thread({
        stage_state: stateOf({
          current_stage: '阶段1B', done_stages: ['阶段0', '阶段1A', '阶段1B'], revision: 5,
        }),
        messages: [{ id: 'a1', role: 'assistant', content: '最新结论', timestamp: '' }],
      }));
    vi.mocked(api.stageAction).mockRejectedValue(new ApiError('线程阶段状态已变化，请刷新后重试', 409));
    const err = vi.spyOn(message, 'error');
    setup();
    await ready();

    fireEvent.click(stageButton('阶段1A'));
    fireEvent.click(await screen.findByRole('button', { name: '仅查看' }));
    expect(screen.getByRole('region', { name: '只读查看中' })).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: '修改本阶段（后续阶段失效）' }));
    fireEvent.click(await screen.findByRole('button', { name: '确认修改' }));
    await waitFor(() => expect(err).toHaveBeenCalledWith('线程阶段状态已变化，请刷新后重试'));
    await waitFor(() => expect(api.getThread).toHaveBeenCalledTimes(2));
    expect(await screen.findByText('最新结论')).toBeInTheDocument();
    expect(screen.queryByRole('region', { name: '只读查看中' })).toBeNull();
    expect(screen.getByRole('button', { name: '选择第 1 条消息中的助手回复' })).toHaveAttribute('aria-pressed', 'false');
    expect(exportButton()).toBeDisabled();
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
  });
});
