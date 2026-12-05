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

/** 当前支持的数据库类型（可扩展枚举；卡片展示只依赖字段本身，未知类型原样显示不报错） */
export type DbType = 'mysql';

/** 一条已保存的连接（响应投影，不含密码） */
export interface DatabaseConnection {
  name: string;
  db_type: string;
  host: string;
  port: number;
  username: string;
  database: string;
  created_at: string;
  updated_at: string;
}

/** 创建 / 更新请求体（更新时 `password` 为空串表示保留原密码） */
export interface ConnectionPayload {
  db_type: string;
  name: string;
  host: string;
  port: number;
  username: string;
  password: string;
  database: string;
}

/** 「测试」按钮的请求体（未保存的连接参数） */
export interface TestConnectionPayload {
  db_type: string;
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

export const deleteDatabaseConnection = (name: string) =>
  request<{ name: string; message: string }>(`${BASE}/${seg(name)}`, { method: 'DELETE' });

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
