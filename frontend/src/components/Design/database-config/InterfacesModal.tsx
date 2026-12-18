'use client';

/**
 * 「接口」弹窗：该连接下的接口清单（013，FR-009~FR-011、FR-020/FR-021）。
 *
 * 口径（`specs/013-database-interfaces/contracts/rest-api.md`）：
 * - 打开即拉列表，**只读**——查看列表不会写入接口文件、不会重启 business-mcp；
 * - 空清单是正常状态：提示「该连接下还没有接口」，而不是报错（生成入口在卡片上，本弹窗只读）；
 * - 「表」列渲染 `tables`（表型单表、自定义 SQL 多表同一口径）：后端只在表检查成功时
 *   给 `missing_tables`（哪些表不见了），缺省=未知，不能把"未知"渲染成"已删除"；
 * - 「同步表结构」（后端 `regenerate`）/ 删除都要打接口并重启服务：重启失败不回滚，直接透传原因（含日志指引）。
 *
 * 状态三态：加载（`loading`）/ 成功（列表或空态）/ 失败（可读原因 + 重试），不留静默等待。
 */
import { useCallback, useEffect, useState } from 'react';
import { Button, Empty, Modal, Table, Tag, message } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import type { DatabaseConnection, DatabaseInterface } from '@/api/database-connections';
import { deleteInterface, listInterfaces, regenerateInterface } from '@/api/database-connections';
import { errorText } from './connection-form';
import { summarizeScriptSteps } from './interface-schema-view';
import CreateInterfacesModal from './CreateInterfacesModal';
import { editableInterface } from './interface-edit';

const OP_LABELS: Record<DatabaseInterface['op'], string> = {
  query: '查询',
  create: '新增',
  update: '修改',
  delete: '删除',
};

const OP_COLORS: Record<DatabaseInterface['op'], string> = {
  query: 'blue',
  create: 'green',
  update: 'orange',
  delete: 'red',
};

/** 重启失败要明确告知「文件已写、服务没起来」，否则用户以为整次操作白做了 */
function reportRestart(restart: { running: boolean; message: string } | undefined) {
  if (!restart) return;
  if (restart.running) return;
  message.warning(restart.message);
}

interface Props {
  conn: DatabaseConnection | null;
  onClose: () => void;
  /** 接口增删改后通知容器刷新卡片计数 */
  onChanged?: () => void;
}

