'use client';

/** 结果审阅区：业务待确认项（选择/补充）、本体结构图、逐题来源与验证，以及生成新稿/复制摘要。 */
import { useEffect, useMemo, useRef, useState, type SyntheticEvent } from 'react';
import ReviewAnswer from './ReviewAnswer';
import { QUESTION_AXES } from './constants';
import {
  buildDecisions,
  choiceLabel,
  choicesFor,
  reviewState,
  describeChanges,
  hasDirtyRules,
  isPendingRule,
  reviewLabels,
  reviewGroup,
  isRuleDirty,
  ruleTitle,
  ruleChoice,
  ruleSupplement,
  setRuleDraft,
  sortedRuleRows,
  termText,
  type RuleDrafts,
} from './model';
import { buildSummaryText, claroLabel } from './format';

import { Btn, PanelCard, ToneTag } from './ui';
import type { Decision, Question, Rule, Snapshot } from './types';

interface ReviewPanelProps {
  onLocate?: (id: string) => void;
  page?: string;
  target?: { id: string };
  snapshot: Snapshot;
  busy: boolean;
  onRevise: (decisions: Decision[]) => Promise<boolean>;
  onEditInput: () => void | Promise<void>;
  onCopySummary: (text: string) => void;
  onDirtyChange?: (dirty: boolean) => void;
}

function AxisTags({ question }: { question: Question }) {
  const statuses = (question.statuses || {}) as Record<string, boolean | undefined>;
  return (
    <span className="inline-flex flex-wrap gap-1">
      {QUESTION_AXES.map((axis) => {
        const on = Boolean(statuses[axis.key]);
        return (
          <ToneTag
            key={axis.key}
            tone={on ? (axis.key === 'pending_confirmation' ? 'yellow' : 'green') : 'gray'}
          >
            {on ? `${axis.key === 'pending_confirmation' ? '•' : '✓'} ${axis.label}` : `— ${axis.off}`}
          </ToneTag>
        );
      })}
    </span>
  );
}

function ruleNote(rule: Rule, draftChoice: string): string {
  if (draftChoice === 'review' || draftChoice === 'uncertain') {
    return rule.kind === 'clarification'
      ? '暂不确定：保留澄清问题待确认，不写入对应关系'
      : '暂不确定：保留原问题与已知关系，不追加最低数量限制';
  }
  if (draftChoice === 'optional') return '允许暂时没有：不添加最低数量限制（需用户明确确认）';
  if (draftChoice === 'required') return '每张至少一个：写入最低数量约束';
  if (draftChoice === 'confirm') return '确认澄清项（有对齐关系时写入 OWL）';
  if (draftChoice === 'deny') return '否认澄清项：不写入对应关系';
  return rule.kind === 'clarification'
    ? '当前稿未处理该澄清项（待用户确认，未写入关系）'
    : '当前稿只保留关系、未加最低数量限制（AI 推断默认，尚未经用户确认）';
}

