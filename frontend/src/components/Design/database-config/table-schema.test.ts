/** 表结构展示口径单测（逐条对齐 contracts/table-schema.md）。 */
import { describe, it, expect } from 'vitest';
import type { ColumnInfo, IndexInfo, TableInfo } from '@/api/database-connections';
import {
  DASH,
  columnTypeText,
  displayComment,
  displayDefault,
  filterTables,
  indexColumnsText,
  keyLabel,
  nullableText,
  tableCountLabel,
  uniqueText,
} from './table-schema';

const tables: TableInfo[] = [
  { name: 'purchase_order', type: 'BASE TABLE', comment: '采购订单' },
  { name: 'V_Order_Summary', type: 'VIEW', comment: '' },
  { name: 'order_item', type: 'BASE TABLE', comment: '' },
];

const column: ColumnInfo = {
  name: 'id', data_type: 'bigint', column_type: 'bigint unsigned', nullable: false,
  column_default: null, column_key: 'PRI', auto_increment: true, comment: '主键', position: 1,
};

describe('filterTables', () => {
  it('按子串过滤且不区分大小写', () => {
    expect(filterTables(tables, 'ORDER').map(t => t.name)).toEqual(['purchase_order', 'V_Order_Summary', 'order_item']);
    expect(filterTables(tables, 'v_order').map(t => t.name)).toEqual(['V_Order_Summary']);
  });

  it('空关键字/纯空格恢复全部；无命中返回空数组', () => {
    expect(filterTables(tables, '')).toHaveLength(3);
    expect(filterTables(tables, '   ')).toHaveLength(3);
    expect(filterTables(tables, 'not_exists')).toEqual([]);
  });

  it('不改动入参数组（派生且无副作用）', () => {
    const before = [...tables];
    filterTables(tables, 'order');
    expect(tables).toEqual(before);
  });
});

describe('displayDefault（null / 空串 / 原样三态）', () => {
  it('null → 破折号占位', () => {
    expect(displayDefault(null)).toBe(DASH);
  });

  it('空串 → 明确标出「空串」（与 null 区分）', () => {
    expect(displayDefault('')).toBe("''（空串）");
  });

  it('表达式与字面量原样透出', () => {
    expect(displayDefault('CURRENT_TIMESTAMP')).toBe('CURRENT_TIMESTAMP');
    expect(displayDefault('0')).toBe('0');
  });
});

describe('displayComment', () => {
  it('空串/null → 破折号，其余原样', () => {
    expect(displayComment('')).toBe(DASH);
    expect(displayComment(null)).toBe(DASH);
    expect(displayComment('采购订单')).toBe('采购订单');
  });
});

describe('nullableText / uniqueText', () => {
  it('布尔转中文', () => {
    expect(nullableText(true)).toBe('是');
    expect(nullableText(false)).toBe('否');
    expect(uniqueText(true)).toBe('是');
    expect(uniqueText(false)).toBe('否');
  });
});

describe('keyLabel', () => {
  it('PRI/UNI/MUL 与空值', () => {
    expect(keyLabel('PRI')).toBe('主键');
    expect(keyLabel('UNI')).toBe('唯一');
    expect(keyLabel('MUL')).toBe('索引');
    expect(keyLabel('')).toBe('');
  });
});

describe('columnTypeText', () => {
  it('优先完整类型（含长度/精度），缺失时回落基础类型', () => {
    expect(columnTypeText(column)).toBe('bigint unsigned');
    expect(columnTypeText({ ...column, column_type: '' })).toBe('bigint');
    expect(columnTypeText({ ...column, column_type: 'decimal(10,2)' })).toBe('decimal(10,2)');
  });
});

describe('indexColumnsText', () => {
  it('按序以逗号连接（含复合索引）', () => {
    const idx: IndexInfo = { name: 'idx_pair', unique: false, columns: ['order_id', 'line_no'] };
    expect(indexColumnsText(idx)).toBe('order_id, line_no');
    expect(indexColumnsText({ ...idx, columns: ['id'] })).toBe('id');
  });
});

describe('tableCountLabel', () => {
  it('计数含视图', () => {
    expect(tableCountLabel(0)).toBe('表（0）');
    expect(tableCountLabel(128)).toBe('表（128）');
  });
});
