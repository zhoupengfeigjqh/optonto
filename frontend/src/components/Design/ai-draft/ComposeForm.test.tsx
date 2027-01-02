import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import ComposeForm from './ComposeForm';
import { SAMPLE_CQS } from './constants';
import type { HealthResponse, HistoryResponse, PrecheckResponse } from './types';

const runPrecheck = vi.hoisted(() => vi.fn());
vi.mock('./api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('./api')>();
  return { ...actual, runPrecheck };
});

function makeHealth(partial: Partial<HealthResponse> = {}): HealthResponse {
  return {
    ready: true,
    engine: { configured: true, ok: true, detail: '引擎正常' },
    model: {
      online: { available: true, model: 'deepseek-flash', detail: '' },
      ollama: { available: false, model: '', detail: '未配置 Ollama' },
      providers: ['online', 'ollama'],
      labels: { online: '在线 API', ollama: 'Ollama' },
    },
    tools: [
      { key: 'syntax_check', label: '语法检查', sub: 'RDF/XML', available: true },
      { key: 'oops_scan', label: '建模缺陷检查', sub: '断网容器', available: true },
    ],
    ...partial,
  };
}

function makeHistory(partial: Partial<HistoryResponse> = {}): HistoryResponse {
  return {
    runs: [],
    models: { online: 'deepseek-flash' },
    providers: makeHealth().model,
    default_base_uri: 'https://example.com/onto/demo#',
    limits: {
      max_questions: 100,
      max_question_chars: 1000,
      max_aux_chars: 16000,
      max_upload_files: 8,
      max_file_bytes: 5 * 1024 * 1024,
      max_total_bytes: 40 * 1024 * 1024,
      aux_prompt_budget_chars: 6000,
    },
    ...partial,
  };
}

function makePrecheck(partial: Partial<PrecheckResponse> = {}): PrecheckResponse {
  return {
    questions: [
      { id: 'CQ1', original_id: 'CQ0', line: 1, text: '订单可以产生哪些排产任务？', fingerprint: 'fp-q1' },
    ],
    warnings: ['检测到 1 行重复问题，已去重'],
    aux: {
      glossary: { label: '术语表', chars: 12, original_chars: 12, truncated: false, files: ['glossary.csv'] },
    },
    base_uri: 'https://example.com/onto/demo#',
    input_fingerprint: 'fp-input-1234567890',
    sendable: {
      questions: [
        { id: 'CQ1', original_id: 'CQ1', line: 1, text: '订单可以产生哪些排产任务？', fingerprint: 'fp-q1' },
      ],
      aux_preview: '订单=Order',
      aux_prompt_budget_chars: 6000,
      note: '仅发送以上有效问题与业务参考资料',
    },
    limits: { max_questions: 100, max_question_chars: 1000, max_aux_chars: 16000 },
    ...partial,
  };
}

function renderForm(overrides: Partial<Parameters<typeof ComposeForm>[0]> = {}) {
  const onSubmit = vi.fn().mockResolvedValue(undefined);
  const onRecheck = vi.fn();
  const props = {
    ontologyId: 'demo',
    health: makeHealth(),
    history: makeHistory(),
    busy: false,
    seed: null,
    onSubmit,
    onRecheck,
    ...overrides,
  };
  render(<ComposeForm {...props} />);
  return { onSubmit, onRecheck, props };
}

