/**
 * 自定义 SQL 编辑器的纯逻辑（无 React 依赖，可穷举单测）。
 *
 * 参数声明用一行一条的文本编辑（`name:type[:required]`），比表格控件更快也更不容易点错；
 * 「至少传一个」用一行指令 `# any: a, b`（与逐参数 `:required` 的 AND 语义并存），
 * 解析失败必须给出**具体哪一行**，否则用户只能干瞪眼（章程 IV：本地交互反馈要可读）。
 *
 * 契约：`specs/013-database-interfaces/contracts/rest-api.md` §8。
 */
import type { JsonSchemaNode, OpInput, SqlColumn, SqlParamDeclaration } from '@/api/database-connections';

export const PARAM_TYPES: SqlParamDeclaration['type'][] = ['string', 'integer', 'number', 'boolean'];
const PARAM_NAME_RE = /^[A-Za-z_][A-Za-z0-9_]*$/;

export interface ParamsParseResult {
  params: SqlParamDeclaration[];
  /** 「至少传一个」的参数组（来自 `# any: a, b`）；空数组 = 不限 */
  requireAny: string[];
  error: string | null;
}

/** `# any: a, b`（也接受中文冒号/逗号）；其余 `#` 行按注释忽略 */
const ANY_DIRECTIVE_RE = /^#\s*any\s*[:：]\s*(.+)$/i;

/** `startDate:string:required` → `{name, type, required}`；空行与 `#` 注释忽略 */
export function parseParamsText(text: string): ParamsParseResult {
  const params: SqlParamDeclaration[] = [];
  const seen = new Set<string>();
  const lines = text.split('\n');
  let anyGroup: { names: string[]; line: number } | null = null;

  for (let index = 0; index < lines.length; index += 1) {
    const line = lines[index].trim();
    if (!line) continue;
    if (line.startsWith('#')) {
      const matched = ANY_DIRECTIVE_RE.exec(line);
      if (!matched) continue; // 普通注释
      if (anyGroup) {
        return { params: [], requireAny: [], error: `第 ${index + 1} 行：# any 只能声明一组` };
      }
      const names = matched[1]
        .split(/[,，]/)
        .map(name => name.trim())
        .filter(name => name.length > 0);
      anyGroup = { names, line: index + 1 };
      continue;
    }
    const parts = line.split(':').map(part => part.trim());
    const [name, type, flag] = parts;
    if (!name || !PARAM_NAME_RE.test(name)) {
      return { params: [], requireAny: [], error: `第 ${index + 1} 行：参数名不合法（只允许字母、数字与下划线，且不以数字开头）` };
    }
    if (seen.has(name)) {
      return { params: [], requireAny: [], error: `第 ${index + 1} 行：参数 ${name} 重复` };
    }
    if (!PARAM_TYPES.includes(type as SqlParamDeclaration['type'])) {
      return { params: [], requireAny: [], error: `第 ${index + 1} 行：类型必须是 ${PARAM_TYPES.join(' / ')}` };
    }
    seen.add(name);
    const param: SqlParamDeclaration = { name, type: type as SqlParamDeclaration['type'] };
    if (flag && flag !== 'required') {
      return { params: [], requireAny: [], error: `第 ${index + 1} 行：只有 required 标记，其余字段请留空` };
    }
    if (flag === 'required') param.required = true;
    params.push(param);
  }

  if (!anyGroup) return { params, requireAny: [], error: null };
  if (anyGroup.names.length < 2) {
    return {
      params: [], requireAny: [],
      error: `第 ${anyGroup.line} 行：# any 至少需要两个参数（单参数请标 :required）`,
    };
  }
  const unknown = anyGroup.names.filter(name => !seen.has(name));
  if (unknown.length > 0) {
    return {
      params: [], requireAny: [],
      error: `第 ${anyGroup.line} 行：# any 含未声明的参数 ${unknown.join('、')}`,
    };
  }
  return { params, requireAny: Array.from(new Set(anyGroup.names)), error: null };
}

export interface SamplesParseResult {
  values: Record<string, unknown>;
  error: string | null;
}

/** 示例值（探测用）：空串 = 没有；必须是 JSON 对象 */
export function parseSampleValues(text: string): SamplesParseResult {
  const trimmed = text.trim();
  if (!trimmed) return { values: {}, error: null };
  try {
    const parsed = JSON.parse(trimmed);
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      return { values: {}, error: '示例值必须是 JSON 对象，如 {"startDate": "2026-01-01"}' };
    }
    return { values: parsed as Record<string, unknown>, error: null };
  } catch {
    return { values: {}, error: '示例值不是合法 JSON' };
  }
}

/** 把探测返回的 outputSchema 还原成输出列（手工声明为空时用于回填展示） */
export function columnsFromSchema(schema: JsonSchemaNode | undefined): SqlColumn[] {
  const properties = schema?.properties?.result?.items?.properties ?? {};
  return Object.entries(properties).map(([name, node]) => ({
    name,
    type: node.type ?? 'string',
    description: node.description,
  }));
}

export interface CustomDraft {
  tables: string[];
  statement: string;
  params: SqlParamDeclaration[];
  /** `# any: a, b` 解析出的「至少传一个」组 */
  requireAny: string[];
  sampleValues: Record<string, unknown>;
  outputColumns: SqlColumn[];
}

/** 组装保存用的自定义操作；缺表/缺语句/缺输出列都返回可读错误而不是让后端兜底 */
export function buildCustomOp(draft: CustomDraft): { op: OpInput | null; error: string | null } {
  if (draft.tables.length === 0) return { op: null, error: '请至少勾选一张表' };
  if (!draft.statement.trim()) return { op: null, error: '请填写 SQL 语句' };
  if (draft.outputColumns.length === 0) return { op: null, error: '请先探测输出列或手工声明' };
  const op: OpInput = {
    op: 'query',
    mode: 'custom',
    tables: draft.tables,
    statement: draft.statement.trim(),
    sql_params: draft.params,
    sample_values: draft.sampleValues,
    output_columns: draft.outputColumns,
  };
  if (draft.requireAny.length > 0) {
    op.require = { mode: 'any', fields: draft.requireAny };
  }
  return { op, error: null };
}

/** 校验/探测的最小载荷（给按钮用，省得两处各拼一次） */
export function sqlPayload(draft: Pick<CustomDraft, 'tables' | 'statement' | 'params'>) {
  return { tables: draft.tables, statement: draft.statement.trim(), params: draft.params };
}
