'use client';

/**
 * 数据库配置页的两类卡片（展示组件：状态与回调全部由容器 `DatabaseConfig` 传入）。
 *
 * - `ConnectionCard`：一条已保存的连接，展示名称/主机/端口/数据库 + 三个入口（修改/删除/查看表）；
 * - `NewConnectionCard`：恒为列表第一项的「新建」卡片（中央加号，FR-002）。
 *
 * 样式一律沿用既有卡片 token（`bg-dark-card` / `border-dark-border` / `text-text-muted` / `text-xs`），
 * 与「接口映射」「MCP发布」保持同一套字体族与字号层级（FR-004）。
 * 长名称/长地址单行截断 + `title` 悬停看全量，避免卡片被撑破。
 */
import type { ReactNode } from 'react';
import { Button } from 'antd';
import { PlusOutlined } from '@ant-design/icons';
import type { DatabaseConnection } from '@/api/database-connections';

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

interface ConnectionCardProps {
  conn: DatabaseConnection;
  onEdit: (conn: DatabaseConnection) => void;
  onDelete: (conn: DatabaseConnection) => void;
  onShowTables: (conn: DatabaseConnection) => void;
}

export function ConnectionCard({ conn, onEdit, onDelete, onShowTables }: ConnectionCardProps) {
  return (
    <div className="bg-dark-card border border-dark-border rounded-lg p-5 w-96 flex flex-col">
      <div className="flex items-start justify-between mb-3 gap-2">
        <span className="text-text-primary text-sm font-semibold truncate" title={conn.name}>{conn.name}</span>
        {/* 类型原样展示：新增类型不要求迁移既有记录（FR-006） */}
        <span className="text-text-muted text-xs shrink-0">{conn.db_type}</span>
      </div>
      <div className="text-xs text-text-muted space-y-1 mb-4 flex-1">
        <InfoRow label="主机">{conn.host}</InfoRow>
        <InfoRow label="端口">{String(conn.port)}</InfoRow>
        <InfoRow label="数据库">{conn.database}</InfoRow>
      </div>
      <div className="flex gap-2">
        <Button onClick={() => onEdit(conn)}>修改</Button>
        <Button onClick={() => onShowTables(conn)}>查看表</Button>
        <Button danger onClick={() => onDelete(conn)}>删除</Button>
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
