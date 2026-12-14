/** interface-schema-view 单测：inputSchema → 参数摘要 / 必填口径（与后端生成口径同源）。 */
import { describe, it, expect } from 'vitest';
import { describeRequirement, summarizeInputSchema, summarizeScriptSteps } from './interface-schema-view';

const schema = (over: Record<string, unknown> = {}) => ({
  type: 'object',
  properties: {
    purchaseOrderId: { type: 'string' },
    rawMaterialName: { type: 'string' },
    limit: { type: 'integer' },
    offset: { type: 'integer' },
  },
  ...over,
});

describe('summarizeInputSchema', () => {
  it('分页参数被排除，不进业务入参', () => {
    const summary = summarizeInputSchema(schema());
    expect(summary.params.map(p => p.name)).toEqual(['purchaseOrderId', 'rawMaterialName']);
  });

  it('required 标记全必传', () => {
    const summary = summarizeInputSchema(schema({ required: ['purchaseOrderId'] }));
    expect(summary.params.find(p => p.name === 'purchaseOrderId')).toMatchObject({ required: true, inAnyGroup: false });
    expect(summary.params.find(p => p.name === 'rawMaterialName')).toMatchObject({ required: false, inAnyGroup: false });
  });

  it('anyOf 的分句合并成同一组「至少传一个」', () => {
    const summary = summarizeInputSchema(schema({
      anyOf: [{ required: ['purchaseOrderId'] }, { required: ['rawMaterialName'] }],
    }));
    expect(summary.anyGroups).toEqual([['purchaseOrderId', 'rawMaterialName']]);
    expect(summary.params.every(p => p.inAnyGroup)).toBe(true);
  });

  it('anyOf 指向不存在的属性时忽略（脏 schema 不崩）', () => {
    const summary = summarizeInputSchema(schema({ anyOf: [{ required: ['ghost'] }] }));
    expect(summary.anyGroups).toEqual([]);
    expect(summary.params.every(p => p.inAnyGroup)).toBe(false);
  });

  it('缺 schema / 空 properties 返回空摘要', () => {
    expect(summarizeInputSchema(undefined)).toEqual({ params: [], anyGroups: [] });
    expect(summarizeInputSchema({ type: 'object' }).params).toEqual([]);
  });

  it('缺 type 的参数按 string 展示', () => {
    const summary = summarizeInputSchema({ type: 'object', properties: { a: {} } });
    expect(summary.params[0]).toMatchObject({ name: 'a', type: 'string' });
  });
});

describe('describeRequirement', () => {
  it('无约束时为「全部可选」', () => {
    expect(describeRequirement(summarizeInputSchema(schema()))).toBe('全部可选');
  });

  it('全必传', () => {
    const summary = summarizeInputSchema(schema({ required: ['purchaseOrderId', 'rawMaterialName'] }));
    expect(describeRequirement(summary)).toBe('必传：purchaseOrderId、rawMaterialName');
  });

  it('至少传一个', () => {
    const summary = summarizeInputSchema(schema({
      anyOf: [{ required: ['purchaseOrderId'] }, { required: ['rawMaterialName'] }],
    }));
    expect(describeRequirement(summary)).toBe('至少传一个：purchaseOrderId/rawMaterialName');
  });

  it('必传与至少传一个并存', () => {
    const summary = summarizeInputSchema(schema({
      required: ['purchaseOrderId'],
      anyOf: [{ required: ['rawMaterialName'] }],
    }));
    expect(describeRequirement(summary)).toBe('必传：purchaseOrderId');
  });
});

describe('summarizeScriptSteps（016 事务详情）', () => {
  it('补序号与中文口径：写步骤「影响 N 行」、守卫「返回 N 行」', () => {
    expect(summarizeScriptSteps([
      { op: 'update', statement: 'UPDATE t SET a = 1', expect_affected: 1 },
      { op: 'query', statement: 'SELECT id FROM t', expect_rows: 1 },
    ])).toEqual([
      { index: 1, op: 'update', opLabel: '修改', statement: 'UPDATE t SET a = 1', expectation: '影响 1 行' },
      { index: 2, op: 'query', opLabel: '守卫查询', statement: 'SELECT id FROM t', expectation: '返回 1 行' },
    ]);
  });

  it('守卫期望 0 行时写明「必须不存在」', () => {
    expect(summarizeScriptSteps([{ op: 'query', statement: 'SELECT 1', expect_rows: 0 }])[0].expectation)
      .toBe('返回 0 行（必须不存在）');
  });

  it('缺期望行数显示「未声明」；空/缺省输入返回空数组（脏数据不崩）', () => {
    expect(summarizeScriptSteps([{ op: 'delete', statement: 'DELETE FROM t' }])[0].expectation).toBe('未声明');
    expect(summarizeScriptSteps([])).toEqual([]);
    expect(summarizeScriptSteps(undefined)).toEqual([]);
    expect(summarizeScriptSteps(null)).toEqual([]);
  });
});
