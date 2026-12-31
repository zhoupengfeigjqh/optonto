import { beforeEach, describe, expect, it, vi } from 'vitest';
import { renderHook } from '@testing-library/react';
import { useRunActions } from './useRunActions';
import type { Snapshot } from './types';

const api = vi.hoisted(() => ({
  createRun: vi.fn(),
  fetchEditableInput: vi.fn(),
  rerunRun: vi.fn(),
  makeIdempotencyKey: vi.fn(() => 'idem-key'),
  emptyAux: vi.fn(() => ({ glossary: [], reference: [], doc: [], constraints: [] })),
}));
vi.mock('./api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('./api')>();
  return { ...actual, ...api };
});
const messageMock = vi.hoisted(() => ({
  success: vi.fn(),
  error: vi.fn(),
  info: vi.fn(),
}));
vi.mock('antd', () => ({ message: messageMock }));

const SNAPSHOT: Snapshot = {
  run_id: 'run-1',
  status: 'succeeded',
  delivery_status: 'not_compliant',
  parent_run_id: null,
  provider: 'online',
  mode: 'standard',
  base_uri: 'https://example.org/o#',
  input_fingerprint: 'fp-1',
  exclusions: [
    {
      signature: 'sig-1',
      text: '订单 ⊑ ∀产生.排产任务',
      reason: 'wrong_source',
      note: '',
      source_run_id: 'run-1',
      applied: true,
    },
  ],
};

function setup(overrides: Partial<Parameters<typeof useRunActions>[0]> = {}) {
  const setBusy = vi.fn();
  const refreshHistory = vi.fn().mockResolvedValue({ runs: [] });
  const selectRun = vi.fn();
  const openCompose = vi.fn();
  const initialProps: Parameters<typeof useRunActions>[0] = {
    ontologyId: 'demo',
    snapshot: SNAPSHOT,
    busy: false,
    setBusy,
    refreshHistory,
    selectRun,
    openCompose,
    ...overrides,
  };
  const hook = renderHook((props: Parameters<typeof useRunActions>[0]) => useRunActions(props), {
    initialProps,
  });
  return { ...hook, setBusy, refreshHistory, selectRun, openCompose };
}

