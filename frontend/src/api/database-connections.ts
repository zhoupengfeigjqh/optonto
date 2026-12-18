/**
 * 数据库配置接口（数据引擎 → 数据库配置）。
 *
 * 契约唯一来源：`specs/012-database-config/contracts/rest-api.md`（章程 VI：两侧同源）。
 * 响应类型**不声明 `password`**——密码只进不出（FR-023），声明了就会出现没人能填的死键。
 *
 * 路径参数是连接名（可含中文与空格），一律 `encodeURIComponent`；
 * 表名同理（契约 `table-schema.md` §6）。
 */
import { request } from './http';

/**
 * 当前支持的数据库类型。
 *
 * 只用于**请求体**（创建/测试只允许受支持类型，契约 012 §3.2）；响应里的 `db_type` 仍是
 * `string`——展示只依赖字段本身，未来新增类型时不能让前端类型反过来约束需求（FR-006）。
 */
export type DbType = 'mysql';

/** 一条已保存的连接（响应投影，不含密码） */
export interface DatabaseConnection {
  name: string;
  db_type: string;
  host: string;
  port: number;
  username: string;
  database: string;
  /** 是否允许在该连接上创建自定义 SQL 接口（013，默认关闭） */
  allow_custom_sql?: boolean;
  created_at: string;
  updated_at: string;
}

/** 创建 / 更新请求体（更新时 `password` 为空串表示保留原密码） */
export interface ConnectionPayload {
  db_type: DbType;
  name: string;
  host: string;
  port: number;
  username: string;
  password: string;
  database: string;
  /** 013：允许自定义 SQL（缺省关闭；开启后才出现自由查询入口） */
  allow_custom_sql?: boolean;
}

/** 「测试」按钮的请求体（未保存的连接参数） */
export interface TestConnectionPayload {
  db_type: DbType;
  host: string;
  port: number;
  username: string;
  password: string;
}

/** 「测试」的返回：连通性通过后可选用的业务库清单 */
export interface TestDatabasesResult {
  databases: string[];
}

export interface TableInfo {
  name: string;
  type: 'BASE TABLE' | 'VIEW';
  comment: string;
}

export interface TableList {
  database: string;
  tables: TableInfo[];
}

export interface ColumnInfo {
  name: string;
  data_type: string;
  /** 含长度/精度的完整类型（展示以它为准） */
  column_type: string;
  nullable: boolean;
  column_default: string | null;
  column_key: '' | 'PRI' | 'UNI' | 'MUL';
  auto_increment: boolean;
  comment: string;
  position: number;
}

export interface IndexInfo {
  name: string;
  unique: boolean;
  columns: string[];
}

export interface TableSchema {
  database: string;
  table: string;
  type: 'BASE TABLE' | 'VIEW';
  comment: string;
  columns: ColumnInfo[];
  indexes: IndexInfo[];
  ddl: string;
}

const BASE = '/api/database-connections';

const seg = (value: string): string => encodeURIComponent(value);

/** 连接清单（后端按 `created_at` 升序返回，前端不重排） */
export const listDatabaseConnections = () => request<DatabaseConnection[]>(BASE);

export const createDatabaseConnection = (payload: ConnectionPayload) =>
  request<DatabaseConnection>(BASE, { method: 'POST', body: JSON.stringify(payload) });

export const updateDatabaseConnection = (name: string, payload: ConnectionPayload) =>
  request<DatabaseConnection>(`${BASE}/${seg(name)}`, { method: 'PUT', body: JSON.stringify(payload) });

/**
 * 删除连接的返回（契约 `contracts/rest-api.md`）：连接名 + 级联删除的接口数。
 * `restart` **只在真有接口被级联删除时出现**（重启失败不回滚文件，调用方据此提示）。
 */
export interface ConnectionDeleteResult {
  name: string;
  message: string;
  interfaces_removed: number;
  restart?: RestartResult;
}

export const deleteDatabaseConnection = (name: string) =>
  request<ConnectionDeleteResult>(`${BASE}/${seg(name)}`, { method: 'DELETE' });

/**
 * 测试连接（不落盘）：验证参数能否连通并返回可选业务库。
 * 接口路径沿用契约的 `/probe`（后端语义即"探测连接"），前端统一以「测试」表述。
 */
export const testConnection = (payload: TestConnectionPayload) =>
  request<TestDatabasesResult>(`${BASE}/probe`, { method: 'POST', body: JSON.stringify(payload) });

/** 测试**已保存的连接**：修改弹窗不回填密码，重新选库只能走这里 */
export const testSavedConnection = (name: string) =>
  request<TestDatabasesResult>(`${BASE}/${seg(name)}/probe`, { method: 'POST' });

