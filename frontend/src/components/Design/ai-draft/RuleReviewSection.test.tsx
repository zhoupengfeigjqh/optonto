import { useState } from 'react';
import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import RuleReviewSection from './RuleReviewSection';
import type { RuleDrafts } from './model';
import type { Question, Rule } from './types';

const CARD: Rule = {
  rule_id: 'rule-card',
  kind: 'cardinality',
  question_id: 'CQ1',
  question_fingerprint: 'fp-1',
  question: '每张订单是否必须产生排产任务？',
  choices: ['optional', 'required', 'review'],
  status: 'pending',
  decision: null,
  supplement: '',
};

const CLARIFY: Rule = {
  rule_id: 'rule-clarify',
  kind: 'clarification',
  question_id: 'CQ2',
  question_fingerprint: 'fp-2',
  question: '能否换用其他设备？',
  choices: ['confirm', 'deny', 'uncertain'],
  status: 'pending',
  decision: null,
  priority: 'recommended',
  answer_type: 'relation',
  proposal: { subject_label: '设备故障', predicate_label: '影响', object_label: '订单延期' },
};

const REQUIRED: Rule = { ...CARD, rule_id: 'rule-req', priority: 'required', question: '必要规则？' };

const QUESTIONS: Question[] = [
  { id: 'CQ1', text: '订单可以产生哪些排产任务？', rules: [CARD, REQUIRED] },
  { id: 'CQ2', text: '设备故障有什么影响？', rules: [CLARIFY] },
];

describe('RuleReviewSection 规则分组与受控更新', () => {
  it('按优先级分组渲染，空规则显示占位', () => {
    const optional: Rule = { ...CARD, rule_id: 'rule-opt', priority: 'optional', question: '可选规则？' };
    const { rerender } = render(
      <RuleReviewSection
        questions={[...QUESTIONS, { id: 'CQ3', text: '可选？', rules: [optional] }]}
        drafts={{}}
        setDrafts={vi.fn()}
        working={false}
        onSelectQuestion={vi.fn()}
      />,
    );
    const summaries = Array.from(document.querySelectorAll('summary')).map((el) => el.textContent || '');
    expect(summaries.some((text) => text.includes('必须确认 · 1'))).toBe(true);
    expect(summaries.some((text) => text.includes('建议确认 · 2'))).toBe(true);
    expect(summaries.some((text) => text.includes('可选完善 · 1'))).toBe(true);
    expect(screen.getAllByRole('button', { name: /定位原题 CQ1/ }).length).toBe(2);
    expect(screen.getByText(/涉及关系（AI 提议，确认后才写入）：设备故障 → 影响 → 订单延期/)).toBeInTheDocument();
    rerender(
      <RuleReviewSection
        questions={[]}
        drafts={{}}
        setDrafts={vi.fn()}
        working={false}
        onSelectQuestion={vi.fn()}
      />,
    );
    expect(screen.getByText('暂无待确认事项')).toBeVisible();
  });

  it('无优先级旧规则走 legacy 分组并显示提示文案', () => {
    render(
      <RuleReviewSection
        questions={[{ id: 'CQ1', text: '订单？', rules: [{ ...CARD, priority: undefined }] }]}
        drafts={{}}
        setDrafts={vi.fn()}
        working={false}
        onSelectQuestion={vi.fn()}
      />,
    );
    expect(screen.getByLabelText('CQ1 每张订单是否必须产生排产任务？')).toBeVisible();
    expect(screen.getByText(/「允许暂时没有」会明确允许关系为空/)).toBeVisible();
  });

  it('选择与取消回传受控更新，禁用态不可编辑，原生控件键盘可达', async () => {
    const user = userEvent.setup();
    function Harness({ working = false }: { working?: boolean }) {
      const [drafts, setDrafts] = useState<RuleDrafts>({});
      return (
        <>
          <RuleReviewSection
            questions={QUESTIONS}
            drafts={drafts}
            setDrafts={setDrafts}
            working={working}
            onSelectQuestion={vi.fn()}
          />
          <output data-testid="draft">{JSON.stringify(drafts)}</output>
        </>
      );
    }
    const { rerender } = render(<Harness />);
    const select = screen.getByLabelText('CQ1 每张订单是否必须产生排产任务？');
    select.focus();
    expect(select).toHaveFocus();
    await user.selectOptions(select, 'required');
    expect(screen.getByText('已修改')).toBeInTheDocument();
    expect(JSON.parse(screen.getByTestId('draft').textContent || '{}')).toEqual({
      'rule-card': { choice: 'required', supplement: '' },
    });
    await user.selectOptions(select, 'optional');
    expect(JSON.parse(screen.getByTestId('draft').textContent || '{}')).toEqual({
      'rule-card': { choice: 'optional', supplement: '' },
    });
    await user.keyboard('{ArrowDown}');
    expect(select).toHaveFocus();
    rerender(<Harness working />);
    expect(screen.getByLabelText('CQ1 每张订单是否必须产生排产任务？')).toBeDisabled();
    expect(screen.getByRole('radio', { name: '确认' })).toBeDisabled();
  });

  it('目标规则节点带高亮且填回 ruleRefs，定位按钮回调题号', async () => {
    const user = userEvent.setup();
    const onSelectQuestion = vi.fn();
    const ruleRefs = { current: {} as Record<string, HTMLDivElement | null> };
    render(
      <RuleReviewSection
        questions={QUESTIONS}
        drafts={{}}
        setDrafts={vi.fn()}
        working={false}
        target={{ id: 'rule-card' }}
        onSelectQuestion={onSelectQuestion}
        ruleRefs={ruleRefs}
      />,
    );
    expect(ruleRefs.current['rule-card']).toBeTruthy();
    expect(ruleRefs.current['rule-card']?.className).toContain('ring-1');
    await user.click(screen.getAllByRole('button', { name: '定位原题 CQ1' })[0]);
    expect(onSelectQuestion).toHaveBeenCalledWith('CQ1');
  });

  it('澄清项支持选择选项并在补充说明中输入', async () => {
    const user = userEvent.setup();
    function Harness() {
      const [drafts, setDrafts] = useState<RuleDrafts>({});
      return (
        <>
          <RuleReviewSection
            questions={QUESTIONS}
            drafts={drafts}
            setDrafts={setDrafts}
            working={false}
            onSelectQuestion={vi.fn()}
          />
          <output data-testid="draft">{JSON.stringify(drafts)}</output>
        </>
      );
    }
    render(<Harness />);
    await user.click(screen.getByRole('radio', { name: '确认' }));
    expect(JSON.parse(screen.getByTestId('draft').textContent || '{}')).toEqual({
      'rule-clarify': { choice: 'confirm', supplement: '' },
    });
    const supplement = screen.getByLabelText('业务说明：能否换用其他设备？');
    expect(supplement).toBeEnabled();
    await user.type(supplement, '可换用');
    expect(JSON.parse(screen.getByTestId('draft').textContent || '{}')).toEqual({
      'rule-clarify': { choice: 'confirm', supplement: '可换用' },
    });
  });
});
