'use client';

/** 结果审阅区：冲突公理人工排除、业务待确认规则、逐题审阅，以及生成新稿/复制摘要。 */
import { useEffect, useMemo, useRef, useState } from 'react';
import { Modal } from 'antd';
import ConflictCard from './ConflictCard';
import QuestionDetail from './QuestionDetail';
import RuleReviewSection from './RuleReviewSection';
import { EXCLUSION_REASON_LABELS, LOCKED_WARNING } from './constants';
import {
  buildDecisions,
  describeChanges,
  hasDirtyRules,
  isRuleDirty,
  reviewState,
  ruleChoice,
  ruleSupplement,
  type RuleDrafts,
} from './model';
import { buildSummaryText } from './format';
import {
  buildChangeSummary,
  buildExclusionPayload,
  conflictCandidates,
  draftFor,
  hasDirtyExclusions,
  isLockedCandidate,
  validateExclusionDraft,
  type ExclusionDrafts,
} from './revision-draft';
import { Btn, PanelCard } from './ui';
import type { ExclusionInput } from './api';
import type { Decision, Snapshot } from './types';

interface ReviewPanelProps {
  onLocate?: (id: string) => void;
  page?: string;
  target?: { id: string };
  snapshot: Snapshot;
  busy: boolean;
  onRevise: (decisions: Decision[], exclusions: ExclusionInput[]) => Promise<boolean>;
  onEditInput: () => void | Promise<void>;
  onCopySummary: (text: string) => void;
  onDirtyChange?: (dirty: boolean) => void;
}

