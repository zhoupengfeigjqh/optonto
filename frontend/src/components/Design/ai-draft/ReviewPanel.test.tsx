import { describe, expect, it, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import ReviewPanel from './ReviewPanel';
import type { Question, Rule, Snapshot } from './types';

const cardPending: Rule = {
  rule_id: 'rule-card',
  kind: 'cardinality',
  question_id: 'CQ1',
  question_fingerprint: 'fp-q1',
  question_text: '订单可以产生哪些排产任务？',
  question: '每张订单是否必须产生排产任务？',
  choices: ['optional', 'required', 'review'],
  status: 'pending',
  decision: null,
  supplement: '',
};

const cardDecided: Rule = {
  ...cardPending,
  rule_id: 'rule-decided',
  question: '已确认的数量规则？',
  status: 'decided',
  decision: 'optional',
  choice_labels: { optional: '允许暂时没有', required: '至少一个' },
};

const clarifyPending: Rule = {
  rule_id: 'rule-clarify',
  kind: 'clarification',
  question_id: 'CQ2',
  question_fingerprint: 'fp-q2',
  question_text: '设备故障对订单延期有什么影响？',
  question: '故障时能否换用其他设备？',
  choices: ['confirm', 'deny', 'uncertain'],
  status: 'pending',
  decision: null,
  proposal: {
    subject: 'EquipmentFailure',
    subject_label: '设备故障',
    predicate: 'affects',
    predicate_label: '影响',
    object: 'OrderDelay',
    object_label: '订单延期',
  },
  supplement: '',
};

const QUESTIONS: Question[] = [
  {
    id: 'CQ1',
    text: '订单可以产生哪些排产任务？',
    line: 1,
    atoms: [
      {
        id: 'CQ1.1',
        text: '订单产生哪些排产任务？',
        claRO: 'ro-2',
        question_type: 'domain',
      },
    ],
    terms: {
      classes: [
        { local_name: 'Order', label: '订单' },
        { local_name: 'SchedTask', label: '排产任务' },
      ],
      object_properties: [
        { local_name: 'drivesScheduling', label: '驱动排产', domain: 'Order', range: 'SchedTask' },
      ],
      data_properties: [{ local_name: 'priority', label: '优先级', domain: 'Order', range: 'string' }],
    },
    rules: [cardPending, cardDecided],
    decision_text: '无用户确认的变更',
    axioms_written: [
      {
        axiom_id: 'ax-1',
        text: 'Order ⊑ ∃drivesScheduling.SchedTask',
        origin_label: 'AI 推断',
        rationale: '默认只建关系',
      },
    ],
    coverage: { state: 'partial', summary: '部分覆盖：缺少排产任务类型' },
    pending_items: ['是否每张订单都必须产生排产任务'],
    effective_tests: {
      count: 1,
      passed: 0,
      failed: 1,
      state: 'failed',
      summary: '1 项测试未通过',
      tests: [
        {
          test_id: 't1',
          expression: 'Order ⊑ ∃drivesScheduling.SchedTask',
          verdict: 'Failed',
          reason: '未满足',
        },
      ],
    },
    statuses: {
      extracted: true,
      pending_confirmation: true,
      confirmed: false,
      written: true,
      verified: false,
    },
    verification_scope: '本地六项检查（部分未执行）',
  },
  {
    id: 'CQ2',
    text: '设备故障对订单延期有什么影响？',
    line: 2,
    rules: [clarifyPending],
    coverage: { summary: '待澄清' },
    effective_tests: { summary: '未执行', tests: [] },
    statuses: { extracted: true },
  },
];

function makeSnapshot(partial: Partial<Snapshot> = {}): Snapshot {
  return {
    run_id: 'run-child',
    status: 'succeeded',
    delivery_status: 'pending_review',
    parent_run_id: 'run-parent',
    changes: ['CQ1：每张订单是否必须产生排产任务？：待确认 → 至少一个（本次新增最低数量约束）'],
    summary: '# AI 初稿摘要\n已确认 1 项',
    questions: QUESTIONS,
    ...partial,
  };
}

function renderPanel(partial: Partial<Parameters<typeof ReviewPanel>[0]> = {}) {
  const onRevise = vi.fn().mockResolvedValue(true);
  const onEditInput = vi.fn();
  const onCopySummary = vi.fn();
  const onDirtyChange = vi.fn();
  const props = {
    snapshot: makeSnapshot(),
    busy: false,
    onRevise,
    onEditInput,
    onCopySummary,
    onDirtyChange,
    ...partial,
  };
  render(<ReviewPanel {...props} />);
  return { onRevise, onEditInput, onCopySummary, onDirtyChange, props };
}

describe('ReviewPanel 规则确认与重新生成', () => {
  it('待确认规则排在前面，展示状态、当前选择与修改记录', async () => {
    renderPanel();
    expect(screen.queryByText('业务规则确认')).toBeNull();
    expect(screen.queryByText('2 项待确认 · 确认后可生成新稿，原稿保留')).toBeNull();
    const selects = Array.from(document.querySelectorAll('select[id^="ai-draft-rule-"]'));
    expect(selects.map((select) => select.id)).toEqual([
      'ai-draft-rule-rule-card',
      'ai-draft-rule-rule-clarify',
      'ai-draft-rule-rule-decided',
    ]);
    expect(screen.getByLabelText('CQ1 每张订单是否必须产生排产任务？')).toHaveValue('');
    expect(screen.getAllByText(/当前：待用户确认/).length).toBe(2);
    expect(screen.getByText(/当前选择：允许暂时没有（用户确认）/)).toBeVisible();
    expect(screen.getByText(/涉及关系（AI 提议，确认后才写入）：设备故障 → 影响 → 订单延期/)).toBeVisible();
    await userEvent.click(screen.getByText('查看修改记录'));
    expect(screen.getByText(/CQ1：每张订单是否必须产生排产任务？/)).toBeVisible();
    expect(screen.getByRole('button', { name: '生成新稿' })).toBeDisabled();
    expect(screen.getByRole('button', { name: '复制摘要' })).toBeEnabled();
  });

  it('改选后标记尚未生效，列出中文差异并禁用摘要，提交后回传决定并清空草稿', async () => {
    const user = userEvent.setup();
    const { onRevise, onCopySummary, onDirtyChange } = renderPanel();
    const select = screen.getByLabelText('CQ1 每张订单是否必须产生排产任务？');
    await user.selectOptions(select, 'required');
    expect(screen.getByText('已修改')).toBeVisible();
    expect(screen.getByText(/已修改 1 项/)).toBeVisible();
    await userEvent.click(screen.getByText(/生成新稿或撤销后可下载/));
    expect(
      screen.getByText('CQ1：每张订单是否必须产生排产任务？：待确认 → 每张至少一个（本次新增最低数量约束）'),
    ).toBeVisible();
    expect(screen.getByRole('button', { name: '复制摘要' })).toBeDisabled();
    expect(screen.getByText(/生成新稿或撤销后可下载/)).toBeVisible();
    expect(onDirtyChange).toHaveBeenLastCalledWith(true);

    const revise = screen.getByRole('button', { name: '生成新稿' });
    expect(revise).toBeEnabled();
    await user.click(revise);
    expect(onRevise).toHaveBeenCalledTimes(1);
    expect(onRevise).toHaveBeenCalledWith([
      {
        rule_id: 'rule-card',
        question_id: 'CQ1',
        question_fingerprint: 'fp-q1',
        choice: 'required',
        supplement: '',
      },
      {
        rule_id: 'rule-decided',
        question_id: 'CQ1',
        question_fingerprint: 'fp-q1',
        choice: 'optional',
        supplement: '',
      },
    ], []);
    await vi.waitFor(() => expect(onDirtyChange).toHaveBeenLastCalledWith(false));
    expect(screen.getByRole('button', { name: '复制摘要' })).toBeEnabled();
    expect(screen.getByRole('button', { name: '生成新稿' })).toBeDisabled();

    await user.click(screen.getByRole('button', { name: '复制摘要' }));
    expect(onCopySummary).toHaveBeenCalledWith('# AI 初稿摘要\n已确认 1 项');
  });

  it('澄清项支持确认/否认/暂不确定与补充说明', async () => {
    const user = userEvent.setup();
    const { onRevise } = renderPanel();
    const select = screen.getByLabelText('CQ2 故障时能否换用其他设备？');
    const supplement = screen.getByLabelText('补充说明：故障时能否换用其他设备？');
    expect(supplement).toBeDisabled();
    expect(supplement).toHaveAttribute('maxlength', '1000');

    await user.selectOptions(select, 'confirm');
    expect(supplement).toBeEnabled();
    expect(screen.getByText('确认澄清项（有对齐关系时写入 OWL）')).toBeVisible();
    await user.type(supplement, '可换用其他设备');
    await userEvent.click(screen.getByText(/生成新稿或撤销后可下载/));
    expect(
      screen.getByText(/确认并写入关系 设备故障 → 影响 → 订单延期）；补充说明：可换用其他设备/),
    ).toBeVisible();
    await user.click(screen.getByRole('button', { name: '生成新稿' }));
    expect(onRevise).toHaveBeenCalledWith([
      {
        rule_id: 'rule-decided',
        question_id: 'CQ1',
        question_fingerprint: 'fp-q1',
        choice: 'optional',
        supplement: '',
      },
      {
        rule_id: 'rule-clarify',
        question_id: 'CQ2',
        question_fingerprint: 'fp-q2',
        choice: 'confirm',
        supplement: '可换用其他设备',
      },
    ], []);

    await user.selectOptions(select, 'deny');
    expect(screen.getByText('否认澄清项：不写入对应关系')).toBeVisible();
    await user.selectOptions(select, 'uncertain');
    expect(screen.getByText('暂不确定：保留澄清问题待确认，不写入对应关系')).toBeVisible();
    await user.selectOptions(select, 'confirm');
    expect(screen.getByText('确认澄清项（有对齐关系时写入 OWL）')).toBeVisible();
  });

  it('提交失败时保留修改并提示；空规则与忙碌状态', async () => {
    const user = userEvent.setup();
    const onRevise = vi.fn().mockResolvedValue(false);
    const { rerender } = render(
      <ReviewPanel
        snapshot={makeSnapshot()}
        busy={false}
        onRevise={onRevise}
        onEditInput={vi.fn()}
        onCopySummary={vi.fn()}
      />,
    );
    await user.selectOptions(screen.getByLabelText('CQ1 每张订单是否必须产生排产任务？'), 'review');
    await userEvent.click(screen.getByText(/生成新稿或撤销后可下载/));
    expect(screen.getByText(/保留待确认，不追加限制/)).toBeVisible();
    await user.click(screen.getByRole('button', { name: '生成新稿' }));
    expect(onRevise).toHaveBeenCalledTimes(1);
    expect(screen.getByText('已修改')).toBeVisible();

    rerender(
      <ReviewPanel
        snapshot={makeSnapshot({ questions: [], parent_run_id: null, changes: [] })}
        busy={false}
        onRevise={onRevise}
        onEditInput={vi.fn()}
        onCopySummary={vi.fn()}
      />,
    );
    expect(screen.getByText('暂无待确认事项')).toBeVisible();
    expect(screen.getByText('（无题目）')).toBeVisible();

    rerender(
      <ReviewPanel
        snapshot={makeSnapshot()}
        busy
        onRevise={onRevise}
        onEditInput={vi.fn()}
        onCopySummary={vi.fn()}
      />,
    );
    expect(screen.getByLabelText('CQ1 每张订单是否必须产生排产任务？')).toBeDisabled();
    expect(screen.getByRole('button', { name: '生成新稿' })).toBeDisabled();
    expect(screen.getByRole('button', { name: '复制摘要' })).toBeDisabled();
    expect(screen.getByRole('button', { name: '编辑原问题' })).toBeDisabled();
  });
});

describe('ReviewPanel 结构图与逐题审阅', () => {
  it('按题展示原题、原子 CQ、术语、用户确认、公理、覆盖、测试与验证范围', async () => {
    const user = userEvent.setup();
    renderPanel();
    const scope = vi.spyOn(Element.prototype, 'scrollIntoView');
    expect(screen.queryByText('逐题审阅')).toBeNull();

    await user.click(screen.getAllByRole('button', { name: '定位原题 CQ1' })[0]);
    expect(scope).toHaveBeenCalled();
    const details = document.querySelector('#ai-draft-q-CQ1') as HTMLDetailsElement;
    expect(details.open).toBe(true);
    const panel = within(details);
    expect(panel.getByText('✓ 已提取')).toBeVisible();
    expect(panel.getByText('• 待确认')).toBeVisible();
    expect(panel.getByText('— 未确认')).toBeVisible();

    expect(panel.queryByText(/原行号 1/)).toBeNull();
    expect(panel.getByText('问题拆解')).toBeVisible();
    expect(panel.getByText('订单产生哪些排产任务？')).toBeVisible();
    expect(panel.getByText(/领域问题 · ro-2/)).not.toBeVisible();
    await user.click(panel.getByText('查看拆解依据'));
    expect(panel.getByText(/领域问题 · ro-2/)).toBeVisible();
    expect(panel.queryByText(/重组：/)).toBeNull();
    expect(
      panel.getByText(
        /订单（Order）、排产任务（SchedTask）、驱动排产（drivesScheduling）、优先级（priority）/,
      ),
    ).toBeVisible();
    expect(panel.queryByText('建议关系 · 未写入：')).toBeNull();
    expect(panel.queryByText('用户确认：')).toBeNull();
    expect(panel.queryByText('无用户确认的变更')).toBeNull();
    await user.click(panel.getByText(/OWL 公理/));
    expect(panel.getAllByText('Order ⊑ ∃drivesScheduling.SchedTask')).toHaveLength(2);
    expect(panel.getByText(/依据：AI 推断；理由：默认只建关系/)).toBeVisible();
    expect(panel.getByText('覆盖情况：')).toBeVisible();
    expect(panel.getByText(/部分覆盖：缺少排产任务类型/)).toBeVisible();
    expect(panel.getByText(/待确认项：是否每张订单都必须产生排产任务/)).toBeVisible();
    expect(panel.getByText('测试结果：')).toBeVisible();
    expect(panel.getByText(/1 项测试未通过/)).toBeVisible();
    expect(panel.getByText(/Failed/)).toBeVisible();
    expect(panel.getByText(/（未满足）/)).toBeVisible();
    expect(panel.getByText('验证范围：')).toBeVisible();
    expect(panel.getByText('本地六项检查（部分未执行）')).toBeVisible();

    await user.click(screen.getByRole('button', { name: '定位原题 CQ2' }));
    const second = document.querySelector('#ai-draft-q-CQ2') as HTMLDetailsElement;
    expect(second.open).toBe(true);
    const q2 = within(second);
    expect(q2.queryByText('直接使用原题')).toBeNull();
    expect(q2.getByText('未提取到术语')).toBeVisible();
    expect(q2.queryByText(/OWL 公理/)).toBeNull();
    expect(q2.getByText('待澄清')).toBeVisible();
  });

  it('无标题/无规则补充与修改稿无变更时简洁展示，载入原问题触发回调', async () => {
    const user = userEvent.setup();
    const { onEditInput } = renderPanel({
      snapshot: makeSnapshot({
        parent_run_id: 'run-parent',
        changes: [],
        questions: [{ id: 'CQ9', text: '仅有原题' }],
      }),
    });
    expect(screen.getByText('暂无待确认事项')).toBeVisible();
    expect(screen.queryByText('查看修改记录')).toBeNull();
    expect(screen.queryByText(/已应用变更/)).toBeNull();
    await user.click(screen.getByRole('button', { name: '编辑原问题' }));
    expect(onEditInput).toHaveBeenCalledTimes(1);
  });

  it('无父任务时不显示修改稿行，title 缺失的回退文案可见', () => {
    renderPanel({
      snapshot: makeSnapshot({
        parent_run_id: null,
        changes: [],
        questions: [
          {
            id: 'CQ5',
            text: '原题',
            rules: [
              { ...cardPending, rule_id: 'no-title', question_id: '', question: '', question_text: '' },
            ],
          },
        ],
      }),
    });
    expect(screen.queryByText(/本稿为修改稿/)).toBeNull();
    expect(screen.getByText('（无规则文案）')).toBeVisible();
    expect(screen.getByText(/原题：原题/)).toBeVisible();
  });
});

it('撤销修改恢复原稿并解除下载限制', async () => {
  const { onDirtyChange, onRevise } = renderPanel();
  const field = screen.getByLabelText('CQ1 每张订单是否必须产生排产任务？');
  await userEvent.selectOptions(field, 'required');
  await userEvent.click(screen.getByText('撤销修改'));
  expect(field).toHaveValue('');
  expect(onDirtyChange).toHaveBeenLastCalledWith(false);
  expect(onRevise).not.toHaveBeenCalled();
});
it('筛选与题号检索共同生效', async () => {
  renderPanel();
  await userEvent.click(screen.getByRole('button', { name: /^待确认 / }));
  await userEvent.type(screen.getByLabelText('搜索业务问题'), 'cq2');
  expect(document.querySelector('#ai-draft-q-CQ1')).toBeNull();
  expect(document.querySelector('#ai-draft-q-CQ2')).toBeTruthy();
});

it('相同题文的数量约束按关系区分，修改摘要保留关系名', async () => {
  const rules = ['产生排产任务', '关联排产任务'].map((predicate_label, i) => ({
    ...cardPending,
    kind: 'cardinality',
    rule_id: 'rel-' + i,
    predicate_label,
  }));
  renderPanel({ snapshot: makeSnapshot({ questions: [{ id: 'CQ1', text: '订单有哪些任务？', rules }] }) });
  await userEvent.selectOptions(screen.getByRole('combobox', { name: /「产生排产任务」关系/ }), 'required');
  expect(screen.getByRole('combobox', { name: /「关联排产任务」关系/ })).toHaveValue('');
  await userEvent.click(screen.getByText(/生成新稿或撤销后可下载/));
  expect(screen.getByText(/CQ1：「产生排产任务」关系/)).toBeVisible();
});

it('必须确认展示单多值答案，可选完善折叠，不要求用户回答全部规则', async () => {
  const upper: Rule = {
    ...clarifyPending,
    question_id: 'CQ1',
    rule_id: 'upper',
    question: '一条订单明细是只对应一种货品，还是可以包含多种货品？',
    priority: 'required',
    answer_type: 'upper',
    proposal: null,
    choices: ['one', 'many', 'uncertain'],
    choice_labels: { one: '最多一种', many: '允许多种', uncertain: '暂不确定' },
  };
  const { onRevise } = renderPanel({
    snapshot: makeSnapshot({
      questions: [{ id: 'CQ1', text: '订单明细', rules: [upper, { ...cardPending, priority: 'optional' }] }],
    }),
  });
  expect(screen.getByText(/必须确认 · 1/)).toBeVisible();
  expect(screen.getByText(/可选完善 · 1/).closest('details')?.open).toBe(false);
  expect(screen.queryByRole('radio', { name: '否认' })).toBeNull();
  await userEvent.click(screen.getByRole('radio', { name: '最多一种' }));
  await userEvent.click(screen.getByText('生成新稿'));
  expect(onRevise).toHaveBeenCalledWith([expect.objectContaining({ choice: 'one' })], []);
});

it('开放澄清直接填写说明，不需要先确认是非', async () => {
  const open: Rule = {
    ...clarifyPending,
    priority: 'recommended',
    answer_type: 'open',
    choices: ['explain', 'uncertain'],
    proposal: null,
  };
  const { onRevise } = renderPanel({
    snapshot: makeSnapshot({ questions: [{ id: 'CQ2', text: '设备调度', rules: [open] }] }),
  });
  await userEvent.type(screen.getByRole('textbox', { name: /业务说明/ }), '只可换用同类设备');
  expect(screen.getByText(/发送至所选模型/)).toBeVisible();
  await userEvent.click(screen.getByText('生成新稿'));
  expect(onRevise).toHaveBeenCalledWith([
    expect.objectContaining({ choice: 'explain', supplement: '只可换用同类设备' }),
  ], []);
});

const CONFLICT: NonNullable<Snapshot['conflict']> = {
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
    { signature: 'sig-2', text: '订单 ⊑ ∃产生.排产任务', sources: ['CQ1'], origin: 'ai_inferred' },
  ],
  groups: [],
};

