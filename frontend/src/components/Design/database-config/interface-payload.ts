/**
 * 「新建接口」弹窗的三模式载荷组装（纯函数，从 461 行弹窗里抽出）。
 *
 * 三种载荷**互不污染**：table 只带表字段选择，custom 只带 statement/输出列，
 * script 只带 steps/output_step（契约 `specs/016-transactional-interface/contracts/rest-api.md` §2）。
 * `overwrite` 由调用方按预览冲突决定，三种模式同口径。
 */
import type { InterfaceCreatePayload, InterfaceOp, OpInput } from '@/api/database-connections';
import { buildCustomOp, type CustomDraft } from './sql-query';
import { buildScriptOp, type ScriptDraft } from './transaction-script';

/** 表模式每个操作的两个字段选择（与弹窗的 `FieldState` 结构一致） */
export type FieldSelection = Record<InterfaceOp, { params: string[]; output: string[] }>;

export interface PayloadResult {
  payload: InterfaceCreatePayload | null;
  error: string | null;
}

export interface TablePayloadInput {
  /** 已读到的表名（`schema.table`）；未选表传 `null` */
  schemaTable: string | null;
  ops: InterfaceOp[];
  fields: FieldSelection;
  requireMode: 'none' | 'all' | 'any';
  /** 查询接口：是否开启模糊查询（缺省 false，不下发） */
  fuzzy?: boolean;
  overwrite: boolean;
  /** 编辑模式：锁定原工具名与标题（创建模式缺省交给后端生成） */
  identity?: { tool_name: string; title?: string };
}

/**
 * 表模式载荷：字段留空即「交给后端默认」，只有显式选过才下发——
 * 与改造前逐字一致（`table` + `ops[]` + 可选 `params`/`output_fields`/`require`）。
 */
export function buildTablePayload(
  { schemaTable, ops, fields, requireMode, fuzzy = false, overwrite, identity }: TablePayloadInput,
): PayloadResult {
  if (!schemaTable) return { payload: null, error: '请先选择数据表' };
  if (ops.length === 0) return { payload: null, error: '请至少选择一个操作' };

  const list: OpInput[] = ops.map(op => {
    const item: OpInput = { op };
    if (identity) {
      item.tool_name = identity.tool_name;
      if (identity.title?.trim()) item.title = identity.title.trim();
    }
    const picked = fields[op];
    if (picked.params.length > 0) item.params = picked.params;
    if (picked.output.length > 0) item.output_fields = picked.output;
    // 查询入参必填方式：只在选了过滤字段且非「全部可选」时下发（缺省即全可选）
    if (op === 'query' && requireMode !== 'none' && picked.params.length > 0) {
      item.require = { mode: requireMode };
    }
    // 模糊查询：只在查询操作且开启时下发（缺省即关闭）
    if (op === 'query' && fuzzy) item.fuzzy = true;
    return item;
  });
  return { payload: { table: schemaTable, ops: list, overwrite }, error: null };
}

/** 自定义 SQL 载荷：单条只读 SELECT（`mode: 'custom'`） */
export function buildCustomPayload(
  { draft, overwrite }: { draft: CustomDraft | null; overwrite: boolean },
): PayloadResult {
  if (!draft) return { payload: null, error: '请填写自定义 SQL' };
  const { op, error } = buildCustomOp(draft);
  if (!op) return { payload: null, error };
  return { payload: { ops: [op], overwrite }, error: null };
}

/** 事务载荷：单条 `mode: 'script'`（步骤校验全部在 `buildScriptOp` 里完成） */
export function buildScriptPayload(
  { draft, overwrite }: { draft: ScriptDraft | null; overwrite: boolean },
): PayloadResult {
  if (!draft) return { payload: null, error: '请填写自定义事务' };
  const { op, error } = buildScriptOp(draft);
  if (!op) return { payload: null, error };
  return { payload: { ops: [op], overwrite }, error: null };
}
