/**
 * StageNoticeCard 单测（spec 018 / T029、T035）：
 * 已导出待推进、全流程结束、只读查看中三种变体的文案、禁用态与回调。
 */
import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import type { StageDefinition } from '@/api/client';
import StageNoticeCard from './StageNoticeCard';

const STAGE: StageDefinition = {
  id: '阶段1A', name: '概念清单确认', unit: 'u', goal: 'g', entry: 'e', exit: 'x',
};

describe('StageNoticeCard', () => {
  it('已导出待推进：展示下一阶段并触发 onAdvance', () => {
    const onAdvance = vi.fn();
    render(<StageNoticeCard variant="exported-pending" nextStage={STAGE} onAdvance={onAdvance} />);
    expect(screen.getByRole('region', { name: '已导出待推进' })).toBeInTheDocument();
    expect(screen.getByText('当前阶段需求已导出，是否进入下一阶段？')).toBeInTheDocument();
    expect(screen.getByText('下一阶段：阶段1A 概念清单确认')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '进入下一阶段 · 阶段1A 概念清单确认' }));
    expect(onAdvance).toHaveBeenCalledTimes(1);
  });

  it('已导出待推进：advancing 时按钮禁用', () => {
    const onAdvance = vi.fn();
    render(<StageNoticeCard variant="exported-pending" nextStage={STAGE} advancing onAdvance={onAdvance} />);
    const button = screen.getByRole('button', { name: /进入下一阶段/ });
    expect(button).toBeDisabled();
    fireEvent.click(button);
    expect(onAdvance).not.toHaveBeenCalled();
  });

  it('全流程结束：展示结束文案且无操作按钮', () => {
    render(<StageNoticeCard variant="finished" />);
    expect(screen.getByRole('region', { name: '全流程结束' })).toBeInTheDocument();
    expect(screen.getByText('需求已导出 · 全流程结束')).toBeInTheDocument();
    expect(screen.queryByRole('button')).toBeNull();
  });

  it('只读查看中：展示阶段名与返回/修改按钮回调', () => {
    const onBackToCurrent = vi.fn();
    const onModify = vi.fn();
    render(
      <StageNoticeCard
        variant="viewing"
        stage={STAGE}
        onBackToCurrent={onBackToCurrent}
        onModify={onModify}
      />,
    );
    expect(screen.getByRole('region', { name: '只读查看中' })).toBeInTheDocument();
    expect(screen.getByText('只读查看中 · 阶段1A 概念清单确认')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '返回当前阶段' }));
    expect(onBackToCurrent).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole('button', { name: '修改本阶段（后续阶段失效）' }));
    expect(onModify).toHaveBeenCalledTimes(1);
  });

  it('只读查看中：modifying 时两个按钮均禁用', () => {
    render(
      <StageNoticeCard
        variant="viewing"
        stage={STAGE}
        modifying
        onBackToCurrent={vi.fn()}
        onModify={vi.fn()}
      />,
    );
    expect(screen.getByRole('button', { name: /返回当前阶段/ })).toBeDisabled();
    expect(screen.getByRole('button', { name: /修改本阶段/ })).toBeDisabled();
  });
});