export default function InterfacesModal({ conn, onClose, onChanged }: Props) {
  const [items, setItems] = useState<DatabaseInterface[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  /** 编辑目标：非空时在其上弹出「编辑数据库接口」弹窗，保存后刷新本列表 */
  const [editItem, setEditItem] = useState<DatabaseInterface | null>(null);

  const load = useCallback(async () => {
    if (!conn) return;
    setLoading(true);
    setError(null);
    try {
      const result = await listInterfaces(conn.name);
      setItems(result.interfaces);
    } catch (e) {
      setError(errorText(e));
      setItems([]);
    } finally {
      setLoading(false);
    }
  }, [conn]);

  useEffect(() => {
    setEditItem(null);
    if (!conn) {
      setItems([]);
      setError(null);
      return;
    }
    void load();
  }, [conn, load]);

  /**
   * 「同步表结构」：以库为准重算参数与返回 schema（可能让 Agent 的既有映射失效），先确认再执行。
   * 只同步数据库事实，不动用户选的列、标题与必填方式；接口名/标题/创建时间保留。
   */
  const handleRegenerate = (item: DatabaseInterface) => {
    if (!conn || busy) return;
    Modal.confirm({
      title: <span style={{ color: '#fff' }}>{`按最新表结构同步「${item.name}」？`}</span>,
      content: (
        <span style={{ color: '#fff' }}>
          将以数据库当前结构重算参数与返回 schema（接口名、标题与创建时间保留，已选字段不变），
          随后重启 business-mcp；已配置的映射如涉及被删列，需在映射页重新对齐。
        </span>
      ),
      okText: '同步表结构',
      cancelText: '取消',
      onOk: async () => {
        setBusy(item.name);
        try {
          const result = await regenerateInterface(conn.name, item.name);
          message.success(`已同步「${item.name}」的表结构`);
          reportRestart(result.restart);
          await load();
          onChanged?.();
        } catch (e) {
          message.error(errorText(e));
        } finally {
          setBusy(null);
        }
      },
    });
  };

  const handleDelete = (item: DatabaseInterface) => {
    if (!conn) return;
    const restartHint = item.missing_tables?.length
      ? '该接口引用的表已不存在，删除后不会再影响运行中的服务。'
      : '删除后该工具会从 business-mcp 移除并重启服务，Agent 将无法再调用。';
    Modal.confirm({
      title: <span style={{ color: '#fff' }}>{`删除接口「${item.name}」？`}</span>,
      content: <span style={{ color: '#fff' }}>{restartHint}</span>,
      okText: '删除',
      cancelText: '取消',
      okButtonProps: { danger: true },
      onOk: async () => {
        setBusy(item.name);
        try {
          const result = await deleteInterface(conn.name, item.name);
          message.success(`已删除「${item.name}」`);
          reportRestart(result.restart);
          await load();
          onChanged?.();
        } catch (e) {
          message.error(errorText(e));
        } finally {
          setBusy(null);
        }
      },
    });
  };

  const columns: ColumnsType<DatabaseInterface> = [
    {
      title: '接口',
      dataIndex: 'name',
      render: (_, item) => (
        <div className="flex flex-col">
          <span className="text-text-primary text-sm" title={item.title}>{item.title || item.name}</span>
          <span className="text-text-muted text-xs">{item.name}</span>
        </div>
      ),
    },
    {
      title: '操作',
      dataIndex: 'op',
      width: 80,
      // 事务接口落盘的 op 固定是 query，直接渲染会显示成「查询」——按 mode 单独标注
      render: (op: DatabaseInterface['op'], item) => (
        item.mode === 'script'
          ? <Tag color="purple">事务</Tag>
          : <Tag color={OP_COLORS[op]}>{OP_LABELS[op]}</Tag>
      ),
    },
    {
      title: '表',
      dataIndex: 'tables',
      render: (tables: string[] | undefined, item) => {
        if (!tables?.length) return <span className="text-text-muted text-xs">—</span>;
        const missing = new Set(item.missing_tables || []);
        return (
          <span className="flex flex-wrap gap-1">
            {tables.map(name => (
              <Tag key={name} color={missing.has(name) ? 'red' : 'default'} className="text-xs">
                {missing.has(name) ? `${name}（已删除）` : name}
              </Tag>
            ))}
          </span>
        );
      },
    },
    {
      title: '入参/出参',
      width: 110,
      render: (_, item) => (
        <span className="text-text-muted text-xs">{item.param_count} / {item.output_count}</span>
      ),
    },
    {
      title: '更新时间',
      dataIndex: 'updated_at',
      width: 170,
      render: (value: string) => (
        <span className="text-text-muted text-xs">{value ? value.replace('T', ' ').slice(0, 19) : '—'}</span>
      ),
    },
    {
      title: '',
      width: 220,
      render: (_, item) => (
        <div className="flex gap-2">
          <Button
            size="small"
            disabled={!editableInterface(item)}
            title={!editableInterface(item) ? '接口声明缺少原始配置或步骤，无法编辑' : undefined}
            onClick={() => setEditItem(item)}
          >
            编辑
          </Button>
          <Button
            size="small"
            loading={busy === item.name}
            disabled={item.mode === 'script'}
            title={item.mode === 'script' ? '事务接口不支持重新生成：请编辑步骤后覆盖保存' : undefined}
            onClick={() => handleRegenerate(item)}
          >
            同步表结构
          </Button>
          <Button size="small" danger loading={busy === item.name} onClick={() => handleDelete(item)}>
            删除
          </Button>
        </div>
      ),
    },
  ];

  return (
    <>
      <Modal
        title={conn ? `数据库接口 - ${conn.name}` : '数据库接口'}
        open={!!conn}
        onCancel={onClose}
        width={980}
        footer={null}
        forceRender
      >
        {error ? (
          <div className="py-8 text-center space-y-3">
            <p className="text-text-secondary text-sm">{error}</p>
            <Button onClick={load} loading={loading}>重试</Button>
          </div>
        ) : (
          <Table<DatabaseInterface>
            rowKey="name"
            size="small"
            loading={loading}
            columns={columns}
            dataSource={items}
            pagination={false}
            // 事务接口展开看步骤：列表只回 {op, statement, expect_*}，序号在这里补
            expandable={{
              rowExpandable: item => item.mode === 'script' && (item.steps?.length ?? 0) > 0,
              expandedRowRender: item => (
                <div className="space-y-1">
                  {summarizeScriptSteps(item.steps).map(step => (
                    <div key={step.index} className="flex gap-2">
                      {/* 标题抬到 text-secondary、语句用 text-primary：既拉开层级，也避开 text-muted 的低对比 */}
                      <span className="text-text-secondary text-xs shrink-0">
                        第 {step.index} 步 · {step.opLabel} · {step.expectation}
                      </span>
                      <code className="text-xs text-text-primary break-all">{step.statement}</code>
                    </div>
                  ))}
                </div>
              ),
            }}
            locale={{
              emptyText: (
                <Empty
                  image={Empty.PRESENTED_IMAGE_SIMPLE}
                  description={<span className="text-text-muted text-xs">该连接下还没有接口</span>}
                />
              ),
            }}
          />
        )}
      </Modal>
      {conn && editItem && (
        <CreateInterfacesModal
          conn={conn}
          open
          editTarget={editItem}
          onClose={() => setEditItem(null)}
          onCreated={() => { void load(); onChanged?.(); }}
        />
      )}
    </>
  );
}
