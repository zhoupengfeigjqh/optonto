/**
 * 接口编辑回显纯逻辑单测：三种模式的落盘 sql → 编辑草稿还原，以及编辑按钮可用性判定。
 */
import { describe, it, expect } from 'vitest';
import type { DatabaseInterface, JsonSchemaNode } from '@/api/database-connections';
import {
  customEditDraft,
  editableInterface,
  outputColumnsOf,
  scriptEditDraft,
  tableEditState,
} from './interface-edit';

const base: DatabaseInterface = {
  name: 'query_device',
  title: '查询设备',
  description: '',
  op: 'query',
  mode: 'table',
  tables: ['device'],
  connection: 'warehouse_maintenance',
  param_count: 1,
  output_count: 1,
  created_at: '2026-12-17T00:00:00+00:00',
  updated_at: '2026-12-17T00:00:00+00:00',
  inputSchema: { type: 'object' },
  outputSchema: { type: 'object' },
};

describe('tableEditState', () => {
  it('查询：还原过滤/返回字段与 require_all 必填方式', () => {
    const item: DatabaseInterface = {
      ...base,
      sql: {
        table: 'device', op: 'query', select: ['device_id', 'status'],
        where: ['device_id'], write: [], pk: ['id'], require_all: ['device_id'],
      },
    };
    expect(tableEditState(item)).toEqual({
      table: 'device',
      op: 'query',
      fields: {
        query: { params: ['device_id'], output: ['device_id', 'status'] },
        create: { params: [], output: [] },
        update: { params: [], output: [] },
        delete: { params: [], output: [] },
      },
      requireMode: 'all',
      fuzzy: false,
      title: '查询设备',
    });
  });

  it('查询：回显 fuzzy 模糊查询开关', () => {
    const item: DatabaseInterface = {
      ...base,
      sql: {
        table: 'device', op: 'query', select: ['device_id'], where: ['device_id'],
        fuzzy: true, fuzzy_fields: ['device_id'],
      },
    };
    expect(tableEditState(item)?.fuzzy).toBe(true);
  });

  it('查询：require_any 映射为 any；无必填组映射为 none', () => {
    const anyItem: DatabaseInterface = {
      ...base,
      sql: { table: 'device', op: 'query', select: ['device_id'], where: ['device_id', 'status'], require_any: ['device_id', 'status'] },
    };
    expect(tableEditState(anyItem)?.requireMode).toBe('any');
    const noneItem: DatabaseInterface = {
      ...base,
      sql: { table: 'device', op: 'query', select: ['device_id'], where: [] },
    };
    expect(tableEditState(noneItem)?.requireMode).toBe('none');
  });

  it('新增：写入字段取 write，返回字段取 select', () => {
    const item: DatabaseInterface = {
      ...base,
      name: 'create_fault_event', op: 'create',
      sql: { table: 'fault_event', op: 'create', write: ['event_id', 'device_id'], select: ['event_id'] },
    };
    const state = tableEditState(item);
    expect(state?.op).toBe('create');
    expect(state?.fields.create).toEqual({ params: ['event_id', 'device_id'], output: ['event_id'] });
  });

  it('修改：只回显可改字段，不回显返回字段', () => {
    const item: DatabaseInterface = {
      ...base,
      op: 'update',
      sql: { table: 'device', op: 'update', write: ['status'], select: ['device_id'] },
    };
    expect(tableEditState(item)?.fields.update).toEqual({ params: ['status'], output: [] });
  });

  it('删除与缺省 table：仍可还原（table 回落到 tables[0]）', () => {
    const item: DatabaseInterface = {
      ...base,
      op: 'delete',
      sql: { op: 'delete', pk: ['id'] },
    };
    expect(tableEditState(item)?.table).toBe('device');
    expect(tableEditState(item)?.fields.delete).toEqual({ params: [], output: [] });
  });

  it('非表模式、缺 sql 或表名为空时返回 null', () => {
    expect(tableEditState(base)).toBeNull();
    expect(tableEditState({ ...base, mode: 'custom', sql: { table: 'device', op: 'query' } })).toBeNull();
    expect(tableEditState({ ...base, tables: [], sql: { op: 'query', select: ['device_id'] } })).toBeNull();
  });
});

describe('outputColumnsOf', () => {
  it('从 outputSchema 的 result.items.properties 还原输出列（含描述与类型兜底）', () => {
    const schema: JsonSchemaNode = {
      type: 'object',
      properties: {
        result: {
          type: 'array',
          items: {
            type: 'object',
            properties: {
              device_id: { type: 'string', description: '设备编号' },
              total: { type: 'integer' },
              weird: { type: 'object' },
            },
          },
        },
      },
    };
    expect(outputColumnsOf(schema)).toEqual([
      { name: 'device_id', type: 'string', description: '设备编号' },
      { name: 'total', type: 'integer' },
      { name: 'weird', type: 'string' },
    ]);
    expect(outputColumnsOf({ type: 'object' })).toEqual([]);
  });
});

