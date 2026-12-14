/**
 * 事务接口（`mode: 'script'`）编辑器的纯逻辑：默认值、前端预检、载荷组装。
 *
 * 文案与后端 `core-backend/services/transaction_script.py` 同风格（契约
 * `specs/016-transactional-interface/contracts/rest-api.md` §5）：步骤类错误一律带「第 N 步」，
 * 让用户在弹窗里就能定位，而不是提交后等 400。
 *
 * **只做预检，不做 SQL 解析**：语法/表白名单/参数存在性由后端 sqlglot 判定（一处权威，章程 VI）。
 */
import type { OpInput, ScriptStepInput, SqlColumn, SqlParamDeclaration } from '@/api/database-connections';

export type ScriptOp = ScriptStepInput['op'];

/** 步骤操作类型（顺序即下拉展示顺序） */
export const SCRIPT_OPS: ScriptOp[] = ['update', 'insert', 'delete', 'query'];
export const WRITE_OPS: ScriptOp[] = ['insert', 'update', 'delete'];
export const STEP_LABELS: Record<ScriptOp, string> = {
  insert: '新增', update: '修改', delete: '删除', query: '守卫查询',
};

/** 与后端 `transaction_script.MAX_STEPS` 同口径 */
export const MAX_SCRIPT_STEPS = 20;
/** 与后端 `_DEFAULT_TOOL_NAME` 同口径 */
export const DEFAULT_SCRIPT_TOOL_NAME = 'tx_custom';
/** 写步骤的缺省输出列（与后端 `AFFECTED_ROWS_COLUMN` 同口径） */
export const AFFECTED_ROWS_COLUMN: SqlColumn = { name: 'affected_rows', type: 'integer' };

/** 工具名规则，与后端 `interface_schema.TOOL_NAME_RE` 同源 */
const TOOL_NAME_RE = /^[a-zA-Z_][a-zA-Z0-9_]*$/;

export interface ScriptStepDraft {
  op: ScriptOp;
  statement: string;
  /** 写步骤必填（默认 1）：实际影响行数不符即整体回滚 */
  expectAffected?: number;
  /** 守卫查询必填（默认 1）：0 表示「必须不存在」 */
  expectRows?: number;
}

export interface ScriptDraft {
  toolName: string;
  title: string;
  /** 本次白名单：步骤语句只允许引用这些表 */
  tables: string[];
  /** 接口入参（所有步骤共用一份） */
  params: SqlParamDeclaration[];
  steps: ScriptStepDraft[];
  /** 输出步骤（1 起；缺省 = 最后一步） */
  outputStep: number;
  /** 输出列（输出步骤为查询时必填） */
  outputColumns: SqlColumn[];
}

export const isWriteStep = (op: ScriptOp): boolean => WRITE_OPS.includes(op);

/** 新步骤的默认值：写步骤默认期望影响 1 行，守卫查询默认期望 1 行（后端要求必填，不给空） */
export function defaultStep(op: ScriptOp = 'update'): ScriptStepDraft {
  return isWriteStep(op)
    ? { op, statement: '', expectAffected: 1 }
    : { op, statement: '', expectRows: 1 };
}

/** 切换步骤类型时同步期望字段：写 ↔ 查询互换，避免残留另一侧的旧值 */
export function withStepOp(step: ScriptStepDraft, op: ScriptOp): ScriptStepDraft {
  if (isWriteStep(op)) {
    return { op, statement: step.statement, expectAffected: step.expectAffected ?? 1 };
  }
  return { op, statement: step.statement, expectRows: step.expectRows ?? 1 };
}

export function emptyDraft(existingNames: string[] = []): ScriptDraft {
  return {
    toolName: defaultScriptToolName(existingNames),
    title: '',
    tables: [],
    params: [],
    steps: [defaultStep('update')],
    outputStep: 1,
    outputColumns: [],
  };
}

/**
 * 默认接口名：优先 `tx_custom`，被占用则 `tx_custom_2`、`_3`…
 * 同名会覆盖既有接口，因此创建时必须避开已有名字（与 `defaultToolName` 同策略）。
 */
export function defaultScriptToolName(existingNames: string[]): string {
  const used = new Set(existingNames);
  if (!used.has(DEFAULT_SCRIPT_TOOL_NAME)) return DEFAULT_SCRIPT_TOOL_NAME;
  let index = 2;
  while (used.has(`${DEFAULT_SCRIPT_TOOL_NAME}_${index}`)) index += 1;
  return `${DEFAULT_SCRIPT_TOOL_NAME}_${index}`;
}