export const listTables = (name: string) =>
  request<TableList>(`${BASE}/${seg(name)}/tables`);

export const getTableSchema = (name: string, table: string) =>
  request<TableSchema>(`${BASE}/${seg(name)}/tables/${seg(table)}/schema`);

// ─── 数据库接口（013，契约 specs/013-database-interfaces/contracts/rest-api.md）──

export type InterfaceOp = 'query' | 'create' | 'update' | 'delete';

/**
 * 接口的三种模式（016，契约 `specs/016-transactional-interface/contracts/rest-api.md` §8）：
 * - `table`：单表生成（013）；
 * - `custom`：一条只读 SQL（013）；
 * - `script`：多步原子写事务（016）。
 */
export type OpMode = 'table' | 'custom' | 'script';

/** 事务步骤（`mode: 'script'`）：写步骤填 `expect_affected`，守卫查询填 `expect_rows` */
export interface ScriptStepInput {
  op: 'insert' | 'update' | 'delete' | 'query';
  statement: string;
  /** 写步骤必填（前端默认 1） */
  expect_affected?: number;
  /** 守卫查询必填（前端默认 1；0 表示必须不存在） */
  expect_rows?: number;
}

/** JSON Schema 片段（只声明用得到的键，避免把 JSON Schema 全量搬进前端类型） */
export interface JsonSchemaNode {
  type?: string;
  format?: string;
  enum?: string[];
  description?: string;
  maxLength?: number;
  minimum?: number;
  maximum?: number;
  default?: number;
  properties?: Record<string, JsonSchemaNode>;
  required?: string[];
  /** 至少传一个的组合约束（每个分句一个 required 子集，只支持一组） */
  anyOf?: { required?: string[] }[];
  items?: JsonSchemaNode;
}

/** 已落盘的接口原始配置（列表投影的 `sql` 字段，供编辑弹窗回显） */
export interface DatabaseInterfaceSql {
  connection?: string;
  op?: InterfaceOp;
  mode?: OpMode;
  /** 表模式 */
  table?: string;
  select?: string[];
  write?: string[];
  where?: string[];
  pk?: string[];
  require_all?: string[];
  require_any?: string[];
  /** 查询接口：模糊查询开关（缺省 false）与参与模糊的字符串过滤字段（表模式） */
  fuzzy?: boolean;
  fuzzy_fields?: string[];
  /** 自定义 SQL / 事务 */
  tables?: string[];
  statement?: string;
  params?: SqlParamDeclaration[];
  /** 事务模式 */
  steps?: ScriptStepInput[];
  output_step?: number;
  output_columns?: SqlColumn[];
}

/** 一条已保存的接口（列表投影，带 schema 供详情/预览） */
export interface DatabaseInterface {
  name: string;
  title: string;
  description: string;
  op: InterfaceOp;
  /** 三种模式标识（016：恒返回；前端据此选择详情渲染分支） */
  mode: OpMode;
  /** 仅 `script`：步骤清单（详情展示用） */
  steps?: ScriptStepInput[];
  /** 接口涉及的表：表/视图型为单元素；自定义 SQL / 事务为实际涉及的表（可能多张） */
  tables: string[];
  connection: string;
  param_count: number;
  output_count: number;
  created_at: string;
  updated_at: string;
  /** 已不存在的表（结构性风险，仅当表检查成功时出现；缺省表示未知） */
  missing_tables?: string[];
  /** 原始落盘配置（编辑回显用；旧响应可能缺省） */
  sql?: DatabaseInterfaceSql;
  inputSchema: JsonSchemaNode;
  outputSchema: JsonSchemaNode;
}

export interface InterfaceList {
  connection: string;
  database: string;
  interfaces: DatabaseInterface[];
}

export interface InterfaceSummaryItem {
  connection: string;
  total: number;
  /** 只统计 `table` 模式（事务接口不混进「查」的计数） */
  by_op: Record<InterfaceOp, number>;
  /** 三种模式计数（`total = table + custom + script`）；旧响应可能没有，按缺失降级 */
  by_mode?: Partial<Record<OpMode, number>>;
}

export interface InterfaceSummary {
  connections: InterfaceSummaryItem[];
}

/** 工具声明成品（预览返回，字段与落盘一致） */
export interface GeneratedInterface {
  name: string;
  title: string;
  description: string;
  sql: Record<string, unknown>;
  inputSchema: JsonSchemaNode;
  outputSchema: JsonSchemaNode;
}

export interface SqlParamDeclaration {
  name: string;
  type: 'string' | 'integer' | 'number' | 'boolean';
  required?: boolean;
  description?: string;
  format?: string;
  enum?: string[];
}

