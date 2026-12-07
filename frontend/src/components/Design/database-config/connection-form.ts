/**
 * 数据库连接表单的纯逻辑（无 React 依赖，可独立穷举单测）。
 *
 * 与 `ConnectionFormModal` 的分工：本文件回答「能不能存 / 存什么 / 该用哪套凭据测试」，
 * 组件只负责把答案渲染成输入框、下拉与禁用态（章程 I：渲染路径不做判断逻辑）。
 *
 * 三条口径来自契约（`specs/012-database-config/contracts/rest-api.md`）：
 * - 端口 1–65535；名称去首尾空格后 1–64，不含 `/` `\` 与控制字符；
 * - 编辑态密码留空 = 保留原密码（所以「能不能存」在编辑态不要求密码非空）；
 * - 仅改名不触发连通验证 → 编辑态只要连接参数没变，就不需要重新测试。
 *
 * 用词：用户动作统一叫「测试」（测试连接并拉出可选库），不再叫「查询」——
 * 「查询」听起来像查数据，实际做的是连通性验证。
 */
import type { ConnectionPayload, DatabaseConnection, TestConnectionPayload } from '@/api/database-connections';

/** create = 新建；edit = 修改（同一个弹窗的两种模式） */
export type FormMode = 'create' | 'edit';

/** 表单状态：端口以文本保存，提交前才合法化（避免输入过程被强行改写） */
export interface ConnectionFormState {
  name: string;
  host: string;
  port: string;
  username: string;
  password: string;
  database: string;
  /** 013：允许自定义 SQL（默认关闭；开启后该连接才出现自由查询入口） */
  allowCustomSql: boolean;
}

export const NAME_MAX_LEN = 64;
const PORT_MIN = 1;
const PORT_MAX = 65535;
const FORBIDDEN_NAME_CHARS = ['/', '\\'];
/** 控制字符（含换行、制表符）：会破坏日志与路径，与后端校验同口径 */
const CONTROL_CHAR = /[\u0000-\u001f\u007f]/;

export const EMPTY_FORM: ConnectionFormState = {
  name: '',
  host: '',
  port: '3306',
  username: '',
  password: '',
  database: '',
  allowCustomSql: false,
};

/** 编辑态回填：密码恒留空（FR-017 回填但绝不回显密码） */
export function formFromConnection(conn: DatabaseConnection): ConnectionFormState {
  return {
    name: conn.name,
    host: conn.host,
    port: String(conn.port),
    username: conn.username,
    password: '',
    database: conn.database,
    allowCustomSql: conn.allow_custom_sql ?? false,
  };
}

/** 端口文本 → 数字；非法（空/非整数/越界）返回 null，调用方据此提示 */
export function parsePort(text: string): number | null {
  const raw = text.trim();
  if (!/^\d+$/.test(raw)) return null;
  const port = Number(raw);
  return port >= PORT_MIN && port <= PORT_MAX ? port : null;
}

/** 名称按后端口径 `strip()`（展示与提交都用修剪后的值） */
export function normalizeName(text: string): string {
  return text.trim();
}

/**
 * 决策「测试」走哪套凭据：
 * - 新建 → 用表单参数（`form`）；
 * - 修改且这次填了密码 → 用表单参数（新密码才是用户想验证的）；
 * - 修改且改了地址/端口/用户名但没填密码 → `need-password`（旧密码配新地址没有意义）；
 * - 修改且只改库/只改名 → `saved`（用已保存凭据，密码本就不回填）。
 */
export type TestStrategy = 'form' | 'saved' | 'need-password';

export function testStrategy(form: ConnectionFormState, initial: DatabaseConnection | null): TestStrategy {
  if (!initial) return 'form';
  if (form.password.trim()) return 'form';
  const endpointChanged = normalizeName(form.host) !== initial.host
    || parsePort(form.port) !== initial.port
    || normalizeName(form.username) !== initial.username;
  return endpointChanged ? 'need-password' : 'saved';
}

/** 必填项问题清单（顺序即界面顺序，空数组表示通过） */
export function validateForm(form: ConnectionFormState, mode: FormMode): string[] {
  const problems: string[] = [];
  const name = normalizeName(form.name);
  if (!name) problems.push('请填写连接名称');
  else if (name.length > NAME_MAX_LEN) problems.push(`连接名称不能超过 ${NAME_MAX_LEN} 个字符`);
  else if (FORBIDDEN_NAME_CHARS.some(ch => name.includes(ch)) || CONTROL_CHAR.test(name)) {
    problems.push('连接名称不能包含 / \\ 或控制字符');
  }

  if (!form.host.trim()) problems.push('请填写数据库地址');
  if (parsePort(form.port) === null) problems.push('端口必须是 1–65535 的整数');
  if (!form.username.trim()) problems.push('请填写数据库用户名');
  // 编辑态密码留空 = 保留原值，故只有新建态才要求密码
  if (mode === 'create' && !form.password) problems.push('请填写数据库密码');
  return problems;
}

/** 保存按钮可点条件：必填齐全 + 已选定数据库（选库只能由「测试」带出，故等价于"已测试通过"） */
export function canSubmit(form: ConnectionFormState, mode: FormMode): boolean {
  return validateForm(form, mode).length === 0 && Boolean(form.database);
}

/** 禁用原因（提示文案，避免"看起来能点但没反应"）；可点时空串 */
export function disabledReason(form: ConnectionFormState, mode: FormMode): string {
  const problems = validateForm(form, mode);
  if (problems.length > 0) return problems[0];
  if (!form.database) return '请先点「测试」并选择数据库';
  return '';
}

/** 组装创建/更新请求体：端口转数字、名称/地址/用户名去空格，密码原样（空格可能是真的） */
export function buildPayload(form: ConnectionFormState): ConnectionPayload {
  return {
    db_type: 'mysql',
    name: normalizeName(form.name),
    host: normalizeName(form.host),
    port: parsePort(form.port) ?? 0,
    username: normalizeName(form.username),
    password: form.password,
    database: normalizeName(form.database),
    allow_custom_sql: form.allowCustomSql,
  };
}

/** 组装测试请求体（不含库名：测试的就是"连得上、有哪些库"） */
export function buildTestPayload(form: ConnectionFormState): TestConnectionPayload {
  return {
    db_type: 'mysql',
    host: normalizeName(form.host),
    port: parsePort(form.port) ?? 0,
    username: normalizeName(form.username),
    password: form.password,
  };
}

/** 连接参数（地址/端口/用户名/密码/库）是否变更——变更即必须重新测试并重验（FR-018） */
export function isEndpointChanged(initial: DatabaseConnection, form: ConnectionFormState): boolean {
  return normalizeName(form.host) !== initial.host
    || parsePort(form.port) !== initial.port
    || normalizeName(form.username) !== initial.username
    || Boolean(form.password)
    || normalizeName(form.database) !== initial.database;
}

/**
 * 编辑态是否还需要「测试」才能保存：
 * 只改名 → 不需要（FR-018「仅改名不触发连通性验证」）；
 * 改了连接参数或清空了库 → 需要重新选库。
 */
export function needsRetest(initial: DatabaseConnection, form: ConnectionFormState): boolean {
  if (normalizeName(form.name) !== initial.name && !isEndpointChanged(initial, form)) return false;
  return isEndpointChanged(initial, form) || !normalizeName(form.database);
}

/** 把异常转成可读文案：后端 `message` 已分类（认证失败/不可达/超时…），原样透传 */
export function errorText(error: unknown): string {
  if (error instanceof Error && error.message) return error.message;
  if (typeof error === 'string' && error) return error;
  return '操作失败，请稍后重试';
}