/** 输出步骤的取值：越界/未填都回落到最后一步 */
export function effectiveOutputStep(draft: Pick<ScriptDraft, 'steps' | 'outputStep'>): number {
  const total = draft.steps.length;
  if (!Number.isInteger(draft.outputStep) || draft.outputStep < 1 || draft.outputStep > total) {
    return total;
  }
  return draft.outputStep;
}

function expectError(step: ScriptStepDraft, index: number): string | null {
  const label = `第 ${index} 步`;
  if (!step.statement.trim()) return `${label}：请填写 SQL 语句`;
  if (isWriteStep(step.op)) {
    if (step.expectAffected === undefined || step.expectAffected === null) {
      return `${label}：写步骤必须声明期望影响行数`;
    }
    if (!Number.isInteger(step.expectAffected) || step.expectAffected < 0) {
      return `${label}：期望行数必须是非负整数`;
    }
    return null;
  }
  if (step.expectRows === undefined || step.expectRows === null) {
    return `${label}：守卫查询必须声明期望返回行数（0 表示必须不存在）`;
  }
  if (!Number.isInteger(step.expectRows) || step.expectRows < 0) {
    return `${label}：期望行数必须是非负整数`;
  }
  return null;
}

/**
 * 前端预检：返回第一条错误文案（`null` = 通过）。
 * 顺序与后端一致：整体（名字/表/步骤数/写步骤）→ 逐步骤 → 输出步骤。
 */
export function validateDraft(draft: ScriptDraft): string | null {
  const toolName = draft.toolName.trim();
  if (!toolName) return '请填写接口名（工具名）';
  if (!TOOL_NAME_RE.test(toolName)) {
    return '接口名不合法（只允许字母、数字与下划线，且不以数字开头）';
  }
  // 表清单重复不报错：由 `buildScriptOp` 去重（与后端 `_tables_of` 同口径，重复不阻断创建）
  if (draft.tables.length === 0) return '请至少勾选一张表';

  if (draft.steps.length === 0) return '自定义事务至少需要一个步骤';
  if (draft.steps.length > MAX_SCRIPT_STEPS) return `自定义事务最多 ${MAX_SCRIPT_STEPS} 个步骤`;

  for (let index = 0; index < draft.steps.length; index += 1) {
    const error = expectError(draft.steps[index], index + 1);
    if (error) return error;
  }

  if (!draft.steps.some(step => isWriteStep(step.op))) {
    return '事务至少需要一个写步骤（insert/update/delete）';
  }

  const outputStep = effectiveOutputStep(draft);
  if (!Number.isInteger(draft.outputStep) || draft.outputStep < 1 || draft.outputStep > draft.steps.length) {
    // 只有显式越界才报错；未填（0/NaN）由 effectiveOutputStep 回落到最后一步
    return `输出步骤超出范围：${draft.outputStep}（共 ${draft.steps.length} 步）`;
  }
  if (!isWriteStep(draft.steps[outputStep - 1].op) && draft.outputColumns.length === 0) {
    return '输出步骤是查询步骤，请声明输出列';
  }
  return null;
}

/** 步骤归一：只保留与 `op` 对应的期望字段（另一侧不落盘，避免声明里出现无意义键） */
function normalizeStep(step: ScriptStepDraft): ScriptStepInput {
  const statement = step.statement.trim();
  if (isWriteStep(step.op)) {
    return { op: step.op, statement, expect_affected: step.expectAffected as number };
  }
  return { op: step.op, statement, expect_rows: step.expectRows as number };
}

/**
 * 组装保存载荷。`tables` 去重保序（与后端 `_tables_of` 同口径）；
 * 输出步骤为写步骤时**不传** `output_columns`，由后端落 `affected_rows`（契约 §2）。
 */
export function buildScriptOp(draft: ScriptDraft): { op: OpInput | null; error: string | null } {
  const error = validateDraft(draft);
  if (error) return { op: null, error };

  const outputStep = effectiveOutputStep(draft);
  const outputIsWrite = isWriteStep(draft.steps[outputStep - 1].op);
  const op: OpInput = {
    op: 'query',
    mode: 'script',
    tool_name: draft.toolName.trim(),
    tables: Array.from(new Set(draft.tables)),
    sql_params: draft.params,
    steps: draft.steps.map(normalizeStep),
    output_step: outputStep,
  };
  if (draft.title.trim()) op.title = draft.title.trim();
  if (!outputIsWrite) op.output_columns = draft.outputColumns;
  return { op, error: null };
}

/** 输出列的手工声明校验（与 custom 的 `normalize_output_columns` 同口径） */
export function outputColumnError(columns: SqlColumn[]): string | null {
  const seen = new Set<string>();
  for (const column of columns) {
    const name = column.name.trim();
    if (!name || !column.type) return '输出列必须同时给出名称与类型';
    if (seen.has(name)) return `输出列重复：${name}`;
    seen.add(name);
  }
  return null;
}
