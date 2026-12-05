'use client';

/**
 * 数据库配置（数据引擎 → 数据库配置）容器。
 *
 * 只做四件事：拉清单、开弹窗、编排 CRUD、驱动刷新——表单与表结构展示分别在
 * `database-config/ConnectionFormModal` 与 `database-config/TablesModal`（章程 I：容器保持薄）。
 *
 * 页面级约定（FR-003）：说明文案必须含**连接条数**与**配置存放位置 `.data/database`**；
 * 无连接时给空态引导。卡片区不平铺分页，新建卡片恒为第一项（FR-002）。
 *
 * 列表读取失败不走"空白页"：给错误态 + 重试（FR-020 三态要求）。
 */
import { useCallback, useEffect, useState } from 'react';
import { Button, Modal, message } from 'antd';
import type { ConnectionPayload, DatabaseConnection } from '@/api/database-connections';
import {
  createDatabaseConnection,
  deleteDatabaseConnection,
  listDatabaseConnections,
  updateDatabaseConnection,
} from '@/api/database-connections';
import { ConnectionCard, NewConnectionCard } from './database-config/cards';
import ConnectionFormModal from './database-config/ConnectionFormModal';
import TablesModal, { type TablesTarget } from './database-config/TablesModal';
import { errorText, type FormMode } from './database-config/connection-form';

interface FormState {
  mode: FormMode;
  initial: DatabaseConnection | null;
}

export default function DatabaseConfig() {
  const [connections, setConnections] = useState<DatabaseConnection[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState('');
  const [form, setForm] = useState<FormState | null>(null);
  const [tablesTarget, setTablesTarget] = useState<TablesTarget | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setLoadError('');
    try {
      setConnections(await listDatabaseConnections());
    } catch (e) {
      setLoadError(errorText(e));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { void load(); }, [load]);

  /** 保存（新建/修改共用）：失败向上抛，由弹窗提示；成功才关弹窗并静默刷新 */
  const handleSubmit = async (payload: ConnectionPayload) => {
    const editing = form?.mode === 'edit' ? form.initial : null;
    if (editing) {
      await updateDatabaseConnection(editing.name, payload);
      message.success('数据库连接已更新');
    } else {
      await createDatabaseConnection(payload);
      message.success('数据库连接已创建');
    }
    setForm(null);
    await load();
  };

  /** 删除：二次确认（含连接名）→ 成功提示 + 刷新；取消不做任何变更（FR-019） */
  const handleDelete = (conn: DatabaseConnection) => {
    Modal.confirm({
      title: <span style={{ color: '#fff' }}>确认删除</span>,
      content: (
        <span style={{ color: '#ef4444' }}>
          删除数据库连接「<strong>{conn.name}</strong>」后不可恢复，确定要删除吗？
        </span>
      ),
      okText: '确认删除',
      cancelText: '取消',
      okButtonProps: { danger: true },
      onOk: async () => {
        try {
          await deleteDatabaseConnection(conn.name);
          message.success('数据库连接已删除');
          await load();
        } catch (e) {
          message.error(errorText(e));
        }
      },
    });
  };

  return (
    <div className="h-full overflow-auto p-6">
      <div className="mb-4">
        <h2 className="text-text-primary text-sm font-semibold">数据库配置</h2>
        <p className="text-text-muted text-xs mt-1">
          共 {connections.length} 个数据库连接，配置保存在 <code className="text-yellow-400">.data/database</code>
          （平台级共享，供数据引擎读取表结构）。
        </p>
      </div>

      {loading && <p className="text-text-muted text-xs">加载中...</p>}

      {!loading && loadError && (
        <div className="space-y-2">
          <p className="text-red-400 text-xs">{loadError}</p>
          <Button size="small" onClick={load}>重试</Button>
        </div>
      )}

      {!loading && !loadError && (
        <>
          {connections.length === 0 && (
            <p className="text-text-muted text-xs mb-3">
              还没有数据库连接。点击下方「新建数据库连接」，填写 MySQL 参数并「测试」验证后可保存。
            </p>
          )}
          <div className="flex gap-4 flex-wrap">
            <NewConnectionCard onClick={() => setForm({ mode: 'create', initial: null })} />
            {connections.map(conn => (
              <ConnectionCard
                key={conn.name}
                conn={conn}
                onEdit={item => setForm({ mode: 'edit', initial: item })}
                onDelete={handleDelete}
                onShowTables={item => setTablesTarget({ name: item.name, database: item.database })}
              />
            ))}
          </div>
        </>
      )}

      <ConnectionFormModal
        open={!!form}
        mode={form?.mode ?? 'create'}
        initial={form?.initial ?? null}
        onCancel={() => setForm(null)}
        onSubmit={handleSubmit}
      />

      <TablesModal data={tablesTarget} onClose={() => setTablesTarget(null)} />
    </div>
  );
}