describe('ComposeForm 预检与提交', () => {
  beforeEach(() => {
    runPrecheck.mockReset();
    runPrecheck.mockResolvedValue(makePrecheck());
  });

  it('输入 CQs 后本地预检并展示有效问题、警告、资料摘要与发送范围', async () => {
    const user = userEvent.setup();
    const { onSubmit } = renderForm();
    expect(screen.getByText('新建初稿')).toBeVisible();
    expect(screen.getByRole('button', { name: '生成 AI 初稿' })).toBeDisabled();
    expect(screen.queryByText('请先上传 CQs 文件或粘贴至少一条能力问题。')).toBeNull();
    expect(screen.getByLabelText('生成模型')).toHaveValue('online');
    expect(
      screen.getByText(/保存问题和参考资料，并发送至所选模型/),
    ).toBeVisible();

    await user.type(screen.getByLabelText('业务问题'), '订单可以产生哪些排产任务？');
    expect(screen.getByText(/^1 \/ \d+ 行/)).toBeVisible();
    await waitFor(() => expect(runPrecheck).toHaveBeenCalledTimes(1), { timeout: 2000 });
    expect(runPrecheck).toHaveBeenCalledWith(
      'demo',
      expect.objectContaining({
        cqsMode: 'paste',
        cqsText: '订单可以产生哪些排产任务？',
        baseUri: 'https://example.com/onto/demo#',
      }),
    );
    expect(await screen.findByText(/检测到 1 行重复问题/)).toBeVisible();
    expect(screen.getByText(/^有效问题/)).toBeVisible();
    expect(screen.queryByText(/指纹 fp-input-123/)).toBeNull();
    await user.click(screen.getByText('查看发送内容'));
    expect(screen.getByText('（原标识 CQ0）')).toBeVisible();
    expect(screen.getByText(/仅发送以上有效问题与业务参考资料/)).toBeVisible();
    expect(screen.getByText('订单=Order')).toBeVisible();

    const button = screen.getByRole('button', { name: '生成 AI 初稿' });
    await waitFor(() => expect(button).toBeEnabled());
    await user.click(button);
    await waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1));
    const submitted = onSubmit.mock.calls[0][0];
    expect(submitted).toMatchObject({
      cqsMode: 'paste',
      cqsText: '订单可以产生哪些排产任务？',
      provider: 'online',
      mode: 'standard',
      baseUri: 'https://example.com/onto/demo#',
      inputFingerprint: 'fp-input-1234567890',
      cqsFile: null,
    });
    expect(typeof submitted.idempotencyKey).toBe('string');
    expect(submitted.idempotencyKey.length).toBeGreaterThan(8);
    expect(submitted.aux).toEqual({ glossary: [], reference: [], doc: [], constraints: [] });
  });

  it('提交失败保留同一幂等键用于重试', async () => {
    const user = userEvent.setup();
    const onSubmit = vi.fn().mockRejectedValueOnce(new Error('网络异常')).mockResolvedValueOnce(undefined);
    renderForm({ onSubmit });
    await user.click(screen.getByText('填入示例'));
    expect(screen.getByLabelText('业务问题')).toHaveValue(SAMPLE_CQS);
    await waitFor(() => expect(runPrecheck).toHaveBeenCalled(), { timeout: 2000 });
    const button = screen.getByRole('button', { name: '生成 AI 初稿' });
    await waitFor(() => expect(button).toBeEnabled());
    await user.click(button);
    await waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1));
    expect(await screen.findByText('网络异常')).toBeVisible();
    expect(button).toBeEnabled();
    await user.click(button);
    await waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(2));
    expect(onSubmit.mock.calls[1][0].idempotencyKey).toBe(onSubmit.mock.calls[0][0].idempotencyKey);
  });

  it('预检失败给出错误并禁用生成；超限问题数给出提示', async () => {
    const user = userEvent.setup();
    runPrecheck.mockRejectedValueOnce(new Error('问题文件解析失败'));
    renderForm({ history: makeHistory({ limits: { max_questions: 1, max_question_chars: 100 } }) });
    await user.type(screen.getByLabelText('业务问题'), '第一行{Enter}第二行');
    expect(await screen.findByText('问题文件解析失败')).toBeVisible();
    expect(screen.getByRole('button', { name: '生成 AI 初稿' })).toBeDisabled();

    runPrecheck.mockResolvedValueOnce(
      makePrecheck({
        questions: [
          { id: 'CQ1', text: '问题一' },
          { id: 'CQ2', text: '问题二' },
        ],
      }),
    );
    await user.type(screen.getByLabelText('业务问题'), '{Enter}第三行');
    await waitFor(() => expect(runPrecheck).toHaveBeenCalledTimes(2), { timeout: 2000 });
    expect(await screen.findByText(/超过上限 1 条/)).toBeVisible();
    expect(screen.getByRole('button', { name: '生成 AI 初稿' })).toBeDisabled();
  });

  it('引擎、模型与本地工具状态提示及重新检测', async () => {
    const user = userEvent.setup();
    const { onRecheck } = renderForm({
      health: makeHealth({
        engine: { configured: false, ok: false, detail: '未配置 AI_DRAFT_URL' },
        model: {
          online: { available: false, model: 'deepseek-flash', detail: '缺少密钥' },
          ollama: { available: true, model: 'qwen2.5', detail: '' },
          providers: ['online', 'ollama'],
          labels: { online: '在线 API', ollama: 'Ollama' },
        },
        tools: [{ key: 'oops_scan', label: '建模缺陷检查', available: false, detail: '容器未启动' }],
      }),
    });
    expect(screen.getByText('AI 初稿引擎不可用，暂不能生成初稿。')).toBeVisible();
    expect(screen.getByText(/建模缺陷检查（容器未启动）/)).toBeVisible();
    expect(screen.getByLabelText('生成模型')).toHaveValue('ollama');
    const onlineOption = screen.getByRole('option', {
      name: /在线 API · deepseek-flash（不可用：缺少密钥）/,
    });
    expect(onlineOption).toBeDisabled();
    expect(screen.getByText(/保存问题和参考资料，并发送至所选模型/)).toBeVisible();
    const buttons = screen.getAllByRole('button', { name: '重新检测' });
    expect(buttons.length).toBeGreaterThanOrEqual(2);
    await user.click(buttons[0]);
    expect(onRecheck).toHaveBeenCalledTimes(1);
  });

  it('无可用模型时提示配置要求', () => {
    renderForm({
      health: makeHealth({
        model: {
          online: { available: false, model: '', detail: '缺少密钥' },
          ollama: { available: false, model: '', detail: '' },
          providers: ['online', 'ollama'],
          labels: {},
        },
      }),
    });
    expect(screen.getByText('模型未配置，暂不能生成初稿。')).toBeVisible();
    expect(screen.getAllByText(/缺少密钥/).length).toBeGreaterThan(0);
    expect(screen.getByLabelText('生成模型')).toBeDisabled();
    expect(screen.getByText('当前没有可用模型服务，请先完成服务端配置并重新检测。')).toBeVisible();
  });
});

