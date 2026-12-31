import { useState } from 'react';
import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import ConflictCard from './ConflictCard';
import { LOCKED_WARNING } from './constants';
import type { Conflict } from './types';
import type { ExclusionDrafts } from './revision-draft';

const CONFLICT: Conflict = {
  code: 'inconsistent',
  complete: true,
  detail: '移除任一公理可解除冲突',
  candidates: [
    {
      signature: 'sig-1',
      text: '订单 ⊑ ∀产生.排产任务（至多一个）',
      sources: ['CQ1'],
      locked: true,
      origin: 'user_question',
    },
    { signature: 'sig-2', text: '订单 ⊑ ∃产生.排产任务', sources: [], origin: 'ai_inferred' },
  ],
  groups: [{ group_id: 'g-1', axioms: [{ signature: 'sig-1', text: '订单 ⊑ ∀产生.排产任务（至多一个）' }] }],
};

function setup(partial: Partial<Parameters<typeof ConflictCard>[0]> = {}) {
  const onChange = vi.fn();
  const drafts: ExclusionDrafts = partial.drafts || {};
  render(<ConflictCard conflict={CONFLICT} drafts={drafts} onChange={onChange} {...partial} />);
  return { onChange };
}

describe('ConflictCard 人工排除交互', () => {
  it('展示候选、来源/来源类型、锁定警告、组提示与动作同源说明', () => {
    setup({ actionDetail: '自定义同源说明：系统不会替用户选择。' });
    expect(screen.getByText('自定义同源说明：系统不会替用户选择。')).toBeVisible();
    expect(screen.getByText('订单 ⊑ ∀产生.排产任务（至多一个）')).toBeVisible();
    expect(screen.getByText('来源：CQ1')).toBeVisible();
    expect(screen.getByText('原文强制要求')).toBeVisible();
    expect(screen.getAllByText(LOCKED_WARNING)).toHaveLength(1);
    expect(screen.getByText('AI 推断')).toBeVisible();
    expect(screen.getByText(/冲突组 g-1：/)).toBeVisible();
    expect(screen.getByText('移除任一公理可解除冲突')).toBeVisible();
    expect(screen.getByText(/已选 0 条公理/)).toBeVisible();
  });

  it('默认说明在缺少动作文案时降级，未定位时给出原因与替代提示', () => {
    render(<ConflictCard conflict={null} drafts={{}} onChange={vi.fn()} />);
    expect(screen.queryByRole('region', { name: '冲突公理人工排除' })).toBeNull();
    render(
      <ConflictCard
        conflict={{ code: 'inconsistent', complete: false, detail: '探测超时', candidates: [] }}
        drafts={{}}
        onChange={vi.fn()}
      />,
    );
    expect(screen.getByText('探测超时')).toBeVisible();
    expect(screen.getByText('可查看诊断信息，或编辑原问题后重新生成。')).toBeVisible();
    expect(screen.getByText('可勾选下方公理并填写原因；系统不会替用户选择。')).toBeVisible();
  });

  it('原生复选框可用键盘勾选，选择后出现原因与说明输入并触发受控更新', async () => {
    const user = userEvent.setup();
    const { onChange } = setup();
    const checkbox = screen.getByLabelText('排除公理 订单 ⊑ ∃产生.排产任务');
    checkbox.focus();
    expect(checkbox).toHaveFocus();
    await user.keyboard(' ');
    expect(onChange).toHaveBeenCalledWith({
      'sig-2': { selected: true, reason: '', note: '' },
    });
  });

  it('已选状态展示原因选择、other 必填提示与校验信息，且禁用态不可操作', async () => {
    const user = userEvent.setup();
    const drafts: ExclusionDrafts = { 'sig-2': { selected: true, reason: '', note: '' } };
    const onChange = vi.fn();
    const { rerender } = render(
      <ConflictCard conflict={CONFLICT} drafts={drafts} onChange={onChange} />,
    );
    expect(screen.getByLabelText('排除原因：订单 ⊑ ∃产生.排产任务')).toHaveValue('');
    expect(screen.getByRole('alert')).toHaveTextContent('请为已选公理选择排除原因');
    await user.selectOptions(screen.getByLabelText('排除原因：订单 ⊑ ∃产生.排产任务'), 'other');
    expect(onChange).toHaveBeenCalledWith({
      'sig-2': { selected: true, reason: 'other', note: '' },
    });
    rerender(
      <ConflictCard
        conflict={CONFLICT}
        drafts={{ 'sig-2': { selected: true, reason: 'other', note: '' } }}
        onChange={onChange}
      />,
    );
    expect(screen.getAllByText('排除原因为「其他」时请填写说明').length).toBeGreaterThan(0);
    expect(screen.getByRole('alert')).toHaveTextContent('排除原因为「其他」时请填写说明');
    expect(screen.getByLabelText('排除说明：订单 ⊑ ∃产生.排产任务')).toHaveAttribute(
      'maxlength',
      '500',
    );
    fireEvent.change(screen.getByLabelText('排除说明：订单 ⊑ ∃产生.排产任务'), {
      target: { value: '保留评估' },
    });
    expect(onChange).toHaveBeenLastCalledWith({
      'sig-2': { selected: true, reason: 'other', note: '保留评估' },
    });
    expect(screen.getByText(/已选 1 条公理/)).toBeVisible();
    expect(screen.getByText(/剩余候选 1 条/)).toBeVisible();
    rerender(
      <ConflictCard conflict={CONFLICT} drafts={{}} onChange={onChange} disabled />,
    );
    expect(screen.getByLabelText('排除公理 订单 ⊑ ∀产生.排产任务（至多一个）')).toBeDisabled();
    expect(screen.getByLabelText('排除公理 订单 ⊑ ∃产生.排产任务')).toBeDisabled();
  });

  it('取消勾选回到未选状态且不展示输入', async () => {
    const user = userEvent.setup();
    const drafts: ExclusionDrafts = { 'sig-1': { selected: true, reason: '', note: '' } };
    const onChange = vi.fn();
    render(<ConflictCard conflict={CONFLICT} drafts={drafts} onChange={onChange} />);
    expect(screen.getByRole('alert')).toHaveTextContent('请为已选公理选择排除原因');
    await user.click(screen.getByLabelText('排除公理 订单 ⊑ ∀产生.排产任务（至多一个）'));
    expect(onChange).toHaveBeenCalledWith({
      'sig-1': { selected: false, reason: '', note: '' },
    });
  });

  it('16 条候选首渲染与一次选择交互耗时（jsdom，performance.now）', () => {
    const conflict: Conflict = {
      code: 'inconsistent',
      complete: true,
      detail: '多候选冲突',
      candidates: Array.from({ length: 16 }, (_, index) => ({
        signature: `sig-${index}`,
        text: `冲突公理候选 ${index}：订单 ⊑ ∀产生.排产任务（至多一个）`,
        sources: ['CQ1', 'CQ2'],
        locked: index === 0,
        origin: index === 0 ? 'user_question' : 'ai_inferred',
      })),
      groups: [],
    };
    function Harness() {
      const [drafts, setDrafts] = useState<ExclusionDrafts>({});
      return <ConflictCard conflict={conflict} drafts={drafts} onChange={setDrafts} />;
    }
    const started = performance.now();
    const { container } = render(<Harness />);
    const firstRenderMs = performance.now() - started;
    const checkbox = container.querySelector('input[type="checkbox"]') as HTMLInputElement;
    const clickStarted = performance.now();
    fireEvent.click(checkbox);
    const interactionMs = performance.now() - clickStarted;
    console.info(`[perf] ConflictCard firstRenderMs=${firstRenderMs.toFixed(2)} interactionMs=${interactionMs.toFixed(2)}`);
    expect(checkbox.checked).toBe(true);
    expect(screen.getAllByRole('checkbox')).toHaveLength(16);
    expect(firstRenderMs).toBeLessThan(1000);
    expect(interactionMs).toBeLessThan(1000);
  });
});
