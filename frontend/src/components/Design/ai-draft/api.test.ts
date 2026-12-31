import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '@/api/http-error';

const request = vi.hoisted(() => vi.fn());
vi.mock('@/api/http', () => ({ request }));

import {
  apiBase, buildRunFormData, cancelRun, createRun, deleteRun, emptyAux, eventsUrl, fetchEditableInput,
  fetchFileText, fetchHealth, fetchHistory, fetchRun, fileUrl, makeIdempotencyKey, previousInput, renameRun, rerunRun, runPrecheck,
  zipUrl, type ComposeInput,
} from './api';

function baseInput(partial: Partial<ComposeInput> = {}): ComposeInput {
  return {
    cqsMode: 'paste',
    cqsFile: null,
    cqsText: '订单可以产生哪些排产任务？',
    aux: emptyAux(),
    baseUri: ' https://example.com/onto# ',
    provider: 'online',
    ...partial,
  };
}

describe('api 表单组装', () => {
  it('粘贴模式组装字段并省略空的可选字段', () => {
    const form = buildRunFormData(baseInput());
    expect(form.get('cqs')).toBeNull();
    expect(form.get('cqs_text')).toBe('订单可以产生哪些排产任务？');
    expect(form.get('provider')).toBe('online');
    expect(form.get('base_uri')).toBe('https://example.com/onto#');
    expect(form.get('mode')).toBe('standard');
    expect(form.get('claro_lang')).toBeNull();
    expect(form.get('options')).toBeNull();
    expect(form.get('parent_run_id')).toBeNull();
    expect(form.get('decisions')).toBeNull();
    expect(form.get('exclusions')).toBeNull();
    expect(form.get('input_fingerprint')).toBeNull();
    expect(form.get('idempotency_key')).toBeNull();
  });

  it('上传模式、业务参考资料与修改稿参数全部进入表单', () => {
    const cqs = new File(['问题一'], 'cqs.txt', { type: 'text/plain' });
    const glossary = new File(['订单,Order'], 'glossary.csv', { type: 'text/csv' });
    const doc = new File(['领域文档'], 'doc.md', { type: 'text/markdown' });
    const input = baseInput({
      cqsMode: 'upload', cqsFile: cqs, cqsText: '不应提交', provider: '',
      aux: { ...emptyAux(), glossary: [glossary, glossary], doc: [doc] },
      mode: 'custom', options: { tests: false }, claroLang: 'en',
      parentRunId: 'run-parent', decisions: [{ rule_id: 'r1', question_id: 'CQ1', question_fingerprint: 'fp', choice: 'required' }],
      inputFingerprint: 'fp-input', idempotencyKey: 'key-1',
    });
    const form = buildRunFormData(input);
    expect(form.get('cqs_text')).toBeNull();
    expect((form.get('cqs') as File).name).toBe('cqs.txt');
    expect(form.getAll('aux_glossary')).toHaveLength(2);
    expect((form.get('aux_doc') as File).name).toBe('doc.md');
    expect(form.get('provider')).toBe('online');
    expect(form.get('mode')).toBe('custom');
    expect(form.get('options')).toBe(JSON.stringify({ tests: false }));
    expect(form.get('claro_lang')).toBe('en');
    expect(form.get('parent_run_id')).toBe('run-parent');
    expect(JSON.parse(String(form.get('decisions')))).toEqual([
      { rule_id: 'r1', question_id: 'CQ1', question_fingerprint: 'fp', choice: 'required' },
    ]);
    expect(form.get('input_fingerprint')).toBe('fp-input');
    expect(form.get('idempotency_key')).toBe('key-1');
  });

  it('排除列表非空时序列化进表单，空列表不追加字段', () => {
    const exclusions = [{ signature: 'sig-1', reason: 'wrong_source', note: '来源过期' }];
    const form = buildRunFormData(baseInput({ parentRunId: 'run-parent', exclusions }));
    expect(JSON.parse(String(form.get('exclusions')))).toEqual(exclusions);
    expect(buildRunFormData(baseInput({ exclusions: [] })).get('exclusions')).toBeNull();
  });

  it('空业务参考资料返回四类空数组且幂等键非空', () => {
    expect(emptyAux()).toEqual({ glossary: [], reference: [], doc: [], constraints: [] });
    expect(typeof makeIdempotencyKey()).toBe('string');
    expect(makeIdempotencyKey().length).toBeGreaterThan(8);
    expect(apiBase('a b', '/runs')).toBe('/api/ontologies/a%20b/ai-draft/runs');
    expect(apiBase('demo')).toBe('/api/ontologies/demo/ai-draft');
  });
});

