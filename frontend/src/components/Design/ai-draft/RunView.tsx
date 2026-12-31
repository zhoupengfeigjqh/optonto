'use client';

/**
 * 当前任务工作区视图（纯呈现）：标题与操作、状态提示、原始输入、审阅、过程与产物。
 * 状态与数据获取全部由容器 AiDraft 持有；本组件只按快照渲染并上抛用户动作。
 */
import { fetchArchivedEvents } from './api';
import { useEffect, useState } from 'react';
import { Drawer } from 'antd';
import ReportOverview from './ReportOverview';
import { pages, type Page } from './workspacePages';
import TermsPanel from './TermsPanel';
import { reviewState } from './model';
import { STAGES } from './constants';
import ConceptMap from './ConceptMap';
import RunHeader from './RunHeader';
import RunProgress, { type SseState } from './RunProgress';
import ArtifactsPanel, { documents } from './ArtifactsPanel';
import ConflictSummary from './ConflictSummary';
import ReviewPanel from './ReviewPanel';
import { AlertBox, Btn, PanelCard } from './ui';
import { flagLabel, runBanner } from './format';
import type { ExclusionInput } from './api';
import type { Decision, EditableInput, RunEvent, Snapshot } from './types';

export interface RunViewProps {
  ontologyId: string;
  snapshot: Snapshot;
  snapshotError: string;
  inputInfo: EditableInput | null;
  events: RunEvent[];
  sseState: SseState;
  activeRun: boolean;
  busy: boolean;
  selectedStage: string | null;
  rulesDirty: boolean;
  onRetrySnapshot: () => void;
  onRerun: () => void;
  onCancel: () => void;
  onDelete: () => void;
  onSelectStage: (key: string | null) => void;
  onRevise: (decisions: Decision[], exclusions: ExclusionInput[]) => Promise<boolean>;
  onEditInput: () => void;
  onCopySummary: (text: string) => void;
  onDirtyChange: (dirty: boolean) => void;
}

function LegacyBody({ snapshot }: { snapshot: Snapshot }) {
  const report = Object.entries(snapshot.legacy_report || {});
  const questions = snapshot.questions || [];
  return (
    <div>
      <AlertBox tone="gray" icon="i" title="旧版初稿（只读）">
        仅可查看或删除。需要修改时请新建初稿。
      </AlertBox>
      <PanelCard title="历史问题" sub={`${questions.length} 题`}>
        {questions.map((question) => (
          <p key={question.id} className="mb-1 text-xs leading-relaxed text-text-secondary">
            <span className="mr-1 font-mono text-[11px] text-blue-400">{question.id}</span>
            {question.text}
          </p>
        ))}
        {report.length > 0 && (
          <ul className="ml-4 mt-2 list-disc space-y-0.5 text-[11.5px] text-text-muted">
            {report.map(([key, value]) => (
              <li key={key}>
                {key} · {value}
              </li>
            ))}
          </ul>
        )}
      </PanelCard>
    </div>
  );
}

