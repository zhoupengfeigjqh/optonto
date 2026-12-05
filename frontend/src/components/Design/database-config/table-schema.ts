/**
 * 「查看表」弹窗的纯逻辑（无 React 依赖，可独立穷举单测）。
 *
 * 口径唯一来源：`specs/012-database-config/contracts/table-schema.md`。
 * 这里的每条规则都对应契约表格里的一行，改动前先改契约（章程 VI：两侧同源）。
 */
import type { ColumnInfo, IndexInfo, TableInfo } from '@/api/database-connections';

/** 空值占位符（默认值/注释/字段名等统一用它，避免出现空白单元格） */
export const DASH = '—';

/**
 * 表名不区分大小写过滤（契约 §5）：清空即恢复全部。
 * 纯前端派生，不做分页（分页会破坏"左侧全量表名"的直觉）。
 */
export function filterTables(tables: TableInfo[], keyword: string): TableInfo[] {
  const needle = keyword.trim().toLowerCase();
  if (!needle) return tables;
  return tables.filter(t => t.name.toLowerCase().includes(needle));
}

/** 默认值展示（契约 §2）：`null` → 「—」；空串 → 明确标出「空串」；其余原样 */
export function displayDefault(value: string | null): string {
  if (value === null || value === undefined) return DASH;
  return value === '' ? "''（空串）" : value;
}

export function displayComment(comment: string | null | undefined): string {
  return comment ? comment : DASH;
}

/** 允许空（契约 §2）：`是` / `否` */
export function nullableText(nullable: boolean): string {
  return nullable ? '是' : '否';
}

/** 唯一（契约 §3）：`是` / `否` */
export function uniqueText(unique: boolean): string {
  return unique ? '是' : '否';
}

/** 键标识（契约 §2）：PRI → 主键；UNI → 唯一；MUL → 索引；其余为空 */
export function keyLabel(columnKey: ColumnInfo['column_key'] | string): string {
  switch (columnKey) {
    case 'PRI': return '主键';
    case 'UNI': return '唯一';
    case 'MUL': return '索引';
    default: return '';
  }
}

/** 类型展示（契约 §2）：展示含长度/精度的 `column_type`，自增另起标签，故此处不拼接 */
export function columnTypeText(column: ColumnInfo): string {
  return column.column_type || column.data_type;
}

/** 索引字段（契约 §3）：按 SEQ_IN_INDEX 顺序以 `, ` 连接 */
export function indexColumnsText(index: IndexInfo): string {
  return index.columns.join(', ');
}

/** 表清单标题计数：含视图（契约 §5） */
export function tableCountLabel(count: number): string {
  return `表（${count}）`;
}
