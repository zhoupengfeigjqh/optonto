'use client';

/**
 * 「查看表」弹窗：左栏表/视图清单，右栏按 Navicat 表设计视图的口径展示
 * 字段 / 索引 / 建表语句（`contracts/table-schema.md`，FR-013~016）。
 *
 * 三个刻意的取舍：
 * - **只读**：不出现任何保存/执行/改表入口（FR-016），DDL 用 `<pre>` 等宽展示（可选中复制）；
 * - **默认选第一张表**（FR-015），切换表只替换右栏，左栏选中态用 `aria-current` 标出；
 * - **不做分页**：表多时靠滚动 + 搜索过滤，分页会让"左侧全量表名"的直觉失效。
 *
 * 失败处理：打开即失败（连接已失效）→ 左栏给错误 + 重试；单表失效 → 右栏给错误，仍可改选其它表。
 */
import { useEffect, useMemo, useState } from 'react';
import { Button, Input, Modal, Tag, message } from 'antd';
import { DownOutlined, RightOutlined } from '@ant-design/icons';
import type { TableInfo, TableSchema } from '@/api/database-connections';
import { getTableSchema, listTables } from '@/api/database-connections';
import { errorText } from './connection-form';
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

/** 弹窗数据：`null` 即关闭（只读弹窗沿用 `data: T | null` + `open={!!data}` 范式） */
export interface TablesTarget {
  name: string;
  database: string;
}

interface Props {
  data: TablesTarget | null;
  onClose: () => void;
}