describe('useRunActions 任务动作', () => {
  beforeEach(() => {
    Object.values(api).forEach((mock) => mock.mockReset());
    api.makeIdempotencyKey.mockReturnValue('idem-key');
    api.emptyAux.mockReturnValue({ glossary: [], reference: [], doc: [], constraints: [] });
    Object.values(messageMock).forEach((mock) => mock.mockReset());
  });

  it('handleRevise 组装规则与排除载荷并切换到新稿，重复时提示已打开', async () => {
    api.createRun.mockResolvedValue({ run_id: 'run-2', duplicate: true });
    const { result, refreshHistory, selectRun, setBusy } = setup();
    const decisions = [
      { rule_id: 'r1', question_id: 'CQ1', question_fingerprint: 'fp', choice: 'required' },
    ];
    const exclusions = [{ signature: 'sig-1', reason: 'wrong_source', note: '来源已废弃' }];
    await expect(result.current.handleRevise(decisions, exclusions)).resolves.toBe(true);
    expect(api.createRun).toHaveBeenCalledWith('demo', {
      cqsMode: 'paste',
      cqsFile: null,
      cqsText: '',
      aux: { glossary: [], reference: [], doc: [], constraints: [] },
      baseUri: 'https://example.org/o#',
      provider: 'online',
      mode: 'standard',
      options: undefined,
      parentRunId: 'run-1',
      decisions,
      exclusions,
      inputFingerprint: 'fp-1',
      idempotencyKey: 'idem-key',
    });
    expect(messageMock.success).toHaveBeenCalledWith('相同修改已提交，已打开对应任务');
    expect(refreshHistory).toHaveBeenCalledTimes(1);
    expect(selectRun).toHaveBeenCalledWith('run-2');
    expect(setBusy.mock.calls).toEqual([[true], [false]]);
  });

  it('只改规则时不携带排除字段；失败透出错误信息并保留原稿', async () => {
    api.createRun.mockRejectedValue(new Error('排除公理需基于原稿生成新稿'));
    const { result, selectRun, setBusy } = setup();
    await expect(result.current.handleRevise([], [])).resolves.toBe(false);
    expect(api.createRun.mock.calls[0][1].exclusions).toBeUndefined();
    expect(messageMock.error).toHaveBeenCalledWith('排除公理需基于原稿生成新稿');
    expect(selectRun).not.toHaveBeenCalled();
    expect(setBusy.mock.calls).toEqual([[true], [false]]);
  });

  it('旧稿或忙碌状态不提交修订', async () => {
    const legacy = setup({ snapshot: { ...SNAPSHOT, legacy: true } });
    await expect(legacy.result.current.handleRevise([], [])).resolves.toBe(false);
    const busy = setup({ busy: true });
    await expect(busy.result.current.handleRevise([], [])).resolves.toBe(false);
    const empty = setup({ snapshot: null });
    await expect(empty.result.current.handleRevise([], [])).resolves.toBe(false);
    expect(api.createRun).not.toHaveBeenCalled();
  });

  it('handleEditInput 载入原题并显著提示排除公理不继承，不携带排除', async () => {
    api.fetchEditableInput.mockResolvedValue({
      run_id: 'run-1',
      questions: [{ id: 'CQ1', original_id: 'Q1', text: '订单可以产生哪些排产任务？' }],
      decisions: [
        {
          rule_id: 'r1',
          question_id: 'CQ1',
          question_fingerprint: 'fp-q1',
          choice: 'confirm',
          supplement: '补充',
        },
      ],
      aux: { doc: { chars: 10 } },
      base_uri: 'https://example.org/new#',
      provider: 'online',
      mode: 'fast',
      warnings: ['原警告'],
      need_reupload: [{ filename: 'a.md' }],
    });
    const { result, openCompose, setBusy } = setup();
    await result.current.handleEditInput();
    expect(api.fetchEditableInput).toHaveBeenCalledWith('demo', 'run-1');
    const seed = openCompose.mock.calls[0][0];
    expect(seed.cqsText).toBe('[CQ:Q1] 订单可以产生哪些排产任务？');
    expect(seed.notice).toContain('已载入原问题和设置');
    expect(seed.notice).toContain('已排除的公理不随改题继承，新稿将重新评估全部公理');
    expect(seed.notice).toContain('参考资料需重新上传');
    expect(seed.notice).toContain('原任务缺失附件：a.md');
    expect(seed.notice).toContain('原任务警告：原警告');
    expect(seed.notice).not.toContain('已合并补充说明');
    expect(seed).not.toHaveProperty('exclusions');
    expect(seed).not.toHaveProperty('decisions');
    expect(setBusy.mock.calls).toEqual([[true], [false]]);
  });

  it('handleEditInput 无排除时不提示该行，失败时提示错误', async () => {
    api.fetchEditableInput.mockResolvedValue({
      run_id: 'run-1',
      questions: [{ id: 'CQ1', text: '订单？' }],
      decisions: [],
    });
    const { result, openCompose } = setup({ snapshot: { ...SNAPSHOT, exclusions: [] } });
    await result.current.handleEditInput();
    expect(openCompose.mock.calls[0][0].notice).not.toContain('不随改题继承');
    expect(openCompose.mock.calls[0][0].notice).not.toContain('参考资料需重新上传');
    api.fetchEditableInput.mockRejectedValue(new Error('输入读取失败'));
    await result.current.handleEditInput();
    expect(messageMock.error).toHaveBeenCalledWith('输入读取失败');
  });

  it('handleCopySummary 成功与剪贴板不可用', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
    const { result } = setup();
    await result.current.handleCopySummary('摘要文本');
    expect(writeText).toHaveBeenCalledWith('摘要文本');
    expect(messageMock.success).toHaveBeenCalledWith('摘要已复制');
    Object.defineProperty(navigator, 'clipboard', { value: undefined, configurable: true });
    await result.current.handleCopySummary('摘要文本');
    expect(messageMock.error).toHaveBeenCalledWith('无法访问剪贴板，请手动复制摘要文本');
  });

  it('handleRerun 处理成功、排队、重复与失败提示', async () => {
    api.rerunRun.mockResolvedValueOnce({ run_id: 'run-2', queue_position: 1 });
    const { result, selectRun, refreshHistory } = setup();
    await result.current.handleRerun();
    expect(api.rerunRun).toHaveBeenCalledWith('demo', 'run-1', 'idem-key');
    expect(messageMock.success).toHaveBeenCalledWith('已提交相同输入的新任务，原任务保持不变');
    expect(refreshHistory).toHaveBeenCalled();
    expect(selectRun).toHaveBeenCalledWith('run-2');

    api.rerunRun.mockResolvedValueOnce({ run_id: 'run-3', queue_position: 2 });
    await result.current.handleRerun();
    expect(messageMock.success).toHaveBeenLastCalledWith('已加入队列（第 2 位）');

    api.rerunRun.mockResolvedValueOnce({ run_id: 'run-4', duplicate: true });
    await result.current.handleRerun();
    expect(messageMock.info).toHaveBeenCalledWith('已打开正在处理的相同任务');

    api.rerunRun.mockRejectedValueOnce(new Error('重跑失败'));
    await result.current.handleRerun();
    expect(messageMock.error).toHaveBeenCalledWith('重跑失败');
  });

  it('运行中或旧稿不允许重跑', async () => {
    const running = setup({ snapshot: { ...SNAPSHOT, status: 'running' } });
    await running.result.current.handleRerun();
    const legacy = setup({ snapshot: { ...SNAPSHOT, legacy: true } });
    await legacy.result.current.handleRerun();
    expect(api.rerunRun).not.toHaveBeenCalled();
  });
});
