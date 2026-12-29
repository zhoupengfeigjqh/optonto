import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import AiDraft from './AiDraft';
import type {
  HealthResponse,
  HistoryEntry,
  HistoryResponse,
  PrecheckResponse,
  Snapshot,
} from './ai-draft/types';

const api = vi.hoisted(() => ({
  fetchHealth: vi.fn(),
  fetchHistory: vi.fn(),
  fetchRun: vi.fn(),
  fetchArchivedEvents: vi.fn().mockResolvedValue([]),
  fetchEditableInput: vi.fn(),
  fetchFileText: vi.fn(),
  runPrecheck: vi.fn(),
  createRun: vi.fn(),
  rerunRun: vi.fn(),
  cancelRun: vi.fn(),
  deleteRun: vi.fn(),
}));
vi.mock('./ai-draft/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('./ai-draft/api')>();
  return { ...actual, ...api };
});

const subscribeRunEvents = vi.hoisted(() => vi.fn());
vi.mock('./ai-draft/sse', async (importOriginal) => {
  const actual = await importOriginal<typeof import('./ai-draft/sse')>();
  return { ...actual, subscribeRunEvents };
});

const HEALTH: HealthResponse = {
  ready: true,
  engine: { configured: true, ok: true, detail: '引擎正常' },
  model: {
    online: { available: true, model: 'mock-model', detail: '' },
    ollama: { available: false, model: '', detail: '未配置' },
    providers: ['online', 'ollama'],
    labels: { online: '在线 API', ollama: 'Ollama' },
  },
  tools: [
    { key: 'syntax_check', label: '语法检查', available: true },
    { key: 'tbox_guard', label: '本体结构检查', available: true },
    { key: 'cq_coverage', label: '业务问题覆盖', available: true },
    { key: 'oops_scan', label: '建模缺陷检查', available: true },
    { key: 'hermit_consistency', label: '逻辑一致性检查', available: true },
    { key: 'themis_test', label: '本体测试', available: true },
  ],
};

const EMPTY_HISTORY: HistoryResponse = {
  runs: [],
  models: { online: 'mock-model' },
  providers: HEALTH.model,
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
};

const RUN_ENTRY: HistoryEntry = {
  run_id: 'run-1',
  topic: '订单可以产生哪些排产任务？',
  status: 'succeeded',
  delivery_status: 'pending_review',
  mode: 'standard',
  created_at: '2026-12-26T10:00:00',
  question_count: 1,
  provider: 'online',
  model: 'mock-model',
};

const PRECHECK: PrecheckResponse = {
  questions: [
    { id: 'CQ1', original_id: 'CQ1', line: 1, text: '订单可以产生哪些排产任务？', fingerprint: 'fp-q1' },
  ],
  warnings: [],
  aux: {},
  base_uri: 'https://example.com/onto/demo#',
  input_fingerprint: 'fp-1',
  sendable: { questions: [], aux_preview: '', aux_prompt_budget_chars: 6000, note: '仅发送有效问题' },
};

const CARD_RULE = {
  rule_id: 'rule-1',
  kind: 'cardinality',
  question_id: 'CQ1',
  question_fingerprint: 'fp-q1',
  question_text: '订单可以产生哪些排产任务？',
  question: '每张订单是否必须产生排产任务？',
  choices: ['optional', 'required', 'review'],
  status: 'pending',
  decision: null,
  supplement: '',
};

