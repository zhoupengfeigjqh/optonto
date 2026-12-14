'use client';

/**
 * 数据库配置页的两类卡片（展示组件：状态与回调全部由容器 `DatabaseConfig` 传入）。
 *
 * - `ConnectionCard`：一条已保存的连接，展示名称/主机/端口/数据库/接口计数 + 四个入口
 *   （修改 / 查看表 / 查看接口 / 新建接口），删除独立放在右上角（危险色的窄按钮）。
 *   标题按「连接名称（数据库类型）」展示（2026-12-07 用户指定），类型取 `db_type` 原值、
 *   缺失或空串时不写括号（FR-006：展示只依赖字段本身，不硬编码具体类型）；
 * - `NewConnectionCard`：恒为列表第一项的「新建」卡片（中央加号，FR-002）。
 *
 * 样式一律沿用既有卡片 token（`bg-dark-card` / `border-dark-border` / `text-text-muted` / `text-xs`），
 * 与「接口映射」「MCP发布」保持同一套字体族与字号层级（FR-004）。
 * 长名称/长地址单行截断 + `title` 悬停看全量，避免卡片被撑破。
 */
import type { ReactNode } from 'react';
import { Button } from 'antd';
import { PlusOutlined } from '@ant-design/icons';
import type { DatabaseConnection, InterfaceSummaryItem } from '@/api/database-connections';

/** 信息行：`标签：值`，值允许是 <code> 等节点 */
export function InfoRow({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex gap-1">
      <span className="shrink-0">{label}：</span>
      <span className="text-text-secondary truncate" title={typeof children === 'string' ? children : undefined}>
        {children}
      </span>
    </div>
  );
}

/** 类型后缀：`（mysql）`；字段缺失/空串返回空串（不硬编码具体类型，FR-006） */
export function typeSuffix(dbType: string | null | undefined): string {
  const text = (dbType ?? '').trim();
  return text ? `（${text}）` : '';
}

/** 标题全量文本（给 `title` 悬停用）：`名称（类型）` */
export function titleText(name: string, dbType: string | null | undefined): string {
  return `${name}${typeSuffix(dbType)}`;
}

/**
 * 接口计数文案：汇总缺失/未加载时显示「—」而不是「0 个」——
 * 「0」会被读成"确认没有接口"，而事实是"还没拿到数据"（FR-009/FR-011）。
 *
 * 事务接口（016）单独成段：`by_op` 只统计表模式，事务数只能取 `by_mode.script`；
 * 旧响应没有 `by_mode` 时按 0 处理（不显示事务段，不影响既有文案）。
 */
export function interfaceCountText(summary: InterfaceSummaryItem | null | undefined): string {
  if (!summary) return '—';
  if (summary.total === 0) return '0 个';
  const parts = ([['query', '查'], ['create', '增'], ['update', '改'], ['delete', '删']] as const)
    .filter(([op]) => (summary.by_op?.[op] ?? 0) > 0)
    .map(([op, label]) => `${label}${summary.by_op[op]}`);
  const script = summary.by_mode?.script ?? 0;
  const head = parts.join(' ');
  const detail = script > 0 ? (head ? `${head}；事务${script}` : `事务${script}`) : head;
  return `${summary.total} 个${detail ? `（${detail}）` : ''}`;
}

interface ConnectionCardProps {
  conn: DatabaseConnection;
  /** 该连接的接口计数；未加载/失败为 null → 显示「—」 */
  summary?: InterfaceSummaryItem | null;
  onEdit: (conn: DatabaseConnection) => void;
  onDelete: (conn: DatabaseConnection) => void;
  onShowTables: (conn: DatabaseConnection) => void;
  onShowInterfaces: (conn: DatabaseConnection) => void;
  onCreateInterface: (conn: DatabaseConnection) => void;
}

export function ConnectionCard(
  { conn, summary = null, onEdit, onDelete, onShowTables, onShowInterfaces, onCreateInterface }: ConnectionCardProps,
) {
  return (
    <div className="bg-dark-card border border-dark-border rounded-lg p-5 w-96 flex flex-col">
      <div className="flex items-start justify-between mb-3 gap-2">
        {/* 名称（类型）：类型取 db_type 原值，空串不写括号；整体单行截断，悬停看全量 */}
        <span
          className="text-text-primary text-sm font-semibold truncate"
          title={titleText(conn.name, conn.db_type)}
        >
          <span>{conn.name}</span>
          <span className="text-text-muted font-normal">{typeSuffix(conn.db_type)}</span>
        </span>
        {/* 右上角：删除入口（危险色窄按钮），与下方「修改」分开，避免误点 */}
        <Button danger size="small" className="shrink-0" onClick={() => onDelete(conn)}>删除</Button>
      </div>
      <div className="text-xs text-text-muted space-y-1 mb-4 flex-1">
        <InfoRow label="主机">{conn.host}</InfoRow>
        <InfoRow label="端口">{String(conn.port)}</InfoRow>
        <InfoRow label="数据库">{conn.database}</InfoRow>
        <InfoRow label="接口">{interfaceCountText(summary)}</InfoRow>
      </div>
      <div className="flex gap-2 flex-wrap">
        <Button onClick={() => onEdit(conn)}>修改</Button>
        <Button onClick={() => onShowTables(conn)}>查看表</Button>
        <Button onClick={() => onShowInterfaces(conn)}>查看接口</Button>
        <Button onClick={() => onCreateInterface(conn)}>新建接口</Button>
      </div>
    </div>
  );
}

export function NewConnectionCard({ onClick }: { onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="bg-dark-card border border-dashed border-dark-border rounded-lg p-5 w-96 min-h-[168px] flex flex-col items-center justify-center gap-2 text-text-muted hover:border-accent-blue hover:text-accent-blue transition-colors"
    >
      <PlusOutlined style={{ fontSize: 24 }} />
      <span className="text-sm">新建数据库连接</span>
    </button>
  );
}
