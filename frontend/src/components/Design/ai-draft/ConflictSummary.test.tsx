import { describe, expect, it, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import ConflictSummary from './ConflictSummary';
import type { Conflict } from './types';

const CONFLICT: Conflict = {
  code: 'inconsistent',
  complete: true,
  detail: '删除后仍冲突',
  candidates: [
    {
      signature: 'sig-1',
      text: '订单 ⊑ ∀产生.排产任务（至多一个）',
      sources: ['CQ1', 'CQ2'],
      locked: true,
      origin: 'user_question',
    },
    { signature: 'sig-2', text: '订单 ⊑ ∃产生.排产任务', origin: 'ai_inferred' },
  ],
  groups: [{ group_id: 'g-1', axioms: [{ signature: 'sig-1', text: '订单 ⊑ ∀产生.排产任务（至多一个）' }] }],
};

describe('ConflictSummary 质量检查只读冲突块', () => {
  it('无冲突返回 null', () => {
    const { container } = render(<ConflictSummary conflict={null} />);
    expect(container.firstChild).toBeNull();
    const { container: empty } = render(<ConflictSummary />);
    expect(empty.firstChild).toBeNull();
  });

  it('展示冲突码、候选文本/来源/锁定与组提示，回调去业务复核', () => {
    const onGoReview = vi.fn();
    render(<ConflictSummary conflict={CONFLICT} onGoReview={onGoReview} />);
    expect(screen.getByRole('region', { name: '冲突公理定位' })).toBeVisible();
    expect(screen.getByText('inconsistent')).toBeVisible();
    expect(screen.getByText('已定位')).toBeVisible();
    expect(screen.getByText('订单 ⊑ ∀产生.排产任务（至多一个）')).toBeVisible();
    expect(screen.getByText('来源：CQ1、CQ2')).toBeVisible();
    expect(screen.getByText('原文强制要求')).toBeVisible();
    expect(screen.getByText('已锁定')).toBeVisible();
    expect(screen.getByText('订单 ⊑ ∃产生.排产任务')).toBeVisible();
    expect(screen.getByText('AI 推断')).toBeVisible();
    expect(screen.getByText(/冲突组 g-1：/)).toBeVisible();
    expect(screen.getByText('删除后仍冲突')).toBeVisible();
    fireEvent.click(screen.getByRole('button', { name: '去业务复核处理' }));
    expect(onGoReview).toHaveBeenCalledTimes(1);
  });

  it('未完整定位时展示原因与替代路径，缺少回调时不渲染按钮', () => {
    render(
      <ConflictSummary
        conflict={{ code: 'inconsistent', complete: false, detail: '已用完 16 次探测预算', candidates: [] }}
      />,
    );
    expect(screen.getByText('未完整定位')).toBeVisible();
    expect(screen.getByText('已用完 16 次探测预算')).toBeVisible();
    expect(screen.getByText('可查看诊断信息，或修改原问题后重新生成。')).toBeVisible();
    expect(screen.queryByRole('button', { name: '去业务复核处理' })).toBeNull();
  });

  it('未定位且无 detail 时使用兜底文案', () => {
    render(<ConflictSummary conflict={{ code: 'inconsistent', complete: false }} />);
    expect(screen.getByText('未能定位到可人工排除的约束公理。')).toBeVisible();
  });
});
