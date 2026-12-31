import { checksInMode, latestChecks, fmtDur, checkKindLabel } from './format';
import { EXCLUSION_REASON_LABELS, TOOL_LABELS } from './constants';
import { reviewState, ruleTitle, reviewLabels } from './model';

import type { Action, Snapshot } from './types';

import type { Page } from './workspacePages';
export default function ReportOverview({
  snapshot: s,
  go,
}: {
  snapshot: Snapshot;
  go: (page: Page, id?: string) => void;
}) {
  const questions = s.questions ?? [],
    graph = s.preview;
  const count = (state: string) => questions.filter((q) => q.coverage?.state === state).length;
  const covered = count('covered'),
    partial = count('partial'),
    missing = count('missing');
  const unknown = questions.length - covered - partial - missing;
  const latest = latestChecks(s.checks);
  const required = new Set(s.mandatory_tools ?? ['syntax_check', 'tbox_guard', 'hermit_consistency']);
  const tasks = questions
    .map((q) => ({ q, ...reviewState(q) }))
    .filter((t) => t.pending.length || t.issues.length);
  const toolsInMode = checksInMode(s.mode);
  const stats = [
    ['本体类', graph?.nodes.length],
    ['对象属性', graph?.objectCount],
    ['数据属性', graph?.dataCount],
    ['公理', s.stats?.axiom_count],
  ];
  const ok = s.status === 'succeeded';
  const actions = Array.isArray(s.actions) ? s.actions : null;
  const exclusions = s.exclusions ?? [];
  const failedTests = questions.filter((q) => q.effective_tests?.state === 'failed');
  const checkIssues = toolsInMode.filter((t) => latest[t.key] && latest[t.key].kind !== 'pass');
  const actionTarget = (action: Action) => {
    if (action.kind === 'decide') return action.rule_id ? () => go('review', action.rule_id) : undefined;
    if (action.kind === 'exclude_axiom') return () => go('review', 'conflict');
    if (action.kind === 'edit_question') {
      const qid = action.question_ids?.[0];
      return () => go('matrix', qid);
    }
    return undefined;
  };
  const actionLabel: Record<string, string> = {
    decide: '去确认 ›',
    exclude_axiom: '去处理冲突 ›',
    edit_question: '查看原题 ›',
  };
  return (
    <article className="space-y-4 text-sm text-text-secondary">
      {graph && (
        <div className="grid grid-cols-2 rounded-lg bg-[#0e1520] py-3 text-center md:grid-cols-4">
          {stats.map(([label, n]) => (
            <div key={label}>
              <strong className="block text-xl text-text-primary">{n ?? '—'}</strong>
              {label}
            </div>
          ))}
        </div>
      )}
      {s.revision?.kind === 'exclusions' && (
        <p className="rounded-lg border border-blue-500/30 bg-blue-500/10 px-3 py-2 text-xs text-blue-200">
          确定性修订：复用原稿产物与零模型调用（来源 {s.revision.source_run_id || '—'}）
        </p>
      )}
      <div className="grid gap-6 md:grid-cols-2">
        <section>
          <b className="text-text-primary">业务问题覆盖</b>
          {questions.length > 0 && ok ? (
            <>
              <button className="float-right text-blue-400" onClick={() => go('matrix')}>
                逐题审阅 ›
              </button>
              <p className="mt-2">
                完整覆盖 {covered} / {questions.length} 题
              </p>
              <div className="my-2 flex h-2 overflow-hidden rounded bg-slate-700">
                {[covered, partial, missing].map((n, i) => (
                  <div
                    key={i}
                    className={['bg-emerald-400', 'bg-amber-400', 'bg-red-400'][i]}
                    style={{ width: (n / questions.length) * 100 + '%' }}
                  />
                ))}
              </div>
              {[
                partial && '部分覆盖 ' + partial,
                missing && '未覆盖 ' + missing,
                unknown && '未知 ' + unknown,
              ]
                .filter(Boolean)
                .join(' · ')}
            </>
          ) : (
            <p>暂无完整评估</p>
          )}
        </section>
        <section>
          <button className="float-right text-blue-400" onClick={() => go('quality')}>
            检查详情 ›
          </button>
          <b className="text-text-primary">质量检查</b>
          {toolsInMode.length > 0 && toolsInMode.every((t) => latest[t.key]?.kind === 'pass') ? (
            <p className="mt-2">
              {toolsInMode.length}/{toolsInMode.length} 通过
            </p>
          ) : (
            [true, false].map((must) => {
              const tools = toolsInMode.filter((t) => required.has(t.key) === must);
              if (!tools.length) return null;
              return (
                <p key={String(must)} className="mt-2">
                  {must ? '必要' : '辅助'}检查 · {tools.filter((t) => latest[t.key]?.kind === 'pass').length}/
                  {tools.length} 通过
                  {tools
                    .filter((t) => latest[t.key]?.kind !== 'pass')
                    .map((t) => (
                      <span key={t.key} className="ml-2 text-amber-300">
                        {t.label} {latest[t.key] ? checkKindLabel(latest[t.key].kind) : '无记录'}
                      </span>
                    ))}
                </p>
              );
            })
          )}
        </section>
      </div>
      {actions ? (
        actions.length > 0 && (
          <div className="border-t border-dark-border pt-3">
            <b>未决问题与下一步 · {actions.length}</b>
            {actions.map((action, index) => {
              const target = actionTarget(action);
              return (
                <div
                  key={action.action_id || index}
                  className="space-y-1 border-b border-dark-border py-2.5 last:border-0"
                >
                  <p className="text-text-primary">{action.title}</p>
                  {action.detail && <p>{action.detail}</p>}
                  {target && (
                    <button className="text-blue-400" onClick={target}>
                      {actionLabel[action.kind] || '前往处理 ›'}
                    </button>
                  )}
                </div>
              );
            })}
          </div>
        )
      ) : (
        ok &&
        tasks.length > 0 && (
          <div className="border-t border-dark-border pt-3">
            <b>待处理事项 · {tasks.length} 题</b>
            {tasks.map(({ q, issues, pending }) => (
              <div key={q.id} className="space-y-2 border-b border-dark-border py-3 last:border-0">
                <p className="text-text-primary">
                  {q.id}　{q.text}
                </p>
                {issues.length > 0 && (
                  <div className="flex justify-between gap-3">
                    <span>{issues.join(' · ')}</span>
                    <button className="shrink-0 text-blue-400" onClick={() => go('matrix', q.id)}>
                      查看原题 ›
                    </button>
                  </div>
                )}
                {pending.length > 0 && (
                  <details open={pending.length === 1}>
                    <summary className="cursor-pointer text-amber-300">{pending.length} 项规则待确认</summary>
                    {pending.map((rule) => (
                      <div key={rule.rule_id} className="flex justify-between gap-3">
                        <span>
                          {rule.priority && reviewLabels[rule.priority] + ' · '}
                          {ruleTitle(rule)}
                        </span>
                        <button className="shrink-0 text-blue-400" onClick={() => go('review', rule.rule_id)}>
                          确认规则 ›
                        </button>
                      </div>
                    ))}
                  </details>
                )}
              </div>
            ))}
          </div>
        )
      )}
      {exclusions.length > 0 && (
        <div className="border-t border-dark-border pt-3">
          <b className="text-text-primary">事后修改记录</b>
          <table className="mt-2 w-full table-auto border-collapse text-xs">
            <thead>
              <tr className="border-b border-dark-border text-left text-text-muted">
                <th className="py-1.5 pr-2">公理</th>
                <th className="py-1.5 pr-2">原因</th>
                <th className="py-1.5 pr-2">说明</th>
                <th className="py-1.5 pr-2">状态</th>
              </tr>
            </thead>
            <tbody>
              {exclusions.map((item, index) => (
                <tr key={item.signature || index} className="border-b border-dark-border last:border-0">
                  <td className="py-1.5 pr-2 font-mono text-text-primary">{item.text || item.signature}</td>
                  <td className="py-1.5 pr-2">
                    {EXCLUSION_REASON_LABELS[item.reason || ''] || item.reason || '—'}
                  </td>
                  <td className="py-1.5 pr-2">{item.note || '—'}</td>
                  <td className="py-1.5 pr-2">{item.applied ? '已生效' : '未生效'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {!ok && (
        <button className="text-blue-400" onClick={() => go('process')}>
          查看生成日志 ›
        </button>
      )}
      <details>
        <summary className="cursor-pointer">诊断信息</summary>
        <div className="mt-1 space-y-1 text-xs">
          <p>
            覆盖：完整 {covered} · 部分 {partial} · 未覆盖 {missing} · 未评估 {unknown}
          </p>
          <p>
            测试：{failedTests.length ? `${failedTests.length} 题未通过（${failedTests.map((q) => q.id).join('、')}）` : '无未通过'}
          </p>
          <p>
            检查：
            {checkIssues.length
              ? checkIssues
                  .map((t) => `${TOOL_LABELS[t.key] || t.key} ${checkKindLabel(latest[t.key].kind)}`)
                  .join('、')
              : '当前模式检查均通过或无记录'}
          </p>
          {!!s.warnings?.length && <p>运行提示：{s.warnings.join('；')}</p>}
          {!!s.flags?.length && <p>标记：{s.flags.join('、')}</p>}
          {s.error?.message && <p>失败原因：{s.error.message}</p>}
        </div>
      </details>
      <details>
        <summary className="cursor-pointer">技术详情</summary>模型 {s.model || '—'} · 耗时{' '}
        {fmtDur(s.stats?.elapsed_ms)} · 自动修正 {s.stats?.corrections ?? '—'} 次 · 原子问题{' '}
        {s.stats?.atomic_cq_count ?? '—'} 条 · 测试 {s.stats?.test_count ?? '—'} 项
        <p>结构统计来自交付文件，公理数量取自引擎统计。业务覆盖不代表逻辑验证通过。</p>
      </details>
    </article>
  );
}
