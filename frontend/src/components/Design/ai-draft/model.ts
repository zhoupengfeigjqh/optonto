/** AI 初稿结构化模型：本体结构图、术语表、溯源与规则决策（纯函数，图与列表共用同一份映射）。 */
import { CHOICE_LABELS } from './constants';

import type { Decision, PropertyRef, Question, Rule } from './types';

export interface DataPropertyRow {
  local_name: string;
  label: string;
  range?: string | null;
}

export interface GraphNode {
  constraints?: string[];
  id: string;
  label: string;
  sources: string[];
  dataProperties: DataPropertyRow[];
}

export interface GraphEdge {
  id: string;
  source: string;
  target: string;
  predicate: string;
  label: string;
  questionIds: string[];
}

export interface GraphUnplaced {
  id: string;
  predicate: string;
  label: string;
  domain?: string | null;
  range?: string | null;
  questionIds: string[];
}

export interface GraphModel {
  nodes: GraphNode[];
  edges: GraphEdge[];
  unplaced: GraphUnplaced[];
  unboundData: DataPropertyRow[];
}

function addSource(list: string[], value: string): void {
  if (value && !list.includes(value)) list.push(value);
}

export interface TermRow {
  local_name: string;
  label: string;
  aliases: string[];
  sources: string[];
}

export interface PropertyRow {
  local_name: string;
  label: string;
  aliases: string[];
  domain?: string | null;
  range?: string | null;
  sources: string[];
}

export interface TermsTable {
  classes: TermRow[];
  objectProperties: PropertyRow[];
  dataProperties: PropertyRow[];
}

export function collectTerms(questions: Question[]): TermsTable {
  const classes = new Map<string, TermRow>();
  const objectProperties = new Map<string, PropertyRow>();
  const dataProperties = new Map<string, PropertyRow>();
  const addProp = (target: Map<string, PropertyRow>, prop: PropertyRef, source: string): void => {
    if (!prop?.local_name) return;
    const key = `${prop.local_name}|${prop.domain || ''}|${prop.range || ''}`;
    let row = target.get(key);
    if (!row) {
      row = {
        local_name: prop.local_name,
        label: prop.label || prop.local_name,
        aliases: [],
        domain: prop.domain ?? null,
        range: prop.range ?? null,
        sources: [],
      };
      target.set(key, row);
    }
    for (const alias of prop.aliases || []) {
      if (alias && !row.aliases.includes(alias)) row.aliases.push(alias);
    }
    addSource(row.sources, source);
  };
  for (const question of questions || []) {
    const terms = question.terms || {};
    for (const cls of terms.classes || []) {
      if (!cls.local_name) continue;
      let row = classes.get(cls.local_name);
      if (!row) {
        row = {
          local_name: cls.local_name,
          label: cls.label || cls.local_name,
          aliases: [],
          sources: [],
        };
        classes.set(cls.local_name, row);
      }
      for (const alias of cls.aliases || []) {
        if (alias && !row.aliases.includes(alias)) row.aliases.push(alias);
      }
      addSource(row.sources, question.id);
    }
    for (const prop of terms.object_properties || []) addProp(objectProperties, prop, question.id);
    for (const prop of terms.data_properties || []) addProp(dataProperties, prop, question.id);
  }
  return {
    classes: Array.from(classes.values()),
    objectProperties: Array.from(objectProperties.values()),
    dataProperties: Array.from(dataProperties.values()),
  };
}

export function termText(question: Question): string {
  const terms = question.terms || {};
  const pieces: string[] = [];
  const push = (label?: string, local?: string) => {
    const text = label || local || '';
    if (!text) return;
    pieces.push(local && label && label !== local ? `${label}（${local}）` : text);
  };
  for (const cls of terms.classes || []) push(cls.label, cls.local_name);
  for (const prop of terms.object_properties || []) push(prop.label, prop.local_name);
  for (const prop of terms.data_properties || []) push(prop.label, prop.local_name);
  return pieces.length ? pieces.join('、') : '未提取到术语';
}

export interface RuleRow {
  rule: Rule;
  question: Question;
}

export function flattenRules(questions: Question[]): RuleRow[] {
  const rows: RuleRow[] = [];
  for (const question of questions || []) {
    for (const rule of question.rules || []) {
      if (rule?.rule_id) rows.push({ rule, question });
    }
  }
  return rows;
}

export function isPendingRule(rule: Rule): boolean {
  return (rule.status || 'pending') === 'pending' && rule.priority !== 'optional' && !isDeferred(rule);
}
export function isDeferred(rule: Rule) {
  return rule.decision === 'uncertain' || rule.decision === 'review';
}
export const reviewLabels = {
  required: '必须确认',
  recommended: '建议确认',
  optional: '可选完善',
  deferred: '暂不确定',
  done: '已处理',
};
export function reviewGroup(rule: Rule): keyof typeof reviewLabels {
  if (isDeferred(rule)) return 'deferred';
  if (rule.status === 'decided') return 'done';
  return rule.priority ?? 'recommended';
}

export function sortedRuleRows(questions: Question[]): RuleRow[] {
  const rows = flattenRules(questions);
  return [
    ...rows.filter((row) => isPendingRule(row.rule)),
    ...rows.filter((row) => !isPendingRule(row.rule)),
  ];
}

export function choicesFor(rule: Rule): string[] {
  if (rule.choices?.length) return rule.choices;
  return Object.keys(CHOICE_LABELS[rule.kind || 'cardinality'] || CHOICE_LABELS.cardinality);
}

export function choiceLabel(rule: Pick<Rule, 'kind' | 'choice_labels'>, choice: string): string {
  if (rule.choice_labels?.[choice]) return rule.choice_labels[choice];
  return CHOICE_LABELS[rule.kind || 'cardinality']?.[choice] || choice;
}