function makeSucceeded(partial: Partial<Snapshot> = {}): Snapshot {
  return {
    run_id: 'run-1',
    input_summary: {
      run_id: 'run-1',
      questions: [{ id: 'CQ1', text: '订单可以产生哪些排产任务？' }],
      warnings: ['预检提示：已去重 1 行'],
    },
    status: 'succeeded',
    delivery_status: 'pending_review',
    created_at: '2026-12-26T10:00:00',
    finished_at: '2026-12-26T10:02:00',
    topic: '订单可以产生哪些排产任务？',
    provider: 'online',
    model: 'mock-model',
    mode: 'standard',
    base_uri: 'https://example.com/onto/demo#',
    input_fingerprint: 'fp-1',
    options: { atomic: true, identification: true, refinement: true, axioms: true, tests: true },
    downloadable: true,
    summary: '# AI 初稿摘要\n订单：每张订单是否必须产生排产任务？待确认',
    stages: [
      { key: 'input', status: 'finish', duration_ms: 100 },
      { key: 'atomize', status: 'finish', duration_ms: 200 },
      { key: 'terms', status: 'finish', duration_ms: 300 },
      { key: 'axioms', status: 'finish', duration_ms: 400 },
      { key: 'tests', status: 'finish', duration_ms: 500 },
      { key: 'generate', status: 'finish', duration_ms: 600 },
      { key: 'validate', status: 'finish', duration_ms: 700 },
      { key: 'package', status: 'finish', duration_ms: 800 },
    ],
    term_calls: [
      { key: 'TermExtraction', label: '术语抽取', status: 'finish', duration_ms: 100 },
      { key: 'TermIdentification', label: '术语识别', status: 'finish', duration_ms: 100 },
      { key: 'TermRefinement', label: '术语精炼', status: 'finish', duration_ms: 100 },
    ],
    checks: [
      { tool: 'syntax_check', kind: 'pass', summary: '语法通过', round: 1, phase: 'final', attempt: 1 },
    ],
    stats: {
      cq_count: 1,
      atomic_cq_count: 1,
      class_count: 2,
      object_property_count: 1,
      datatype_property_count: 0,
      axiom_count: 1,
      test_count: 1,
      checks_passed: 1,
      checks_total: 1,
    },
    questions: [
      {
        id: 'CQ1',
        text: '订单可以产生哪些排产任务？',
        rules: [CARD_RULE],
        statuses: { extracted: true, pending_confirmation: true },
        terms: {
          classes: [
            { local_name: 'Order', label: '订单' },
            { local_name: 'SchedTask', label: '排产任务' },
          ],
          object_properties: [
            { local_name: 'drivesScheduling', label: '驱动排产', domain: 'Order', range: 'SchedTask' },
          ],
        },
        atoms: [{ id: 'CQ1.1', text: '订单产生哪些排产任务？', claRO: 'ro-2' }],
      },
    ],
    artifact_status: {
      allowed: ['draft.owl', 'draft.ttl', 'report.md'],
      present: ['draft.owl', 'draft.ttl', 'report.md'],
      files: [
        {
          name: 'draft.owl',
          size: 2048,
          url: '/api/ontologies/demo/ai-draft/runs/run-1/files/draft.owl',
          downloadable: true,
        },
        {
          name: 'draft.ttl',
          size: 1024,
          url: '/api/ontologies/demo/ai-draft/runs/run-1/files/draft.ttl',
          downloadable: true,
        },
        {
          name: 'report.md',
          size: 512,
          url: '/api/ontologies/demo/ai-draft/runs/run-1/files/report.md',
          downloadable: true,
        },
      ],
    },
    ...partial,
  };
}

function makeRunning(runId = 'run-active', partial: Partial<Snapshot> = {}): Snapshot {
  return {
    run_id: runId,
    status: 'running',
    created_at: '2026-12-26T10:00:00',
    topic: '运行中的任务',
    provider: 'online',
    model: 'mock-model',
    mode: 'standard',
    base_uri: 'https://example.com/onto/demo#',
    delivery_status: null,
    stages: [
      { key: 'input', status: 'finish', duration_ms: 100 },
      { key: 'atomize', status: 'process', duration_ms: null },
    ],
    checks: [],
    ...partial,
  };
}

function makeHistoryWith(run: HistoryEntry): HistoryResponse {
  return { ...EMPTY_HISTORY, runs: [run] };
}

