/**
 * 接口编辑回显纯逻辑：把列表投影的 `sql`（+ outputSchema）还原成三种模式的编辑草稿。
 *
 * 保存复用「同名覆盖」路径（`createInterfaces` + `overwrite: true`），不新增后端写接口；
 * 工具名在编辑期锁定，避免改名导致映射页配置失效。
 */
import type { DatabaseInterface, JsonSchemaNode, ScriptStepInput, SqlColumn } from '@/api/database-connections';
import type { FieldSelection } from './interface-payload';
import type { CustomDraft } from './sql-query';
import type { ScriptDraft, ScriptStepDraft } from './transaction-script';

export type EditRequireMode = 'none' | 'all' | 'any';

export interface TableEditState {
  table: string;
  op: DatabaseInterface['op'];
  fields: FieldSelection;
  requireMode: EditRequireMode;
  fuzzy: boolean;
  title: string;
}

const OPS = ['query', 'create', 'update', 'delete'] as const;
const COLUMN_TYPES = ['string', 'integer', 'number', 'boolean'];

function emptyFields(): FieldSelection {
  return {
    query: { params: [], output: [] },
    create: { params: [], output: [] },
    update: { params: [], output: [] },
    delete: { params: [], output: [] },
  };
}

/** 表模式：把落盘的 `sql` 还原成选表/操作/字段/必填方式/标题 */
export function tableEditState(item: DatabaseInterface): TableEditState | null {
  const sql = item.sql;
  if (!sql || item.mode !== 'table') return null;
  const table = sql.table || item.tables[0] || '';
  const op = sql.op || item.op;
  if (!table || !OPS.includes(op)) return null;

  const fields = emptyFields();
  const select = [...(sql.select ?? [])];
  const where = [...(sql.where ?? [])];
  const write = [...(sql.write ?? [])];
  if (op === 'query') {
    fields.query = { params: where, output: select };
  } else if (op === 'create') {
    fields.create = { params: write, output: select };
  } else if (op === 'update') {
    fields.update = { params: write, output: [] };
  }
  const requireMode: EditRequireMode = sql.require_all?.length
    ? 'all'
    : (sql.require_any?.length ? 'any' : 'none');
  return { table, op, fields, requireMode, fuzzy: Boolean(sql.fuzzy), title: item.title };
}

/** 从 outputSchema 的 result.items.properties 还原输出列（自定义 SQL 未单独落盘 output_columns） */
export function outputColumnsOf(schema: JsonSchemaNode): SqlColumn[] {
  const properties = schema.properties?.result?.items?.properties ?? {};
  return Object.entries(properties).map(([name, node]) => {
    const column: SqlColumn = {
      name,
      type: typeof node.type === 'string' && COLUMN_TYPES.includes(node.type) ? node.type : 'string',
    };
    if (node.description) column.description = node.description;
    return column;
  });
}

/** 自定义 SQL：参数文本由 `formatParamsText` 还原；输出列取自已落盘 schema */
export function customEditDraft(item: DatabaseInterface): CustomDraft | null {
  const sql = item.sql;
  if (!sql || item.mode !== 'custom') return null;
  return {
    toolName: item.name,
    title: item.title,
    tables: [...(sql.tables ?? item.tables)],
    statement: sql.statement ?? '',
    params: (sql.params ?? []).map(param => ({ ...param })),
    requireAny: [...(sql.require_any ?? [])],
    fuzzy: Boolean(sql.fuzzy),
    sampleValues: {},
    outputColumns: outputColumnsOf(item.outputSchema),
  };
}

function toStepDraft(raw: ScriptStepInput): ScriptStepDraft | null {
  const op = raw.op;
  if (op !== 'insert' && op !== 'update' && op !== 'delete' && op !== 'query') return null;
  const statement = raw.statement ?? '';
  if (op === 'query') {
    return { op, statement, expectRows: raw.expect_rows ?? 1 };
  }
  return { op, statement, expectAffected: raw.expect_affected ?? 1 };
}

/** 事务：还原步骤、输出步骤、输出列与参数声明 */
export function scriptEditDraft(item: DatabaseInterface): ScriptDraft | null {
  const sql = item.sql;
  if (!sql || item.mode !== 'script') return null;
  const steps: ScriptStepDraft[] = [];
  for (const raw of sql.steps ?? []) {
    const step = toStepDraft(raw);
    if (!step) return null;
    steps.push(step);
  }
  if (steps.length === 0) return null;
  const rawOutput = sql.output_step ?? steps.length;
  const outputStep = rawOutput >= 1 && rawOutput <= steps.length ? rawOutput : steps.length;
  return {
    toolName: item.name,
    title: item.title,
    tables: [...(sql.tables ?? item.tables)],
    params: (sql.params ?? []).map(param => ({ ...param })),
    steps,
    outputStep,
    outputColumns: (sql.output_columns ?? []).map(column => ({ ...column })),
  };
}

/** 列表里「编辑」按钮是否可用：必须有可还原的落盘配置（旧响应缺 sql 时禁用并给提示） */
export function editableInterface(item: DatabaseInterface): boolean {
  if (!item.sql) return false;
  if (item.mode === 'custom') return true;
  if (item.mode === 'script') return (item.sql.steps?.length ?? 0) > 0;
  return tableEditState(item) !== null;
}
