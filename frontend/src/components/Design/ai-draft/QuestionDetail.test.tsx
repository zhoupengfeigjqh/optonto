import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import QuestionDetail from './QuestionDetail';
import type { Question } from './types';

const QUESTION: Question = {
  id: 'CQ1',
  text: '订单可以产生哪些排产任务？',
  atoms: [
    { id: 'CQ1.1', text: '订单产生哪些排产任务？', claRO: 'ro-2', question_type: 'domain' },
    { id: 'CQ1.2', text: '排产任务是什么？', claRO: 'spec-1', question_type: 'specification' },
  ],
  terms: { classes: [{ local_name: 'Order', label: '订单' }] },
  rules: [
    {
      rule_id: 'r1',
      kind: 'cardinality',
      question_id: 'CQ1',
      question: '是否必须产生排产任务？',
      choices: ['optional', 'required'],
      status: 'pending',
    },
  ],
  exclusions: [
    {
      signature: 'sig-1',
      text: '订单 ⊑ ∀产生.排产任务（至多一个）',
      reason: 'wrong_source',
      note: '来源文档已废弃',
    },
    { signature: 'sig-2', text: '订单 ⊑ ∃产生.排产任务', reason: 'other' },
  ],
  coverage: { state: 'partial', summary: '部分覆盖：缺少任务状态' },
  pending_items: ['是否必须产生排产任务'],
  effective_tests: {
    state: 'failed',
    summary: '1 项未通过',
    tests: [{ test_id: 't1', expression: 'Order ⊑ ∃产生', verdict: 'Failed', reason: '未满足' }],
  },
  statuses: { extracted: true, pending_confirmation: true },
  verification_scope: '本地六项检查',
};

describe('QuestionDetail 逐题审阅卡片', () => {
  it('展开后展示人工排除标签、公理文本、原因与说明', () => {
    const onToggle = vi.fn();
    render(<QuestionDetail question={QUESTION} open onToggle={onToggle} />);
    expect(screen.getByText('CQ1')).toBeVisible();
    expect(screen.getByText('部分覆盖')).toBeVisible();
    expect(screen.getByText('1 项待确认')).toBeVisible();
    expect(screen.getByText('测试未通过')).toBeVisible();
    expect(screen.getByText('人工排除')).toBeVisible();
    expect(screen.getByText('订单 ⊑ ∀产生.排产任务（至多一个）')).toBeVisible();
    expect(screen.getByText(/原因：依据有误；说明：来源文档已废弃/)).toBeVisible();
    expect(screen.getByText(/原因：其他/)).toBeVisible();
    expect(screen.getByText('问题拆解')).toBeVisible();
    fireEvent.click(screen.getByText('查看拆解依据'));
    expect(screen.getByText(/建模说明 · spec-1/)).toBeVisible();
    expect(screen.getByText(/项未通过/)).toBeVisible();
    expect(screen.getByText('本地六项检查')).toBeVisible();
    fireEvent.click(screen.getByText('CQ1'));
    expect(onToggle).not.toHaveBeenCalled();
  });

  it('旧快照无排除字段时正常展示且不出现人工排除块', () => {
    render(
      <QuestionDetail
        question={{ id: 'CQ2', text: '设备故障有什么影响？', coverage: { state: 'covered' } }}
        open
        onToggle={vi.fn()}
      />,
    );
    expect(screen.getByText('完整覆盖')).toBeVisible();
    expect(screen.queryByText('人工排除')).toBeNull();
    expect(screen.getByText('未评估')).toBeVisible();
    expect(screen.getByText('—')).toBeVisible();
  });

  it('折叠时不渲染明细并通过原生 toggle 事件回调', () => {
    const onToggle = vi.fn();
    const { container } = render(
      <QuestionDetail question={QUESTION} open={false} onToggle={onToggle} />,
    );
    const details = container.querySelector('details') as HTMLDetailsElement;
    expect(details.open).toBe(false);
    expect(screen.queryByText('人工排除')).toBeNull();
    fireEvent.click(screen.getByText('CQ1'));
    expect(details.open).toBe(true);
  });
});