describe('AiDraft 容器', () => {
  beforeEach(() => {
    Object.values(api).forEach((mock) => mock.mockReset());
    api.fetchArchivedEvents.mockResolvedValue([]);
    subscribeRunEvents.mockReset();
    subscribeRunEvents.mockResolvedValue(undefined);
    api.fetchHealth.mockResolvedValue(HEALTH);
    api.fetchHistory.mockResolvedValue(EMPTY_HISTORY);
    api.fetchRun.mockResolvedValue(makeSucceeded());
    api.runPrecheck.mockResolvedValue(PRECHECK);
    api.fetchFileText.mockResolvedValue('<rdf:RDF />');
    api.fetchEditableInput.mockResolvedValue({
      run_id: 'run-1',
      questions: [{ id: 'CQ1', original_id: 'CQ1', line: 1, text: '订单可以产生哪些排产任务？' }],
      warnings: ['预检提示：已去重 1 行'],
      base_uri: 'https://example.com/onto/demo#',
      provider: 'online',
      mode: 'standard',
    });
    api.createRun.mockResolvedValue({ run_id: 'run-1', queue_position: 1 });
    api.rerunRun.mockResolvedValue({ run_id: 'run-2', queue_position: 1 });
    api.cancelRun.mockResolvedValue(makeSucceeded({ status: 'cancelled', delivery_status: null }));
    api.deleteRun.mockResolvedValue({ run_id: 'run-1', deleted: true });
  });

  it('有输入时新建需要确认，可返回继续编辑', async () => {
    const user = userEvent.setup();
    render(<AiDraft ontologyId="demo" />);
    const field = await screen.findByLabelText('业务问题');
    await user.type(field, '未保存的问题');
    await user.click(screen.getByRole('button', { name: '新建 AI 初稿' }));
    await user.click(await screen.findByRole('button', { name: '继续编辑' }));
    expect(field).toHaveValue('未保存的问题');
    expect(api.createRun).not.toHaveBeenCalled();
  });
  it('粘贴 CQs 后预检并提交，创建成功后进入任务工作区展示审阅、过程与产物', async () => {
    const user = userEvent.setup();
    render(<AiDraft ontologyId="demo" />);
    expect(await screen.findByText('新建初稿')).toBeVisible();
    await user.click(screen.getByText('服务状态'));
    expect(screen.getByText('● 在线 API mock-model')).toBeVisible();
    await user.type(screen.getByLabelText('业务问题'), '订单可以产生哪些排产任务？');
    await waitFor(() => expect(api.runPrecheck).toHaveBeenCalled(), { timeout: 2500 });
    const generate = screen.getByRole('button', { name: '生成 AI 初稿' });
    await waitFor(() => expect(generate).toBeEnabled());
    await user.click(generate);

    await waitFor(() => expect(api.createRun).toHaveBeenCalledTimes(1));
    const [oid, input] = api.createRun.mock.calls[0];
    expect(oid).toBe('demo');
    expect(input).toMatchObject({
      cqsMode: 'paste',
      cqsText: '订单可以产生哪些排产任务？',
      provider: 'online',
      mode: 'standard',
      baseUri: 'https://example.com/onto/demo#',
      inputFingerprint: 'fp-1',
    });
    expect(typeof input.idempotencyKey).toBe('string');

    await waitFor(() => expect(screen.getByText(/^业务复核/)).toBeEnabled());
    await user.click(screen.getByText(/^业务复核/));
    expect(await screen.findByText('编辑原问题')).toBeVisible();
    expect(screen.getByText('去确认')).toBeVisible();
    expect(screen.getByText('生成过程')).toBeVisible();
    await user.click(screen.getByText('文档下载 ↓'));
    expect(screen.getByText('OWL（RDF/XML）')).toBeVisible();
    expect(screen.getByText('暂时无法预览，请下载文档查看。')).toBeVisible();
    expect(await screen.findByText('业务问题 · 1')).toBeVisible();
    expect(screen.getByText(/预检提示：已去重 1 行/)).toBeInTheDocument();
    expect(screen.getByText('订单可以产生哪些排产任务？', { selector: 'p' })).toBeInTheDocument();
    expect(await screen.findByText(/rdf:RDF/)).toBeVisible();
    expect(api.fetchRun).toHaveBeenCalledWith('demo', 'run-1', expect.any(AbortSignal));
    expect(subscribeRunEvents).not.toHaveBeenCalled();
    expect(api.fetchEditableInput).not.toHaveBeenCalled();
    expect(api.fetchArchivedEvents).not.toHaveBeenCalled();
    expect(api.fetchFileText).toHaveBeenCalledWith('demo', 'run-1', 'draft.owl');
  });

  it('选择历史任务后改选规则：禁用下载与摘要，修改稿提交父任务决定并切换到新任务', async () => {
    const user = userEvent.setup();
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
    api.fetchHistory.mockResolvedValue(makeHistoryWith(RUN_ENTRY));
    api.fetchRun.mockImplementation(async (_oid: string, runId: string) =>
      runId === 'run-2'
        ? makeRunning('run-2', { parent_run_id: 'run-1', topic: '修改后的任务' })
        : makeSucceeded(),
    );
    api.createRun.mockResolvedValue({ run_id: 'run-2', queue_position: 1 });

    render(<AiDraft ontologyId="demo" />);
    await user.click(screen.getByText(/历史初稿 ·/));
    const historyButton = await screen.findByRole('button', { name: /订单可以产生哪些排产任务/ });
    await user.click(historyButton);
    await waitFor(() => expect(screen.getByText(/^业务复核/)).toBeEnabled());
    await user.click(screen.getByText(/^业务复核/));
    expect(await screen.findByText('编辑原问题')).toBeVisible();
    expect(api.fetchRun).toHaveBeenCalledWith('demo', 'run-1', expect.any(AbortSignal));
    await user.click(screen.getByText('文档下载 ↓'));
    expect(await screen.findByRole('link', { name: /^下载当前文件/ })).toHaveAttribute(
      'download',
      'draft.owl',
    );

    await user.click(screen.getByRole('button', { name: /close/i }));
    await user.click(screen.getByRole('button', { name: '复制摘要' }));
    expect(writeText).toHaveBeenCalledWith('# AI 初稿摘要\n订单：每张订单是否必须产生排产任务？待确认');

    await user.selectOptions(screen.getByLabelText('CQ1 每张订单是否必须产生排产任务？'), 'required');
    expect(screen.getAllByText(/修改未生效/).length).toBeGreaterThan(0);
    expect(screen.queryByRole('link', { name: /^下载当前文件/ })).toBeNull();
    expect(screen.getByRole('button', { name: '复制摘要' })).toBeDisabled();
    await user.click(screen.getByText(/生成新稿或撤销后可下载/));
    expect(
      screen.getByText(/CQ1：每张订单是否必须产生排产任务？：待确认 → 每张至少一个（本次新增最低数量约束）/),
    ).toBeVisible();

    await user.click(screen.getByRole('button', { name: '生成新稿' }));
    await waitFor(() => expect(api.createRun).toHaveBeenCalledTimes(1));
    expect(api.createRun.mock.calls[0][1]).toMatchObject({
      parentRunId: 'run-1',
      provider: 'online',
      mode: 'standard',
      baseUri: 'https://example.com/onto/demo#',
      inputFingerprint: 'fp-1',
      cqsText: '',
      decisions: [
        {
          rule_id: 'rule-1',
          question_id: 'CQ1',
          question_fingerprint: 'fp-q1',
          choice: 'required',
          supplement: '',
        },
      ],
    });
    await waitFor(() => expect(api.fetchRun).toHaveBeenCalledWith('demo', 'run-2', expect.any(AbortSignal)));
    expect(await screen.findByRole('heading', { name: /修改后的任务/ })).toBeVisible();
    expect(screen.getByText('修改稿')).toBeVisible();
    await user.click(screen.getByText(/任务详情 ·/));
    expect(screen.getByText('run-1')).toBeVisible();
  });

  it('运行中任务：SSE 事件更新并触发终态刷新，支持取消、重跑与删除确认', async () => {
    const user = userEvent.setup();
    const running = makeRunning('run-active', { topic: '当前运行任务' });
    const cancelled = makeRunning('run-active', {
      topic: '当前运行任务',
      status: 'cancelled',
      delivery_status: null,
      stages: [{ key: 'input', status: 'finish', duration_ms: 100 }],
    });
    api.fetchHistory
      .mockResolvedValueOnce(
        makeHistoryWith({
          ...RUN_ENTRY,
          run_id: 'run-active',
          topic: '当前运行任务',
          status: 'running',
          delivery_status: null,
        }),
      )
      .mockResolvedValue(EMPTY_HISTORY);
    let activeSnapshot = running;
    api.fetchRun.mockImplementation(async (_oid: string, runId: string) => {
      if (runId === 'run-new') return makeSucceeded({ run_id: 'run-new', topic: '重跑后的任务' });
      return activeSnapshot;
    });
    api.cancelRun.mockImplementation(async () => {
      activeSnapshot = cancelled;
      return cancelled;
    });
    api.rerunRun.mockResolvedValue({ run_id: 'run-new', queue_position: 1 });
    api.deleteRun.mockResolvedValue({ run_id: 'run-new', deleted: true });
    subscribeRunEvents.mockImplementation(
      async (
        _url: string,
        options: {
          onOpen?: () => void;
          onEvent?: (event: { seq: number; type: string; message: string }) => void;
        },
      ) => {
        options.onOpen?.();
        options.onEvent?.({ seq: 1, type: 'tool.finished', message: '语法检查通过' });
      },
    );

    render(<AiDraft ontologyId="demo" />);
    await user.click(screen.getByText(/历史初稿 ·/));
    await user.click(await screen.findByRole('button', { name: /当前运行任务/ }));
    expect(await screen.findByRole('heading', { name: /当前运行任务/ })).toBeVisible();
    expect(screen.getByText('生成中')).toBeVisible();
    expect(screen.getByRole('button', { name: '删除' })).toBeDisabled();
    await user.click(screen.getByText(/生成日志/));
    expect(await screen.findByText('语法检查通过')).toBeVisible();

    await user.click(screen.getByRole('button', { name: '取消任务' }));
    const confirmCancel = await screen.findByRole('button', { name: '确认取消' });
    await user.click(confirmCancel);
    await waitFor(() => expect(api.cancelRun).toHaveBeenCalledWith('demo', 'run-active'));
    await waitFor(() => expect(screen.getByText('已取消')).toBeVisible());

    const rerun = screen.getByRole('button', { name: '重新生成' });
    await waitFor(() => expect(rerun).toBeEnabled());
    await user.click(rerun);
    await waitFor(() => expect(api.rerunRun).toHaveBeenCalledWith('demo', 'run-active', expect.any(String)));
    expect(await screen.findByRole('heading', { name: /重跑后的任务/ })).toBeVisible();

    await user.click(screen.getByRole('button', { name: '删除' }));
    const confirmDelete = await screen.findByRole('button', { name: '确认删除' });
    await user.click(confirmDelete);
    await waitFor(() => expect(api.deleteRun).toHaveBeenCalledWith('demo', 'run-new'));
    expect(await screen.findByText('新建初稿')).toBeVisible();
  });

  it('SSE 终态事件触发快照刷新并进入审阅', async () => {
    const user = userEvent.setup();
    const running = makeRunning('run-active');
    api.fetchHistory.mockResolvedValueOnce(
      makeHistoryWith({
        ...RUN_ENTRY,
        run_id: 'run-active',
        topic: '事件驱动任务',
        status: 'running',
        delivery_status: null,
      }),
    );
    api.fetchRun
      .mockResolvedValueOnce(running)
      .mockResolvedValue(makeSucceeded({ run_id: 'run-active', topic: '事件驱动任务' }));
    let emit: ((event: { seq: number; type: string; message: string }) => void) | undefined;
    subscribeRunEvents.mockImplementation(
      async (
        _url: string,
        options: { onEvent?: (event: { seq: number; type: string; message: string }) => void },
      ) => {
        emit = options.onEvent;
      },
    );
    render(<AiDraft ontologyId="demo" />);
    await user.click(screen.getByText(/历史初稿 ·/));
    await user.click(await screen.findByRole('button', { name: /事件驱动任务/ }));
    await waitFor(() => expect(emit).toBeDefined());
    expect(await screen.findByRole('heading', { name: /事件驱动任务/ })).toBeVisible();
    emit?.({ seq: 5, type: 'run.finished', message: '任务完成' });
    await waitFor(() => expect(api.fetchRun.mock.calls.length).toBeGreaterThanOrEqual(2));
    await waitFor(() => expect(screen.getByText(/^业务复核/)).toBeEnabled());
    await user.click(screen.getByText(/^业务复核/));
    expect(await screen.findByText('编辑原问题')).toBeVisible();
    expect(screen.getByText('去确认')).toBeVisible();
  });

  it('旧版只读任务展示历史快照与报告键值，不提供审阅与下载', async () => {
    const user = userEvent.setup();
    const legacySnapshot: Snapshot = {
      run_id: 'run-old',
      legacy: true,
      status: 'succeeded',
      delivery_status: 'passed_auto',
      created_at: '2026-10-01T08:00:00',
      topic: '旧版任务',
      mode: 'standard',
      questions: [{ id: 'CQ1', text: '旧版原题' }],
      legacy_report: { HermiT: '未验证' },
      artifact_status: { allowed: [], present: [], files: [] },
    };
    api.fetchHistory.mockResolvedValue(
      makeHistoryWith({ ...RUN_ENTRY, run_id: 'run-old', topic: '旧版任务', legacy: true }),
    );
    api.fetchRun.mockResolvedValue(legacySnapshot);
    render(<AiDraft ontologyId="demo" />);
    await user.click(screen.getByText(/历史初稿 ·/));
    await user.click(await screen.findByRole('button', { name: /旧版任务/ }));
    expect(await screen.findByText('旧版初稿（只读）')).toBeVisible();
    expect(screen.getByText('旧版原题')).toBeVisible();
    expect(screen.getByText('HermiT · 未验证')).toBeVisible();
    expect(screen.getByText('旧版只读')).toBeVisible();
    expect(screen.queryByRole('link', { name: /draft\.owl/ })).toBeNull();
    expect(screen.queryByRole('button', { name: '复制摘要' })).toBeNull();
    expect(screen.getByRole('button', { name: '重新生成' })).toBeDisabled();

    await user.click(screen.getByRole('button', { name: '新建 AI 初稿' }));
    expect(await screen.findByText('新建初稿')).toBeVisible();
    expect(screen.getByLabelText('业务问题')).toHaveValue('');
  });

  it('编辑原问题时预填问题、Base URI 与提示，并重新预检', async () => {
    const user = userEvent.setup();
    api.fetchHistory.mockResolvedValue(makeHistoryWith(RUN_ENTRY));
    api.fetchEditableInput.mockResolvedValue({
      run_id: 'run-1',
      parent_run_id: null,
      questions: [
        { id: 'CQ1', original_id: 'CQ0', line: 1, text: '订单可以产生哪些排产任务？', fingerprint: 'q1' },
      ],
      decisions: [
        {
          rule_id: 'r1',
          question_id: 'CQ1',
          question_fingerprint: 'q1',
          choice: 'confirm',
          supplement: '支持换机',
        },
        {
          rule_id: 'r2',
          question_id: 'CQ1',
          question_fingerprint: 'old',
          choice: 'confirm',
          supplement: '旧题说明',
        },
      ],
      warnings: ['原任务警告'],
      aux: { doc: { label: '领域文档', chars: 10, files: ['a.md'] } },
      attachments: [{ category: 'doc', filename: 'a.md', size: 10, reusable: false }],
      need_reupload: [{ category: 'doc', filename: 'a.md' }],
      base_uri: 'https://example.com/onto/demo#',
      provider: 'online',
      mode: 'custom',
      options: { atomic: true, identification: true, refinement: true, axioms: true, tests: false },
      input_fingerprint: 'fp-1',
    });
    render(<AiDraft ontologyId="demo" />);
    await user.click(screen.getByText(/历史初稿 ·/));
    await user.click(await screen.findByRole('button', { name: /订单可以产生哪些排产任务/ }));
    await waitFor(() => expect(screen.getByText(/^业务复核/)).toBeEnabled());
    await user.click(screen.getByText(/^业务复核/));
    expect(await screen.findByText('编辑原问题')).toBeVisible();
    await user.click(screen.getByRole('button', { name: '编辑原问题' }));
    expect(await screen.findByText(/已载入原问题和设置/)).toBeVisible();
    expect(screen.getByLabelText('业务问题')).toHaveValue(
      '[CQ:CQ0] 订单可以产生哪些排产任务？（已确认补充：支持换机）',
    );
    expect(screen.getByText(/参考资料需重新上传/)).toBeVisible();
    expect(screen.getByText(/原任务缺失附件：a\.md/)).toBeVisible();
    expect(screen.getByText(/原任务警告：原任务警告/)).toBeVisible();
    await user.click(screen.getByText('高级设置'));
    expect(screen.getByLabelText('生成模式')).toHaveValue('custom');
    expect(screen.getByLabelText('测试生成')).not.toBeChecked();
    await waitFor(
      () =>
        expect(api.runPrecheck).toHaveBeenCalledWith(
          'demo',
          expect.objectContaining({
            cqsText: '[CQ:CQ0] 订单可以产生哪些排产任务？（已确认补充：支持换机）',
            baseUri: 'https://example.com/onto/demo#',
          }),
        ),
      { timeout: 2500 },
    );
  });

  it('历史加载失败与快照读取失败给出错误与重试入口', async () => {
    const user = userEvent.setup();
    api.fetchHistory
      .mockRejectedValueOnce(new Error('历史接口异常'))
      .mockResolvedValueOnce(makeHistoryWith(RUN_ENTRY));
    api.fetchRun.mockRejectedValueOnce(new Error('任务不存在')).mockResolvedValueOnce(makeSucceeded());
    render(<AiDraft ontologyId="demo" />);
    expect(await screen.findByText('历史初稿加载失败，列表可能不是最新。')).toBeVisible();
    expect(screen.getByText('历史接口异常')).toBeVisible();
    await user.click(screen.getByRole('button', { name: '重试' }));
    await user.click(screen.getByText(/历史初稿 ·/));
    const historyButton = await screen.findByRole('button', { name: /订单可以产生哪些排产任务/ });
    expect(screen.queryByText('历史接口异常')).toBeNull();

    await user.click(historyButton);
    expect(await screen.findByText('读取任务失败')).toBeVisible();
    expect(screen.getByText('任务不存在')).toBeVisible();
    const retryButtons = screen.getAllByRole('button', { name: '重试' });
    await user.click(retryButtons[retryButtons.length - 1]);
    await waitFor(() => expect(screen.getByText(/^业务复核/)).toBeEnabled());
    await user.click(screen.getByText(/^业务复核/));
    expect(await screen.findByText('编辑原问题')).toBeVisible();
  });

  it('健康检测异常时允许在新建表单重新检测并刷新历史', async () => {
    const user = userEvent.setup();
    api.fetchHealth.mockReset();
    api.fetchHealth
      .mockResolvedValueOnce({
        ...HEALTH,
        engine: { configured: false, ok: false, detail: '未配置 AI_DRAFT_URL' },
      })
      .mockResolvedValueOnce(HEALTH);
    render(<AiDraft ontologyId="demo" />);
    expect(await screen.findByText('AI 初稿引擎不可用，暂不能生成初稿。')).toBeVisible();
    await user.click(screen.getByRole('button', { name: '重新检测' }));
    await waitFor(() => expect(api.fetchHealth).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(screen.queryByText('AI 初稿引擎不可用，暂不能生成初稿。')).toBeNull());
    await user.click(screen.getByText('服务状态'));
    expect(screen.getByText('● 引擎就绪')).toBeVisible();
    expect(api.fetchHistory.mock.calls.length).toBeGreaterThanOrEqual(2);
  });
});