export interface SqlColumn {
  name: string;
  type: string;
  description?: string;
}

/** 一次操作：缺省/`table` 走单表生成，`custom` 走自定义 SQL，`script` 走多步事务 */
export interface OpInput {
  op: InterfaceOp;
  tool_name?: string;
  title?: string;
  /** 表模式：过滤/写入列；自定义/事务模式不使用 */
  params?: string[];
  /** 表模式 query：入参必填方式（缺省 none = 全可选）；fields 缺省 = 全部已选过滤字段 */
  require?: { mode: 'none' | 'all' | 'any'; fields?: string[] };
  /** 查询接口：开启后所有字符串输入参数支持模糊查询（缺省 false） */
  fuzzy?: boolean;
  /** 表模式：返回列（缺省=全列；显式空数组=不返回行） */
  output_fields?: string[];
  mode?: OpMode;
  /** 自定义/事务：本次表清单（事务里同时是步骤语句的白名单） */
  tables?: string[];
  statement?: string;
  /** 自定义/事务：接口入参声明 */
  sql_params?: SqlParamDeclaration[];
  sample_values?: Record<string, unknown>;
  /** 自定义/事务：输出列（事务的输出步骤为查询时必填） */
  output_columns?: SqlColumn[];
  /** 事务：有序步骤（1..20，至少一个写步骤） */
  steps?: ScriptStepInput[];
  /** 事务：输出步骤（1 起；缺省=最后一步） */
  output_step?: number;
}

export interface InterfacePreview {
  tools: GeneratedInterface[];
  conflicts: string[];
  warnings: string[];
}

export interface InterfaceCreatePayload {
  /** 自定义 SQL 分支不需要 table；表模式必填 */
  table?: string;
  ops: OpInput[];
  overwrite?: boolean;
}

export interface RestartResult {
  service: string;
  running: boolean;
  message: string;
}

export interface InterfaceCreateResult {
  created: string[];
  updated: string[];
  total: number;
  restart: RestartResult;
}

export interface InterfaceDeleteResult {
  removed: string;
  total: number;
  restart: RestartResult;
}

export interface InterfaceRegenerateResult {
  interface: { name: string; updated_at: string };
  restart: RestartResult;
}

export interface SqlValidateResult {
  ok: boolean;
  tables: string[];
  params: string[];
  warnings: string[];
}

export interface SqlProbeResult {
  columns: SqlColumn[];
  outputSchema: JsonSchemaNode;
  warnings: string[];
}

export interface SqlGenerateResult {
  statement: string;
  warnings: string[];
}

export const listInterfaces = (name: string) =>
  request<InterfaceList>(`${BASE}/${seg(name)}/interfaces`);

export const previewInterfaces = (name: string, payload: InterfaceCreatePayload) =>
  request<InterfacePreview>(`${BASE}/${seg(name)}/interfaces/preview`, {
    method: 'POST',
    body: JSON.stringify(payload),
  });

export const createInterfaces = (name: string, payload: InterfaceCreatePayload) =>
  request<InterfaceCreateResult>(`${BASE}/${seg(name)}/interfaces`, {
    method: 'POST',
    body: JSON.stringify(payload),
  });

export const deleteInterface = (name: string, tool: string) =>
  request<InterfaceDeleteResult>(`${BASE}/${seg(name)}/interfaces/${seg(tool)}`, { method: 'DELETE' });

export const regenerateInterface = (name: string, tool: string) =>
  request<InterfaceRegenerateResult>(`${BASE}/${seg(name)}/interfaces/${seg(tool)}/regenerate`, {
    method: 'POST',
  });

/** 跨连接的接口计数（一次请求，卡片不逐连接打接口 —— FR-009） */
export const getInterfaceSummary = () => request<InterfaceSummary>('/api/database-interfaces/summary');

export const validateCustomSql = (name: string, payload: {
  tables: string[];
  statement: string;
  params?: SqlParamDeclaration[];
}) =>
  request<SqlValidateResult>(`${BASE}/${seg(name)}/sql/validate`, {
    method: 'POST',
    body: JSON.stringify(payload),
  });

export const probeCustomSql = (name: string, payload: {
  tables: string[];
  statement: string;
  params?: SqlParamDeclaration[];
  sample_values?: Record<string, unknown>;
  output_columns?: SqlColumn[];
}) =>
  request<SqlProbeResult>(`${BASE}/${seg(name)}/sql/probe`, {
    method: 'POST',
    body: JSON.stringify(payload),
  });

export const generateCustomSql = (name: string, payload: { tables: string[]; description: string }) =>
  request<SqlGenerateResult>(`${BASE}/${seg(name)}/sql/generate`, {
    method: 'POST',
    body: JSON.stringify(payload),
  });
