'use client';

import { Button } from 'antd';
import type { StageDefinition } from '@/api/client';

interface StageIntroCardProps {
  stage: StageDefinition;
  starting: boolean;
  disabled?: boolean;
  onStart: () => void;
}

/** 阶段说明卡：进入某个阶段后先展示「要做啥」，用户确认开始后才解锁对话。 */
export default function StageIntroCard({ stage, starting, disabled = false, onStart }: StageIntroCardProps) {
  return (
    <section
      aria-label={`阶段说明 ${stage.id} ${stage.name}`}
      className="rounded-lg border border-dark-border bg-dark-card px-4 py-3 mb-3"
    >
      <div className="flex items-center justify-between gap-3 mb-2">
        <h4 className="text-sm font-semibold text-text-primary">阶段说明 · {stage.id} {stage.name}</h4>
        <Button
          type="primary"
          size="small"
          loading={starting}
          disabled={disabled || starting}
          onClick={onStart}
        >
          开始本阶段对话
        </Button>
      </div>
      <dl className="grid grid-cols-1 gap-1 text-xs">
        <div className="flex gap-2">
          <dt className="shrink-0 text-text-muted">要做啥</dt>
          <dd className="text-text-secondary">{stage.goal}</dd>
        </div>
        <div className="flex gap-2">
          <dt className="shrink-0 text-text-muted">进入条件</dt>
          <dd className="text-text-secondary">{stage.entry}</dd>
        </div>
        <div className="flex gap-2">
          <dt className="shrink-0 text-text-muted">单元划分</dt>
          <dd className="text-text-secondary">{stage.unit}</dd>
        </div>
        <div className="flex gap-2">
          <dt className="shrink-0 text-text-muted">退出条件</dt>
          <dd className="text-text-secondary">{stage.exit}</dd>
        </div>
      </dl>
    </section>
  );
}
