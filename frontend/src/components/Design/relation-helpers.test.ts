import { describe, expect, it } from 'vitest';
import { attrOptionList, attrTypeOf, conceptOptionList, linkAttrTextOf } from './relation-helpers';
import type { Concept } from '@/api/design';

const concepts: Concept[] = [
  {
    name: 'Document',
    description: '',
    title: '单据',
    attributes: [{ name: 'docNo', type: 'string', title: '单据编号' }],
  },
  {
    name: 'PurchaseOrder',
    description: '',
    title: '采购单',
    attributes: [{ name: 'poId', type: 'string' }],
    inherited_attributes: [
      { name: 'docNo', type: 'string', title: '继承编号', inherited_from: 'Document' },
    ],
  },
];

describe('relation-helpers', () => {
  it('概念选项与属性选项优先使用中文名并覆盖继承属性', () => {
    expect(conceptOptionList(concepts)).toEqual([
      { label: '单据', value: 'Document' },
      { label: '采购单', value: 'PurchaseOrder' },
    ]);
    expect(attrOptionList(concepts, 'PurchaseOrder')).toEqual([
      { label: 'poId（string）', value: 'poId' },
      { label: '继承编号（string）', value: 'docNo' },
    ]);
    expect(attrOptionList(concepts, 'Missing')).toEqual([]);
  });

  it('按概念与属性解析有效类型', () => {
    expect(attrTypeOf(concepts, 'PurchaseOrder', 'docNo')).toBe('string');
    expect(attrTypeOf(concepts, 'PurchaseOrder', 'missing')).toBeUndefined();
    expect(attrTypeOf(concepts, undefined, 'docNo')).toBeUndefined();
  });

  it('关系关联属性展示使用两端中文名与属性中文名', () => {
    expect(linkAttrTextOf(concepts, {
      source: 'PurchaseOrder', target: 'Document', source_attr: 'poId', target_attr: 'docNo',
    })).toBe('采购单.poId = 单据.单据编号');
    expect(linkAttrTextOf(concepts, {
      source: 'PurchaseOrder', target: 'Document', source_attr: '', target_attr: 'docNo',
    })).toBe('-');
  });
});
