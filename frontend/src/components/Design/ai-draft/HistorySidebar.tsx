'use client';

/** 历史初稿侧栏与健康状态徽章。 */
import { fmtDateTime, modeLabel, statusDotClass, statusShortLabel } from './format';
import { Btn, ToneTag } from './ui';
import { PROVIDER_LABELS } from './constants';
import type { HealthResponse, HistoryResponse } from './types';

interface HealthBadgesProps {
  health: HealthResponse | null;
}

export function HealthBadges({ health }: HealthBadgesProps) {
  if (!health) {
    return (
      <div className="flex flex-wrap gap-1.5 px-4 pb-3">
        <ToneTag tone="gray">健康检测中…</ToneTag>
      </div>
    );
  }
  const model = health.model;
  const available =
    model?.providers
      ?.map((key) => ({ key, info: model[key as 'online' | 'ollama'] }))
      .filter((item) => item.info?.available) || [];
  const tools = health.tools || [];
  const toolReady = tools.filter((tool) => tool.available).length;
  const unavailable = tools.filter((tool) => !tool.available);
  return (
    <div className="flex flex-wrap gap-1.5 px-4 pb-3">
      {available.length ? (
        available.map((item) => (
          <span key={item.key} title={`${PROVIDER_LABELS[item.key] || item.key} · ${item.info.model}`}>
            <ToneTag tone="green">
              ● {PROVIDER_LABELS[item.key] || item.key} {item.info.model}
            </ToneTag>
          </span>
        ))
      ) : (
        <span title={model?.online?.detail || model?.ollama?.detail || '未配置可用模型'}>
          <ToneTag tone="red">● 模型未配置</ToneTag>
        </span>
      )}
      <span title={health.engine.detail || 'AI 初稿引擎'}>
        <ToneTag tone={health.engine.ok ? 'green' : 'red'}>
          ● {health.engine.ok ? '引擎就绪' : '引擎不可用'}
        </ToneTag>
      </span>
      <span
        title={
          unavailable.length
            ? unavailable.map((tool) => `${tool.label}：${tool.detail || '不可用'}`).join('；')
            : '暂无异常'
        }
      >
        <ToneTag tone={toolReady === tools.length && tools.length > 0 ? 'green' : 'yellow'}>
          ● 本地工具 {toolReady}/{tools.length}
        </ToneTag>
      </span>
    </div>
  );
}

interface HistorySidebarProps {
  ontologyId: string;
  history: HistoryResponse | null;
  health: HealthResponse | null;
  selectedRunId: string | null;
  composing: boolean;
  onNew: () => void;
  onSelect: (runId: string) => void;
  onRenamed?: () => void;
}

import { useState } from 'react';
import { Drawer, Input, Modal, message } from 'antd';
import { errorMessage } from '@/lib/values';
import { renameRun } from './api';
import { DRAFT_NAME_MAX } from './constants';