function InputPreview({ inputInfo }: { inputInfo: EditableInput }) {
  const questions = inputInfo.questions || [];
  const warnings = inputInfo.warnings || [];
  return (
    <div>
      <div className="space-y-1 border-t border-dark-border px-4 py-2.5 text-xs leading-relaxed text-text-secondary">
        {questions.map((question) => (
          <p key={question.id}>
            <span className="mr-1 font-mono text-[11px] text-blue-400">{question.id}</span>
            {question.text}
            {question.original_id && question.original_id !== question.id && (
              <span className="ml-1 text-[11px] text-text-muted">（原标识 {question.original_id}）</span>
            )}
          </p>
        ))}
        {warnings.length > 0 && (
          <ul className="mt-1 ml-4 list-disc text-amber-200">
            {warnings.map((warning, index) => (
              <li key={index}>{warning}</li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}

export default function RunView({
  ontologyId,
  snapshot,
  snapshotError,
  inputInfo,
  events,
  sseState,
  activeRun,
  busy,
  selectedStage,
  rulesDirty,
  onRetrySnapshot,
  onRerun,
  onCancel,
  onDelete,
  onSelectStage,
  onRevise,
  onEditInput,
  onCopySummary,
  onDirtyChange,
}: RunViewProps) {
  const [page, setPage] = useState<Page>(activeRun || snapshot.status === 'failed' ? 'process' : 'report');
  const [archive, setArchive] = useState<RunEvent[] | null>(null);
  const [logError, setLogError] = useState(false);
  useEffect(() => {
    if (activeRun || snapshot.legacy || page !== 'process' || archive || logError) return;
    const controller = new AbortController();
    fetchArchivedEvents(ontologyId, snapshot.run_id, controller.signal)
      .then((rows) => {
        if (!controller.signal.aborted) setArchive(rows);
      })
      .catch(() => {
        if (!controller.signal.aborted) setLogError(true);
      });
    return () => controller.abort();
  }, [activeRun, snapshot.legacy, snapshot.run_id, ontologyId, page, archive, logError]);
  const displayed = archive ?? events;
  const [target, setTarget] = useState<{ id: string }>();
  const [files, setFiles] = useState(false);
  const [terms, setTerms] = useState(false);
  const canDownload = documents(snapshot).length > 0;
  const pending = (snapshot.questions ?? [])
    .flatMap((q) => reviewState(q).pending)
    .sort((a, b) => Number(b.priority === 'required') - Number(a.priority === 'required'));
  const urgent = pending.filter((rule) => rule.priority === 'required');
  const notices = [...new Set([...(snapshot.flags ?? []).map(flagLabel), ...(snapshot.warnings ?? [])])];

  const ready = snapshot.status === 'succeeded';
  const go = (next: Page, id?: string) => {
    setPage(next);
    setTarget(id ? { id } : undefined);
    if (!id)
      requestAnimationFrame(() =>
        document.getElementById('draft-details')?.scrollIntoView?.({ block: 'start' }),
      );
  };
  const visibleStages = (snapshot.stages || []).filter(s => STAGES.some(meta => meta.key === s.key));
  const skipped = visibleStages.filter((stage) => stage.status === 'skip').length ?? 0;
  const processed = visibleStages.filter((s) => ['finish', 'skip'].includes(s.status)).length;
  const banner = snapshot.legacy ? null : runBanner(snapshot);
  return (
    <>
      <RunHeader snapshot={snapshot} busy={busy} onRerun={onRerun} onCancel={onCancel} onDelete={onDelete} />
      {snapshotError && (
        <AlertBox
          tone="yellow"
          icon="!"
          title="刷新失败，内容可能不是最新。"
          actions={
            <Btn size="sm" variant="ghost" onClick={onRetrySnapshot}>
              重试
            </Btn>
          }
        >
          {snapshotError}
        </AlertBox>
      )}
      {snapshot.legacy ? (
        <LegacyBody snapshot={snapshot} />
      ) : (
        <>
          {banner && !(activeRun && snapshot.cancel_requested) && (
            <AlertBox
              tone={banner.tone}
              icon={banner.icon}
              title={
                ready && snapshot.delivery_status === 'pending_review' && pending.length
                  ? urgent.length
                    ? `有 ${urgent.length} 项业务规则必须确认`
                    : `有 ${pending.length} 项业务规则待确认`
                  : banner.title
              }
              actions={
                rulesDirty ? (
                  <Btn onClick={() => go('review')}>查看修改</Btn>
                ) : ready && pending.length ? (
                  <Btn onClick={() => go('review', pending[0].rule_id)}>去确认</Btn>
                ) : snapshot.status === 'failed' ? (
                  <Btn onClick={() => go('process')}>查看生成日志</Btn>
                ) : ready && !canDownload ? (
                  <Btn
                    onClick={() => go(snapshot.delivery_status === 'not_compliant' ? 'quality' : 'report')}
                  >
                    查看诊断
                  </Btn>
                ) : ready && snapshot.delivery_status === 'partial_checks' ? (
                  <Btn onClick={() => go('quality')}>查看检查结果</Btn>
                ) : ready && snapshot.delivery_status === 'pending_review' ? (
                  <Btn onClick={() => go('report')}>查看待处理事项</Btn>
                ) : undefined
              }
            >
              {rulesDirty ? '当前预览和生成报告仍为原稿。' : banner.body}
            </AlertBox>
          )}
          {activeRun && snapshot.cancel_requested && <AlertBox tone="yellow" icon="!" title="正在取消" />}
          {!!notices.length && (
            <details className="mb-3 text-xs text-amber-300">
              <summary className="cursor-pointer">运行提示 · {notices.length}</summary>
              <ul className="ml-4 list-disc">
                {notices.map((n) => (
                  <li key={n}>{n}</li>
                ))}
              </ul>
            </details>
          )}
          <div className="grid gap-4 xl:grid-cols-[minmax(370px,34%)_minmax(0,1fr)]">
            <section className="h-[440px] overflow-auto rounded-xl border border-dark-border bg-dark-card p-4">
              <h2 className="mb-3 font-semibold text-text-primary">
                业务问题 · {inputInfo?.questions?.length || snapshot.questions?.length || 0}
              </h2>
              {inputInfo?.questions?.length ? (
                <InputPreview inputInfo={inputInfo} />
              ) : (
                <div className="space-y-2 text-sm text-text-secondary">
                  {snapshot.questions?.map((q) => (
                    <p key={q.id}>
                      {q.id}　{q.text}
                    </p>
                  ))}
                  {!snapshot.questions?.length && '暂无可显示的原问题'}
                </div>
              )}
            </section>
            <section className="h-[440px] min-w-0 overflow-auto rounded-xl border border-dark-border bg-dark-card px-4 pb-4">
              <div className="sticky top-0 z-10 flex flex-wrap items-center justify-between gap-2 bg-dark-card py-3">
                <h2 className="shrink-0 font-semibold text-text-primary">本体预览</h2>
                <div className="flex gap-2">
                  {ready && !!snapshot.questions?.length && (
                    <Btn size="sm" variant="ghost" onClick={() => setTerms(true)}>
                      术语表
                    </Btn>
                  )}
                  <Btn
                    disabled={!canDownload || rulesDirty}
                    title={
                      rulesDirty
                        ? '请先应用或撤销修改'
                        : !canDownload
                          ? '暂无可下载的本体文档'
                          : '下载本体文档'
                    }
                    onClick={() => setFiles(true)}
                  >
                    文档下载 ↓
                  </Btn>
                </div>
              </div>
              {snapshot.preview ? (
                <ConceptMap
                  graph={snapshot.preview}
                  questions={snapshot.questions || []}
                  focusQuestionId={target?.id || null}
                  onSelectQuestion={(id) => go('matrix', id)}
                />
              ) : (
                <p className="grid h-72 place-content-center rounded-lg bg-[#0b1017] text-sm text-text-secondary">
                  {snapshot.preview_error ||
                    (activeRun
                      ? '正在生成…'
                      : canDownload
                        ? '暂时无法预览，请下载文档查看。'
                        : ready
                          ? '本次未生成可下载的本体文件，请查看生成报告。'
                          : '本次未生成本体文件，请查看生成过程。')}
                </p>
              )}
            </section>
          </div>
          <section id="draft-details" className="mt-4 rounded-xl border border-dark-border bg-dark-card p-4">
            <nav aria-label="初稿详情" className="mb-4 flex gap-5 overflow-auto border-b border-dark-border">
              {(Object.keys(pages) as Page[]).map((key) => (
                <button
                  key={key}
                  aria-pressed={key === page}
                  disabled={
                    (!ready && (key === 'matrix' || key === 'review')) || (activeRun && key === 'report')
                  }
                  onClick={() => {
                    setPage(key);
                    setTarget(undefined);
                  }}
                  className={
                    'shrink-0 border-b-2 pb-3 text-sm disabled:opacity-40 ' +
                    (key === page
                      ? 'border-blue-400 text-blue-400'
                      : 'border-transparent text-text-secondary')
                  }
                >
                  {pages[key]}
                  {key === 'review'
                    ? rulesDirty
                      ? ' · 修改未生效'
                      : pending.length
                        ? ' · ' + pending.length
                        : ''
                    : ''}
                </button>
              ))}
            </nav>
            {page === 'process' && (
              <div className="mb-3 text-xs text-text-secondary">
                阶段进度 {processed}/{STAGES.length}
                {skipped > 0 && ' · 跳过 ' + skipped + ' 项'}
              </div>
            )}
            {page === 'process' &&
              !activeRun &&
              !archive &&
              (logError ? (
                <Btn onClick={() => setLogError(false)}>日志读取失败，重试</Btn>
              ) : (
                <p className="text-xs text-text-muted">正在读取归档日志…</p>
              ))}
            {ready && (
              <ReviewPanel
                onLocate={(id) => go('matrix', id)}
                page={page}
                target={target}
                snapshot={snapshot}
                busy={busy}
                onRevise={onRevise}
                onEditInput={onEditInput}
                onCopySummary={onCopySummary}
                onDirtyChange={onDirtyChange}
              />
            )}
            {(page === 'process' || page === 'quality') && (
              <>
                {page === 'quality' && (
                  <ConflictSummary
                    conflict={snapshot.conflict}
                    onGoReview={() => go('review', 'conflict')}
                  />
                )}
                <RunProgress
                  page={page}
                  stages={snapshot.stages}
                  termCalls={snapshot.term_calls}
                  checks={snapshot.checks || []}
                  events={displayed}
                  mode={snapshot.mode}
                  active={activeRun}
                  selectedStage={selectedStage}
                  onSelectStage={onSelectStage}
                  sseState={sseState}
                />
              </>
            )}
            {page === 'report' && <ReportOverview snapshot={snapshot} go={go} />}
          </section>
          <Drawer
            width="min(900px, 96vw)"
            classNames={{ header: '[&_.ant-drawer-title]:!text-black' }}
            title="术语表"
            open={terms}
            onClose={() => setTerms(false)}
          >
            {terms && <TermsPanel snapshot={snapshot} />}
          </Drawer>
          <Drawer width="min(900px, 96vw)" title="文档下载" open={files} onClose={() => setFiles(false)}>
            {files && (
              <ArtifactsPanel ontologyId={ontologyId} snapshot={snapshot} downloadsDisabled={rulesDirty} />
            )}
          </Drawer>
        </>
      )}
    </>
  );
}
