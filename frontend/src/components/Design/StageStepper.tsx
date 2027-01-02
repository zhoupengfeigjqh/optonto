'use client';

import type { StageDefinition, StageState } from '@/api/client';
import { stageStatusOf, type StageStatus } from './conversation-stage';

interface StageStepperProps {
  stages: StageDefinition[];
  state: StageState;
  viewingStage: string | null;
  onStageClick: (stageId: string) => void;
}

const STATUS_LABEL: Record<StageStatus, string> = {
  current: '当前',
  done: '已完成',
  skipped: '已跳过',
  viewing: '查看中',
  invalid: '已失效',
  locked: '未解锁',
};

const STATUS_CLASS: Record<StageStatus, string> = {
  current: 'border-accent-blue bg-accent-blue/20 text-text-primary',
  done: 'border-dark-border bg-dark-card text-text-primary hover:border-accent-blue/60',
  skipped: 'border-amber-500/40 bg-amber-500/10 text-amber-300 hover:border-accent-blue/60',
  viewing: 'border-accent-blue border-dashed bg-dark-bg text-accent-blue',
  invalid: 'border-red-500/40 bg-red-500/10 text-red-300',
  locked: 'border-dark-border bg-dark-bg text-text-muted',
};

const STATUS_TITLE: Record<StageStatus, string> = {
  current: '当前阶段',
  done: '点击查看或修改该已完成阶段',
  skipped: '该阶段已跳过（未确认、未导出），点击查看；如需补做请使用「修改阶段」',
  viewing: '正在只读查看该阶段',
  invalid: '该阶段已失效，需按顺序重做',
  locked: '该阶段尚未解锁，不能跳跃',
};

/** 阶段条：按服务端 `stages` 顺序渲染全部阶段按钮，状态由服务端 stage_state 派生。 */
export default function StageStepper({ stages, state, viewingStage, onStageClick }: StageStepperProps) {
  return (
    <nav aria-label="定稿阶段条" className="flex flex-wrap gap-1.5 mb-3">
      {stages.map((stage) => {
        const status = stageStatusOf(stage, state, viewingStage, stages);
        const label = STATUS_LABEL[status];
        return (
          <button
            key={stage.id}
            type="button"
            aria-label={`${stage.id} ${stage.name}（${label}）`}
            aria-current={status === 'current' ? 'step' : undefined}
            aria-disabled={status === 'locked' || status === 'invalid'}
            title={STATUS_TITLE[status]}
            onClick={() => onStageClick(stage.id)}
            className={`rounded-md border px-2 py-1 text-xs transition-colors focus-visible:ring-2 focus-visible:ring-blue-400 ${STATUS_CLASS[status]}`}
          >
            <span className="font-medium">{stage.id}</span>
            <span className="ml-1">{stage.name}</span>
          </button>
        );
      })}
    </nav>
  );
}
