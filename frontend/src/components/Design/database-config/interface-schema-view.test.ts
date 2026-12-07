/** interface-schema-view 单测：inputSchema → 参数摘要 / 必填口径（与后端生成口径同源）。 */
import { describe, it, expect } from 'vitest';
import { describeRequirement, summarizeInputSchema } from './interface-schema-view';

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
  it('分页参数单列，不进业务入参', () => {
    const summary = summarizeInputSchema(schema());
    expect(summary.params.map(p => p.name)).toEqual(['purchaseOrderId', 'rawMaterialName']);
    expect(summary.paging).toEqual(['limit', 'offset']);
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
    expect(summarizeInputSchema(undefined)).toEqual({ params: [], anyGroups: [], paging: [] });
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
