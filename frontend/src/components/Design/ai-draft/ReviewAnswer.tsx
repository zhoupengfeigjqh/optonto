import {
  choiceLabel,
  choicesFor,
  ruleChoice,
  ruleSupplement,
  ruleTitle,
  type RuleDrafts,
  type RuleDraft,
} from './model';
import type { Rule } from './types';

/** 开放问题直接作答。结构化选择只展示服务端校验过的选项。 */
export default function ReviewAnswer({
  rule,
  drafts,
  disabled,
  update,
}: {
  rule: Rule;
  drafts: RuleDrafts;
  disabled: boolean;
  update: (patch: Partial<RuleDraft>) => void;
}) {
  const choice = ruleChoice(rule, drafts);
  const note = ruleSupplement(rule, drafts);
  const open = rule.answer_type === 'open';
  const deferred = choice === 'uncertain' || choice === 'review';
  const title = ruleTitle(rule);
  const field = (
    <textarea
      rows={2}
      maxLength={1000}
      aria-label={`业务说明：${title}`}
      disabled={disabled}
      value={note}
      onChange={(e) =>
        update({
          supplement: e.target.value,
          choice: open ? (e.target.value ? 'explain' : rule.decision ? 'explain' : '') : choice,
        })
      }
      placeholder="请填写具体业务规则或例外情况"
      className="mt-2 block w-full rounded-md border border-dark-border bg-dark-card p-2 text-sm text-text-primary"
    />
  );
  return (
    <fieldset className="mt-2 min-w-0" disabled={disabled} aria-label={`${rule.question_id} ${title}`}>
      {open ? (
        <div className="flex flex-wrap items-center gap-3">
          <div className="min-w-[180px] flex-1">
            {deferred ? (
              <button type="button" className="text-blue-400" onClick={() => update({ choice: 'explain' })}>
                填写业务说明
              </button>
            ) : (
              field
            )}
          </div>
          <label className="flex items-center gap-1.5">
            <input
              type="checkbox"
              checked={deferred}
              onChange={(e) => update({ choice: e.target.checked ? 'uncertain' : note ? 'explain' : '' })}
            />
            暂不确定
          </label>
        </div>
      ) : (
        <>
          <div className="flex flex-wrap gap-2">
            {choicesFor(rule).map((code) => (
              <label
                key={code}
                className={`flex cursor-pointer items-center gap-1.5 rounded-md border px-3 py-2 ${code === choice ? 'border-blue-400 bg-blue-500/10 text-blue-300' : 'border-dark-border text-text-secondary'}`}
              >
                <input
                  type="radio"
                  className="accent-blue-400"
                  name={rule.rule_id}
                  checked={choice === code}
                  onChange={() => update({ choice: code })}
                />
                {choiceLabel(rule, code)}
              </label>
            ))}
          </div>
          {rule.answer_type === 'upper' && (
            <p className="mt-2 text-text-muted">只确认数量上限，不改变是否必填。</p>
          )}
          {rule.kind === 'clarification' &&
            choice &&
            !deferred &&
            (choice === 'explain' ? (
              field
            ) : (
              <details open={!!rule.supplement} className="mt-2 text-text-muted">
                <summary className="cursor-pointer">补充说明（可选）</summary>
                {field}
              </details>
            ))}
        </>
      )}
    </fieldset>
  );
}