export interface RuleDraft {
  choice: string;
  supplement: string;
}

export type RuleDrafts = Record<string, RuleDraft>;

export function ruleChoice(rule: Rule, drafts: RuleDrafts): string {
  return drafts[rule.rule_id]?.choice ?? rule.decision ?? '';
}

export function ruleSupplement(rule: Rule, drafts: RuleDrafts): string {
  return drafts[rule.rule_id]?.supplement ?? rule.supplement ?? '';
}

export function setRuleDraft(drafts: RuleDrafts, rule: Rule, patch: Partial<RuleDraft>): RuleDrafts {
  const current = drafts[rule.rule_id] || {
    choice: rule.decision ?? '',
    supplement: rule.supplement ?? '',
  };
  return {
    ...drafts,
    [rule.rule_id]: {
      choice: patch.choice ?? current.choice,
      supplement: patch.supplement ?? current.supplement,
    },
  };
}

export function isRuleDirty(rule: Rule, drafts: RuleDrafts): boolean {
  const draft = drafts[rule.rule_id];
  if (!draft) return false;
  const savedChoice = rule.decision ?? '';
  const savedSupplement = rule.supplement ?? '';
  return draft.choice !== savedChoice || (draft.supplement || '') !== savedSupplement;
}

export function dirtyRuleRows(questions: Question[], drafts: RuleDrafts): RuleRow[] {
  return flattenRules(questions).filter((row) => isRuleDirty(row.rule, drafts));
}

export function hasDirtyRules(questions: Question[], drafts: RuleDrafts): boolean {
  return dirtyRuleRows(questions, drafts).length > 0;
}

export function buildDecisions(questions: Question[], drafts: RuleDrafts): Decision[] {
  const decisions: Decision[] = [];
  for (const question of questions || []) {
    for (const rule of question.rules || []) {
      const choice = ruleChoice(rule, drafts);
      if (!choice || (rule.answer_type && !isRuleDirty(rule, drafts))) continue;
      const supplement = rule.kind === 'clarification' ? ruleSupplement(rule, drafts) : '';
      decisions.push({
        rule_id: rule.rule_id,
        question_id: rule.question_id || question.id,
        question_fingerprint: rule.question_fingerprint || question.fingerprint || '',
        choice,
        supplement,
      });
    }
  }
  return decisions;
}

function effectText(rule: Rule, choice: string): string {
  if (rule.answer_type) {
    if (choice === 'uncertain' || choice === 'review') return '（暂缓处理，不新增限制）';
    if (rule.answer_type === 'restriction') {
      if (choice === 'confirm') return '（采纳该限制并写入公理）';
      if (choice === 'deny') return '（不采纳该限制）';
    }
    if (choice === 'one' && rule.target) return '（只限制上限，不要求必须存在）';
    if (choice === 'many' && rule.target) return '（不添加数量上限）';
    if (
      choice === 'explain' ||
      rule.answer_type === 'semantic' ||
      (rule.kind === 'clarification' && !rule.target)
    )
      return '（按回答重新提取）';
    return '';
  }
  if (rule.kind === 'clarification') {
    if (choice === 'confirm') {
      const proposal = rule.proposal;
      if (proposal?.subject_label && proposal?.predicate_label && proposal?.object_label) {
        return `（确认并写入关系 ${proposal.subject_label} → ${proposal.predicate_label} → ${proposal.object_label}）`;
      }
      return '（确认澄清项）';
    }
    if (choice === 'deny') return '（否认澄清项，不写入对应关系）';
    return '（保留待确认）';
  }
  if (choice === 'required') return '（本次新增最低数量约束）';
  if (choice === 'optional') return '（不添加最低数量限制）';
  return '（保留待确认，不追加限制）';
}

// 同一对概念可以通过不同关系连接，数量约束必须指明具体关系。
export function ruleTitle(rule: Rule): string {
  const question = rule.question?.trim() || '（无规则文案）';
  const relation = rule.predicate_label?.trim() || rule.predicate;
  if (rule.kind !== 'cardinality' || !relation) return question;
  return `「${relation}」关系 · ${question}`;
}

export function describeChanges(questions: Question[], drafts: RuleDrafts): string[] {
  return dirtyRuleRows(questions, drafts).map(({ rule }) => {
    const before = rule.decision ? choiceLabel(rule, rule.decision) : '待确认';
    const after = choiceLabel(rule, ruleChoice(rule, drafts));
    const effect = effectText(rule, ruleChoice(rule, drafts));
    const supplement = rule.kind === 'clarification' ? ruleSupplement(rule, drafts) : '';
    const supplementText =
      supplement && supplement !== (rule.supplement || '') ? `；补充说明：${supplement}` : '';
    return `${rule.question_id}：${ruleTitle(rule)}：${before} → ${after}${effect}${supplementText}`;
  });
}

/** 仅统计可操作的规则，覆盖与业务测试分别判断。 */
export function reviewState(q: Question) {
  const pending = (q.rules ?? [])
    .filter((r) => r.rule_id && isPendingRule(r))
    .sort((a, b) => Number(b.priority === 'required') - Number(a.priority === 'required'));
  const incomplete = ['partial', 'missing'].includes(q.coverage?.state ?? '');
  const failed = q.effective_tests?.state === 'failed';
  const issues = [
    incomplete && (q.coverage?.summary || '问题未完整覆盖'),
    failed && (q.effective_tests?.summary || '业务测试未通过'),
  ].filter((v): v is string => !!v);
  return { pending, incomplete, failed, issues };
}
