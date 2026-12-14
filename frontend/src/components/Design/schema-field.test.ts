import { expect, it } from 'vitest';
import { parseFieldMap, schemaField, schemaFields } from './schema-field';
import { flattenFieldTypes, schemaToParams } from './data-engine/data-engine-helpers';
import { flattenResponseFields } from './rule/rule-design';

it('保留零值、布尔值和嵌套示例，忽略非文本标题', () => {
  expect(schemaField({ example: 0, title: {} })).toMatchObject({ example: '0', title: '' });
  expect(schemaField({ example: false, required: false })).toMatchObject({ example: 'false', required: false });
  expect(schemaField({ example: { id: 1 } }).example).toBe('{"id":1}');
});

it('嵌套数组只展开有效字段，异常属性不会被拆成字符或下标', () => {
  const fields = {
    rows: { type: 'array', items: { type: 'object', properties: { id: { type: 'integer' } } } },
    bad: { type: 'array', items: { type: 'object', properties: ['invalid'] } },
  };
  expect(flattenResponseFields(fields).map(field => field.path)).toEqual(['rows', 'rows[].id', 'bad']);
  expect(flattenFieldTypes(fields)['rows[*].id']).toBe('integer');
  expect(schemaToParams({ properties: 'broken' })).toEqual({});
});

it('接受简写和对象字段，拒绝非对象的顶层 JSON', () => {
  const fields = parseFieldMap('{"id":"integer","name":{"type":"string","required":false}}');
  expect(schemaFields(fields)).toMatchObject([
    { name: 'id', type: 'integer', required: true },
    { name: 'name', type: 'string', required: false },
  ]);
  for (const text of ['null', '[]', 'false', '"text"']) {
    expect(() => parseFieldMap(text)).toThrow('字段定义必须是 JSON 对象');
  }
});
