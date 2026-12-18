/** 三模式载荷组装单测（章程 VI：三种载荷互不污染，table/custom 与改造前逐字一致）。 */
import { describe, it, expect } from 'vitest';
import type { FieldSelection } from './interface-payload';
import { buildCustomPayload, buildScriptPayload, buildTablePayload } from './interface-payload';
import type { CustomDraft } from './sql-query';
import type { ScriptDraft } from './transaction-script';

const fields: FieldSelection = {
  query: { params: ['rawMaterialName'], output: [] },
  create: { params: [], output: ['purchaseOrderId'] },
  update: { params: [], output: [] },
  delete: { params: [], output: [] },
};

const customDraft: CustomDraft = {
  toolName: 'query_summary',
  tables: ['purchase_record'],
  statement: 'SELECT rawMaterialName FROM purchase_record LIMIT 10',
  params: [],
  requireAny: [],
  sampleValues: {},
  outputColumns: [{ name: 'rawMaterialName', type: 'string' }],
};

const scriptDraft: ScriptDraft = {
  toolName: 'tx_confirm',
  title: '确认到货',
  tables: ['purchase_record'],
  params: [{ name: 'orderId', type: 'string', required: true }],
  steps: [{ op: 'update', statement: 'UPDATE purchase_record SET a = 1 WHERE id = :orderId', expectAffected: 1 }],
  outputStep: 1,
  outputColumns: [],
};

describe('buildTablePayload', () => {
  it('形状与改造前一致：table + ops[] + overwrite，留空字段不下发', () => {
    const { payload, error } = buildTablePayload({
      schemaTable: 'purchase_record',
      ops: ['query', 'create'],
      fields,
      requireMode: 'all',
      overwrite: false,
    });
    expect(error).toBeNull();
    expect(payload).toEqual({
      table: 'purchase_record',
      ops: [
        { op: 'query', params: ['rawMaterialName'], require: { mode: 'all' } },
        { op: 'create', output_fields: ['purchaseOrderId'] },
      ],
      overwrite: false,
    });
  });

  it('必填方式只在选了过滤字段时下发（缺省=全部可选）', () => {
    const { payload } = buildTablePayload({
      schemaTable: 'purchase_record',
      ops: ['query'],
      fields: { ...fields, query: { params: [], output: [] } },
      requireMode: 'any',
      overwrite: true,
    });
    expect(payload?.ops[0]).toEqual({ op: 'query' });
    expect(payload?.overwrite).toBe(true);
  });

  it('未选表 / 未选操作给出可读错误', () => {
    expect(buildTablePayload({ schemaTable: null, ops: ['query'], fields, requireMode: 'none', overwrite: false }))
      .toEqual({ payload: null, error: '请先选择数据表' });
    expect(buildTablePayload({ schemaTable: 't', ops: [], fields, requireMode: 'none', overwrite: false }))
      .toEqual({ payload: null, error: '请至少选择一个操作' });
  });

  it('查询开启模糊查询时下发 fuzzy=true，其它操作不带', () => {
    const { payload } = buildTablePayload({
      schemaTable: 'purchase_record', ops: ['query', 'create'], fields,
      requireMode: 'none', fuzzy: true, overwrite: false,
    });
    expect(payload?.ops[0]).toMatchObject({ op: 'query', fuzzy: true });
    expect(payload?.ops[1]).not.toHaveProperty('fuzzy');
  });

  it('表模式载荷不含 custom/script 的键', () => {
    const { payload } = buildTablePayload({
      schemaTable: 'purchase_record', ops: ['query'], fields, requireMode: 'none', overwrite: false,
    });
    const keys = Object.keys(payload?.ops[0] ?? {});
    expect(keys).not.toContain('steps');
    expect(keys).not.toContain('sql_params');
    expect(keys).not.toContain('statement');
  });
});

describe('buildCustomPayload', () => {
  it('单条 custom 载荷，字段与 013 一致', () => {
    const { payload, error } = buildCustomPayload({ draft: customDraft, overwrite: false });
    expect(error).toBeNull();
    expect(payload).toEqual({
      ops: [{
        op: 'query',
        mode: 'custom',
        tool_name: 'query_summary',
        tables: ['purchase_record'],
        statement: 'SELECT rawMaterialName FROM purchase_record LIMIT 10',
        sql_params: [],
        sample_values: {},
        output_columns: [{ name: 'rawMaterialName', type: 'string' }],
      }],
      overwrite: false,
    });
    expect(payload?.ops[0]).not.toHaveProperty('steps');
    expect(payload?.ops[0]).not.toHaveProperty('table');
  });

  it('自定义 SQL 开启模糊查询时下发 fuzzy=true（关闭时不下发）', () => {
    const withFuzzy = buildCustomPayload({ draft: { ...customDraft, fuzzy: true }, overwrite: false });
    expect(withFuzzy.payload?.ops[0].fuzzy).toBe(true);
    const without = buildCustomPayload({ draft: customDraft, overwrite: false });
    expect(without.payload?.ops[0]).not.toHaveProperty('fuzzy');
  });

  it('草稿缺失时返回错误', () => {
    expect(buildCustomPayload({ draft: null, overwrite: false }))
      .toEqual({ payload: null, error: '请填写自定义 SQL' });
  });
});

describe('buildScriptPayload', () => {
  it('script 载荷只含 script 键，不带 table/statement/sample_values', () => {
    const { payload, error } = buildScriptPayload({ draft: scriptDraft, overwrite: true });
    expect(error).toBeNull();
    const op = payload?.ops[0];
    expect(op).toEqual({
      op: 'query',
      mode: 'script',
      tool_name: 'tx_confirm',
      title: '确认到货',
      tables: ['purchase_record'],
      sql_params: [{ name: 'orderId', type: 'string', required: true }],
      steps: [{ op: 'update', statement: 'UPDATE purchase_record SET a = 1 WHERE id = :orderId', expect_affected: 1 }],
      output_step: 1,
    });
    expect(Object.keys(op ?? {}).sort()).toEqual([
      'mode', 'op', 'output_step', 'sql_params', 'steps', 'tables', 'title', 'tool_name',
    ]);
    expect(payload?.overwrite).toBe(true);
  });

  it('草稿缺失或预检失败时不产出载荷', () => {
    expect(buildScriptPayload({ draft: null, overwrite: false }))
      .toEqual({ payload: null, error: '请填写自定义事务' });
    expect(buildScriptPayload({ draft: { ...scriptDraft, steps: [] }, overwrite: false }))
      .toEqual({ payload: null, error: '自定义事务至少需要一个步骤' });
  });
});
