'use client';

/** AI 初稿任务动作钩子：修订（规则决策 + 人工排除）、编辑原问题、复制摘要与重跑。 */
import { message } from 'antd';
import { errorMessage } from '@/lib/values';
import {
  createRun,
  emptyAux,
  fetchEditableInput,
  makeIdempotencyKey,
  rerunRun,
  type ExclusionInput,
} from './api';
import type { ComposeSeed } from './ComposeForm';
import { isActiveStatus } from './format';
import type { Decision, RunCreated, Snapshot } from './types';

export interface RunActionsOptions {
  ontologyId: string;
  snapshot: Snapshot | null;
  busy: boolean;
  setBusy: (value: boolean) => void;
  refreshHistory: () => Promise<unknown>;
  selectRun: (runId: string) => void;
  openCompose: (seed: ComposeSeed | null) => void;
}

/** 新建/重跑/修改稿创建成功的统一提示（重复打开、排队位次与普通成功）。 */
export function notifyRunCreated(created: RunCreated, successText: string): void {
  if (created.duplicate) message.info('已打开正在处理的相同任务');
  else if (created.queue_position && created.queue_position > 1)
    message.success(`已加入队列（第 ${created.queue_position} 位）`);
  else message.success(successText);
}

export function useRunActions({
  ontologyId,
  snapshot,
  busy,
  setBusy,
  refreshHistory,
  selectRun,
  openCompose,
}: RunActionsOptions) {
  async function handleRevise(
    decisions: Decision[],
    exclusions: ExclusionInput[] = [],
  ): Promise<boolean> {
    if (!snapshot || snapshot.legacy || busy) return false;
    const parent = snapshot;
    setBusy(true);
    try {
      const created = await createRun(ontologyId, {
        cqsMode: 'paste',
        cqsFile: null,
        cqsText: '',
        aux: emptyAux(),
        baseUri: parent.base_uri || '',
        provider: parent.provider || 'online',
        mode: parent.mode || 'standard',
        options: parent.options,
        parentRunId: parent.run_id,
        decisions,
        exclusions: exclusions.length ? exclusions : undefined,
        inputFingerprint: parent.input_fingerprint,
        idempotencyKey: makeIdempotencyKey(),
      });
      message.success(created.duplicate ? '相同修改已提交，已打开对应任务' : '已创建修改稿，原稿已保留');
      await refreshHistory();
      selectRun(created.run_id);
      return true;
    } catch (error) {
      message.error(errorMessage(error));
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function handleEditInput() {
    if (!snapshot || snapshot.legacy) return;
    const runId = snapshot.run_id;
    setBusy(true);
    try {
      const editable = await fetchEditableInput(ontologyId, runId);
      let includedNotes = false;
      const text = (editable.questions || [])
        .map((question) => {
          const label = question.original_id || question.id;
          const id = /[\]\r\n]/.test(label) ? question.id : label;
          const original = `[CQ:${id}] ${question.text}`;
          const notes = (editable.decisions || [])
            .filter(
              (item) =>
                item.question_id === question.id &&
                question.fingerprint &&
                item.question_fingerprint === question.fingerprint &&
                !['uncertain', 'review', 'deny'].includes(item.choice),
            )
            .map((item) => item.supplement?.replace(/\s+/g, ' ').trim())
            .filter((note) => Boolean(note));
          if (!notes.length) return original;
          includedNotes = true;
          return `${original}（已确认补充：${[...new Set(notes)].join('；')}）`;
        })
        .join('\n');
      const parts = ['已载入原问题和设置，提交后创建新稿。'];
      if (includedNotes) parts.push('已合并补充说明，请重新确认业务规则。');
      if ((snapshot.exclusions || []).length) {
        parts.push('已排除的公理不随改题继承，新稿将重新评估全部公理。');
      }
      const hasAux = Object.keys(editable.aux || {}).length > 0 || (editable.attachments || []).length > 0;
      if (hasAux) parts.push('参考资料需重新上传。沿用原附件请选择「生成新稿」或「重新生成」。');
      const reupload = (editable.need_reupload || [])
        .map((item) => item.filename || item.category || '')
        .filter(Boolean);
      if (reupload.length) parts.push(`原任务缺失附件：${reupload.join('、')}。`);
      if (editable.warnings?.length) parts.push(`原任务警告：${editable.warnings.join('；')}`);
      openCompose({
        atomSourceId: runId,
        cqsText: text,
        baseUri: editable.base_uri || snapshot.base_uri || '',
        provider: editable.provider || snapshot.provider || '',
        mode: editable.mode || snapshot.mode || 'standard',
        claroLang: editable.claro_lang || snapshot.claro_lang,
        options: editable.options || snapshot.options,
        notice: parts.join(' '),
      });
    } catch (error) {
      message.error(errorMessage(error));
    } finally {
      setBusy(false);
    }
  }

  async function handleCopySummary(text: string) {
    try {
      if (!navigator.clipboard?.writeText) throw new Error('clipboard unavailable');
      await navigator.clipboard.writeText(text);
      message.success('摘要已复制');
    } catch {
      message.error('无法访问剪贴板，请手动复制摘要文本');
    }
  }

  async function handleRerun() {
    if (!snapshot || snapshot.legacy || isActiveStatus(snapshot.status)) return;
    setBusy(true);
    try {
      const created = await rerunRun(ontologyId, snapshot.run_id, makeIdempotencyKey());
      notifyRunCreated(created, '已提交相同输入的新任务，原任务保持不变');
      await refreshHistory();
      selectRun(created.run_id);
    } catch (error) {
      message.error(errorMessage(error));
    } finally {
      setBusy(false);
    }
  }

  return { handleRevise, handleEditInput, handleCopySummary, handleRerun };
}
