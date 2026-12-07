/** behavior-response 单测：与后端 services/behavior_response.py 同口径的返回结构契约。 */
import { describe, it, expect } from 'vitest';
import { validateBehaviorResponse } from './behavior-response';

const RESULT_SPEC = { type: 'array', items: { type: 'object', properties: { orderId: { type: 'string' } } } };
const AFFECTED_SPEC = { type: 'integer', title: '影响行数', example: 1 };

const check = (name: string, response: Record<string, unknown>, op_type = 'command') =>
  validateBehaviorResponse({ name, op_type, response });

describe('放行场景', () => {
  it('空返回结构放行（存量行为整批未声明 response）', () => {
    expect(check('CreateOrder', {})).toBeNull();
    expect(check('QueryOrder', {}, 'query')).toBeNull();
  });

  it('非对象返回结构放行（形制异常交由后端 400 兜底）', () => {
    expect(validateBehaviorResponse({ name: 'X', op_type: 'command', response: [] as never })).toBeNull();
  });

  it('创建类返回 result / 状态变更类返回 affected_rows 放行', () => {
    expect(check('CreateOrder', { result: RESULT_SPEC })).toBeNull();
    expect(check('CancelOrder', { affected_rows: AFFECTED_SPEC })).toBeNull();
    expect(check('QueryOrderSQL', { result: RESULT_SPEC }, 'query')).toBeNull();
  });

  it('无明确语义前缀的行为两种形态都放行', () => {
    expect(check('ReceiveRawMaterial', { affected_rows: AFFECTED_SPEC })).toBeNull();
    expect(check('ReceiveRawMaterial', { result: RESULT_SPEC })).toBeNull();
  });
});

describe('拒绝场景', () => {
  it('包装层字段被拒绝', () => {
    for (const wrapper of ['code', 'data', 'success', 'error', 'status_code']) {
      expect(check('QueryOrder', { [wrapper]: { type: 'array' } }, 'query')).toContain('包装层');
    }
  });

  it('未知顶层键与混用被拒绝', () => {
    expect(check('QueryOrder', { rows: RESULT_SPEC }, 'query')).toContain('只允许 result 或 affected_rows');
    expect(check('CreateOrder', { result: RESULT_SPEC, affected_rows: AFFECTED_SPEC })).toContain('不得混用');
  });

  it('query 不得返回 affected_rows', () => {
    expect(check('QueryOrder', { affected_rows: AFFECTED_SPEC }, 'query')).toContain('不能返回 affected_rows');
  });

  it('result 必须是 array + items(object)', () => {
    expect(check('CreateOrder', { result: { type: 'object' } })).toContain('必须是数组');
    expect(check('CreateOrder', { result: { type: 'array' } })).toContain('缺少 items');
    expect(check('CreateOrder', { result: { type: 'array', items: { type: 'string' } } })).toContain('必须是对象');
    expect(check('CreateOrder', { result: 'array' })).toContain('必须用对象描述');
  });

  it('affected_rows 必须是 integer', () => {
    expect(check('CancelOrder', { affected_rows: { type: 'number' } })).toContain('必须是整数');
    expect(check('CancelOrder', { affected_rows: 'integer' })).toContain('必须用对象描述');
  });

  it('名称语义与返回键冲突被拒绝', () => {
    expect(check('CreateOrder', { affected_rows: AFFECTED_SPEC })).toContain('应返回 result');
    expect(check('CancelOrder', { result: RESULT_SPEC })).toContain('应返回 affected_rows');
  });
});
