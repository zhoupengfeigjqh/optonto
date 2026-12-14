/**
 * 接口 `inputSchema` 的展示投影（纯逻辑，可直接单测）。
 *
 * 为什么要抽出来：预览此前只显示工具名，用户看不到「哪些参数必填、哪些是至少传一个」，
 * 保存后才在运行期被 400 打回。这里把 schema 收敛成三样东西：
 * 业务入参（名称/类型/是否必传/是否属于「至少传一个」组）、OR 组、分页参数。
 *
 * 与后端 `services/interface_schema.py` 同源：`required` = 全必传（AND），
 * `anyOf[].required` = 至少传一个（OR，只支持一组）；`limit` / `offset` 是生成器追加的
 * 分页参数，不算业务入参（列表页的 `param_count` 也是这么排除的）。
 */
import type { JsonSchemaNode, OpMode, ScriptStepInput } from '@/api/database-connections';

/** 生成器追加的分页参数：不是业务入参，摘要里直接排除（列表页 param_count 同口径） */
const PAGING_KEYS = ['limit', 'offset'];

export interface ParamSummary {
  name: string;
  type: string;
  /** 全必传（对应 schema.required） */
  required: boolean;
  /** 属于「至少传一个」组（对应 schema.anyOf） */
  inAnyGroup: boolean;
}

export interface SchemaSummary {
  params: ParamSummary[];
  /** 至少传一个的组；后端只产一组，保持数组形态以便兼容后续多组 */
  anyGroups: string[][];
}

const isText = (value: unknown): value is string => typeof value === 'string' && value.trim() !== '';

/** 把 inputSchema 收敛成可渲染的摘要；缺 schema 时返回空摘要（不抛错，调用方照常渲染） */
export function summarizeInputSchema(schema?: JsonSchemaNode | null): SchemaSummary {
  const properties = schema?.properties ?? {};
  const required = new Set((schema?.required ?? []).filter(isText));
  // 后端每字段一个分句（[{required:[a]},{required:[b]}]），语义上属于**同一组**「至少传一个」，
  // 所以这里合并成一个组再展示；多组是未来扩展，结构上仍用数组承载。
  const clauses = (schema?.anyOf ?? [])
    .map(group => (group?.required ?? []).filter(name => isText(name) && name in properties))
    .filter(group => group.length > 0);
  const anyGroups = clauses.length > 0 ? [Array.from(new Set(clauses.flat()))] : [];
  const grouped = new Set(anyGroups.flat());

  const params: ParamSummary[] = [];
  for (const [name, node] of Object.entries(properties)) {
    if (PAGING_KEYS.includes(name)) continue; // 分页参数由运行期追加，不算业务入参
    params.push({
      name,
      type: typeof node?.type === 'string' && node.type ? node.type : 'string',
      required: required.has(name),
      inAnyGroup: grouped.has(name),
    });
  }
  return { params, anyGroups };
}

/** 一句中文口径：`必传：a；至少传一个：b/c`；没有任何约束时返回「全部可选」 */
export function describeRequirement(summary: SchemaSummary): string {
  const parts: string[] = [];
  const allRequired = summary.params.filter(param => param.required).map(param => param.name);
  if (allRequired.length > 0) parts.push(`必传：${allRequired.join('、')}`);
  for (const group of summary.anyGroups) {
    if (group.length > 1) parts.push(`至少传一个：${group.join('/')}`);
  }
  return parts.length > 0 ? parts.join('；') : '全部可选';
}

// ─── 三种模式的展示口径（016）────────────────────────────────────────────────

export const MODE_LABELS: Record<OpMode, string> = {
  table: '表',
  custom: '自定义',
  script: '事务',
};

export const STEP_OP_LABELS: Record<ScriptStepInput['op'], string> = {
  insert: '新增',
  update: '修改',
  delete: '删除',
  query: '守卫查询',
};

export interface ScriptStepSummary {
  /** 1 起的步骤序号（与后端错误文案里的「第 N 步」同口径） */
  index: number;
  op: ScriptStepInput['op'];
  opLabel: string;
  statement: string;
  /** `影响 1 行` / `返回 1 行（0=必须不存在）`；缺失时给「未声明」 */
  expectation: string;
}

/** 事务详情投影：列表只给 `{op, statement, expect_*}`，这里补序号与中文口径 */
export function summarizeScriptSteps(steps?: ScriptStepInput[] | null): ScriptStepSummary[] {
  return (steps ?? []).map((step, position) => {
    const write = step.op !== 'query';
    const value = write ? step.expect_affected : step.expect_rows;
    const expectation = value === undefined || value === null
      ? '未声明'
      : write
        ? `影响 ${value} 行`
        : `返回 ${value} 行${value === 0 ? '（必须不存在）' : ''}`;
    return {
      index: position + 1,
      op: step.op,
      opLabel: STEP_OP_LABELS[step.op] ?? step.op,
      statement: step.statement,
      expectation,
    };
  });
}
