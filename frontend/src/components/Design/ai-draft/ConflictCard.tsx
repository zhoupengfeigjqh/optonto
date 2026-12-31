'use client';

/** 业务复核页的冲突公理人工排除卡片（原生控件、受控草稿、风险告知与校验提示）。 */
import {
  EXCLUSION_REASONS,
  LOCKED_WARNING,
  MAX_EXCLUSION_NOTE,
} from './constants';
import {
  conflictCandidates,
  draftFor,
  isLockedCandidate,
  selectedSignatures,
  setExclusionNote,
  setExclusionReason,
  setExclusionSelected,
  summarizeExclusionImpact,
  validateExclusionDraft,
  type ExclusionDrafts,
} from './revision-draft';
import { originLabel } from './ConflictSummary';
import { ToneTag } from './ui';
import type { Conflict } from './types';

export interface ConflictCardProps {
  conflict?: Conflict | null;
  drafts: ExclusionDrafts;
  onChange: (next: ExclusionDrafts) => void;
  disabled?: boolean;
  actionDetail?: string;
}

export default function ConflictCard({
  conflict,
  drafts,
  onChange,
  disabled = false,
  actionDetail,
}: ConflictCardProps) {
  if (!conflict) return null;
  const candidates = conflictCandidates(conflict);
  const groups = conflict.groups || [];
  const selected = selectedSignatures(conflict, drafts);
  const validation = validateExclusionDraft(conflict, drafts);
  const detail = conflict.detail?.trim();
  const hint = actionDetail || '可勾选下方公理并填写原因；系统不会替用户选择。';
  return (
    <section
      aria-label="冲突公理人工排除"
      className="mb-3 rounded-lg border border-amber-500/30 bg-amber-500/5 px-3 py-2.5 text-xs leading-relaxed text-text-secondary"
    >
      <div className="flex flex-wrap items-center gap-2">
        <b className="text-text-primary">冲突公理</b>
        {conflict.code && <ToneTag tone="red">{conflict.code}</ToneTag>}
        <ToneTag tone={conflict.complete ? 'yellow' : 'gray'}>
          {conflict.complete ? '已定位' : '未完整定位'}
        </ToneTag>
      </div>
      <p className="mt-1.5 text-[11.5px] text-text-muted">{hint}</p>
      {candidates.length === 0 ? (
        <div className="mt-2 text-amber-200">
          <p>{detail || '未能定位到可人工排除的约束公理。'}</p>
          <p className="mt-1 text-text-muted">可查看诊断信息，或编辑原问题后重新生成。</p>
        </div>
      ) : (
        <div className="mt-2 space-y-2">
          {candidates.map((candidate) => {
            const draft = draftFor(drafts, candidate.signature);
            const label = candidate.text || candidate.signature;
            const locked = isLockedCandidate(candidate);
            const checkboxId = `ai-draft-exclude-${candidate.signature}`;
            return (
              <div
                key={candidate.signature}
                className={`rounded-md border px-2.5 py-2 ${draft.selected ? 'border-blue-500/40 bg-blue-500/5' : 'border-dark-border bg-[#0e1520]'}`}
              >
                <div className="flex flex-wrap items-start gap-2">
                  <input
                    id={checkboxId}
                    type="checkbox"
                    aria-label={`排除公理 ${label}`}
                    checked={draft.selected}
                    disabled={disabled}
                    onChange={(event) =>
                      onChange(setExclusionSelected(drafts, candidate.signature, event.target.checked))
                    }
                    className="mt-0.5 h-3.5 w-3.5 accent-blue-500"
                  />
                  <label htmlFor={checkboxId} className="min-w-0 flex-1 break-words text-text-primary">
                    <span className="font-mono text-[11.5px]">{label}</span>
                  </label>
                  <span className="flex flex-wrap items-center gap-1">
                    {candidate.sources?.length ? (
                      <span className="text-[11px] text-text-muted">来源：{candidate.sources.join('、')}</span>
                    ) : null}
                    <ToneTag tone="gray">{originLabel(candidate.origin)}</ToneTag>
                    {locked && <ToneTag tone="red">已锁定</ToneTag>}
                  </span>
                </div>
                {locked && (
                  <p className="mt-1.5 rounded border border-amber-500/40 bg-amber-500/10 px-2 py-1 text-[11.5px] text-amber-200">
                    {LOCKED_WARNING}
                  </p>
                )}
                {draft.selected && (
                  <div className="mt-2 flex flex-wrap items-end gap-2">
                    <div>
                      <label
                        htmlFor={`ai-draft-reason-${candidate.signature}`}
                        className="mb-0.5 block text-[11px] text-text-muted"
                      >
                        排除原因
                      </label>
                      <select
                        id={`ai-draft-reason-${candidate.signature}`}
                        aria-label={`排除原因：${label}`}
                        value={draft.reason}
                        disabled={disabled}
                        onChange={(event) =>
                          onChange(setExclusionReason(drafts, candidate.signature, event.target.value))
                        }
                        className="min-w-[160px] rounded-md border border-dark-border bg-[#0b1017] px-2 py-1.5 text-xs text-text-primary outline-none focus:border-blue-500 disabled:opacity-50"
                      >
                        <option value="" disabled>
                          请选择排除原因
                        </option>
                        {EXCLUSION_REASONS.map((item) => (
                          <option key={item.key} value={item.key}>
                            {item.label}
                          </option>
                        ))}
                      </select>
                    </div>
                    <div className="min-w-[200px] flex-1">
                      <label
                        htmlFor={`ai-draft-note-${candidate.signature}`}
                        className="mb-0.5 block text-[11px] text-text-muted"
                      >
                        {draft.reason === 'other' ? '排除说明（必填）' : '排除说明（可选）'}
                      </label>
                      <input
                        id={`ai-draft-note-${candidate.signature}`}
                        aria-label={`排除说明：${label}`}
                        maxLength={MAX_EXCLUSION_NOTE}
                        value={draft.note}
                        disabled={disabled}
                        placeholder={
                          draft.reason === 'other' ? '必填：请说明排除该公理的理由' : '可选：补充说明'
                        }
                        onChange={(event) =>
                          onChange(setExclusionNote(drafts, candidate.signature, event.target.value))
                        }
                        className="w-full rounded-md border border-dark-border bg-[#0b1017] px-2 py-1.5 text-xs text-text-primary outline-none focus:border-blue-500 disabled:opacity-50"
                      />
                    </div>
                    {draft.reason === 'other' && !draft.note.trim() && (
                      <p className="w-full text-[11px] text-amber-300">
                        排除原因为「其他」时请填写说明
                      </p>
                    )}
                  </div>
                )}
              </div>
            );
          })}
          <p className="text-[11.5px] text-text-secondary">
            已选 {selected.length} 条公理。{summarizeExclusionImpact(conflict, drafts)}
          </p>
          {validation && (
            <p role="alert" className="text-[11.5px] text-amber-300">
              {validation}
            </p>
          )}
        </div>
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