describe('api 请求封装', () => {
  beforeEach(() => {
    request.mockReset();
    request.mockResolvedValue({ ok: true });
  });

  it('健康、历史、快照与编辑输入', async () => {
    await fetchHealth('demo');
    expect(request).toHaveBeenLastCalledWith('/api/ontologies/demo/ai-draft/health');
    await fetchHistory('demo');
    expect(request).toHaveBeenLastCalledWith('/api/ontologies/demo/ai-draft/runs');
    const signal=new AbortController().signal;
    await fetchRun('demo','run/1',signal);
    expect(request).toHaveBeenLastCalledWith('/api/ontologies/demo/ai-draft/runs/run%2F1',{signal});
    await fetchEditableInput('demo', 'r1');
    expect(request).toHaveBeenLastCalledWith('/api/ontologies/demo/ai-draft/runs/r1/editable-input');
  });

  it('预检不带决定、指纹与幂等键，提交携带；重跑、取消、删除方法正确', async () => {
    const input = baseInput({ inputFingerprint: 'fp', idempotencyKey: 'key', decisions: [] });
    await runPrecheck('demo', input);
    const precheckCall = request.mock.calls[0];
    expect(precheckCall[0]).toBe('/api/ontologies/demo/ai-draft/precheck');
    expect(precheckCall[1]).toMatchObject({ method: 'POST', body: expect.any(FormData) });
    const precheckBody = precheckCall[1].body as FormData;
    expect(precheckBody.get('input_fingerprint')).toBeNull();
    expect(precheckBody.get('idempotency_key')).toBeNull();

    await createRun('demo', input);
    const createCall = request.mock.calls[1];
    expect(createCall[0]).toBe('/api/ontologies/demo/ai-draft/runs');
    expect(createCall[1].method).toBe('POST');
    expect((createCall[1].body as FormData).get('input_fingerprint')).toBe('fp');
    expect((createCall[1].body as FormData).get('idempotency_key')).toBe('key');

    await rerunRun('demo', 'r1');
    expect(request).toHaveBeenLastCalledWith('/api/ontologies/demo/ai-draft/runs/r1/rerun', { method: 'POST', body: '{}' });
    await rerunRun('demo', 'r1', 'key-rerun');
    expect(request).toHaveBeenLastCalledWith('/api/ontologies/demo/ai-draft/runs/r1/rerun', {
      method: 'POST', body: JSON.stringify({ idempotency_key: 'key-rerun' }),
    });
    await cancelRun('demo', 'r1');
    expect(request).toHaveBeenLastCalledWith('/api/ontologies/demo/ai-draft/runs/r1/cancel', { method: 'POST' });
    await deleteRun('demo', 'r1');
    expect(request).toHaveBeenLastCalledWith('/api/ontologies/demo/ai-draft/runs/r1', { method: 'DELETE' });
  });

  it('生成文件、ZIP 与事件流地址', () => {
    expect(fileUrl('demo', 'r1', 'draft.owl')).toBe('/api/ontologies/demo/ai-draft/runs/r1/files/draft.owl');
    expect(fileUrl('demo', 'r 1', 'a b.md')).toBe('/api/ontologies/demo/ai-draft/runs/r%201/files/a%20b.md');
    expect(zipUrl('demo', 'r1')).toBe('/api/ontologies/demo/ai-draft/runs/r1/download');
    expect(eventsUrl('demo', 'r1')).toBe('/api/ontologies/demo/ai-draft/runs/r1/events');
  });

  it('读取文件文本成功与失败', async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal('fetch', fetchMock);
    fetchMock.mockResolvedValueOnce({ ok: true, text: async () => '# 报告' });
    await expect(fetchFileText('demo', 'r1', 'report.md')).resolves.toBe('# 报告');
    expect(fetchMock).toHaveBeenCalledWith('/api/ontologies/demo/ai-draft/runs/r1/files/report.md', { cache: 'no-store' });

    fetchMock.mockResolvedValueOnce({ ok: false, status: 404, json: async () => ({ message: '文件不存在' }) });
    await expect(fetchFileText('demo', 'r1', 'report.md')).rejects.toMatchObject({ status: 404, message: '文件不存在' });
    fetchMock.mockResolvedValueOnce({ ok: false, status: 500, json: async () => { throw new Error('bad'); } });
    try {
      await fetchFileText('demo', 'r1', 'report.md');
      expect.unreachable();
    } catch (error) {
      expect(error).toBeInstanceOf(ApiError);
      expect((error as ApiError).status).toBe(500);
    }
  });
});

it('检查只上传新增文件，提交只引用快照，过期后校验指纹再重试', async () => {
  request.mockReset();
  const file = new File(['a'], 'a.txt');
  const input = baseInput({ aux: { doc: [file] }, inputId: 'one', inputFingerprint: 'fp' });
  const previous = previousInput('demo', 'one', input);
  await runPrecheck('demo', { ...input, previous, aux: { doc: [file, new File(['b'], 'b.txt')] } });
  const body = request.mock.calls[0][1].body as FormData;
  expect(body.get('previous_input_id')).toBe('one');
  expect(body.get('reuse_text')).toBe('1');
  expect(body.has('cqs_text')).toBe(false);
  expect(body.getAll('aux_doc')[0]).toBe('0');
  expect((body.getAll('aux_doc')[1] as File).name).toBe('b.txt');
  expect(body.has('provider')).toBe(false);
  request.mockRejectedValueOnce(new ApiError('输入快照已失效', 422))
    .mockResolvedValueOnce({ input_id: 'two', input_fingerprint: 'fp' })
    .mockResolvedValueOnce({ run_id: 'run' });
  await createRun('demo', input);
  const sent = request.mock.calls[1][1].body as FormData;
  expect(sent.has('aux_doc')).toBe(false);
  expect(sent.has('cqs_text')).toBe(false);
  expect(request.mock.calls[3][1].body.get('input_id')).toBe('two');
});

it('草稿名随表单下发，重命名走 PUT 端点', async () => {
  const form = buildRunFormData(baseInput({ name: ' 订单排程稿 ' }));
  expect(form.get('name')).toBe('订单排程稿');
  expect(buildRunFormData(baseInput({ name: '  ' })).has('name')).toBe(false);
  request.mockReset();
  request.mockResolvedValueOnce({ run_id: 'r1', name: '新名', display_name: '新名' });
  await renameRun('demo', 'r1', '新名');
  expect(request).toHaveBeenCalledWith('/api/ontologies/demo/ai-draft/runs/r1', {
    method: 'PUT', body: JSON.stringify({ name: '新名' }),
  });
});