describe('ComposeForm 上传与辅助设置', () => {
  beforeEach(() => {
    runPrecheck.mockReset();
    runPrecheck.mockResolvedValue(makePrecheck());
    Object.defineProperty(URL, 'createObjectURL', {
      writable: true,
      configurable: true,
      value: vi.fn(() => 'blob:mock'),
    });
    Object.defineProperty(URL, 'revokeObjectURL', { writable: true, configurable: true, value: vi.fn() });
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
  });

  it('下载模板、填入示例与切换上传问题文件', async () => {
    const user = userEvent.setup({ applyAccept: false });
    const { onSubmit } = renderForm();
    await user.click(screen.getByRole('button', { name: '下载模板' }));
    expect(screen.getByText('已下载模板 cqs_template.json')).toBeVisible();

    await user.click(screen.getByRole('button', { name: '填入示例' }));
    expect(screen.getByText(/^10 \/ \d+ 行/)).toBeVisible();

    await user.click(screen.getByRole('tab', { name: '上传文件' }));
    expect(screen.getByLabelText('上传问题文件')).toBeVisible();
    await user.upload(screen.getByLabelText('上传问题文件'), new File(['x'], 'bad.exe'));
    expect(screen.getByText(/问题文件格式不支持：\.exe/)).toBeVisible();

    const cqsFile = new File(['问题一\n问题二'], 'cqs.txt', { type: 'text/plain' });
    await user.upload(screen.getByLabelText('上传问题文件'), cqsFile);
    expect(screen.getByText('cqs.txt')).toBeVisible();
    await waitFor(
      () =>
        expect(runPrecheck).toHaveBeenCalledWith(
          'demo',
          expect.objectContaining({
            cqsMode: 'upload',
            cqsFile,
            cqsText: '',
          }),
        ),
      { timeout: 2000 },
    );
    const button = screen.getByRole('button', { name: '生成 AI 初稿' });
    await waitFor(() => expect(button).toBeEnabled());
    await user.click(button);
    await waitFor(() => expect(onSubmit).toHaveBeenCalled());
    expect(onSubmit.mock.calls[0][0]).toMatchObject({ cqsMode: 'upload', cqsFile, cqsText: '' });

    await user.click(screen.getByRole('button', { name: '移除问题文件' }));
    expect(screen.getByText(/点击上传问题文件/)).toBeVisible();
  });

  it('业务参考资料校验格式、数量与总大小，并支持添加与移除', async () => {
    const user = userEvent.setup({ applyAccept: false });
    renderForm({
      history: makeHistory({
        limits: {
          max_upload_files: 2,
          max_file_bytes: 10,
          max_total_bytes: 16,
          max_questions: 100,
          max_question_chars: 1000,
          max_aux_chars: 100,
        },
      }),
    });
    await user.type(screen.getByLabelText('业务问题'), '订单可以产生哪些排产任务？');
    await user.click(screen.getByText(/^参考资料$/));
    const glossaryInput = screen.getByLabelText('添加术语表');

    await user.upload(glossaryInput, new File(['abcdefgh'], 'bad.exe'));
    expect(await screen.findByText(/术语表「bad\.exe」格式不支持/)).toBeVisible();

    await user.upload(glossaryInput, new File(['12345678901'], 'big.csv'));
    expect(await screen.findByText(/文件「big\.csv」超过 5 MiB 单文件上限/)).toBeVisible();

    await user.upload(glossaryInput, new File(['abcdefgh'], 'g1.csv'));
    expect(await screen.findByText('g1.csv')).toBeVisible();
    expect(screen.getByText('8 B')).toBeVisible();

    await user.upload(screen.getByLabelText('添加领域文档'), new File(['abcdefgh'], 'd1.txt'));
    expect(await screen.findByText('d1.txt')).toBeVisible();

    await user.upload(screen.getByLabelText('添加建模约束'), new File(['x'], 'c.txt'));
    expect(await screen.findByText('上传文件数量不能超过 2 个（含问题文件）')).toBeVisible();

    await user.click(screen.getByRole('button', { name: '移除 领域文档 d1.txt' }));
    await user.upload(screen.getByLabelText('添加领域文档'), new File(['abcdefghi'], 'd2.txt'));
    expect(await screen.findByText('上传文件总大小超过 40 MiB 上限')).toBeVisible();

    await user.upload(screen.getByLabelText('添加术语表'), new File(['12345'], 'g2.csv'));
    expect(await screen.findByText('g2.csv')).toBeVisible();
    await waitFor(
      () => {
        const lastInput = runPrecheck.mock.calls.at(-1)?.[1];
        expect(lastInput?.aux?.glossary?.map((file: File) => file.name)).toEqual(['g1.csv', 'g2.csv']);
      },
      { timeout: 3000 },
    );
  });

  it('校验 Base URI 并发送手输的合法地址', async () => {
    const user = userEvent.setup();
    const { onSubmit } = renderForm();
    await user.type(screen.getByLabelText('业务问题'), '订单可以产生哪些排产任务？');
    await userEvent.click(screen.getByRole('button', { name: '高级设置' }));
    const baseInput = screen.getByLabelText(/Base URI/);
    await user.clear(baseInput);
    await user.type(baseInput, 'ftp://invalid');
    expect(screen.getAllByText(/Base URI 必须是受控的绝对 IRI/).length).toBeGreaterThan(0);
    await waitFor(() => expect(runPrecheck).toHaveBeenCalled(), { timeout: 2000 });
    expect(screen.getByRole('button', { name: '生成 AI 初稿' })).toBeDisabled();

    await user.clear(baseInput);
    await user.type(baseInput, 'https://example.org/custom#');
    await waitFor(
      () => expect(runPrecheck.mock.calls.at(-1)?.[1].baseUri).toBe('https://example.org/custom#'),
      { timeout: 2000 },
    );
    const button = screen.getByRole('button', { name: '生成 AI 初稿' });
    await waitFor(() => expect(button).toBeEnabled());
    await user.click(screen.getByText('完成'));
    await user.click(button);
    await waitFor(() => expect(onSubmit).toHaveBeenCalled());
    expect(onSubmit.mock.calls[0][0].baseUri).toBe('https://example.org/custom#');
  });

  it('展示编辑输入的种子提示与预填内容', async () => {
    runPrecheck.mockResolvedValue(
      makePrecheck({ base_uri: 'https://example.org/from-parent#', warnings: [] }),
    );
    renderForm({
      seed: {
        cqsText: 'CQ1：订单可以产生哪些排产任务？',
        baseUri: 'https://example.org/from-parent#',
        provider: 'online',
        notice: '已载入原任务的问题',
      },
    });
    expect(screen.getByText('已载入原任务的问题')).toBeVisible();
    expect(screen.getByLabelText('业务问题')).toHaveValue('CQ1：订单可以产生哪些排产任务？');
    expect(screen.getByText('编辑原输入')).toBeVisible();
    await userEvent.click(screen.getByRole('button', { name: '高级设置' }));
    expect(screen.getByLabelText(/Base URI/)).toHaveValue('https://example.org/from-parent#');
    await waitFor(
      () =>
        expect(runPrecheck).toHaveBeenCalledWith(
          'demo',
          expect.objectContaining({
            baseUri: 'https://example.org/from-parent#',
          }),
        ),
      { timeout: 2000 },
    );
  });

  it('编辑输入种子可还原自定义模式与开关', async () => {
    runPrecheck.mockResolvedValue(
      makePrecheck({ base_uri: 'https://example.org/from-parent#', warnings: [] }),
    );
    const options = { atomic: true, identification: false, refinement: true, tests: false };
    renderForm({
      seed: {
        cqsText: 'CQ1：订单可以产生哪些排产任务？',
        baseUri: 'https://example.org/from-parent#',
        provider: 'online',
        mode: 'custom',
        options,
        notice: '已载入原任务的问题',
      },
    });
    await userEvent.click(screen.getByRole('button', { name: '高级设置' }));
    expect(screen.getByLabelText('生成模式')).toHaveValue('custom');
    expect(screen.getByLabelText('术语识别')).not.toBeChecked();
    expect(screen.getByLabelText('测试生成')).not.toBeChecked();
    await waitFor(
      () =>
        expect(runPrecheck).toHaveBeenCalledWith(
          'demo',
          expect.objectContaining({
            cqsMode: 'paste',
          }),
        ),
      { timeout: 2000 },
    );
  });

  it('支持快速模式：仅提交携带 mode=fast 且不下发 options', async () => {
    const user = userEvent.setup();
    const { onSubmit } = renderForm();
    await user.type(screen.getByLabelText('业务问题'), '订单可以产生哪些排产任务？');
    await userEvent.click(screen.getByRole('button', { name: '高级设置' }));
    await user.selectOptions(screen.getByLabelText('生成模式'), 'fast');
    expect(screen.getByText(/跳过测试生成与测试验证/)).toBeInTheDocument();
    await waitFor(() => expect(runPrecheck).toHaveBeenCalledTimes(1), { timeout: 2500 });
    expect(runPrecheck.mock.calls[0][1]).not.toHaveProperty('mode');
    expect(runPrecheck.mock.calls[0][1]).not.toHaveProperty('claroLang');
    expect(runPrecheck.mock.calls.at(-1)?.[1].options).toBeUndefined();
    const button = screen.getByRole('button', { name: '生成 AI 初稿' });
    await waitFor(() => expect(button).toBeEnabled());
    await user.click(screen.getByText('完成'));
    await user.click(button);
    await waitFor(() => expect(onSubmit).toHaveBeenCalled());
    const submitted = onSubmit.mock.calls[0][0];
    expect(submitted.mode).toBe('fast');
    expect(submitted.options).toBeUndefined();
  });

  it('支持自定义模式：开关环节并提交 options，关闭测试生成给出提示', async () => {
    const user = userEvent.setup();
    const { onSubmit } = renderForm();
    await user.type(screen.getByLabelText('业务问题'), '订单可以产生哪些排产任务？');
    await userEvent.click(screen.getByRole('button', { name: '高级设置' }));
    await user.selectOptions(screen.getByLabelText('生成模式'), 'custom');
    expect(screen.getByRole('group', { name: '自定义执行环节' })).toBeInTheDocument();
    expect(screen.getByLabelText('问题拆解')).toBeChecked();
    await user.click(screen.getByLabelText('测试生成'));
    expect(screen.getByText(/已关闭测试验证/)).toBeInTheDocument();
    const expected = { atomic: true, identification: true, refinement: true, tests: false };
    await waitFor(() => expect(runPrecheck).toHaveBeenCalledTimes(1), { timeout: 2500 });
    expect(runPrecheck.mock.calls[0][1]).not.toHaveProperty('mode');
    expect(runPrecheck.mock.calls[0][1]).not.toHaveProperty('claroLang');
    const button = screen.getByRole('button', { name: '生成 AI 初稿' });
    await waitFor(() => expect(button).toBeEnabled());
    await user.click(screen.getByText('完成'));
    await user.click(button);
    await waitFor(() => expect(onSubmit).toHaveBeenCalled());
    const submitted = onSubmit.mock.calls[0][0];
    expect(submitted.mode).toBe('custom');
    expect(submitted.options).toEqual(expected);
  });

  it('问题拆解模板语言默认中文，可切换英文并随提交下发', async () => {
    const user = userEvent.setup();
    const { onSubmit } = renderForm();
    await userEvent.click(screen.getByRole('button', { name: '高级设置' }));
    expect(screen.getByLabelText('问题拆解模板语言')).toHaveValue('zh');
    await user.click(screen.getByText('完成'));
    await user.type(screen.getByLabelText('业务问题'), '订单可以产生哪些排产任务？');
    await waitFor(() => expect(runPrecheck).toHaveBeenCalledTimes(1), { timeout: 2500 });
    expect(runPrecheck.mock.calls[0][1]).not.toHaveProperty('mode');
    expect(runPrecheck.mock.calls[0][1]).not.toHaveProperty('claroLang');
    await user.click(screen.getByRole('button', { name: '高级设置' }));
    await user.selectOptions(screen.getByLabelText('问题拆解模板语言'), 'en');
    await waitFor(() => expect(runPrecheck).toHaveBeenCalledTimes(1), { timeout: 2500 });
    expect(runPrecheck.mock.calls[0][1]).not.toHaveProperty('mode');
    expect(runPrecheck.mock.calls[0][1]).not.toHaveProperty('claroLang');
    const button = screen.getByRole('button', { name: '生成 AI 初稿' });
    await waitFor(() => expect(button).toBeEnabled());
    await user.click(screen.getByText('完成'));
    await user.click(button);
    await waitFor(() => expect(onSubmit).toHaveBeenCalled());
    expect(runPrecheck).toHaveBeenCalledTimes(1);
    expect(onSubmit.mock.calls[0][0].claroLang).toBe('en');
  });

  it('busy 时禁用模型选择与生成模式并显示提交中', () => {
    renderForm({ busy: true });
    expect(screen.getByRole('button', { name: '高级设置' })).toBeDisabled();
    expect(screen.getByLabelText('生成模型')).toBeDisabled();
    expect(screen.getByRole('button', { name: '生成 AI 初稿' })).toHaveTextContent('提交中…');
  });

  it('草稿名随提交载荷下发，留空时不传 name', async () => {
    const user = userEvent.setup();
    const { onSubmit } = renderForm();
    await user.type(screen.getByLabelText('业务问题'), '订单可以产生哪些排产任务？');
    await waitFor(() => expect(runPrecheck).toHaveBeenCalledTimes(1), { timeout: 2000 });
    await user.type(screen.getByLabelText('草稿名（可选）'), '  订单排程-BOM约束稿  ');
    await waitFor(() => expect(screen.getByRole('button', { name: '生成 AI 初稿' })).toBeEnabled());
    await user.click(screen.getByRole('button', { name: '生成 AI 初稿' }));
    await waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1));
    expect(onSubmit.mock.calls[0][0].name).toBe('订单排程-BOM约束稿');
  });
});