export default function HistorySidebar({
  ontologyId,
  history,
  health,
  selectedRunId,
  composing,
  onNew,
  onSelect,
  onRenamed,
}: HistorySidebarProps) {
  const [open, setOpen] = useState(false);
  const [renaming, setRenaming] = useState<{ runId: string; name: string } | null>(null);
  const [renameSaving, setRenameSaving] = useState(false);
  const runs = history?.runs || [];

  const handleRename = async () => {
    if (!renaming || renameSaving) return;
    const name = renaming.name.trim();
    if (!name) { message.warning('草稿名不能为空'); return; }
    if (name.length > DRAFT_NAME_MAX) {
      message.warning(`草稿名不能超过 ${DRAFT_NAME_MAX} 个字符`);
      return;
    }
    setRenameSaving(true);
    try {
      await renameRun(ontologyId, renaming.runId, name);
      message.success('草稿已重命名');
      setRenaming(null);
      onRenamed?.();
    } catch (error) {
      message.error(errorMessage(error));
    } finally {
      setRenameSaving(false);
    }
  };
  return (
    <header className="flex flex-wrap items-center gap-2 border-b border-dark-border bg-dark-card px-5 py-3">
      <h2 className="mr-auto font-semibold text-text-primary">AI 初稿</h2>
      <details className="relative text-xs text-text-secondary">
        <summary className="cursor-pointer">服务状态</summary>
        <div className="absolute right-0 z-30 mt-2 w-64 rounded-lg border border-slate-700 bg-dark-card p-3 shadow-xl">
          <HealthBadges health={health} />
          {health?.tools
            ?.filter((t) => !t.available)
            .map((t) => (
              <p key={t.key} className="mt-2">
                {t.label} · {t.detail || '不可用'}
              </p>
            ))}
        </div>
      </details>
      <Btn onClick={() => setOpen(true)}>历史初稿 · {runs.length}</Btn>
      <Btn variant="primary" onClick={onNew} aria-label="新建 AI 初稿">
        ＋ 新建
      </Btn>
      <Drawer
        classNames={{ header: '[&_.ant-drawer-title]:!text-black', body: '!text-black [&_span]:!text-black' }}
        open={open}
        title={`历史初稿 · ${runs.length}`}
        onClose={() => setOpen(false)}
        width={360}
      >
        <div className="flex-1 overflow-y-auto px-2.5 pb-3.5">
          {!runs.length ? (
            <div className="px-2.5 py-6 text-center text-xs">暂无历史初稿</div>
          ) : (
            runs.map((run) => {
              const active = !composing && run.run_id === selectedRunId;
              const dot = statusDotClass(run);
              const dotClass = {
                run: 'bg-blue-400 shadow-[0_0_0_3px_rgba(59,130,246,0.15)] animate-pulse',
                ok: 'bg-emerald-400 shadow-[0_0_0_3px_rgba(16,185,129,0.15)]',
                warn: 'bg-amber-400 shadow-[0_0_0_3px_rgba(245,158,11,0.15)]',
                bad: 'bg-red-400 shadow-[0_0_0_3px_rgba(239,68,68,0.15)]',
                cancel: 'bg-slate-400 shadow-[0_0_0_3px_rgba(148,163,184,0.15)]',
              }[dot];
              const label = run.display_name || run.name
                || run.topic?.replace(/^CQ\d+\s*[:：]\s*/i, '') || '（无主题）';
              return (
                <div
                  key={run.run_id}
                  className={`mb-1.5 flex items-start gap-1 rounded-lg text-black border px-2.5 py-2 ${active ? 'border-blue-500/40 bg-blue-500/10' : 'border-transparent hover:bg-slate-100'}`}
                >
                  <button
                    type="button"
                    aria-pressed={active}
                    title={'#' + run.run_id.slice(-4) + ' · ' + modeLabel(run.mode) + ' · ' + label}
                    onClick={() => {
                      setOpen(false);
                      onSelect(run.run_id);
                    }}
                    className="min-w-0 flex-1 text-left"
                  >
                    <span className="flex items-center gap-1.5">
                      <span
                        className={`h-[7px] w-[7px] shrink-0 rounded-full ${dotClass}`}
                        aria-hidden="true"
                      />
                      <span className="text-xs font-semibold tabular-nums">{fmtDateTime(run.created_at)}</span>
                    </span>
                    <span className="mt-1 block truncate text-xs">{label}</span>
                    <span className="mt-1 flex flex-wrap items-center gap-1.5 text-[11.5px]">
                      <span>{statusShortLabel(run)}</span>
                      {run.question_count != null && <span>· {run.question_count} 题</span>}
                      {run.parent_run_id && <ToneTag tone="yellow">修改稿</ToneTag>}
                      {run.legacy && <ToneTag tone="gray">旧版</ToneTag>}
                    </span>
                  </button>
                  {!run.legacy && (
                    <button
                      type="button"
                      aria-label="重命名草稿"
                      title="重命名草稿"
                      onClick={() => setRenaming({ runId: run.run_id, name: label })}
                      className="shrink-0 rounded px-1.5 py-0.5 text-xs text-slate-600 hover:bg-slate-200"
                    >
                      改名
                    </button>
                  )}
                </div>
              );
            })
          )}
        </div>
      </Drawer>
      <Modal
        title="重命名草稿"
        open={renaming !== null}
        onOk={() => void handleRename()}
        onCancel={() => { if (!renameSaving) setRenaming(null); }}
        okText="保存"
        cancelText="取消"
        confirmLoading={renameSaving}
        maskClosable={!renameSaving}
        closable={!renameSaving}
        cancelButtonProps={{ disabled: renameSaving }}
        classNames={{ header: '[&_.ant-modal-title]:!text-black', body: '!text-black' }}
      >
        <Input
          aria-label="草稿名"
          value={renaming?.name || ''}
          maxLength={DRAFT_NAME_MAX}
          onChange={(e) => setRenaming(prev => prev ? { ...prev, name: e.target.value } : prev)}
          onPressEnter={() => void handleRename()}
          placeholder={`请输入草稿名（最多 ${DRAFT_NAME_MAX} 字）`}
          autoFocus
        />
      </Modal>
    </header>
  );
}
