'use client';

/** 新建初稿表单：本地预检（不调用模型）、参考资料、模型披露与提交。 */
import { useEffect, useMemo, useRef, useState } from 'react';
import { Input, message, Modal } from 'antd';
import { errorMessage } from '@/lib/values';
import {
  AUX_CATEGORIES,
  CLARO_LANG_CHOICES,
  CQ_TEMPLATE,
  DEFAULT_CLARO_LANG,
  DRAFT_NAME_MAX,
  DEFAULT_MODE,
  QUESTION_FORMATS,
  SAMPLE_CQS,
  type AuxCategory,
} from './constants';
import {
  BASE_URI_RE,
  initialModeOptions,
  providerOptions,
  submitOptions,
  useLimits,
} from './compose';
import ModeSelector from './ModeSelector';
import { formatBytes } from './format';
import { emptyAux, makeIdempotencyKey, previousInput, runPrecheck, type PreviousInput, type ComposeInput } from './api';
import { AlertBox, Btn, PanelCard, ToneTag } from './ui';
import type { HealthResponse, HistoryResponse, PrecheckResponse } from './types';

export interface ComposeSeed {
  atomSourceId?: string;
  cqsText?: string;
  baseUri?: string;
  provider?: string;
  mode?: string;
  options?: Record<string, boolean>;
  claroLang?: string;
  notice?: string;
}

interface ComposeFormProps {
  ontologyId: string;
  health: HealthResponse | null;
  history: HistoryResponse | null;
  busy: boolean;
  seed?: ComposeSeed | null;
  onDirtyChange?: (dirty: boolean) => void;
  onSubmit: (input: ComposeInput) => Promise<void>;
  onRecheck: () => void;
}

