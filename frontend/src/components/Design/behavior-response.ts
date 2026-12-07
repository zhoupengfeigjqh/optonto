/**
 * 行为返回结构（`response`）契约校验 —— 前端**唯一实现**。
 *
 * 与后端 `services/behavior_response.py` 同一口径（口径源头是本体生成提示词
 * `core-backend/prompts/ontology_generate.py` 的 behaviors 段与模板样例）：
 * 配置层只描述运行期统一信封里的 `data` 内容——
 * 1. 不得出现 `success` / `data` / `error` / `code` 等包装层键；
 * 2. 顶层键二选一：`result`（query 与创建类 command）或 `affected_rows`（状态变更 / 删除类）；
 * 3. `result` = `type: array` + `items`（`type: object`）；`affected_rows` = `type: integer`；
 * 4. query 行为不得返回 `affected_rows`。
 *
 * 前端先校验是为了满足章程 IV「本地交互反馈 ≤100ms」：命中即早退提示，
 * 不必等一次 400 往返；后端仍是最终闸（本文件不替代保存期校验）。
 */
import type { Behavior } from '@/api/design';

type ResponseLike = Pick<Behavior, 'name' | 'op_type' | 'response'>;

/** 运行期信封的包装层键：信封由执行器产出，配置层出现即为口径错误。 */
const WRAPPER_KEYS = ['success', 'data', 'error', 'code', 'message', 'status_code'];

/** 返回结构的合法顶层键（二选一）。 */
const RESPONSE_KEYS = ['result', 'affected_rows'];

/** 名称语义前缀：创建类 ↔ result；状态变更 / 删除类 ↔ affected_rows（仅交叉校验）。 */
const RESULT_PREFIXES = ['Create', 'Add', 'Import', 'Insert', 'New'];
const AFFECTED_ROWS_PREFIXES = ['Update', 'Delete', 'Remove', 'Cancel'];

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === 'object' && value !== null && !Array.isArray(value);

const startsWithAny = (name: string, prefixes: string[]) => prefixes.some(p => name.startsWith(p));

function checkResult(name: string, spec: unknown): string | null {
  if (!isRecord(spec)) return `行为 ${name} 的 result 必须用对象描述（含 type 等字段）`;
  if (spec.type !== 'array') return `行为 ${name} 的 result 必须是数组（type: array）`;
  if (!isRecord(spec.items)) return `行为 ${name} 的 result 缺少 items（需 type: object + properties）`;
  if (spec.items.type !== 'object') return `行为 ${name} 的 result.items 必须是对象（type: object）`;
  return null;
}

function checkAffectedRows(name: string, spec: unknown): string | null {
  if (!isRecord(spec)) return `行为 ${name} 的 affected_rows 必须用对象描述（含 type 等字段）`;
  if (spec.type !== 'integer') return `行为 ${name} 的 affected_rows 必须是整数（type: integer）`;
  return null;
}

/**
 * 校验行为返回结构；返回 `null` = 通过，否则返回可直接进 `message.warning` 的提示文案。
 * `response` 为空 → 放行（存量本体存在整批未声明返回结构的行为）。
 */
export function validateBehaviorResponse(behavior: ResponseLike): string | null {
  const response = behavior.response;
  if (!response || !isRecord(response)) return null;
  const name = (behavior.name || '').trim();
  const keys = Object.keys(response);
  if (keys.length === 0) return null;

  const wrappers = keys.filter(k => WRAPPER_KEYS.includes(k));
  if (wrappers.length > 0) {
    return `返回结构不得包含包装层字段：${wrappers.join('、')}（信封由运行期统一产出）`;
  }

  const unknown = keys.filter(k => !RESPONSE_KEYS.includes(k));
  if (unknown.length > 0) {
    return `返回结构只允许 result 或 affected_rows，当前含：${unknown.join('、')}`;
  }
  if (keys.length > 1) return '返回结构只能二选一（result 或 affected_rows），不得混用';

  if (behavior.op_type === 'query' && keys.includes('affected_rows')) {
    return `查询行为 ${name} 不能返回 affected_rows，请改用 result 数组`;
  }

  if (keys.includes('result')) {
    const error = checkResult(name, response.result);
    if (error) return error;
    if (startsWithAny(name, AFFECTED_ROWS_PREFIXES)) {
      return `行为 ${name} 按名称属状态变更 / 删除类，应返回 affected_rows`;
    }
    return null;
  }

  const error = checkAffectedRows(name, response.affected_rows);
  if (error) return error;
  if (startsWithAny(name, RESULT_PREFIXES)) {
    return `行为 ${name} 按名称属创建类，应返回 result（新建记录的数组）`;
  }
  return null;
}