describe('ReviewPanel 人工排除冲突公理', () => {
  it('冲突卡片与 exclude_axiom 动作说明同源，缺失动作时本地降级', () => {
    renderPanel({
      snapshot: makeSnapshot({
        conflict: CONFLICT,
        actions: [
          {
            action_id: 'exclude_axiom',
            kind: 'exclude_axiom',
            title: '排除冲突公理并生成新稿',
            detail: '同源说明：系统不会替用户选择。',
          },
        ],
      }),
    });
    expect(screen.getByRole('region', { name: '冲突公理人工排除' })).toBeVisible();
    expect(screen.getByText('同源说明：系统不会替用户选择。')).toBeVisible();
    expect(screen.getByText('移除任一公理可解除冲突')).toBeVisible();
  });

  it('动作文案缺失时降级为本地说明', () => {
    renderPanel({
      snapshot: makeSnapshot({ conflict: CONFLICT, actions: [] }),
    });
    expect(screen.getByText('可勾选下方公理并填写原因；系统不会替用户选择。')).toBeVisible();
  });

  it('勾选公理→填写原因与说明→弹窗确认（含锁定警告）→取消不提交→确认回传载荷', async () => {
    const user = userEvent.setup();
    const { onRevise, onCopySummary, onDirtyChange } = renderPanel({
      snapshot: makeSnapshot({
        conflict: CONFLICT,
        questions: [],
        changes: [],
        actions: [{ action_id: 'exclude_axiom', kind: 'exclude_axiom', detail: '同源说明' }],
      }),
    });
    expect(screen.getByRole('button', { name: '生成新稿' })).toBeDisabled();
    expect(screen.getByRole('button', { name: '复制摘要' })).toBeEnabled();
    const checkbox = screen.getByLabelText('排除公理 订单 ⊑ ∀产生.排产任务（至多一个）');
    const alertText = () =>
      screen.getAllByRole('alert').map((node) => node.textContent || '').join(' ');
    await user.click(checkbox);
    expect(alertText()).toContain('请为已选公理选择排除原因');
    expect(screen.getByRole('button', { name: '生成新稿' })).toBeDisabled();
    expect(screen.getByRole('button', { name: '复制摘要' })).toBeDisabled();
    expect(onDirtyChange).toHaveBeenLastCalledWith(true);

    await user.selectOptions(screen.getByLabelText('排除原因：订单 ⊑ ∀产生.排产任务（至多一个）'), 'other');
    expect(alertText()).toContain('排除原因为「其他」时请填写说明');
    expect(screen.getByRole('button', { name: '生成新稿' })).toBeDisabled();
    await user.type(
      screen.getByLabelText('排除说明：订单 ⊑ ∀产生.排产任务（至多一个）'),
      '保留评估',
    );
    expect(screen.getByText(/排除公理：订单 ⊑ ∀产生\.排产任务（至多一个）（其他；说明：保留评估）/)).toBeInTheDocument();
    await user.click(screen.getByText(/生成新稿或撤销后可下载/));
    expect(
      screen.getByText('排除公理：订单 ⊑ ∀产生.排产任务（至多一个）（其他；说明：保留评估）'),
    ).toBeVisible();

    const revise = screen.getByRole('button', { name: '生成新稿' });
    expect(revise).toBeEnabled();
    await user.click(revise);
    expect(onRevise).not.toHaveBeenCalled();
    expect(await screen.findByText('确认排除冲突公理并生成新稿？')).toBeInTheDocument();
    expect(screen.getAllByText('该约束来自用户确认/原文强制要求，排除后新稿不再写入').length).toBeGreaterThanOrEqual(2);
    expect(screen.getAllByText(/排除公理：订单 ⊑ ∀产生\.排产任务（至多一个）/).length).toBeGreaterThan(0);
    await user.click(screen.getByRole('button', { name: /取\s*消/ }));
    expect(onRevise).not.toHaveBeenCalled();

    await user.click(screen.getByRole('button', { name: '生成新稿' }));
    await user.click(await screen.findByRole('button', { name: '确认并生成新稿' }));
    expect(onRevise).toHaveBeenCalledTimes(1);
    expect(onRevise).toHaveBeenCalledWith([], [
      { signature: 'sig-1', reason: 'other', note: '保留评估' },
    ]);
    await vi.waitFor(() =>
      expect(screen.getByLabelText('排除公理 订单 ⊑ ∀产生.排产任务（至多一个）')).not.toBeChecked(),
    );
  });

  it('撤销修改清空规则与排除草稿并恢复本稿/摘要按钮', async () => {
    const user = userEvent.setup();
    const { onRevise } = renderPanel({
      snapshot: makeSnapshot({ conflict: CONFLICT, questions: [], changes: [] }),
    });
    await user.click(screen.getByLabelText('排除公理 订单 ⊑ ∃产生.排产任务'));
    expect(screen.getByRole('button', { name: '生成新稿' })).toBeDisabled();
    await user.click(screen.getByRole('button', { name: '撤销修改' }));
    expect(screen.queryByLabelText('排除原因：订单 ⊑ ∃产生.排产任务')).toBeNull();
    expect(screen.getByRole('button', { name: '复制摘要' })).toBeEnabled();
    expect(onRevise).not.toHaveBeenCalled();
  });

  it('提交失败保留排除草稿，不关闭前提示错误文案', async () => {
    const user = userEvent.setup();
    const onRevise = vi.fn().mockResolvedValue(false);
    render(
      <ReviewPanel
        snapshot={makeSnapshot({ conflict: CONFLICT, questions: [], changes: [] })}
        busy={false}
        onRevise={onRevise}
        onEditInput={vi.fn()}
        onCopySummary={vi.fn()}
      />,
    );
    await user.click(screen.getByLabelText('排除公理 订单 ⊑ ∃产生.排产任务'));
    await user.selectOptions(screen.getByLabelText('排除原因：订单 ⊑ ∃产生.排产任务'), 'wrong_source');
    await user.click(screen.getByRole('button', { name: '生成新稿' }));
    await user.click(await screen.findByRole('button', { name: '确认并生成新稿' }));
    expect(onRevise).toHaveBeenCalledWith([], [{ signature: 'sig-2', reason: 'wrong_source' }]);
    expect(screen.getByLabelText('排除公理 订单 ⊑ ∃产生.排产任务')).toBeChecked();
    expect(screen.getByRole('button', { name: '生成新稿' })).toBeEnabled();
  });

  it('仅改规则不弹排除确认框，并直接提交空排除数组', async () => {
    const user = userEvent.setup();
    const { onRevise } = renderPanel();
    expect(screen.queryByRole('region', { name: '冲突公理人工排除' })).toBeNull();
    await user.selectOptions(screen.getByLabelText('CQ1 每张订单是否必须产生排产任务？'), 'required');
    await user.click(screen.getByRole('button', { name: '生成新稿' }));
    expect(screen.queryByText('确认排除冲突公理并生成新稿？')).toBeNull();
    expect(onRevise).toHaveBeenCalledWith(
      expect.arrayContaining([expect.objectContaining({ rule_id: 'rule-card', choice: 'required' })]),
      [],
    );
  });
});
