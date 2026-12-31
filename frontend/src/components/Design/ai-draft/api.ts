/** AI 初稿接口封装（统一走 @/api/http 的 request 解析错误；文件文本与 SSE 使用原始 fetch）。 */
import { request } from '@/api/http';
import { ApiError, extractErrorMessage } from '@/api/http-error';
import { AUX_CATEGORIES, DEFAULT_MODE } from './constants';
import type {
  Decision,
  EditableInput,
  HealthResponse,
  HistoryResponse,
  PrecheckResponse,
  RunCreated,
  Snapshot,
} from './types';

export interface ExclusionInput {
  signature: string;
  reason: string;
  note?: string;
}

export interface ComposeInput {
  name?: string;
  cqsMode: 'upload' | 'paste';
  cqsFile: File | null;
  cqsText: string;
  aux: Record<string, File[]>;
  baseUri: string;
  provider: string;
  mode?: string;
  options?: Record<string, boolean>;
  claroLang?: string;
  parentRunId?: string | null;
  decisions?: Decision[];
  exclusions?: ExclusionInput[];
  inputFingerprint?: string;
  inputId?: string;
  atomSourceId?: string;
  idempotencyKey?: string;
}

export function emptyAux(): Record<string, File[]> {
  return { glossary: [], reference: [], doc: [], constraints: [] };
}

export function apiBase(ontologyId: string, suffix = ''): string {
  return `/api/ontologies/${encodeURIComponent(ontologyId)}/ai-draft${suffix}`;
}

export function makeIdempotencyKey(): string {
  const cryptoObj = globalThis.crypto as Crypto | undefined;
  if (cryptoObj && typeof cryptoObj.randomUUID === 'function') return cryptoObj.randomUUID();
  return `ai-draft-${Date.now()}-${Math.random().toString(16).slice(2, 10)}`;
}

export function buildRunFormData(input: ComposeInput): FormData {
  const form = new FormData();
  if (input.inputId) form.append('input_id', input.inputId);
  else appendMaterials(form, input);
  if (input.name?.trim()) form.append('name', input.name.trim());
  form.append('provider', input.provider || 'online');
  form.append('base_uri', input.baseUri.trim());
  form.append('mode', input.mode || DEFAULT_MODE);
  if (input.options) form.append('options', JSON.stringify(input.options));
  if (input.claroLang) form.append('claro_lang', input.claroLang);
  if (input.atomSourceId) form.append('atom_source_id', input.atomSourceId);
  if (input.parentRunId) form.append('parent_run_id', input.parentRunId);
  if (input.decisions && input.decisions.length) form.append('decisions', JSON.stringify(input.decisions));
  if (input.exclusions && input.exclusions.length) {
    form.append('exclusions', JSON.stringify(input.exclusions));
  }
  if (input.inputFingerprint) form.append('input_fingerprint', input.inputFingerprint);
  if (input.idempotencyKey) form.append('idempotency_key', input.idempotencyKey);
  return form;
}

export async function fetchHealth(ontologyId: string): Promise<HealthResponse> {
  return request<HealthResponse>(apiBase(ontologyId, '/health'));
}

export async function fetchHistory(ontologyId: string): Promise<HistoryResponse> {
  return request<HistoryResponse>(apiBase(ontologyId, '/runs'));
}

export async function fetchRun(ontologyId: string, runId: string, signal?: AbortSignal): Promise<Snapshot> {
  return request<Snapshot>(apiBase(ontologyId, `/runs/${encodeURIComponent(runId)}`), { signal });
}

export async function fetchEditableInput(ontologyId: string, runId: string): Promise<EditableInput> {
  return request<EditableInput>(apiBase(ontologyId, `/runs/${encodeURIComponent(runId)}/editable-input`));
}

type Materials = Pick<ComposeInput, 'cqsMode' | 'cqsFile' | 'cqsText' | 'aux' | 'baseUri'>;
export type PreviousInput = { ontologyId: string; id: string; files: File[]; text?: string };
const headers = { 'X-Draft-Session': makeIdempotencyKey() };

function appendMaterials(form: FormData, input: Materials, previous?: PreviousInput) {
  function append(field: string, file: File) {
    const index = previous?.files.indexOf(file) ?? -1;
    if (previous && index >= 0) {
      form.set('previous_input_id', previous.id);
      form.append(field, String(index));
    } else form.append(field, file, file.name);
  }
  if (input.cqsMode === 'upload' && input.cqsFile) append('cqs', input.cqsFile);
  else if (previous && previous.text === input.cqsText) {
    form.set('previous_input_id', previous.id);
    form.set('reuse_text', '1');
  } else form.append('cqs_text', input.cqsText);
  for (const category of AUX_CATEGORIES) {
    for (const file of input.aux[category.key] || []) append(category.field, file);
  }
}

