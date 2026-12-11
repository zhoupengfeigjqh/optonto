'use client';

/**
 * 数据库配置（数据引擎 → 数据库配置）容器。
 *
 * 只做五件事：拉连接清单、拉接口计数、开弹窗、编排 CRUD、驱动刷新——表单/表结构/接口列表
 * 分别在 `database-config/ConnectionFormModal`、`TablesModal`、`InterfacesModal`、
 * `CreateInterfacesModal`（章程 I：容器保持薄）。
 *
 * 页面级约定（FR-003）：说明文案必须含**连接条数**与**配置存放位置 `.data/database`**；
 * 无连接时给空态引导。卡片区不平铺分页，新建卡片恒为第一项（FR-002）。
 *
 * 接口计数（013 FR-009）走**一次**汇总请求 `GET /api/database-interfaces/summary`，
 * 不逐连接打接口；汇总失败只降级为「—」并给重试提示，不影响连接本身可用。
 *
 * 列表读取失败不走"空白页"：给错误态 + 重试（FR-020 三态要求）。
 */
import { useCallback, useEffect, useState } from 'react';
import { Button, Modal, message } from 'antd';
import type {
  ConnectionPayload,
  DatabaseConnection,
  InterfaceSummary,
} from '@/api/database-connections';
import {
  createDatabaseConnection,
  deleteDatabaseConnection,
  getInterfaceSummary,
  listDatabaseConnections,
  updateDatabaseConnection,
} from '@/api/database-connections';
import { ConnectionCard, NewConnectionCard } from './database-config/cards';
import ConnectionFormModal from './database-config/ConnectionFormModal';
import CreateInterfacesModal from './database-config/CreateInterfacesModal';
import InterfacesModal from './database-config/InterfacesModal';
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
  const [summary, setSummary] = useState<InterfaceSummary | null>(null);
  const [summaryError, setSummaryError] = useState('');
  const [ifaceConn, setIfaceConn] = useState<DatabaseConnection | null>(null);
  const [createFor, setCreateFor] = useState<DatabaseConnection | null>(null);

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

  /** 接口计数失败不阻断页面：卡片显示「—」，并在页头给一次重试入口（不静默） */
  const loadSummary = useCallback(async () => {
    setSummaryError('');
    try {
      setSummary(await getInterfaceSummary());
    } catch (e) {
      setSummary(null);
      setSummaryError(errorText(e));
    }
  }, []);

  useEffect(() => { void load(); void loadSummary(); }, [load, loadSummary]);

  const refresh = useCallback(async () => {
    await Promise.all([load(), loadSummary()]);
  }, [load, loadSummary]);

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
    await refresh();
  };

  const interfaceTotal = (name: string): number =>
    summary?.connections.find(item => item.connection === name)?.total ?? 0;

  /** 删除：二次确认（含连接名与该连接下的接口数量）→ 成功提示 + 刷新（FR-019 / 013 FR-011） */
  const handleDelete = (conn: DatabaseConnection) => {
    const total = interfaceTotal(conn.name);
    Modal.confirm({
      title: <span style={{ color: '#fff' }}>确认删除</span>,
      content: (
        <span style={{ color: '#ef4444' }}>
          删除数据库连接「<strong>{conn.name}</strong>」后不可恢复，确定要删除吗？
          {total > 0 && <>其下 {total} 个数据库接口也会一并删除，business-mcp 将重启。</>}
        </span>
      ),
      okText: '确认删除',
      cancelText: '取消',
      okButtonProps: { danger: true },
      onOk: async () => {
        try {
          const result = await deleteDatabaseConnection(conn.name);
          const removed = result.interfaces_removed || 0;
          message.success(removed > 0 ? `数据库连接已删除（同时移除 ${removed} 个接口）` : '数据库连接已删除');
          if (result.restart && !result.restart.running) message.warning(result.restart.message);
          if (ifaceConn?.name === conn.name) setIfaceConn(null);
          await refresh();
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
          共 {connections.length} 个数据库连接，平台级共享；配置存于 <code>.data/database</code>。
        </p>
        {summaryError && (
          <p className="text-text-muted text-xs mt-1">
            接口计数暂不可用（{summaryError}）
            <Button type="link" size="small" onClick={loadSummary}>重试</Button>
          </p>
        )}
      </div>

      {loading && <p className="text-text-muted text-xs">加载中...</p>}

      {!loading && loadError && (
        <div className="space-y-2">
          <p className="text-red-400 text-xs">{loadError}</p>
          <Button size="small" onClick={refresh}>重试</Button>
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
                summary={summary?.connections.find(item => item.connection === conn.name) ?? null}
                onEdit={item => setForm({ mode: 'edit', initial: item })}
                onDelete={handleDelete}
                onShowTables={item => setTablesTarget({ name: item.name, database: item.database })}
                onShowInterfaces={setIfaceConn}
                onCreateInterface={setCreateFor}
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

      <InterfacesModal
        conn={ifaceConn}
        onClose={() => setIfaceConn(null)}
        onChanged={loadSummary}
      />

      <CreateInterfacesModal
        conn={createFor}
        open={!!createFor}
        onClose={() => setCreateFor(null)}
        onCreated={loadSummary}
      />
    </div>
  );
}
