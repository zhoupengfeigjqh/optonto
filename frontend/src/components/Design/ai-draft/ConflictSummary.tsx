'use client';

/** 质量检查页只读冲突块：冲突码、候选公理、来源/锁定标记、组提示与未定位降级。 */
import { LOCKED_ORIGINS } from './constants';
import { conflictCandidates } from './revision-draft';
import { Btn, ToneTag } from './ui';
import type { Conflict } from './types';

export function originLabel(origin?: string): string {
  if (origin === 'user_question') return '原文强制要求';
  if (origin === 'user_confirmed') return '用户确认';
  if (origin === 'ai_inferred') return 'AI 推断';
  return origin || '来源未记录';
}

export function isLockedOrigin(origin?: string): boolean {
  return LOCKED_ORIGINS.includes(origin || '');
}

export default function ConflictSummary({
  conflict,
  onGoReview,
}: {
  conflict?: Conflict | null;
  onGoReview?: () => void;
}) {
  if (!conflict) return null;
  const candidates = conflictCandidates(conflict);
  const groups = conflict.groups || [];
  const detail = conflict.detail?.trim();
  return (
    <section
      aria-label="冲突公理定位"
      className="mb-3 rounded-lg border border-red-500/30 bg-red-500/5 px-3 py-2.5 text-xs leading-relaxed text-text-secondary"
    >
      <div className="flex flex-wrap items-center gap-2">
        <b className="text-text-primary">冲突公理定位</b>
        {conflict.code && <ToneTag tone="red">{conflict.code}</ToneTag>}
        <ToneTag tone={conflict.complete ? 'yellow' : 'gray'}>
          {conflict.complete ? '已定位' : '未完整定位'}
        </ToneTag>
        {onGoReview && (
          <Btn size="sm" variant="ghost" className="ml-auto" onClick={onGoReview}>
            去业务复核处理
          </Btn>
        )}
      </div>
      {candidates.length > 0 ? (
        <ul className="ml-4 mt-2 list-disc space-y-1">
          {candidates.map((item) => (
            <li key={item.signature}>
              <span className="font-mono text-[11px] text-text-primary">{item.text || item.signature}</span>
              {item.sources?.length ? (
                <span className="ml-1.5 text-text-muted">来源：{item.sources.join('、')}</span>
              ) : null}
              <span className="ml-1.5">
                <ToneTag tone="gray">{originLabel(item.origin)}</ToneTag>
              </span>
              {(item.locked || isLockedOrigin(item.origin)) && (
                <span className="ml-1.5">
                  <ToneTag tone="red">已锁定</ToneTag>
                </span>
              )}
            </li>
          ))}
        </ul>
      ) : (
        <p className="mt-2 text-amber-200">
          {detail || '未能定位到可人工排除的约束公理。'}
          <span className="ml-1 text-text-muted">可查看诊断信息，或修改原问题后重新生成。</span>
        </p>
      )}
      {groups.length > 0 && (
        <div className="mt-2 text-[11.5px] text-amber-200">
          {groups.map((group, index) => (
            <p key={group.group_id || index}>
              冲突组 {group.group_id || index + 1}：
              {(group.axioms || []).map((item) => item.text || item.signature).join('；')}
            </p>
          ))}
        </div>
      )}
      {candidates.length > 0 && detail && <p className="mt-1.5 text-[11.5px] text-text-muted">{detail}</p>}
    </section>
  );
}