function expired(error: unknown) {
  return error instanceof ApiError && error.status === 422 && error.message.includes('输入快照已失效');
}

export async function runPrecheck(
  ontologyId: string,
  input: Materials & { previous?: PreviousInput; signal?: AbortSignal },
): Promise<PrecheckResponse> {
  const form = new FormData();
  form.set('snapshot', '1');
  form.set('base_uri', input.baseUri.trim());
  const previous = input.previous?.ontologyId === ontologyId ? input.previous : undefined;
  appendMaterials(form, input, previous);
  try {
    return await request<PrecheckResponse>(apiBase(ontologyId, '/precheck'), {
      method: 'POST', body: form, headers, signal: input.signal,
    });
  } catch (error) {
    if (previous && expired(error) && !input.signal?.aborted) {
      return runPrecheck(ontologyId, { ...input, previous: undefined });
    }
    throw error;
  }
}

export function previousInput(ontologyId: string, id: string, input: Materials): PreviousInput {
  const files = input.cqsMode === 'upload' && input.cqsFile ? [input.cqsFile] : [];
  return {
    ontologyId, id, text: input.cqsMode === 'paste' ? input.cqsText : undefined,
    files: files.concat(AUX_CATEGORIES.flatMap(c => input.aux[c.key] || [])),
  };
}

export async function createRun(ontologyId: string, input: ComposeInput): Promise<RunCreated> {
  const post = (data: ComposeInput) => request<RunCreated>(apiBase(ontologyId, '/runs'), {
    method: 'POST', body: buildRunFormData(data), headers,
  });
  try {
    return await post(input);
  } catch (error) {
    if (!input.inputId || !expired(error)) throw error;
    const refreshed = await runPrecheck(ontologyId, input);
    if (!refreshed.input_id || refreshed.input_fingerprint !== input.inputFingerprint) {
      throw new Error('输入已变化，请重新检查后提交');
    }
    return post({ ...input, inputId: refreshed.input_id });
  }
}

export async function rerunRun(
  ontologyId: string,
  runId: string,
  idempotencyKey?: string,
): Promise<RunCreated> {
  const body = idempotencyKey ? { idempotency_key: idempotencyKey } : {};
  return request<RunCreated>(apiBase(ontologyId, `/runs/${encodeURIComponent(runId)}/rerun`), {
    method: 'POST',
    body: JSON.stringify(body),
  });
}

export async function renameRun(
  ontologyId: string,
  runId: string,
  name: string,
): Promise<{ run_id: string; name: string; display_name: string }> {
  return request<{ run_id: string; name: string; display_name: string }>(
    apiBase(ontologyId, `/runs/${encodeURIComponent(runId)}`),
    { method: 'PUT', body: JSON.stringify({ name }) },
  );
}

export async function cancelRun(ontologyId: string, runId: string): Promise<Snapshot> {
  return request<Snapshot>(apiBase(ontologyId, `/runs/${encodeURIComponent(runId)}/cancel`), {
    method: 'POST',
  });
}

export async function deleteRun(
  ontologyId: string,
  runId: string,
): Promise<{ run_id: string; deleted: boolean }> {
  return request<{ run_id: string; deleted: boolean }>(
    apiBase(ontologyId, `/runs/${encodeURIComponent(runId)}`),
    { method: 'DELETE' },
  );
}

export function fileUrl(ontologyId: string, runId: string, name: string): string {
  return apiBase(ontologyId, `/runs/${encodeURIComponent(runId)}/files/${encodeURIComponent(name)}`);
}

export function zipUrl(ontologyId: string, runId: string): string {
  return apiBase(ontologyId, `/runs/${encodeURIComponent(runId)}/download`);
}

export function eventsUrl(ontologyId: string, runId: string): string {
  return apiBase(ontologyId, `/runs/${encodeURIComponent(runId)}/events`);
}

export async function fetchFileText(ontologyId: string, runId: string, name: string): Promise<string> {
  const res = await fetch(fileUrl(ontologyId, runId, name), { cache: 'no-store' });
  if (!res.ok) {
    const body = await res.json().catch(() => null);
    throw new ApiError(extractErrorMessage(body, res.status), res.status, body);
  }
  return res.text();
}

export function fetchArchivedEvents(ontologyId: string, runId: string, signal: AbortSignal) {
  return request<import('./types').RunEvent[]>(
    apiBase(ontologyId, '/runs/' + encodeURIComponent(runId) + '/log'),
    { signal },
  );
}
