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
import type { JsonSchemaNode } from '@/api/database-connections';

/** 生成器追加的分页参数：不是业务入参，展示时单列 */
export const PAGING_KEYS = ['limit', 'offset'];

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
  paging: string[];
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
  const paging: string[] = [];
  for (const [name, node] of Object.entries(properties)) {
    if (PAGING_KEYS.includes(name)) {
      paging.push(name);
      continue;
    }
    params.push({
      name,
      type: typeof node?.type === 'string' && node.type ? node.type : 'string',
      required: required.has(name),
      inAnyGroup: grouped.has(name),
    });
  }
  return { params, anyGroups, paging };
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
