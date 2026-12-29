import { buildGraph } from './graphFixture.test-utils';
import { describe, expect, it } from 'vitest';
import {
  buildDecisions,
  choiceLabel,
  choicesFor,
  collectTerms,
  describeChanges,
  dirtyRuleRows,
  flattenRules,
  hasDirtyRules,
  isPendingRule,
  isRuleDirty,
  ruleChoice,
  ruleSupplement,
  setRuleDraft,
  sortedRuleRows,
  termText,
  type RuleDrafts,
} from './model';
import type { Question, Rule } from './types';

const cardRule: Rule = {
  rule_id: 'rule-1',
  kind: 'cardinality',
  question_id: 'CQ1',
  question_fingerprint: 'fp-1',
  question_text: '订单可以产生哪些排产任务？',
  question: '每张订单是否必须产生排产任务？',
  choices: ['optional', 'required', 'review'],
  status: 'pending',
  decision: null,
  supplement: '',
};

const clarifyRule: Rule = {
  rule_id: 'rule-2',
  kind: 'clarification',
  question_id: 'CQ2',
  question_fingerprint: 'fp-2',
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

function questionWith(partial: Partial<Question>): Question {
  return { id: 'CQ1', text: '原题', fingerprint: 'q-fp', ...partial };
}

describe('model 本体结构图', () => {
  const questions: Question[] = [
    questionWith({
      id: 'CQ1',
      terms: {
        classes: [
          { local_name: 'Order', label: '订单' },
          { local_name: 'SchedTask', label: '排产任务' },
          { local_name: '', label: '忽略' },
        ],
        object_properties: [
          { local_name: 'drivesScheduling', label: '驱动排产', domain: 'Order', range: 'SchedTask' },
          { local_name: '', label: '忽略', domain: 'Order', range: 'SchedTask' },
        ],
        data_properties: [
          { local_name: 'priority', label: '优先级', domain: 'Order', range: 'string' },
          { local_name: 'orphan', label: '孤立属性', range: 'string' },
          { local_name: '', label: '忽略' },
        ],
      },
    }),
    questionWith({
      id: 'CQ2',
      terms: {
        classes: [{ local_name: 'Order', label: '订单' }],
        object_properties: [
          { local_name: 'drivesScheduling', label: '驱动排产', domain: 'Order', range: 'SchedTask' },
          { local_name: 'missingRange', label: '缺失范围', domain: 'Order' },
        ],
        data_properties: [
          { local_name: 'orderNo', label: '订单编号', domain: 'Order', range: 'string' },
          { local_name: 'orphan', label: '孤立属性', range: 'string' },
        ],
      },
    }),
  ];

  it('汇总节点、对象属性边、未定位关系与未绑定数据属性', () => {
    const graph = buildGraph(questions);
    expect(graph.nodes.map((node) => node.id)).toEqual(['Order', 'SchedTask']);
    const order = graph.nodes.find((node) => node.id === 'Order');
    expect(order?.label).toBe('订单');
    expect(order?.sources.sort()).toEqual(['CQ1', 'CQ2']);
    expect(order?.dataProperties.map((prop) => prop.local_name)).toEqual(['priority', 'orderNo']);
    expect(graph.edges).toHaveLength(1);
    expect(graph.edges[0]).toMatchObject({
      source: 'Order',
      target: 'SchedTask',
      predicate: 'drivesScheduling',
      label: '驱动排产',
    });
    expect(graph.edges[0].questionIds).toEqual(['CQ1', 'CQ2']);
    expect(graph.unplaced).toHaveLength(1);
    expect(graph.unplaced[0]).toMatchObject({ predicate: 'missingRange', domain: 'Order', range: null });
    expect(graph.unplaced[0].questionIds).toEqual(['CQ2']);
    expect(graph.unboundData).toEqual([{ local_name: 'orphan', label: '孤立属性', range: 'string' }]);
    expect(buildGraph([])).toEqual({ nodes: [], edges: [], unplaced: [], unboundData: [] });
  });

  it('数据属性缺少 domain 时使用类标识作为占位节点并补全标签', () => {
    const graph = buildGraph([
      questionWith({
        terms: {
          data_properties: [{ local_name: 'createdAt', label: '', domain: 'Order', range: 'date' }],
          object_properties: [{ local_name: 'hasLine', label: '', domain: 'Order', range: 'OrderLine' }],
        },
      }),
    ]);
    expect(graph.nodes.map((node) => node.id)).toEqual(['Order', 'OrderLine']);
    expect(graph.nodes[0].dataProperties[0]).toMatchObject({
      local_name: 'createdAt',
      label: 'createdAt',
      range: 'date',
    });
    expect(graph.edges[0]).toMatchObject({ predicate: 'hasLine', label: 'hasLine' });
  });

});

describe('model 术语、溯源与规则决策', () => {
  it('合并术语表并保留来源与别名', () => {
    const terms = collectTerms([
      questionWith({
        id: 'CQ1',
        terms: {
          classes: [
            { local_name: 'Order', label: '订单', aliases: ['订单单'] },
            { local_name: 'Task', label: '任务' },
          ],
          object_properties: [{ local_name: 'p', label: '属性', aliases: ['关联'], domain: 'Order', range: 'Task' }],
          data_properties: [{ local_name: 'd', label: '编号', aliases: ['单号'], domain: 'Order', range: 'string' }],
        },
      }),
      questionWith({
        id: 'CQ2',
        terms: {
          classes: [{ local_name: 'Order', label: '订单', aliases: ['订单单', '单'] }],
          object_properties: [{ local_name: 'p', label: '属性', aliases: ['关联', '关系'], domain: 'Order', range: 'Task' }],
          data_properties: [{ local_name: '', label: '忽略' }],
        },
      }),
    ]);
    expect(terms.classes).toHaveLength(2);
    expect(terms.classes[0].aliases).toEqual(['订单单', '单']);
    expect(terms.classes[0].sources).toEqual(['CQ1', 'CQ2']);
    expect(terms.classes[1]).toMatchObject({ local_name: 'Task', label: '任务' });
    expect(terms.objectProperties).toHaveLength(1);
    expect(terms.objectProperties[0].aliases).toEqual(['关联', '关系']);
    expect(terms.objectProperties[0].sources).toEqual(['CQ1', 'CQ2']);
    expect(terms.dataProperties).toHaveLength(1);
    expect(terms.dataProperties[0]).toMatchObject({ domain: 'Order', range: 'string' });
    expect(terms.dataProperties[0].aliases).toEqual(['单号']);
  });

  it('拼接术语文本与溯源行', () => {
    expect(termText(questionWith({}))).toBe('未提取到术语');
    expect(
      termText(
        questionWith({
          terms: {
            classes: [{ local_name: 'Order', label: '订单' }],
            object_properties: [{ local_name: 'drivesScheduling', label: '驱动排产' }],
            data_properties: [{ local_name: 'orderNo', label: '' }],
          },
        }),
      ),
    ).toBe('订单（Order）、驱动排产（drivesScheduling）、orderNo');
  });

  it('展开、排序并选择规则', () => {
    const questions = [
      questionWith({
        id: 'Q1',
        rules: [
          { ...cardRule, rule_id: 'decided', status: 'decided', decision: 'optional' },
          { rule_id: '' } as Rule,
        ],
      }),
      questionWith({ id: 'Q2', rules: [{ ...clarifyRule }] }),
    ];
    expect(flattenRules(questions).map((row) => row.rule.rule_id)).toEqual(['decided', 'rule-2']);
    expect(sortedRuleRows(questions).map((row) => row.rule.rule_id)).toEqual(['rule-2', 'decided']);
    expect(isPendingRule({ ...cardRule, status: 'decided' })).toBe(false);
    expect(isPendingRule({ ...cardRule, status: undefined })).toBe(true);
    expect(choicesFor(cardRule)).toEqual(['optional', 'required', 'review']);
    expect(choicesFor({ ...clarifyRule, choices: [] })).toEqual(['confirm', 'deny', 'uncertain']);
    expect(choicesFor({ ...cardRule, choices: undefined, kind: 'unknown' })).toEqual([
      'optional',
      'required',
      'review',
    ]);
    expect(choiceLabel({ kind: 'cardinality' }, 'optional')).toBe('允许暂时没有');
    expect(choiceLabel({ kind: 'cardinality', choice_labels: { optional: '可空' } }, 'optional')).toBe(
      '可空',
    );
    expect(choiceLabel({ kind: 'cardinality' }, 'custom')).toBe('custom');
  });

  it('编辑草稿并生成提交决定', () => {
    const questions = [
      questionWith({ id: 'CQ1', rules: [cardRule] }),
      questionWith({ id: 'CQ2', fingerprint: 'q2-fp', rules: [clarifyRule] }),
    ];
    let drafts: RuleDrafts = {};
    expect(ruleChoice(cardRule, drafts)).toBe('');
    expect(ruleSupplement(clarifyRule, drafts)).toBe('');
    expect(buildDecisions(questions, drafts)).toEqual([]);
    expect(isRuleDirty(cardRule, drafts)).toBe(false);
    expect(hasDirtyRules(questions, drafts)).toBe(false);

    drafts = setRuleDraft(drafts, cardRule, { choice: 'required' });
    drafts = setRuleDraft(drafts, clarifyRule, { choice: 'confirm' });
    drafts = setRuleDraft(drafts, clarifyRule, { supplement: '可换用其他设备' });
    expect(ruleChoice(cardRule, drafts)).toBe('required');
    expect(ruleSupplement(clarifyRule, drafts)).toBe('可换用其他设备');
    expect(isRuleDirty(cardRule, drafts)).toBe(true);
    expect(dirtyRuleRows(questions, drafts)).toHaveLength(2);
    expect(hasDirtyRules(questions, drafts)).toBe(true);
    expect(buildDecisions(questions, drafts)).toEqual([
      {
        rule_id: 'rule-1',
        question_id: 'CQ1',
        question_fingerprint: 'fp-1',
        choice: 'required',
        supplement: '',
      },
      {
        rule_id: 'rule-2',
        question_id: 'CQ2',
        question_fingerprint: 'fp-2',
        choice: 'confirm',
        supplement: '可换用其他设备',
      },
    ]);

    const saved: Rule = { ...clarifyRule, decision: 'deny', supplement: '原说明' };
    expect(isRuleDirty(saved, { [saved.rule_id]: { choice: 'deny', supplement: '原说明' } })).toBe(false);
    expect(isRuleDirty(saved, { [saved.rule_id]: { choice: 'deny', supplement: '新说明' } })).toBe(true);
    expect(
      buildDecisions(
        [questionWith({ id: 'Q9', rules: [{ ...cardRule, rule_id: 'no-qid', question_id: '' } as Rule] })],
        {
          'no-qid': { choice: 'review', supplement: '' },
        },
      ),
    ).toEqual([
      {
        rule_id: 'no-qid',
        question_id: 'Q9',
        question_fingerprint: 'fp-1',
        choice: 'review',
        supplement: '',
      },
    ]);
  });

  it('生成中文修改差异说明', () => {
    const questions = [
      questionWith({ id: 'CQ1', rules: [cardRule] }),
      questionWith({ id: 'CQ2', rules: [clarifyRule] }),
    ];
    expect(describeChanges(questions, { 'rule-1': { choice: 'optional', supplement: '' } })).toEqual([
      'CQ1：每张订单是否必须产生排产任务？：待确认 → 允许暂时没有（不添加最低数量限制）',
    ]);
    expect(describeChanges(questions, { 'rule-1': { choice: 'review', supplement: '' } })).toEqual([
      'CQ1：每张订单是否必须产生排产任务？：待确认 → 暂不确定（保留待确认，不追加限制）',
    ]);
    expect(
      describeChanges(questions, { 'rule-2': { choice: 'confirm', supplement: '可换用其他设备' } }),
    ).toEqual([
      'CQ2：故障时能否换用其他设备？：待确认 → 确认（确认并写入关系 设备故障 → 影响 → 订单延期）；补充说明：可换用其他设备',
    ]);
    expect(
      describeChanges(
        [questionWith({ id: 'Q', rules: [{ ...clarifyRule, rule_id: 'c2', proposal: null }] })],
        {
          c2: { choice: 'confirm', supplement: '' },
        },
      ),
    ).toEqual(['CQ2：故障时能否换用其他设备？：待确认 → 确认（确认澄清项）']);
    expect(describeChanges(questions, { 'rule-2': { choice: 'deny', supplement: '' } })[0]).toContain(
      '（否认澄清项，不写入对应关系）',
    );
    expect(describeChanges(questions, { 'rule-2': { choice: 'uncertain', supplement: '' } })[0]).toContain(
      '（保留待确认）',
    );
  });
});
