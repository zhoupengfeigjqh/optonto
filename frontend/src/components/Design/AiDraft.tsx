'use client';

/**
 * AI 初稿容器：协调健康检查、历史列表、新建表单与任务工作区。
 * 负责数据获取（健康/历史/快照/编辑输入）、SSE 订阅与快照兜底、提交/修改/重跑/取消/删除/复制摘要。
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { Modal, message } from 'antd';
import { errorMessage } from '@/lib/values';
import HistorySidebar from './ai-draft/HistorySidebar';
import ComposeForm, { type ComposeSeed } from './ai-draft/ComposeForm';
import RunView from './ai-draft/RunView';
import { AlertBox, Btn, PanelCard } from './ai-draft/ui';
import {
  cancelRun,
  createRun,
  deleteRun,
  eventsUrl,
  fetchHealth,
  fetchHistory,
  fetchRun,
  type ComposeInput,
} from './ai-draft/api';
import { mergeEvent, subscribeRunEvents } from './ai-draft/sse';
import { isActiveStatus } from './ai-draft/format';
import { useRunActions } from './ai-draft/useRunActions';
import type { HealthResponse, HistoryResponse, RunEvent, Snapshot } from './ai-draft/types';
import type { SseState } from './ai-draft/RunProgress';

function confirmDanger(
  title: string,
  content: string,
  okText: string,
  cancelText = '取消',
): Promise<boolean> {
  return new Promise((resolve) => {
    Modal.confirm({
      title: <span style={{ color: '#fff' }}>{title}</span>,
      content: <span style={{ color: '#9fb0c4' }}>{content}</span>,
      okText,
      cancelText,
      okButtonProps: { danger: true },
      onOk: () => resolve(true),
      onCancel: () => resolve(false),
    });
  });
}

export default function AiDraft({ ontologyId }: { ontologyId: string }) {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [history, setHistory] = useState<HistoryResponse | null>(null);
  const [historyError, setHistoryError] = useState('');
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [composing, setComposing] = useState(true);
  const [composeKey, setComposeKey] = useState(0);
  const [composeSeed, setComposeSeed] = useState<ComposeSeed | null>(null);
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [snapshotLoading, setSnapshotLoading] = useState(false);
  const [snapshotError, setSnapshotError] = useState('');
  const [events, setEvents] = useState<RunEvent[]>([]);
  const [sseState, setSseState] = useState<SseState>('idle');
  const [selectedStage, setSelectedStage] = useState<string | null>(null);
  const [inputDirty, setInputDirty] = useState(false);
  const [rulesDirty, setRulesDirty] = useState(false);
  const recent = useRef(new Map<string, Snapshot>());
  const [busy, setBusy] = useState(false);
  const [syncTick, setSyncTick] = useState(0);

  const refreshHistory = useCallback(async (): Promise<HistoryResponse | null> => {
    try {
      const data = await fetchHistory(ontologyId);
      setHistory(data);
      setHistoryError('');
      return data;
    } catch (error) {
      setHistoryError(errorMessage(error));
      return null;
    }
  }, [ontologyId]);

  // 本体切换：重置状态并加载健康与历史
  useEffect(() => {
    let stopped = false;
    recent.current.clear();
    setHealth(null);
    setHistory(null);
    setHistoryError('');
    setSelectedRunId(null);
    setComposing(true);
    setComposeSeed(null);
    setComposeKey(0);
    setSnapshot(null);
    setSnapshotError('');
    setEvents([]);
    setSelectedStage(null);
    setRulesDirty(false);
    setInputDirty(false);

    fetchHealth(ontologyId)
      .then((data) => {
        if (!stopped) setHealth(data);
      })
      .catch(() => {
        if (!stopped) setHealth(null);
      });
    fetchHistory(ontologyId)
      .then((data) => {
        if (stopped) return;
        setHistory(data);
        setHistoryError('');
      })
      .catch((error) => {
        if (!stopped) setHistoryError(errorMessage(error));
      });
    return () => {
      stopped = true;
    };
  }, [ontologyId]);

  const unsaved = composing ? inputDirty : rulesDirty;
  useEffect(() => {
    if (!unsaved) return;
    const warn = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = true;
    };
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [unsaved]);
  async function leaveFor(action: () => void) {
    if (busy) return;
    if (
      unsaved &&
      !(await confirmDanger(
        composing ? '当前输入尚未提交' : '业务规则修改尚未生效',
        composing ? '离开后将丢失当前表单中的问题和附件。' : '离开后将丢失此次修改，已生成的原稿会保留。',
        '放弃修改并离开',
        '继续编辑',
      ))
    )
      return;
    action();
  }
  const selectRun = useCallback((runId: string) => {
    setComposing(false);
    setSelectedRunId(runId);
    setSnapshotLoading(true);
    setSelectedStage(null);
    setSnapshot(recent.current.get(runId) ?? null);
    setSnapshotError('');
    setEvents([]);
    setRulesDirty(false);
    setInputDirty(false);

    setSyncTick((value) => value + 1);
  }, []);

  const openCompose = useCallback((seed: ComposeSeed | null) => {
    setComposeSeed(seed);
    setComposeKey((value) => value + 1);
    setComposing(true);
    setSelectedRunId(null);
    setSelectedStage(null);
    setSnapshot(null);
    setSnapshotError('');
    setEvents([]);
    setRulesDirty(false);
    setInputDirty(false);
  }, []);
  const runActions = useRunActions({
    ontologyId,
    snapshot,
    busy,
    setBusy,
    refreshHistory,
    selectRun,
    openCompose,
  });

  // 快照加载与兜底刷新（syncTick 驱动）
  useEffect(() => {
    if (composing || !selectedRunId) return;
    let stopped = false;
    const controller = new AbortController();
    setSnapshotLoading(true);
    fetchRun(ontologyId, selectedRunId, controller.signal)
      .then((data) => {
        if (stopped) return;
        if (!isActiveStatus(data.status)) {
          const cache = recent.current;
          cache.delete(selectedRunId);
          cache.set(selectedRunId, data);
          if (cache.size > 5) cache.delete(cache.keys().next().value!);
        } else recent.current.delete(selectedRunId);
        setSnapshot(data);
        setSnapshotError('');
      })
      .catch((error) => {
        if (stopped) return;
        if ((error as { status?: number })?.status === 404) {
          recent.current.delete(selectedRunId);
          setSnapshot(null);
        }
        setSnapshotError(errorMessage(error));
      })
      .finally(() => {
        if (!stopped) setSnapshotLoading(false);
      });
    return () => {
      stopped = true;
      controller.abort();
    };
  }, [ontologyId, selectedRunId, composing, syncTick]);

  const snapshotActive = !!snapshot && !composing && isActiveStatus(snapshot.status);
  // SSE 事件订阅：按 Last-Event-ID 断线续传，事件终态时刷新快照与历史
  useEffect(() => {
    if (!snapshotActive || !selectedRunId) {
      setSseState('idle');
      return;
    }
    let stopped = false;
    let seq = 0;
    let retryTimer: ReturnType<typeof setTimeout> | undefined;
    const controller = new AbortController();
    setEvents([]);
    setSseState('connecting');
    const connect = () => {
      if (stopped) return;
      setSseState('connecting');
      subscribeRunEvents(eventsUrl(ontologyId, selectedRunId), {
        lastEventId: seq,
        signal: controller.signal,
        onOpen: () => {
          if (!stopped) setSseState('open');
        },
        onEvent: (event) => {
          if (stopped) return;
          seq = Math.max(seq, event.seq);
          setEvents((prev) => mergeEvent(prev, event));
          if (
            event.type === 'run.finished' ||
            event.type === 'run.failed' ||
            event.type === 'run.cancelled'
          ) {
            setSyncTick((value) => value + 1);
            void refreshHistory();
          }
        },
      })
        .then(() => {
          if (!stopped) setSseState('idle');
        })
        .catch((error: unknown) => {
          if (stopped) return;
          if ((error as { name?: string } | null)?.name === 'AbortError') return;
          setSseState('error');
          retryTimer = setTimeout(connect, 3000);
        });
    };
    connect();
    return () => {
      stopped = true;
      controller.abort();
      if (retryTimer) clearTimeout(retryTimer);
    };
  }, [ontologyId, selectedRunId, snapshotActive, refreshHistory]);

  const hasActiveHistory = Boolean(history?.runs?.some((run) => isActiveStatus(run.status)));

  // 轮询兜底：存在活动任务时每 3 秒刷新历史与当前快照
  useEffect(() => {
    if (!hasActiveHistory && !snapshotActive) return;
    const timer = setInterval(() => {
      void refreshHistory();
      if (snapshotActive) setSyncTick((value) => value + 1);
    }, 3000);
    return () => clearInterval(timer);
  }, [hasActiveHistory, snapshotActive, refreshHistory, selectedRunId, composing]);

  async function recheckHealth() {
    let ok = false;
    try {
      const data = await fetchHealth(ontologyId);
      setHealth(data);
      ok = true;
    } catch (error) {
      message.error(`重新检测失败：${errorMessage(error)}`);
    }
    await refreshHistory();
    if (ok) message.success('检测完成');
  }

  async function handleSubmit(input: ComposeInput) {
    setBusy(true);
    try {
      const created = await createRun(ontologyId, input);
      if (created.duplicate) message.info('已打开正在处理的相同任务');
      else if (created.queue_position && created.queue_position > 1)
        message.success(`已加入队列（第 ${created.queue_position} 位）`);
      else message.success('已提交生成任务');
      await refreshHistory();
      selectRun(created.run_id);
    } finally {
      setBusy(false);
    }
  }

  async function handleCancel() {
    if (!snapshot || snapshot.legacy || !isActiveStatus(snapshot.status)) return;
    const ok = await confirmDanger('取消本次生成？', '已完成的文件和日志会保留，可重新生成。', '确认取消');
    if (!ok) return;
    setBusy(true);
    try {
      const updated = await cancelRun(ontologyId, snapshot.run_id);
      setSnapshot(updated);
      setSyncTick((value) => value + 1);
      await refreshHistory();
      message.success(updated.cancel_requested ? '正在取消' : '任务已取消');
    } catch (error) {
      message.error(errorMessage(error));
    } finally {
      setBusy(false);
    }
  }

  async function handleDelete() {
    if (!snapshot) return;
    const ok = await confirmDanger(
      '删除该初稿？',
      '将永久删除该初稿、输入记录和生成文件，无法恢复。',
      '确认删除',
    );
    if (!ok) return;
    const runId = snapshot.run_id;
    setBusy(true);
    try {
      await deleteRun(ontologyId, runId);
      recent.current.delete(runId);
      message.success(`初稿已删除`);
      openCompose(null);
      const data = await refreshHistory();
      const next = data?.runs?.[0];
      if (next) selectRun(next.run_id);
    } catch (error) {
      message.error(errorMessage(error));
    } finally {
      setBusy(false);
    }
  }

  const activeRun = Boolean(snapshot && isActiveStatus(snapshot.status));

  return (
    <div className="flex h-full min-h-0 flex-col bg-[#0b1017]">
      <HistorySidebar
        ontologyId={ontologyId}
        history={history}
        health={health}
        selectedRunId={selectedRunId}
        composing={composing}
        onNew={() => void leaveFor(() => openCompose(null))}
        onSelect={(id) => {
          if (id !== selectedRunId) void leaveFor(() => selectRun(id));
        }}
        onRenamed={() => void refreshHistory()}
      />
      <main className="min-w-0 flex-1 overflow-y-auto bg-[#0b1017] p-4 lg:p-5">
        {historyError && (
          <div className="mx-auto max-w-[1480px]">
            <AlertBox
              tone="red"
              icon="✕"
              title="历史初稿加载失败，列表可能不是最新。"
              actions={
                <Btn
                  size="sm"
                  variant="ghost"
                  onClick={() => {
                    void refreshHistory();
                  }}
                >
                  重试
                </Btn>
              }
            >
              {historyError}
            </AlertBox>
          </div>
        )}
        {composing ? (
          <div className="mx-auto grid max-w-[1480px] gap-4 xl:grid-cols-[minmax(370px,34%)_1fr]">
            <ComposeForm
              key={`${ontologyId}:${composeKey}`}
              ontologyId={ontologyId}
              health={health}
              history={history}
              busy={busy}
              seed={composeSeed}
              onDirtyChange={setInputDirty}
              onSubmit={handleSubmit}
              onRecheck={() => {
                void recheckHealth();
              }}
            />
            <section className="hidden min-h-[430px] flex-col rounded-xl border border-dark-border bg-dark-card p-5 xl:flex">
              <h2 className="font-semibold text-text-primary">本体预览</h2>
              <div className="my-4 grid flex-1 place-content-center rounded-lg border border-dashed border-slate-700 bg-[#0b1017] text-center text-sm text-text-secondary">
                <p>生成后在此预览</p>
              </div>
            </section>
          </div>
        ) : (
          <div className="mx-auto max-w-[1480px]">
            {!snapshot && snapshotLoading && (
              <PanelCard>
                <p role="status">正在加载初稿…</p>
              </PanelCard>
            )}
            {!snapshot && snapshotError && (
              <AlertBox
                tone="red"
                icon="✕"
                title="读取任务失败"
                actions={
                  <Btn size="sm" variant="ghost" onClick={() => setSyncTick((value) => value + 1)}>
                    重试
                  </Btn>
                }
              >
                {snapshotError}
              </AlertBox>
            )}
            {!snapshot && !snapshotLoading && !snapshotError && (
              <PanelCard title="尚未选择任务">
                <p className="text-xs text-text-muted">
                  请从「历史初稿」选择任务，或点击「+ 新建」创建新的初稿。
                </p>
              </PanelCard>
            )}
            {snapshot && (
              <RunView
                key={snapshot.run_id}
                ontologyId={ontologyId}
                snapshot={snapshot}
                snapshotError={snapshotError}
                inputInfo={snapshot.input_summary ?? null}
                events={events}
                sseState={sseState}
                activeRun={activeRun}
                busy={busy}
                selectedStage={selectedStage}
                rulesDirty={rulesDirty}
                onRetrySnapshot={() => setSyncTick((value) => value + 1)}
                onRerun={() => {
                  void leaveFor(runActions.handleRerun);
                }}
                onCancel={() => {
                  void handleCancel();
                }}
                onDelete={() => {
                  void handleDelete();
                }}
                onSelectStage={setSelectedStage}
                onRevise={runActions.handleRevise}
                onEditInput={() => {
                  void leaveFor(runActions.handleEditInput);
                }}
                onCopySummary={(text) => {
                  void runActions.handleCopySummary(text);
                }}
                onDirtyChange={setRulesDirty}
              />
            )}
          </div>
        )}
      </main>
    </div>
  );
}
