'use client';

/** 任务工作区头部：任务标识、状态、参数、操作按钮。 */
import { fmtDateTime, isActiveStatus, modeLabel, modeTagClass, providerLabel } from './format';
import { Btn, ToneTag } from './ui';
import type { Snapshot } from './types';

interface RunHeaderProps {
  snapshot: Snapshot;
  busy: boolean;
  onRerun: () => void;
  onCancel: () => void;
  onDelete: () => void;
}

export default function RunHeader({ snapshot, busy, onRerun, onCancel, onDelete }: RunHeaderProps) {
  const active = isActiveStatus(snapshot.status);
  const legacy = Boolean(snapshot.legacy);
  const title = snapshot.topic || snapshot.questions?.[0]?.text || snapshot.run_id;
  const created = fmtDateTime(
    snapshot.created_at || (snapshot.timestamp ? new Date(snapshot.timestamp).toISOString() : ''),
  );
  const finished = fmtDateTime(snapshot.finished_at);
  return (
    <div className="mb-3 flex flex-wrap items-start justify-between gap-3">
      <div className="min-w-0">
        <h1 className="flex flex-wrap items-center gap-2 break-words text-lg font-semibold text-text-primary">
          <span className="min-w-0 break-words">{title}</span>
          {snapshot.parent_run_id && (
            <ToneTag big tone="yellow">
              修改稿
            </ToneTag>
          )}
          {snapshot.rerun_of && (
            <ToneTag big tone="gray">
              再次生成
            </ToneTag>
          )}
          {legacy && (
            <ToneTag big tone="gray">
              旧版只读
            </ToneTag>
          )}
        </h1>
        <details className="mt-1 text-xs text-text-secondary">
          <summary className="cursor-pointer">任务详情 · {created}</summary>
          <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11.5px] text-text-muted">
            <span>
              {created}
              {finished ? ` → ${finished}` : ''}
            </span>
            <span>
              任务：<code className="font-mono text-text-secondary">{snapshot.run_id}</code>
            </span>
            <span>
              模式：<ToneTag tone={modeTagClass(snapshot.mode)}>{modeLabel(snapshot.mode)}</ToneTag>
            </span>
            {snapshot.provider && <span>提供方：{providerLabel(snapshot.provider)}</span>}
            {snapshot.model && (
              <span>
                模型：<code className="font-mono text-text-secondary">{snapshot.model}</code>
              </span>
            )}
            {snapshot.base_uri && (
              <span>
                Base URI：<code className="font-mono text-text-secondary">{snapshot.base_uri}</code>
              </span>
            )}
            {snapshot.parent_run_id && (
              <span>
                来源初稿：<code className="font-mono text-text-secondary">{snapshot.parent_run_id}</code>
              </span>
            )}
            {snapshot.rerun_of && (
              <span>
                来源任务：<code className="font-mono text-text-secondary">{snapshot.rerun_of}</code>
              </span>
            )}
          </div>
        </details>
      </div>
      <div className="flex flex-wrap items-center gap-1.5">
        <Btn
          size="sm"
          variant="ghost"
          disabled={busy || active || legacy}
          onClick={onRerun}
          title={
            legacy
              ? '旧版任务不支持重新生成'
              : active
                ? '任务仍在排队或运行中，完成或取消后再重新生成'
                : '复用该任务输入与参数创建新任务'
          }
        >
          重新生成
        </Btn>
        {active && (
          <Btn
            size="sm"
            variant="danger"
            disabled={busy || Boolean(snapshot.cancel_requested)}
            onClick={onCancel}
          >
            {snapshot.cancel_requested ? '取消中…' : '取消任务'}
          </Btn>
        )}
        <Btn
          size="sm"
          variant="ghost"
          className="text-red-400"
          disabled={busy || active}
          onClick={onDelete}
          title={active ? '任务仍在排队或运行中，不能删除' : '删除该任务目录并从历史初稿中移除'}
        >
          删除
        </Btn>
      </div>
    </div>
  );
}