export default function TablesModal({ data, onClose }: Props) {
  const [tables, setTables] = useState<TableInfo[]>([]);
  const [tablesLoading, setTablesLoading] = useState(false);
  const [tablesError, setTablesError] = useState('');
  const [keyword, setKeyword] = useState('');
  const [selected, setSelected] = useState('');
  const [schema, setSchema] = useState<TableSchema | null>(null);
  const [schemaLoading, setSchemaLoading] = useState(false);
  const [schemaError, setSchemaError] = useState('');
  /** 建表语句默认收起：字段/索引够用，DDL 几十行摊开会把右栏拉长 */
  const [ddlOpen, setDdlOpen] = useState(false);
  /** 手动重试计数：失败后点「重试」只改它，触发同一条加载链路 */
  const [reloadToken, setReloadToken] = useState(0);

  const connName = data?.name ?? '';

  // 打开（或换连接）即拉表清单；`alive` 丢弃关闭后的迟到响应，避免串台
  useEffect(() => {
    if (!connName) return;
    let alive = true;
    setTablesLoading(true);
    setTablesError('');
    setKeyword('');
    setSchema(null);
    setSchemaError('');
    setSelected('');

    listTables(connName)
      .then(result => {
        if (!alive) return;
        setTables(result.tables);
        setSelected(result.tables[0]?.name ?? '');
      })
      .catch((e: unknown) => {
        if (!alive) return;
        setTables([]);
        setTablesError(errorText(e));
      })
      .finally(() => { if (alive) setTablesLoading(false); });

    return () => { alive = false; };
  }, [connName, reloadToken]);

  // 选中表 → 拉该表结构；切换表只替换右栏
  useEffect(() => {
    if (!connName || !selected) {
      setSchema(null);
      return;
    }
    let alive = true;
    setSchemaLoading(true);
    setSchemaError('');
    setDdlOpen(false); // 换表即收起：不会把上一张表的展开态带过去
    getTableSchema(connName, selected)
      .then(result => { if (alive) setSchema(result); })
      .catch((e: unknown) => {
        if (!alive) return;
        setSchema(null);
        setSchemaError(errorText(e));
      })
      .finally(() => { if (alive) setSchemaLoading(false); });

    return () => { alive = false; };
  }, [connName, selected]);

  const visibleTables = useMemo(() => filterTables(tables, keyword), [tables, keyword]);

  /** 复制 DDL：非 https / 老浏览器没有 clipboard 时给出可操作的兜底提示，不静默失败 */
  const copyDdl = async () => {
    const text = schema?.ddl || '';
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
      message.success('建表语句已复制');
    } catch {
      message.error('复制失败，请手动选中复制');
    }
  };

  return (
    <Modal
      title={`查看表 — ${data ? `${data.name} / ${data.database}` : ''}`}
      open={!!data}
      onCancel={onClose}
      footer={null}
      width={1040}
    >
      <div className="flex gap-4" style={{ height: 520 }}>
        {/* ── 左栏：表清单 ── */}
        <div className="w-64 shrink-0 flex flex-col border-r border-dark-border pr-4">
          <div className="flex items-center justify-between mb-2">
            <span className="text-text-primary text-sm">{tableCountLabel(tables.length)}</span>
            {tablesLoading && <span className="text-text-muted text-xs">加载中...</span>}
          </div>
          <Input
            value={keyword}
            onChange={e => setKeyword(e.target.value)}
            placeholder="搜索表名"
            aria-label="搜索表名"
            allowClear
            className="bg-dark-bg border-dark-border text-text-primary mb-2"
          />
          <div className="flex-1 overflow-auto">
            {tablesError && (
              <div className="text-xs space-y-2">
                <p className="text-red-400">{tablesError}</p>
                <Button size="small" onClick={() => setReloadToken(t => t + 1)}>重试</Button>
              </div>
            )}
            {!tablesError && !tablesLoading && visibleTables.length === 0 && (
              <p className="text-text-muted text-xs">
                {tables.length === 0 ? '该数据库下没有表' : '没有匹配的表'}
              </p>
            )}
            {visibleTables.map(table => {
              const active = table.name === selected;
              return (
                <button
                  key={table.name}
                  type="button"
                  onClick={() => setSelected(table.name)}
                  aria-current={active ? 'true' : undefined}
                  title={table.name}
                  className={`w-full text-left px-2 py-1.5 rounded text-xs mb-0.5 flex items-center gap-2 ${
                    active ? 'bg-dark-hover text-accent-blue' : 'text-text-secondary hover:bg-dark-hover'
                  }`}
                >
                  <span className="truncate flex-1">{table.name}</span>
                  {table.type === 'VIEW' && <Tag className="m-0" color="purple">视图</Tag>}
                </button>
              );
            })}
          </div>
        </div>

        {/* ── 右栏：字段 / 索引 / 建表语句（只读） ── */}
        <div className="flex-1 overflow-auto">
          {schemaError && <p className="text-red-400 text-xs mb-2">{schemaError}</p>}
          {!schemaError && schemaLoading && <p className="text-text-muted text-xs">加载表结构...</p>}
          {!schemaError && !schemaLoading && !schema && (
            <p className="text-text-muted text-xs">请选择左侧的表查看结构</p>
          )}

          {schema && (
            <div className="space-y-4">
              <div className="flex items-center gap-2 flex-wrap">
                <h3 className="text-text-primary text-sm font-semibold">{schema.table}</h3>
                <Tag className="m-0">{schema.type}</Tag>
                <span className="text-text-muted text-xs">{displayComment(schema.comment)}</span>
              </div>

              <section>
                <h4 className="text-text-muted text-xs mb-1">字段</h4>
                {schema.columns.length === 0 ? (
                  <p className="text-text-muted text-xs">该对象没有字段</p>
                ) : (
                  <table className="w-full text-xs">
                    <thead>
                      <tr className="text-text-muted">
                        <th className="text-left font-normal pb-1 w-10">序号</th>
                        <th className="text-left font-normal pb-1">字段名</th>
                        <th className="text-left font-normal pb-1">类型</th>
                        <th className="text-left font-normal pb-1 w-16">允许空</th>
                        <th className="text-left font-normal pb-1">默认值</th>
                        <th className="text-left font-normal pb-1 w-16">键</th>
                        <th className="text-left font-normal pb-1">注释</th>
                      </tr>
                    </thead>
                    <tbody>
                      {schema.columns.map(column => (
                        <tr key={column.name} className="border-t border-dark-border">
                          <td className="py-1 font-mono text-text-muted">{column.position}</td>
                          <td className="py-1 font-mono text-text-primary truncate" title={column.name}>{column.name}</td>
                          <td className="py-1 font-mono text-text-secondary">
                            {columnTypeText(column)}
                            {column.auto_increment && <Tag className="m-0 ml-1" color="blue">自增</Tag>}
                          </td>
                          <td className="py-1 text-text-secondary">{nullableText(column.nullable)}</td>
                          <td className="py-1 font-mono text-text-secondary">{displayDefault(column.column_default)}</td>
                          <td className="py-1">
                            {keyLabel(column.column_key)
                              ? <span className="text-yellow-400">{keyLabel(column.column_key)}</span>
                              : ''}
                          </td>
                          <td className="py-1 text-text-secondary truncate" title={column.comment}>{displayComment(column.comment)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </section>

              <section>
                <h4 className="text-text-muted text-xs mb-1">索引</h4>
                {schema.indexes.length === 0 ? (
                  <p className="text-text-muted text-xs">该表没有索引</p>
                ) : (
                  <table className="w-full text-xs">
                    <thead>
                      <tr className="text-text-muted">
                        <th className="text-left font-normal pb-1">索引名</th>
                        <th className="text-left font-normal pb-1 w-16">唯一</th>
                        <th className="text-left font-normal pb-1">字段</th>
                      </tr>
                    </thead>
                    <tbody>
                      {schema.indexes.map(index => (
                        <tr key={index.name} className="border-t border-dark-border">
                          <td className="py-1 font-mono text-text-primary">
                            {index.name}
                            {index.name === 'PRIMARY' && <Tag className="m-0 ml-1">主键</Tag>}
                          </td>
                          <td className="py-1 text-text-secondary">{uniqueText(index.unique)}</td>
                          <td className="py-1 font-mono text-text-secondary">{indexColumnsText(index) || DASH}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </section>

              {/* 建表语句：默认收起（字段/索引已够用），展开后可一键复制 */}
              <section>
                <button
                  type="button"
                  onClick={() => setDdlOpen(open => !open)}
                  aria-expanded={ddlOpen}
                  className="flex items-center gap-1 text-text-muted text-xs hover:text-text-secondary"
                >
                  {ddlOpen ? <DownOutlined /> : <RightOutlined />}
                  <span>建表语句</span>
                </button>
                {ddlOpen && (
                  <div className="mt-1">
                    <div className="flex justify-end mb-1">
                      <Button size="small" onClick={copyDdl} disabled={!schema.ddl}>复制</Button>
                    </div>
                    <pre className="bg-dark-bg border border-dark-border rounded p-2 text-xs font-mono text-text-secondary overflow-auto whitespace-pre">
                      {schema.ddl || DASH}
                    </pre>
                  </div>
                )}
              </section>
            </div>
          )}
        </div>
      </div>
    </Modal>
  );
}
