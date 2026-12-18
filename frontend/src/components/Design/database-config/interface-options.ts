/**
 * 表模式接口的静态选项（从 CreateInterfacesModal 抽出，保持单文件 ≤500 行）。
 */
import type { InterfaceOp } from '@/api/database-connections';

export const OP_ORDER: InterfaceOp[] = ['query', 'create', 'update', 'delete'];

export const OP_LABELS: Record<InterfaceOp, string> = {
  query: '查询', create: '新增', update: '修改', delete: '删除',
};

/** 查询入参必填方式（and / or）：none=全部可选，all=全部必传，any=至少传一个 */
export type RequireMode = 'none' | 'all' | 'any';

export const REQUIRE_OPTIONS: { label: string; value: RequireMode }[] = [
  { label: '全部可选', value: 'none' },
  { label: '全部必传（and）', value: 'all' },
  { label: '至少传一个（or）', value: 'any' },
];

/** 每类操作需要选的两组字段（label 随操作变化；delete 不需要） */
export const FIELD_LABELS: Record<InterfaceOp, { params: string; output: string } | null> = {
  query: { params: '过滤字段（可空=全部可选）', output: '返回字段（缺省=全列）' },
  create: { params: '写入字段（缺省=全部可写列）', output: '返回字段（留空只返回影响行数）' },
  update: { params: '可改字段（缺省=全部非主键列）', output: '' },
  delete: null,
};

export type FieldState = Record<InterfaceOp, { params: string[]; output: string[] }>;

export const EMPTY_FIELDS: FieldState = {
  query: { params: [], output: [] },
  create: { params: [], output: [] },
  update: { params: [], output: [] },
  delete: { params: [], output: [] },
};