export default function ComposeForm({
  ontologyId,
  health,
  history,
  busy,
  seed,
  onDirtyChange,
  onSubmit,
  onRecheck,
}: ComposeFormProps) {
  const limits = useLimits(history);
  const providers = useMemo(() => providerOptions(health, history), [health, history]);
  const [draftName, setDraftName] = useState('');
  const [cqsMode, setCqsMode] = useState<'paste' | 'upload'>('paste');
  const [cqsText, setCqsText] = useState(seed?.cqsText || '');
  const [cqsFile, setCqsFile] = useState<File | null>(null);
  const [aux, setAux] = useState<Record<string, File[]>>(() => emptyAux());
  const [baseUri, setBaseUri] = useState(seed?.baseUri || '');
  const [baseTouched, setBaseTouched] = useState(Boolean(seed?.baseUri));
  const [dialog, setDialog] = useState<'advanced' | 'materials' | null>(null);
  const [provider, setProvider] = useState(seed?.provider || '');
  const [mode, setMode] = useState(seed?.mode || DEFAULT_MODE);
  const [options, setOptions] = useState<Record<string, boolean>>(() =>
    initialModeOptions(seed?.mode, seed?.options),
  );
  const [claroLang, setClaroLang] = useState(seed?.claroLang || DEFAULT_CLARO_LANG);
  const [precheck, setPrecheck] = useState<{
    loading: boolean;
    data: PrecheckResponse | null;
    error: string;
  }>({
    loading: false,
    data: null,
    error: '',
  });
  const [submitting, setSubmitting] = useState(false);
  const previous = useRef<PreviousInput | undefined>(undefined);
  const seqRef = useRef(0);
  const attemptKeyRef = useRef('');

  useEffect(() => {
    if (!baseTouched && history?.default_base_uri) setBaseUri(history.default_base_uri);
  }, [history?.default_base_uri, baseTouched]);

  useEffect(() => {
    if (provider) return;
    const first = providers.find((item) => item.available);
    if (first) setProvider(first.key);
  }, [provider, providers]);

  const pasteLines = useMemo(
    () =>
      cqsText
        .split('\n')
        .map((line) => line.trim())
        .filter((line) => line && !line.startsWith('#')),
    [cqsText],
  );
  const hasInput = cqsMode === 'upload' ? Boolean(cqsFile) : pasteLines.length > 0;
  const auxFiles = useMemo(() => AUX_CATEGORIES.flatMap((cat) => aux[cat.key] || []), [aux]);
  const hasUnsavedInput = !!(cqsText.trim() || cqsFile || auxFiles.length || (baseTouched && baseUri.trim()));
  useEffect(() => {
    onDirtyChange?.(hasUnsavedInput);
  }, [hasUnsavedInput, onDirtyChange]);

  useEffect(() => {
    attemptKeyRef.current = '';
  }, [provider, mode, options, claroLang]);

  useEffect(() => {
    const seq = ++seqRef.current;
    attemptKeyRef.current = '';
    if (!hasInput) {
      setPrecheck({ loading: false, data: null, error: '' });
      return;
    }
    setPrecheck({ loading: true, data: null, error: '' });
    const controller = new AbortController();
    const timer = setTimeout(async () => {
      try {
        const input = {
          cqsMode,
          cqsFile: cqsMode === 'upload' ? cqsFile : null,
          cqsText: cqsMode === 'paste' ? cqsText : '',
          aux,
          baseUri: baseUri.trim(),
          previous: previous.current,
          signal: controller.signal,
        };
        const data = await runPrecheck(ontologyId, input);
        if (controller.signal.aborted || seq !== seqRef.current) return;
        previous.current = data.input_id ? previousInput(ontologyId, data.input_id, input) : undefined;
        setPrecheck({ loading: false, data, error: '' });
      } catch (error) {
        if (controller.signal.aborted || seq !== seqRef.current) return;
        setPrecheck({ loading: false, data: null, error: errorMessage(error) });
      }
    }, 300);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [ontologyId, hasInput, cqsMode, cqsFile, cqsText, aux, baseUri]);

  const baseError =
    baseUri.trim() && !BASE_URI_RE.test(baseUri.trim())
      ? 'Base URI 必须是受控的绝对 IRI（http:// 或 https:// 开头，不含空白，300 字符以内）'
      : baseUri.trim().length > 300
        ? 'Base URI 过长（最多 300 字符）'
        : '';
  const engineBlocked = health ? !health.engine.ok : false;
  const availableProviders = providers.filter((item) => item.available);
  const selectedProvider = providers.find((item) => item.key === provider);
  const precheckReady = Boolean(hasInput && !precheck.loading && precheck.data && !precheck.error);
  const tooManyQuestions = (precheck.data?.questions.length || 0) > limits.max_questions;
  const canSubmit =
    !submitting &&
    !busy &&
    !engineBlocked &&
    !baseError &&
    !tooManyQuestions &&
    Boolean(selectedProvider?.available) &&
    precheckReady;
  const providerUnavailableDetail = providers
    .filter((item) => !item.available && item.detail)
    .map((item) => `${item.label}：${item.detail}`)
    .join('；');
  const missingTools = (health?.tools || []).filter((tool) => !tool.available);

  const validateAdd = (files: File[], category?: AuxCategory): File[] => {
    const allCount = auxFiles.length + (category ? (cqsFile ? 1 : 0) : 0) + files.length;
    if (allCount > limits.max_upload_files) {
      message.error(`上传文件数量不能超过 ${limits.max_upload_files} 个（含问题文件）`);
      return [];
    }
    for (const file of files) {
      const ext = `.${file.name.split('.').pop()?.toLowerCase() || ''}`;
      if (category) {
        if (!category.formats.includes(ext)) {
          message.error(
            `${category.label}「${file.name}」格式不支持：${ext}（支持 ${category.formats.join('、')}）`,
          );
          return [];
        }
      } else if (!QUESTION_FORMATS.includes(ext)) {
        message.error(`问题文件格式不支持：${ext}（支持 txt、md、csv、json）`);
        return [];
      }
      if (file.size > limits.max_file_bytes) {
        message.error(`文件「${file.name}」超过 5 MiB 单文件上限`);
        return [];
      }
    }
    const existingBytes =
      auxFiles.reduce((sum, file) => sum + file.size, 0) + (category && cqsFile ? cqsFile.size : 0);
    const totalBytes = existingBytes + files.reduce((sum, file) => sum + file.size, 0);
    if (totalBytes > limits.max_total_bytes) {
      message.error('上传文件总大小超过 40 MiB 上限');
      return [];
    }
    return files;
  };

  const pickCqsFile = (file: File | null) => {
    if (!file) {
      setCqsFile(null);
      return;
    }
    if (!validateAdd([file]).length) return;
    setCqsFile(file);
  };

  const addAux = (category: AuxCategory, list: FileList | null) => {
    const files = validateAdd(Array.from(list || []), category);
    if (files.length)
      setAux((prev) => ({ ...prev, [category.key]: [...(prev[category.key] || []), ...files] }));
  };

  const removeAux = (category: AuxCategory, index: number) => {
    setAux((prev) => ({ ...prev, [category.key]: (prev[category.key] || []).filter((_, i) => i !== index) }));
  };

  const downloadTemplate = () => {
    try {
      const blob = new Blob([JSON.stringify(CQ_TEMPLATE, null, 2)], {
        type: 'application/json;charset=utf-8',
      });
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = 'cqs_template.json';
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
      message.success('已下载模板 cqs_template.json');
    } catch (error) {
      message.error(`无法下载模板：${errorMessage(error)}`);
    }
  };

  async function handleSubmit() {
    if (!canSubmit || submitting) return;
    setSubmitting(true);
    try {
      const trimmedName = draftName.trim();
      if (trimmedName.length > DRAFT_NAME_MAX) {
        message.warning(`草稿名不能超过 ${DRAFT_NAME_MAX} 个字符`);
        return;
      }
      if (!attemptKeyRef.current) attemptKeyRef.current = makeIdempotencyKey();
      await onSubmit({
        name: trimmedName || undefined,
        cqsMode,
        cqsFile: cqsMode === 'upload' ? cqsFile : null,
        cqsText: cqsMode === 'paste' ? cqsText : '',
        aux,
        baseUri: baseUri.trim(),
        provider,
        mode,
        options: submitOptions(mode, options),
        claroLang,
        atomSourceId: seed?.atomSourceId,
        inputId: precheck.data?.input_id,
        inputFingerprint: precheck.data?.input_fingerprint,
        idempotencyKey: attemptKeyRef.current,
      });
      attemptKeyRef.current = '';
    } catch (error) {
      // 提交失败时保留同一幂等键，用户重试不会重复创建任务
      message.error(errorMessage(error));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="min-w-0">
      {seed?.notice && (
        <AlertBox tone="blue" icon="i" title="编辑原输入">
          {seed.notice}
        </AlertBox>
      )}
      {health && !health.engine.ok && (
        <AlertBox
          tone="red"
          icon="✕"
          title="AI 初稿引擎不可用，暂不能生成初稿。"
          actions={
            <Btn size="sm" variant="ghost" onClick={onRecheck}>
              重新检测
            </Btn>
          }
        >
          {health.engine.detail || '请检查 optonto-ai-draft 服务与 AI_DRAFT_URL 配置'}
          ；其余本地校验工具不受影响。
        </AlertBox>
      )}
      {health && !availableProviders.length && (
        <AlertBox
          tone="red"
          icon="✕"
          title="模型未配置，暂不能生成初稿。"
          actions={
            <Btn size="sm" variant="ghost" onClick={onRecheck}>
              重新检测
            </Btn>
          }
        >
          <details>
            <summary className="cursor-pointer">配置说明</summary>
            请配置在线 API 或 Ollama 服务。{providerUnavailableDetail}
          </details>
        </AlertBox>
      )}
      {health && availableProviders.length > 0 && missingTools.length > 0 && (
        <AlertBox
          tone="yellow"
          icon="!"
          title="部分本地检查工具未就绪。"
          actions={
            <Btn size="sm" variant="ghost" onClick={onRecheck}>
              重新检测
            </Btn>
          }
        >
          {missingTools.map((tool) => `${tool.label}（${tool.detail || '不可用'}）`).join('、')}
          。可继续生成，未执行项不计为通过。
        </AlertBox>
      )}

      <PanelCard title="新建初稿" sub="仅生成本体结构，不含实例，不自动部署">
        <div className="grid gap-3">
          <div>
            <label className="mb-1.5 block text-xs font-medium text-text-secondary" htmlFor="ai-draft-name">
              草稿名（可选）
            </label>
            <Input
              id="ai-draft-name"
              value={draftName}
              maxLength={DRAFT_NAME_MAX}
              onChange={(e) => setDraftName(e.target.value)}
              placeholder={`留空则按首题与时间自动命名（最多 ${DRAFT_NAME_MAX} 字）`}
              className="bg-dark-bg border-dark-border text-text-primary"
            />
          </div>
          <div>
            <label className="mb-1.5 block text-xs font-medium text-text-secondary" htmlFor="ai-draft-cqs">
              你希望本体能回答哪些问题？ <span className="text-red-400">*</span>
            </label>
            <div
              className="mb-2.5 flex items-center gap-1 border-b border-dark-border"
              role="tablist"
              aria-label="问题输入方式"
            >
              <button
                type="button"
                role="tab"
                aria-selected={cqsMode === 'upload'}
                id="ai-draft-tab-upload"
                className={`-mb-px border-b-2 px-3 py-1.5 text-xs ${cqsMode === 'upload' ? 'border-blue-400 font-semibold text-blue-400' : 'border-transparent text-text-secondary hover:text-text-primary'}`}
                onClick={() => setCqsMode('upload')}
              >
                上传文件
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={cqsMode === 'paste'}
                id="ai-draft-tab-paste"
                className={`-mb-px border-b-2 px-3 py-1.5 text-xs ${cqsMode === 'paste' ? 'border-blue-400 font-semibold text-blue-400' : 'border-transparent text-text-secondary hover:text-text-primary'}`}
                onClick={() => setCqsMode('paste')}
              >
                直接输入
              </button>
              <span className="ml-auto flex items-center gap-3 pb-1">
                <Btn variant="link" size="sm" onClick={downloadTemplate}>
                  下载模板
                </Btn>
                <Btn
                  variant="link"
                  size="sm"
                  onClick={() => {
                    setCqsMode('paste');
                    setCqsText(SAMPLE_CQS);
                  }}
                >
                  填入示例
                </Btn>
              </span>
            </div>
            {cqsMode === 'upload' ? (
              <div>
                <input
                  id="ai-draft-cqs-file"
                  aria-label="上传问题文件"
                  type="file"
                  className="sr-only"
                  accept={QUESTION_FORMATS.join(',')}
                  onChange={(event) => {
                    pickCqsFile(event.target.files?.[0] || null);
                    event.target.value = '';
                  }}
                />
                {cqsFile ? (
                  <div className="flex items-center gap-2 rounded-md border border-dark-border bg-[#0e1520] px-2.5 py-1.5 text-xs">
                    <ToneTag tone="green">问题文件</ToneTag>
                    <span className="min-w-0 flex-1 truncate font-medium text-text-primary">
                      {cqsFile.name}
                    </span>
                    <span className="shrink-0 text-[11px] text-text-muted">{formatBytes(cqsFile.size)}</span>
                    <Btn variant="ghost" size="sm" aria-label="移除问题文件" onClick={() => setCqsFile(null)}>
                      ✕
                    </Btn>
                  </div>
                ) : (
                  <label
                    htmlFor="ai-draft-cqs-file"
                    className="block cursor-pointer rounded-lg border border-dashed border-dark-border bg-[#0e1520] p-4 text-center text-xs text-text-muted hover:border-blue-500 hover:text-text-secondary"
                  >
                    <span className="mb-1 block text-xs text-text-secondary">点击上传问题文件</span>
                    JSON、CSV、TXT、MD
                  </label>
                )}
                <details className="mt-1 text-xs text-text-muted">
                  <summary className="cursor-pointer">文件格式说明</summary>
                  JSON 使用 id、value 字段组成的对象数组，CSV 使用 id、value 两列。TXT 和 MD 每行一题，#
                  开头为注释。
                </details>
              </div>
            ) : (
              <div>
                <textarea
                  id="ai-draft-cqs"
                  aria-label="业务问题"
                  rows={6}
                  value={cqsText}
                  onChange={(event) => setCqsText(event.target.value)}
                  placeholder={
                    '每行输入一个业务问题，例如：\n一个订单包含哪些订单明细？\n一个订单明细包含哪些货品？'
                  }
                  className="w-full resize-y rounded-md border border-dark-border bg-[#0e1520] px-3 py-2 font-mono text-xs leading-relaxed text-text-primary outline-none focus:border-blue-500"
                />
                <p className="mt-1.5 text-[11.5px] text-text-muted">
                  {pasteLines.length} / {limits.max_questions} 行
                  {pasteLines.some((line) => line.length >= limits.max_question_chars * 0.9) && (
                    <span> · 每题最多 {limits.max_question_chars} 字符</span>
                  )}
                </p>
              </div>
            )}
          </div>

          <div className="flex flex-wrap gap-2">
            <Btn disabled={busy || submitting} onClick={() => setDialog('advanced')}>
              高级设置
            </Btn>
            <Btn disabled={busy || submitting} onClick={() => setDialog('materials')}>
              参考资料{auxFiles.length > 0 ? ' · ' + auxFiles.length : ''}
            </Btn>
            <Modal
              title={dialog === 'advanced' ? '高级设置' : '参考资料'}
              open={!!dialog}
              width={620}
              onCancel={() => setDialog(null)}
              footer={
                <Btn variant="primary" onClick={() => setDialog(null)}>
                  完成
                </Btn>
              }
            >
              <div className="max-h-[62vh] overflow-y-auto pr-2">
                {dialog === 'advanced' ? (
                  <div className="mt-2.5 space-y-2.5">
                    <label className="block text-[11.5px] text-text-muted" htmlFor="ai-draft-base-uri">
                      Base URI（建议以 # 或 / 结尾）
                    </label>
                    <input
                      id="ai-draft-base-uri"
                      value={baseUri}
                      spellCheck={false}
                      onChange={(event) => {
                        setBaseUri(event.target.value);
                        setBaseTouched(true);
                      }}
                      className="w-full rounded-md border border-dark-border bg-[#0b1017] px-2.5 py-2 font-mono text-xs text-text-primary outline-none focus:border-blue-500"
                    />
                    {baseError && (
                      <p className="text-[11.5px] text-red-400" role="alert">
                        {baseError}
                      </p>
                    )}
                    <ModeSelector
                      mode={mode}
                      options={options}
                      disabled={submitting || busy}
                      onModeChange={setMode}
                      onOptionChange={(key, value) => setOptions((prev) => ({ ...prev, [key]: value }))}
                    />
                    <div>
                      <label
                        className="mb-1 block text-[11.5px] text-text-muted"
                        htmlFor="ai-draft-claro-lang"
                      >
                        问题拆解模板语言
                      </label>
                      <select
                        id="ai-draft-claro-lang"
                        aria-label="问题拆解模板语言"
                        value={claroLang}
                        disabled={submitting || busy}
                        onChange={(event) => setClaroLang(event.target.value)}
                        className="w-full rounded-md border border-dark-border bg-[#0e1520] px-2.5 py-1.5 text-xs text-text-primary outline-none focus:border-blue-500 disabled:opacity-50"
                      >
                        {CLARO_LANG_CHOICES.map((item) => (
                          <option key={item.value} value={item.value}>
                            {item.label}
                          </option>
                        ))}
                      </select>
                      <p className="mt-1 text-[11.5px] leading-relaxed text-text-muted">
                        不改变原问题的语言。
                      </p>
                    </div>
                  </div>
                ) : dialog === 'materials' ? (
                  <div>
                    <p className="mb-2 text-[11.5px] text-text-muted">
                      最多 {limits.max_upload_files} 个文件（含问题文件），单文件 ≤ 5 MiB，合计 ≤ 40 MiB。
                    </p>
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                      {AUX_CATEGORIES.map((category) => (
                        <div
                          key={category.key}
                          className="rounded-lg border border-dashed border-dark-border bg-[#0e1520] p-2 text-[11.5px] text-text-muted hover:border-blue-500"
                        >
                          <label className="block cursor-pointer">
                            <span className="mb-0.5 block text-xs font-semibold text-text-secondary">
                              {category.label}
                            </span>
                            <span className="block font-mono text-[10.5px]">
                              {category.formats.join(' ')}
                            </span>
                            <input
                              type="file"
                              multiple
                              className="sr-only"
                              aria-label={`添加${category.label}`}
                              accept={category.formats.join(',')}
                              onChange={(event) => {
                                addAux(category, event.target.files);
                                event.target.value = '';
                              }}
                            />
                          </label>
                        </div>
                      ))}
                    </div>
                    {auxFiles.length > 0 && (
                      <div className="mt-2 flex flex-wrap gap-1.5">
                        {AUX_CATEGORIES.flatMap((category) =>
                          (aux[category.key] || []).map((file, index) => (
                            <span
                              key={`${category.key}-${index}-${file.name}`}
                              className="inline-flex items-center gap-1.5 rounded-md border border-dark-border bg-[#0e1520] px-2 py-1 text-xs"
                            >
                              <ToneTag tone={category.key === 'reference' ? 'purple' : 'blue'}>
                                {category.label}
                              </ToneTag>
                              <span className="max-w-[160px] truncate text-text-primary">{file.name}</span>
                              <span className="text-[10.5px] text-text-muted">{formatBytes(file.size)}</span>
                              <button
                                type="button"
                                aria-label={`移除 ${category.label} ${file.name}`}
                                className="text-text-muted hover:text-red-400"
                                onClick={() => removeAux(category, index)}
                              >
                                ✕
                              </button>
                            </span>
                          )),
                        )}
                      </div>
                    )}
                    <p className="mt-1.5 text-[11.5px] text-text-muted">
                      最多读取 {limits.max_aux_chars.toLocaleString()} 字符，超出部分会截断。
                    </p>
                  </div>
                ) : null}
              </div>
            </Modal>
          </div>
        </div>

        <div className="mt-4 border-t border-dark-border pt-3.5">
          <div className="flex flex-wrap items-end gap-3">
            <div className="min-w-0 max-w-full">
              <label htmlFor="ai-draft-provider" className="mb-1 block text-[11.5px] text-text-secondary">
                模型服务
              </label>
              <select
                id="ai-draft-provider"
                aria-label="生成模型"
                value={provider}
                onChange={(event) => setProvider(event.target.value)}
                disabled={!availableProviders.length || submitting || busy}
                title={selectedProvider?.model || selectedProvider?.label}
                className="w-[200px] max-w-full truncate rounded-md border border-dark-border bg-[#0e1520] px-2.5 py-1.5 text-xs text-text-primary outline-none focus:border-blue-500 disabled:opacity-50"
              >
                {!providers.length && <option value="">未配置可用模型</option>}
                {providers.map((item) => (
                  <option key={item.key} value={item.key} disabled={!item.available}>
                    {`${item.label} · ${item.model || '未配置模型'}${item.available ? '' : `（不可用：${item.detail || '未配置'}）`}`}
                  </option>
                ))}
              </select>
            </div>
            <div className="ml-auto max-w-[520px] text-right text-[11.5px] leading-relaxed text-text-muted">
              {selectedProvider?.available ? (
                <>
                  生成时会保存问题和参考资料，并发送至所选模型。请勿输入敏感信息。
                </>
              ) : (
                '当前没有可用模型服务，请先完成服务端配置并重新检测。'
              )}
            </div>
            <Btn
              variant="primary"
              size="lg"
              disabled={!canSubmit}
              onClick={handleSubmit}
              aria-label="生成 AI 初稿"
            >
              {submitting || busy ? '提交中…' : '生成 AI 初稿'}
            </Btn>
          </div>
          {baseError && <p className="mt-2 text-[11.5px] text-red-400">{baseError}</p>}
        </div>

        {hasInput && (
          <div className="mt-3 text-xs">
            {precheck.loading && (
              <p className="text-[11.5px] text-text-secondary" role="status">
                正在检查输入…
              </p>
            )}
            {precheck.error && (
              <AlertBox tone="red" icon="✕" title="输入检查未通过">
                {precheck.error}
              </AlertBox>
            )}
            {precheck.data && (
              <div className="space-y-2">
                <p className="text-xs text-text-secondary">
                  有效问题 <b className="text-text-primary">{precheck.data.questions.length}</b> 条
                  {tooManyQuestions && `（超过上限 ${limits.max_questions} 条）`}
                  {auxFiles.length > 0 && ` · ${auxFiles.length} 份辅助资料`}
                </p>
                {precheck.data.warnings?.length > 0 && (
                  <AlertBox tone="yellow" icon="!" title="输入提示">
                    <ul className="ml-4 list-disc">
                      {precheck.data.warnings.map((warning, index) => (
                        <li key={index}>{warning}</li>
                      ))}
                    </ul>
                  </AlertBox>
                )}
                <details className="text-[11.5px] text-text-secondary">
                  <summary className="cursor-pointer text-blue-400">查看发送内容</summary>
                  <div className="mt-2 space-y-1.5">
                    <ul className="ml-4 list-disc text-text-primary">
                      {precheck.data.questions.map((question) => (
                        <li key={question.id}>
                          <span className="font-mono text-[11px] text-blue-400">{question.id}</span>
                          {question.original_id && question.original_id !== question.id && (
                            <span className="ml-1 text-[11px] text-text-muted">
                              （原标识 {question.original_id}）
                            </span>
                          )}
                          {question.line != null && (
                            <span className="ml-1 text-[11px] text-text-muted">原行 {question.line}</span>
                          )}
                          <span className="ml-1">{question.text}</span>
                        </li>
                      ))}
                    </ul>
                    <p className="text-text-muted">
                      {precheck.data.sendable?.note}
                      {precheck.data.expires_in && ` 输入快照最多缓存 ${Math.ceil(precheck.data.expires_in / 60)} 分钟。`}
                    </p>
                    {precheck.data.sendable?.aux_preview && (
                      <pre className="max-h-40 overflow-auto whitespace-pre-wrap break-words rounded-md bg-[#0b1017] p-2">
                        {precheck.data.sendable.aux_preview}
                      </pre>
                    )}
                  </div>
                </details>
              </div>
            )}
          </div>
        )}
      </PanelCard>
    </div>
  );
}