function QuestionDetail({
  question,
  open,
  onToggle,
}: {
  question: Question;
  open: boolean;
  onToggle: (event: SyntheticEvent<HTMLDetailsElement>) => void;
}) {
  const { pending, failed } = reviewState(question);
  const coverage =
    ({ covered: '完整覆盖', partial: '部分覆盖', missing: '未覆盖' } as Record<string, string>)[
      question.coverage?.state ?? ''
    ] || '覆盖未知';
  const tests = question.effective_tests?.tests || [];
  const axioms = question.axioms_written || [];
  return (
    <details
      id={`ai-draft-q-${question.id}`}
      open={open}
      onToggle={onToggle}
      className="mb-2 rounded-lg border border-dark-border bg-[#0e1520] last:mb-0"
    >
      <summary className="flex cursor-pointer flex-wrap items-center gap-2 px-3 py-2.5 text-xs text-text-primary">
        <span className="font-mono text-[11px] text-blue-400">{question.id}</span>
        <span className="min-w-0 flex-1 break-words">{question.text}</span>
        <ToneTag tone={coverage === '完整覆盖' ? 'green' : 'gray'}>{coverage}</ToneTag>
        {!!pending.length && <ToneTag tone="yellow">{pending.length} 项待确认</ToneTag>}
        {failed && <ToneTag tone="yellow">测试未通过</ToneTag>}
        <span className="text-blue-400">{open ? '⌃' : '›'}</span>
      </summary>
      {open && (
        <div className="space-y-2 border-t border-dark-border px-3 py-2.5 text-[11.5px] leading-relaxed text-text-secondary">
          <div>
            <AxisTags question={question} />
          </div>
          {!!question.atoms?.length &&
            (question.atoms.length > 1 || question.atoms[0].text !== question.text) && (
              <div>
                <span className="font-semibold text-text-primary">问题拆解</span>
                <ul className="ml-4 mt-0.5 list-disc space-y-0.5">
                  {(question.atoms || []).map((atom) => (
                    <li key={atom.id}>
                      <span className="font-mono text-[11px] text-blue-400">{atom.id}</span> {atom.text}
                    </li>
                  ))}
                </ul>
                <details className="mt-1">
                  <summary className="cursor-pointer text-blue-400">查看拆解依据</summary>
                  {question.atoms.map(atom => (
                    <p key={atom.id}>
                      {atom.id} · {atom.question_type === 'specification' ? '建模说明' : '领域问题'} · {claroLabel(atom)}
                    </p>
                  ))}
                </details>
              </div>
            )}
          <div>
            <span className="font-semibold text-text-primary">相关术语：</span>
            {termText(question)}
          </div>
          {question.decision_text && question.decision_text !== '无用户确认的变更' && (
            <div>已确认规则　{question.decision_text}</div>
          )}
          {axioms.length > 0 && (
            <details>
              <summary className="cursor-pointer text-blue-400">
                建模规则 · OWL 公理（{axioms.length}）
              </summary>

              <ul className="ml-4 mt-0.5 list-disc space-y-0.5">
                {axioms.map((item, index) => (
                  <li key={item.axiom_id || index}>
                    <span className="font-mono text-[11px] text-text-primary">{item.text}</span>
                    <span className="ml-1.5 text-text-muted">
                      （依据：{item.origin_label || item.origin || '来源未记录'}
                      {item.rationale ? `；理由：${item.rationale}` : ''}）
                    </span>
                  </li>
                ))}
              </ul>
            </details>
          )}
          <div>
            <span className="font-semibold text-text-primary">覆盖情况：</span>
            {question.coverage?.summary || '未评估'}
            {question.pending_items?.length ? (
              <div className="mt-0.5 text-amber-200">待确认项：{question.pending_items.join('；')}</div>
            ) : null}
          </div>
          <div>
            <span className="font-semibold text-text-primary">测试结果：</span>
            {question.effective_tests?.summary || '未执行'}
            {tests.length > 0 && (
              <ul className="ml-4 mt-0.5 list-disc space-y-0.5">
                {tests.map((test, index) => (
                  <li key={test.test_id || index}>
                    <code className="text-[11px] text-text-primary">{test.expression}</code>
                    <span className="ml-1.5">→ {test.verdict || test.outcome || 'not_executed'}</span>
                    {test.reason && <span className="ml-1 text-text-muted">（{test.reason}）</span>}
                  </li>
                ))}
              </ul>
            )}
          </div>
          <div>
            <span className="font-semibold text-text-primary">验证范围：</span>
            {question.verification_scope || '—'}
          </div>
        </div>
      )}
    </details>
  );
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
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});
  const [submitting, setSubmitting] = useState(false);
  const ruleRefs = useRef<Record<string, HTMLDivElement | null>>({});
  const questionRefs = useRef<Record<string, HTMLDivElement | null>>({});

  const ruleRows = useMemo(() => sortedRuleRows(questions), [questions]);

  const dirty = hasDirtyRules(questions, drafts);
  const changes = useMemo(
    () => (dirty ? describeChanges(questions, drafts) : []),
    [dirty, questions, drafts],
  );
  const sections = useMemo(() => {
    if (!ruleRows.some(({ rule }) => rule.priority)) return [{ key: 'legacy', rows: ruleRows, title: '' }];
    return Object.entries(reviewLabels)
      .map(([key, title]) => ({ key, title, rows: ruleRows.filter(({ rule }) => reviewGroup(rule) === key) }))
      .filter((group) => group.rows.length);
  }, [ruleRows]);
  const missingNote = ruleRows.some(
    ({ rule }) => ruleChoice(rule, drafts) === 'explain' && !ruleSupplement(rule, drafts).trim(),
  );
  const sendsNotes = ruleRows.some(
    ({ rule }) =>
      isRuleDirty(rule, drafts) &&
      rule.answer_type &&
      !['uncertain', 'review'].includes(ruleChoice(rule, drafts)) &&
      (!!ruleSupplement(rule, drafts).trim() ||
        rule.answer_type === 'semantic' ||
        (rule.kind === 'clarification' && !rule.target)),
  );
  const [search, setSearch] = useState('');
  const [filter, setFilter] = useState('全部');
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

  useEffect(() => {
    onDirtyChange?.(dirty);
  }, [dirty, onDirtyChange]);

  useEffect(() => {
    if (!target) return;
    if (page === 'review') {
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
  async function handleRevise() {
    if (!dirty || working || missingNote) return;
    setSubmitting(true);
    try {
      const ok = await onRevise(buildDecisions(questions, drafts));
      if (ok) setDrafts({});
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div>
      {(!page || page === 'review') && (
        <div>
          <PanelCard>
            {ruleRows.length === 0 && <p className="mb-2.5 text-xs text-text-muted">暂无待确认事项</p>}
            {sections.map(({ key, title, rows }) => {
              const content = rows.map(({ rule, question }) => {
                const pending = isPendingRule(rule);
                const value = ruleChoice(rule, drafts);
                const rowDirty = isRuleDirty(rule, drafts);
                return (
                  <div
                    key={rule.rule_id}
                    ref={(node) => {
                      ruleRefs.current[rule.rule_id] = node;
                    }}
                    className={`${target?.id === rule.rule_id ? 'ring-1 ring-blue-400' : ''} mb-2.5 scroll-mb-28 rounded-lg border px-3 py-2.5 text-xs last:mb-0 ${pending ? 'border-amber-500/30 bg-amber-500/5' : 'border-dark-border bg-[#0e1520]'}`}
                  >
                    <div className="flex flex-wrap items-center gap-2">
                      {!rule.priority && (
                        <ToneTag tone={pending ? 'yellow' : 'green'}>{pending ? '待确认' : '已确认'}</ToneTag>
                      )}
                      {(rule.related_ids?.length ? rule.related_ids : [question.id]).map((id) => (
                        <button
                          key={id}
                          type="button"
                          className="font-mono text-blue-400 hover:underline"
                          aria-label={`定位原题 ${id}`}
                          onClick={() => selectQuestion(id)}
                        >
                          {id}
                        </button>
                      ))}
                      <span className="font-medium text-text-primary">{ruleTitle(rule)}</span>
                      {rowDirty && <ToneTag tone="yellow">已修改</ToneTag>}
                    </div>
                    {rule.kind === 'clarification' &&
                      (!rule.answer_type || rule.answer_type === 'relation') &&
                      rule.proposal?.subject_label && (
                        <p className="mt-1 text-[11.5px] text-text-muted">
                          涉及关系（AI 提议，确认后才写入）：{rule.proposal.subject_label} →{' '}
                          {rule.proposal.predicate_label} → {rule.proposal.object_label}
                        </p>
                      )}
                    {rule.binding_error && <p className="text-amber-300">{rule.binding_error}</p>}
                    {rule.target && rule.answer_type !== 'relation' && (
                      <p className="mt-1 text-text-muted">
                        {rule.target.subject_label} → {rule.target.predicate_label} →{' '}
                        {rule.target.object_label}
                      </p>
                    )}
                    {!rule.priority && (
                      <p className="mt-1 text-[11.5px] text-text-muted">
                        原题：{rule.question_text || question.text}
                        {' · '}
                        {rule.decision
                          ? `当前选择：${choiceLabel(rule, rule.decision)}（用户确认）`
                          : '当前：待用户确认'}
                      </p>
                    )}
                    {rule.answer_type ? (
                      <ReviewAnswer
                        rule={rule}
                        drafts={drafts}
                        disabled={working}
                        update={(patch) => setDrafts((prev) => setRuleDraft(prev, rule, patch))}
                      />
                    ) : (
                      <div className="mt-2 flex flex-wrap items-end gap-2">
                        <div>
                          <label
                            htmlFor={`ai-draft-rule-${rule.rule_id}`}
                            className="mb-0.5 block text-[11px] text-text-muted"
                          >
                            确认结论
                          </label>
                          <select
                            id={`ai-draft-rule-${rule.rule_id}`}
                            aria-label={`${rule.question_id} ${rule.question ? ruleTitle(rule) : '规则确认'}`}
                            value={value}
                            disabled={working}
                            onChange={(event) =>
                              setDrafts((prev) => setRuleDraft(prev, rule, { choice: event.target.value }))
                            }
                            className="min-w-[200px] rounded-md border border-dark-border bg-[#0b1017] px-2 py-1.5 text-xs text-text-primary outline-none focus:border-blue-500 disabled:opacity-50"
                          >
                            {value === '' && (
                              <option value="" disabled>
                                请选择确认结论
                              </option>
                            )}
                            {choicesFor(rule).map((choice) => (
                              <option key={choice} value={choice}>
                                {choiceLabel(rule, choice)}
                              </option>
                            ))}
                          </select>
                        </div>
                        {rule.kind === 'clarification' && (
                          <div className="min-w-[220px] flex-1">
                            <label
                              htmlFor={`ai-draft-supp-${rule.rule_id}`}
                              className="mb-0.5 block text-[11px] text-text-muted"
                            >
                              {value === 'explain' ? '业务说明（必填）' : '补充说明（可选）'}
                            </label>
                            <input
                              id={`ai-draft-supp-${rule.rule_id}`}
                              aria-label={`补充说明：${rule.question || rule.question_id}`}
                              maxLength={1000}
                              value={ruleSupplement(rule, drafts)}
                              disabled={working || value === '' || value === 'uncertain'}
                              onChange={(event) =>
                                setDrafts((prev) =>
                                  setRuleDraft(prev, rule, { supplement: event.target.value }),
                                )
                              }
                              placeholder="请说明具体业务规则或例外情况"
                              className="w-full rounded-md border border-dark-border bg-[#0b1017] px-2 py-1.5 text-xs text-text-primary outline-none focus:border-blue-500 disabled:opacity-50"
                            />
                          </div>
                        )}
                      </div>
                    )}
                    {!rule.answer_type && (
                      <p className="mt-1.5 text-[11px] text-text-muted">{ruleNote(rule, value)}</p>
                    )}
                  </div>
                );
              });
              if (!title) return <div key={key}>{content}</div>;
              return (
                <details
                  key={key}
                  open={
                    key === 'required' ||
                    (key === 'recommended' && !sections.some((section) => section.key === 'required'))
                  }
                  className="mb-3"
                >
                  <summary className="cursor-pointer rounded-md bg-[#101722] p-3 text-sm text-text-primary">
                    {title} · {rows.length}
                    {key === 'optional' && (
                      <span className="ml-3 text-xs text-text-muted">默认不限制最低数量</span>
                    )}
                    {key === 'required' && (
                      <span className="ml-3 text-xs text-text-muted">未确认前不采用该约束</span>
                    )}
                  </summary>
                  <div className="pt-2">{content}</div>
                </details>
              );
            })}
            {ruleRows.length > 0 && !ruleRows.some(({ rule }) => rule.priority) && (
              <p className="mt-2 text-[11px] leading-relaxed text-text-muted">
                「允许暂时没有」会明确允许关系为空。「暂不确定」保留未决问题和已有强制规则。
              </p>
            )}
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
              {sendsNotes && (
                <span className="w-full text-xs text-amber-300">
                  业务回答和原输入将发送至所选模型，请勿填写敏感信息。
                </span>
              )}
              {dirty && (
                <Btn disabled={working} onClick={() => setDrafts({})}>
                  撤销修改
                </Btn>
              )}
              <Btn variant="primary" disabled={!dirty || working || missingNote} onClick={handleRevise}>
                {submitting ? '提交中…' : '生成新稿'}
              </Btn>
              <Btn disabled={dirty || working} onClick={() => onCopySummary(buildSummaryText(snapshot))}>
                复制摘要
              </Btn>

              <Btn
                variant="ghost"
                title="参考资料需重新上传"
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
