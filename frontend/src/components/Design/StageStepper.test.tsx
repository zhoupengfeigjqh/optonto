/**
 * StageStepper 单测（spec 018 / T019）：5 种状态渲染、无障碍属性、禁用原因与点击回调。
 */
import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import type { StageDefinition, StageState } from '@/api/client';
import StageStepper from './StageStepper';

const STAGES: StageDefinition[] = ['阶段0', '阶段1A', '阶段1B', '阶段2A', '阶段2B'].map((id) => ({
  id, name: `${id}名`, unit: 'u', goal: 'g', entry: 'e', exit: 'x',
}));

const STATE: StageState = {
  current_stage: '阶段1B',
  done_stages: ['阶段0', '阶段1A'],
  invalidated_stages: ['阶段2B'],
  intro_shown: true,
  exported_current: false,
  revision: 1,
};
const VIEWING = '阶段1A';

describe('StageStepper', () => {
  it('渲染全部阶段按钮与 5 种状态文案，并给出 aria 状态与 title', () => {
    render(<StageStepper stages={STAGES} state={STATE} viewingStage={VIEWING} onStageClick={vi.fn()} />);
    expect(screen.getByRole('navigation', { name: '定稿阶段条' })).toBeInTheDocument();

    const done = screen.getByRole('button', { name: '阶段0 阶段0名（已完成）' });
    expect(done).toHaveAttribute('title', '点击查看或修改该已完成阶段');
    expect(done).toHaveAttribute('aria-disabled', 'false');

    const viewing = screen.getByRole('button', { name: '阶段1A 阶段1A名（查看中）' });
    expect(viewing).toHaveAttribute('title', '正在只读查看该阶段');

    const current = screen.getByRole('button', { name: '阶段1B 阶段1B名（当前）' });
    expect(current).toHaveAttribute('aria-current', 'step');
    expect(current).toHaveAttribute('title', '当前阶段');

    const locked = screen.getByRole('button', { name: '阶段2A 阶段2A名（未解锁）' });
    expect(locked).toHaveAttribute('aria-disabled', 'true');
    expect(locked).toHaveAttribute('title', '该阶段尚未解锁，不能跳跃');

    const invalid = screen.getByRole('button', { name: '阶段2B 阶段2B名（已失效）' });
    expect(invalid).toHaveAttribute('aria-disabled', 'true');
    expect(invalid).toHaveAttribute('title', '该阶段已失效，需按顺序重做');
  });

  it('点击阶段按钮向上抛出 stageId', () => {
    const onStageClick = vi.fn();
    render(<StageStepper stages={STAGES} state={STATE} viewingStage={null} onStageClick={onStageClick} />);
    fireEvent.click(screen.getByRole('button', { name: /阶段2A/ }));
    expect(onStageClick).toHaveBeenCalledWith('阶段2A');
  });

  it('skipped_stages 中的已完成阶段展示「已跳过」并给出补做提示', () => {
    const skippedState: StageState = { ...STATE, skipped_stages: ['阶段0'] };
    render(<StageStepper stages={STAGES} state={skippedState} viewingStage={null} onStageClick={vi.fn()} />);
    const skipped = screen.getByRole('button', { name: '阶段0 阶段0名（已跳过）' });
    expect(skipped).toHaveAttribute('title', expect.stringContaining('已跳过'));
    expect(skipped).toHaveAttribute('aria-disabled', 'false');
    // 未登记跳过的已完成阶段不受影响
    expect(screen.getByRole('button', { name: '阶段1A 阶段1A名（已完成）' })).toBeInTheDocument();
  });

  it('阶段按钮为原生 button，可键盘聚焦', () => {
    render(<StageStepper stages={STAGES} state={STATE} viewingStage={null} onStageClick={vi.fn()} />);
    const button = screen.getByRole('button', { name: /阶段0/ });
    button.focus();
    expect(button).toHaveFocus();
    expect(button).toHaveAttribute('type', 'button');
  });
});
