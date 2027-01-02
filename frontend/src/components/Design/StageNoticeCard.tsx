'use client';

import { Button } from 'antd';
import type { StageDefinition } from '@/api/client';

interface StageNoticeBaseProps {
  advancing?: boolean;
  modifying?: boolean;
}

interface ExportedPendingProps extends StageNoticeBaseProps {
  variant: 'exported-pending';
  nextStage: StageDefinition;
  onAdvance: () => void;
}

interface FinishedProps extends StageNoticeBaseProps {
  variant: 'finished';
}

interface ViewingProps extends StageNoticeBaseProps {
  variant: 'viewing';
  stage: StageDefinition;
  onBackToCurrent: () => void;
  onModify: () => void;
}

export type StageNoticeCardProps = ExportedPendingProps | FinishedProps | ViewingProps;

/** 阶段提示卡：已导出待推进 / 全流程结束 / 只读查看中三种变体。 */
export default function StageNoticeCard(props: StageNoticeCardProps) {
  if (props.variant === 'exported-pending') {
    const { nextStage, onAdvance, advancing = false } = props;
    return (
      <section
        aria-label="已导出待推进"
        className="mb-3 flex items-center justify-between gap-3 rounded-lg border border-dark-border bg-dark-card px-4 py-3"
      >
        <div className="text-xs">
          <p className="text-text-primary">当前阶段需求已导出，是否进入下一阶段？</p>
          <p className="text-text-muted mt-1">
            下一阶段：{nextStage.id} {nextStage.name}
          </p>
        </div>
        <Button
          type="primary"
          size="small"
          loading={advancing}
          disabled={advancing}
          onClick={onAdvance}
        >
          进入下一阶段 · {nextStage.id} {nextStage.name}
        </Button>
      </section>
    );
  }

  if (props.variant === 'finished') {
    return (
      <section
        aria-label="全流程结束"
        className="mb-3 rounded-lg border border-accent-green/40 bg-accent-green/10 px-4 py-3 text-xs text-text-primary"
      >
        需求已导出 · 全流程结束
      </section>
    );
  }

  const { stage, onBackToCurrent, onModify, modifying = false } = props;
  return (
    <section
      aria-label="只读查看中"
      className="mb-3 flex items-center justify-between gap-3 rounded-lg border border-accent-blue border-dashed bg-dark-bg px-4 py-3"
    >
      <div className="text-xs">
        <p className="text-accent-blue">只读查看中 · {stage.id} {stage.name}</p>
        <p className="text-text-muted mt-1">
          仅查看不会改变阶段状态；选择修改并确认后，该阶段之后的阶段将全部失效并需按顺序重做。
        </p>
      </div>
      <div className="flex gap-2">
        <Button size="small" disabled={modifying} onClick={onBackToCurrent}>
          返回当前阶段
        </Button>
        <Button size="small" danger loading={modifying} disabled={modifying} onClick={onModify}>
          修改本阶段（后续阶段失效）
        </Button>
      </div>
    </section>
  );
}