describe('customEditDraft', () => {
  it('还原语句、参数、至少传一组与输出列', () => {
    const item: DatabaseInterface = {
      ...base,
      name: 'query_custom', title: '自定义查询', mode: 'custom',
      outputSchema: {
        type: 'object',
        properties: {
          result: { type: 'array', items: { type: 'object', properties: { qty: { type: 'integer' } } } },
        },
      },
      sql: {
        mode: 'custom', tables: ['device'], statement: 'SELECT COUNT(*) AS qty FROM device',
        params: [{ name: 'a', type: 'string', required: true }, { name: 'b', type: 'integer' }],
        require_any: ['a', 'b'],
      },
    };
    expect(customEditDraft(item)).toEqual({
      toolName: 'query_custom',
      title: '自定义查询',
      tables: ['device'],
      statement: 'SELECT COUNT(*) AS qty FROM device',
      params: [{ name: 'a', type: 'string', required: true }, { name: 'b', type: 'integer' }],
      requireAny: ['a', 'b'],
      fuzzy: false,
      sampleValues: {},
      outputColumns: [{ name: 'qty', type: 'integer' }],
    });
  });

  it('自定义 SQL：回显 fuzzy 开关', () => {
    const item: DatabaseInterface = {
      ...base,
      mode: 'custom',
      sql: { mode: 'custom', tables: ['device'], statement: 'SELECT 1 FROM device', fuzzy: true },
    };
    expect(customEditDraft(item)?.fuzzy).toBe(true);
  });

  it('非自定义模式或缺 sql 返回 null', () => {
    expect(customEditDraft(base)).toBeNull();
    expect(customEditDraft({ ...base, mode: 'custom' })).toBeNull();
  });
});

describe('scriptEditDraft', () => {
  it('还原步骤（写/守卫期望行数）、输出步骤与输出列', () => {
    const item: DatabaseInterface = {
      ...base,
      name: 'tx_confirm', title: '确认到货', mode: 'script',
      sql: {
        mode: 'script', tables: ['device'],
        params: [{ name: 'id', type: 'string', required: true }],
        steps: [
          { op: 'update', statement: 'UPDATE device SET status = :s', expect_affected: 2 },
          { op: 'query', statement: 'SELECT COUNT(*) FROM device', expect_rows: 0 },
        ],
        output_step: 2,
        output_columns: [{ name: 'cnt', type: 'integer' }],
      },
    };
    expect(scriptEditDraft(item)).toEqual({
      toolName: 'tx_confirm',
      title: '确认到货',
      tables: ['device'],
      params: [{ name: 'id', type: 'string', required: true }],
      steps: [
        { op: 'update', statement: 'UPDATE device SET status = :s', expectAffected: 2 },
        { op: 'query', statement: 'SELECT COUNT(*) FROM device', expectRows: 0 },
      ],
      outputStep: 2,
      outputColumns: [{ name: 'cnt', type: 'integer' }],
    });
  });

  it('缺省期望行数与越界输出步骤有兜底', () => {
    const item: DatabaseInterface = {
      ...base,
      mode: 'script',
      sql: {
        mode: 'script', tables: ['device'],
        steps: [
          { op: 'insert', statement: 'INSERT INTO device VALUES (1)' },
          { op: 'query', statement: 'SELECT 1' },
          { op: 'delete', statement: 'DELETE FROM device WHERE device_id = 1' },
        ],
        output_step: 9,
      },
    };
    const draft = scriptEditDraft(item);
    expect(draft?.steps[0]).toEqual({ op: 'insert', statement: 'INSERT INTO device VALUES (1)', expectAffected: 1 });
    expect(draft?.steps[1]).toEqual({ op: 'query', statement: 'SELECT 1', expectRows: 1 });
    expect(draft?.outputStep).toBe(3);
    expect(draft?.outputColumns).toEqual([]);
  });

  it('非法步骤 / 空步骤 / 非事务模式返回 null', () => {
    expect(scriptEditDraft(base)).toBeNull();
    expect(scriptEditDraft({ ...base, mode: 'script', sql: { mode: 'script', steps: [] } })).toBeNull();
    expect(scriptEditDraft({
      ...base,
      mode: 'script',
      sql: { mode: 'script', steps: [{ op: 'bogus' as 'update', statement: 'x' }] },
    })).toBeNull();
  });
});

describe('editableInterface', () => {
  it('缺 sql 不可编辑；表/自定义/事务分别按回显能力判定', () => {
    expect(editableInterface(base)).toBe(false);
    expect(editableInterface({ ...base, sql: { table: 'device', op: 'query' } })).toBe(true);
    expect(editableInterface({ ...base, tables: [], sql: { op: 'query', select: ['a'] } })).toBe(false);
    expect(editableInterface({ ...base, mode: 'custom', sql: { mode: 'custom' } })).toBe(true);
    expect(editableInterface({ ...base, mode: 'script', sql: { mode: 'script', steps: [] } })).toBe(false);
    expect(editableInterface({
      ...base, mode: 'script', sql: { mode: 'script', steps: [{ op: 'update', statement: 'UPDATE t SET a = 1' }] },
    })).toBe(true);
  });
});
