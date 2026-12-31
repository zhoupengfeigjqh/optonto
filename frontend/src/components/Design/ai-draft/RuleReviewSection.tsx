'use client';

/** 业务规则审阅区（按必须/建议/可选分组）：受控 drafts 与更新回调，供 ReviewPanel 复用。 */
import { useMemo, type MutableRefObject } from 'react';
import ReviewAnswer from './ReviewAnswer';
import { choiceLabel, choicesFor, isPendingRule, reviewLabels, reviewGroup, isRuleDirty, ruleTitle, ruleChoice, ruleSupplement, setRuleDraft, sortedRuleRows, type RuleDrafts } from './model';
import { ToneTag } from './ui';
import type { Question, Rule } from './types';

export function ruleNote(rule: Rule, draftChoice: string): string {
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

export interface RuleReviewSectionProps {
  questions: Question[];
  drafts: RuleDrafts;
  setDrafts: (updater: (prev: RuleDrafts) => RuleDrafts) => void;
  working: boolean;
  target?: { id: string };
  onSelectQuestion: (id: string) => void;
  ruleRefs?: MutableRefObject<Record<string, HTMLDivElement | null>>;
}

export default function RuleReviewSection({
  questions,
  drafts,
  setDrafts,
  working,
  target,
  onSelectQuestion,
  ruleRefs,
}: RuleReviewSectionProps) {
  const ruleRows = useMemo(() => sortedRuleRows(questions), [questions]);
  const sections = useMemo(() => {
    if (!ruleRows.some(({ rule }) => rule.priority)) return [{ key: 'legacy', rows: ruleRows, title: '' }];
    return Object.entries(reviewLabels)
      .map(([key, title]) => ({ key, title, rows: ruleRows.filter(({ rule }) => reviewGroup(rule) === key) }))
      .filter((group) => group.rows.length);
  }, [ruleRows]);

  return (
    <div>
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
                if (ruleRefs) ruleRefs.current[rule.rule_id] = node;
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
                    onClick={() => onSelectQuestion(id)}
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
    </div>
  );
}
