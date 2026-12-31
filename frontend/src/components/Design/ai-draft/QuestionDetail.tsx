'use client';

/** 逐题审阅卡片（矩阵页）：问题拆解、术语、公理、人工排除、覆盖与测试。 */
import { type SyntheticEvent } from 'react';
import { EXCLUSION_REASON_LABELS, QUESTION_AXES } from './constants';
import { reviewState, termText } from './model';
import { claroLabel } from './format';
import { ToneTag } from './ui';
import type { Question } from './types';

export function AxisTags({ question }: { question: Question }) {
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

export default function QuestionDetail({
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
  const exclusions = question.exclusions || [];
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
          {exclusions.length > 0 && (
            <div>
              <span className="flex flex-wrap items-center gap-1.5 font-semibold text-text-primary">
                <ToneTag tone="red">人工排除</ToneTag>
                {exclusions.length} 条
              </span>
              <ul className="ml-4 mt-0.5 list-disc space-y-0.5">
                {exclusions.map((item) => (
                  <li key={item.signature}>
                    <span className="font-mono text-[11px] text-text-primary">{item.text || item.signature}</span>
                    <span className="ml-1.5 text-text-muted">
                      （原因：{EXCLUSION_REASON_LABELS[item.reason || ''] || item.reason || '未记录'}
                      {item.note ? `；说明：${item.note}` : ''}）
                    </span>
                  </li>
                ))}
              </ul>
            </div>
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