export default function ReviewPanel({
  onLocate,
  page,
  target,
  snapshot,
  busy,
  onRevise,
  onEditInput,
  onCopySummary,
  onDirtyChange,
}: ReviewPanelProps) {
  const questions = useMemo(() => snapshot.questions || [], [snapshot.questions]);
  const [drafts, setDrafts] = useState<RuleDrafts>({});
  const [exclusionDrafts, setExclusionDrafts] = useState<ExclusionDrafts>({});
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});
  const [submitting, setSubmitting] = useState(false);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const ruleRefs = useRef<Record<string, HTMLDivElement | null>>({});
  const questionRefs = useRef<Record<string, HTMLDivElement | null>>({});
  const [search, setSearch] = useState('');
  const [filter, setFilter] = useState('全部');

  const allRules = useMemo(() => questions.flatMap((q) => q.rules || []), [questions]);
  const ruleDirty = hasDirtyRules(questions, drafts);
  const exclusionDirty = hasDirtyExclusions(snapshot.conflict, exclusionDrafts);
  const dirty = ruleDirty || exclusionDirty;
  const exclusionError = validateExclusionDraft(snapshot.conflict, exclusionDrafts);
  const changes = useMemo(
    () =>
      dirty
        ? buildChangeSummary(
            ruleDirty ? describeChanges(questions, drafts) : [],
            snapshot.conflict,
            exclusionDrafts,
          )
        : [],
    [dirty, ruleDirty, questions, drafts, snapshot.conflict, exclusionDrafts],
  );
  const missingNote = allRules.some(
    (rule) => ruleChoice(rule, drafts) === 'explain' && !ruleSupplement(rule, drafts).trim(),
  );
  const sendsNotes = allRules.some(
    (rule) =>
      isRuleDirty(rule, drafts) &&
      rule.answer_type &&
      !['uncertain', 'review'].includes(ruleChoice(rule, drafts)) &&
      (!!ruleSupplement(rule, drafts).trim() ||
        rule.answer_type === 'semantic' ||
        (rule.kind === 'clarification' && !rule.target)),
  );
  const groups = useMemo(() => {
    const rows = questions.map((q) => ({ q, ...reviewState(q) }));
    return new Map([
      ['全部', questions],
      ['待确认', rows.filter((r) => r.pending.length).map((r) => r.q)],
      ['未完整覆盖', rows.filter((r) => r.incomplete).map((r) => r.q)],
      ['测试未通过', rows.filter((r) => r.failed).map((r) => r.q)],
    ]);
  }, [questions]);
  const visible = (groups.get(filter) ?? questions).filter((q) =>
    (q.id + ' ' + q.text).toLowerCase().includes(search.trim().toLowerCase()),
  );
  const working = submitting || busy;
  const excludeAction = snapshot.actions?.find((item) => item.kind === 'exclude_axiom');
  const pendingExclusions = useMemo(() => {
    const rows = buildExclusionPayload(snapshot.conflict, exclusionDrafts);
    return rows.map((row) => ({
      ...row,
      candidate: conflictCandidates(snapshot.conflict).find((item) => item.signature === row.signature),
      draft: draftFor(exclusionDrafts, row.signature),
    }));
  }, [snapshot.conflict, exclusionDrafts]);
  const lockedExclusions = pendingExclusions.filter(
    ({ candidate }) => candidate && isLockedCandidate(candidate),
  );

  useEffect(() => {
    onDirtyChange?.(dirty);
  }, [dirty, onDirtyChange]);

  useEffect(() => {
    if (!target) return;
    if (page === 'review') {
      if (target.id === 'conflict') {
        const frame = requestAnimationFrame(() =>
          document.getElementById('ai-draft-conflict')?.scrollIntoView?.({ block: 'center' }),
        );
        return () => cancelAnimationFrame(frame);
      }
      const row = ruleRefs.current[target.id];
      const section = row?.closest('details');
      if (section) section.open = true;
      row?.scrollIntoView?.({ block: 'center' });
      return;
    }
    setFilter('全部');
    setSearch('');
    setExpanded((prev) => ({ ...prev, [target.id]: true }));
    const frame = requestAnimationFrame(() =>
      questionRefs.current[target.id]?.scrollIntoView?.({ block: 'nearest' }),
    );
    return () => cancelAnimationFrame(frame);
  }, [target, page]);

  function selectQuestion(id: string) {
    if (onLocate) return onLocate(id);
    setExpanded((prev) => ({ ...prev, [id]: true }));
    questionRefs.current[id]?.scrollIntoView?.({ block: 'nearest' });
  }
  async function submitRevise() {
    if (!dirty || working || missingNote || exclusionError) return;
    setSubmitting(true);
    try {
      const ok = await onRevise(
        buildDecisions(questions, drafts),
        buildExclusionPayload(snapshot.conflict, exclusionDrafts),
      );
      if (ok) {
        setDrafts({});
        setExclusionDrafts({});
      }
    } finally {
      setSubmitting(false);
    }
  }
  function handleReviseClick() {
    if (!dirty || working || missingNote || exclusionError) return;
    if (exclusionDirty) {
      setConfirmOpen(true);
      return;
    }
    void submitRevise();
  }
  async function handleConfirm() {
    await submitRevise();
    setConfirmOpen(false);
  }

  return (
    <div>
      {(!page || page === 'review') && (
        <div>
          {snapshot.conflict && (
            <div id="ai-draft-conflict">
              <ConflictCard
                conflict={snapshot.conflict}
                drafts={exclusionDrafts}
                onChange={setExclusionDrafts}
                disabled={working}
                actionDetail={excludeAction?.detail}
              />
            </div>
          )}
          <PanelCard>
            <RuleReviewSection
              questions={questions}
              drafts={drafts}
              setDrafts={setDrafts}
              working={working}
              target={target}
              onSelectQuestion={selectQuestion}
              ruleRefs={ruleRefs}
            />
            {snapshot.parent_run_id && Array.isArray(snapshot.changes) && snapshot.changes.length > 0 && (
              <details className="text-xs text-text-secondary">
                <summary className="cursor-pointer">查看修改记录</summary>
                {snapshot.changes.join('；')}
              </details>
            )}
            <div className="sticky bottom-0 z-10 mt-3 flex flex-wrap items-center gap-2 border-t border-dark-border bg-dark-card py-3">
              {missingNote && (
                <span className="w-full text-xs text-amber-300">请补充业务说明，或选择暂不确定。</span>
              )}
              {exclusionError && (
                <span role="alert" className="w-full text-xs text-amber-300">
                  {exclusionError}
                </span>
              )}
              {sendsNotes && (
                <span className="w-full text-xs text-amber-300">
                  业务回答和原输入将发送至所选模型，请勿填写敏感信息。
                </span>
              )}
              {dirty && (
                <Btn
                  disabled={working}
                  onClick={() => {
                    setDrafts({});
                    setExclusionDrafts({});
                  }}
                >
                  撤销修改
                </Btn>
              )}
              <Btn
                variant="primary"
                disabled={!dirty || working || missingNote || !!exclusionError}
                onClick={handleReviseClick}
              >
                {submitting ? '提交中…' : '生成新稿'}
              </Btn>
              <Btn disabled={dirty || working} onClick={() => onCopySummary(buildSummaryText(snapshot))}>
                复制摘要
              </Btn>

              <Btn
                variant="ghost"
                title={exclusionDirty ? '已排除的公理不随改题继承，新稿将重新评估全部公理' : '参考资料需重新上传'}
                disabled={working}
                onClick={() => {
                  void onEditInput();
                }}
              >
                编辑原问题
              </Btn>
              {dirty && (
                <details className="text-xs text-amber-300">
                  <summary className="cursor-pointer">
                    已修改 {changes.length} 项，生成新稿或撤销后可下载
                  </summary>
                  <ul>
                    {changes.map((change, i) => (
                      <li key={i}>{change}</li>
                    ))}
                  </ul>
                </details>
              )}
            </div>
          </PanelCard>
          <Modal
            open={confirmOpen}
            title={<span style={{ color: '#fff' }}>确认排除冲突公理并生成新稿？</span>}
            okText="确认并生成新稿"
            cancelText="取消"
            confirmLoading={submitting}
            okButtonProps={{ disabled: working || !!exclusionError }}
            onOk={() => {
              void handleConfirm();
            }}
            onCancel={() => {
              if (!submitting) setConfirmOpen(false);
            }}
          >
            <div className="space-y-2 text-xs leading-relaxed text-text-secondary">
              <p>将排除以下公理并基于当前稿生成新稿；原稿保持不变：</p>
              <ul className="ml-4 list-disc space-y-1">
                {pendingExclusions.map(({ signature, reason, note, candidate, draft }) => (
                  <li key={signature}>
                    <span className="font-mono text-text-primary">{candidate?.text || signature}</span>
                    <span className="ml-1.5">
                      原因：{EXCLUSION_REASON_LABELS[reason || draft.reason] || reason || draft.reason || '未选'}
                    </span>
                    {note ? <span className="ml-1.5">说明：{note}</span> : null}
                  </li>
                ))}
              </ul>
              {lockedExclusions.length > 0 && (
                <p className="rounded border border-amber-500/40 bg-amber-500/10 px-2 py-1.5 text-amber-200">
                  {LOCKED_WARNING}
                </p>
              )}
            </div>
          </Modal>
        </div>
      )}
      {(!page || page === 'matrix') && (
        <div>
          <PanelCard>
            <div className="mb-3 flex flex-wrap items-center gap-2">
              {Array.from(groups, ([label, rows]) => (
                <button
                  key={label}
                  aria-pressed={filter === label}
                  onClick={() => setFilter(label)}
                  className="rounded-md px-2 py-1 text-xs text-text-secondary aria-pressed:bg-blue-500/15 aria-pressed:text-blue-400"
                >
                  {label} {rows.length}
                </button>
              ))}
              <input
                aria-label="搜索业务问题"
                placeholder="搜索题号或问题"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                className="ml-auto max-w-full rounded-md border border-dark-border bg-dark-card px-3 py-1 text-sm text-text-primary"
              />
            </div>
            {visible.length === 0 ? (
              <p className="text-xs text-text-muted">{questions.length ? '没有匹配的问题' : '（无题目）'}</p>
            ) : (
              visible.map((question) => (
                <div
                  key={question.id}
                  ref={(node) => {
                    questionRefs.current[question.id] = node;
                  }}
                >
                  <QuestionDetail
                    question={question}
                    open={Boolean(expanded[question.id])}
                    onToggle={(event) => {
                      const isOpen = event.currentTarget.open;
                      setExpanded((prev) =>
                        Boolean(prev[question.id]) === isOpen ? prev : { ...prev, [question.id]: isOpen },
                      );
                    }}
                  />
                </div>
              ))
            )}
          </PanelCard>
        </div>
      )}
    </div>
  );
}
