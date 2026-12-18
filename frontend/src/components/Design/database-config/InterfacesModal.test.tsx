/**
 * 接口列表弹窗单测（013，章程 III）。
 *
 * 覆盖：加载/成功/空/失败四态、涉及表与 `missing_tables` 标注（含自定义 SQL 多表）、
 * 删除二次确认与重启失败提示、同步表结构后刷新。
 * 弹窗为只读视图，不带「关闭 / 新建接口」页脚（新建入口在连接卡片上）。
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import type { DatabaseConnection, DatabaseInterface, TableSchema } from '@/api/database-connections';

vi.mock('@/api/database-connections', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/database-connections')>();
  return {
    ...actual,
    listInterfaces: vi.fn(),
    listTables: vi.fn(),
    getTableSchema: vi.fn(),
    createInterfaces: vi.fn(),
    previewInterfaces: vi.fn(),
    deleteInterface: vi.fn(),
    regenerateInterface: vi.fn(),
  };
});

import InterfacesModal from './InterfacesModal';
import * as api from '@/api/database-connections';

const conn: DatabaseConnection = {
  name: 'onto_material', db_type: 'mysql', host: 'h', port: 3306, username: 'u',
  database: 'onto_material', allow_custom_sql: true,
  created_at: '2026-12-06T00:00:00+00:00', updated_at: '2026-12-06T00:00:00+00:00',
};

const item: DatabaseInterface = {
  name: 'query_purchase_record',
  title: '查询采购记录',
  description: '查询 purchase_record',
  op: 'query',
  mode: 'table',
  tables: ['purchase_record'],
  connection: 'onto_material',
  param_count: 2,
  output_count: 5,
  created_at: '2026-12-06T00:00:00+00:00',
  updated_at: '2026-12-06T03:00:00+00:00',
  missing_tables: ['purchase_record'],
  inputSchema: { type: 'object', properties: {} },
  outputSchema: { type: 'object', properties: {} },
};

const restartOk = { service: 'business', running: true, message: 'ok' };

const schema: TableSchema = {
  database: 'onto_material', table: 'purchase_record', type: 'BASE TABLE', comment: '',
  columns: [
    { name: 'id', data_type: 'bigint', column_type: 'bigint', nullable: false,
      column_default: null, column_key: 'PRI', auto_increment: true, comment: '', position: 1 },
    { name: 'purchaseOrderId', data_type: 'varchar', column_type: 'varchar(32)', nullable: false,
      column_default: null, column_key: '', auto_increment: false, comment: '', position: 2 },
  ],
  indexes: [], ddl: '',
};

function setup(overrides: Partial<React.ComponentProps<typeof InterfacesModal>> = {}) {
  const props = { conn, onClose: vi.fn(), onChanged: vi.fn(), ...overrides };
  render(<InterfacesModal {...props} />);
  return props;
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(api.listInterfaces).mockResolvedValue({
    connection: conn.name, database: conn.database, interfaces: [item],
  });
  vi.mocked(api.listTables).mockResolvedValue({
    database: conn.database,
    tables: [{ name: 'purchase_record', type: 'BASE TABLE', comment: '' }],
  });
  vi.mocked(api.getTableSchema).mockResolvedValue(schema);
  vi.mocked(api.deleteInterface).mockResolvedValue({
    removed: item.name, total: 0, restart: restartOk,
  });
  vi.mocked(api.regenerateInterface).mockResolvedValue({
    interface: { name: item.name, updated_at: '2026-12-07T00:00:00+00:00' }, restart: restartOk,
  });
});

describe('InterfacesModal — 列表与状态', () => {
  it('打开即拉列表：展示标题/名称/操作/入参出参与缺失表标注', async () => {
    setup();
    expect(await screen.findByText('查询采购记录')).toBeInTheDocument();
    expect(screen.getByText('query_purchase_record')).toBeInTheDocument();
    expect(screen.getByText('查询')).toBeInTheDocument();
    expect(screen.getByText('purchase_record（已删除）')).toBeInTheDocument();
    expect(screen.getByText('2 / 5')).toBeInTheDocument();
    expect(api.listInterfaces).toHaveBeenCalledWith('onto_material');
  });

  it('自定义 SQL 多表：全部列出，只标缺失的那张', async () => {
    vi.mocked(api.listInterfaces).mockResolvedValue({
      connection: conn.name, database: conn.database,
      interfaces: [{
        ...item,
        name: 'query_custom', title: '自定义 SQL 查询', op: 'query',
        tables: ['purchase_record', 'inventory'], missing_tables: ['inventory'],
      }],
    });
    setup();
    await screen.findByText('自定义 SQL 查询');
    expect(screen.getByText('purchase_record')).toBeInTheDocument();
    expect(screen.getByText('inventory（已删除）')).toBeInTheDocument();
  });

  it('missing_tables 缺省时不标「已删除」（未知 ≠ 已删除）', async () => {
    vi.mocked(api.listInterfaces).mockResolvedValue({
      connection: conn.name, database: conn.database,
      interfaces: [{ ...item, missing_tables: undefined }],
    });
    setup();
    await screen.findByText('查询采购记录');
    expect(screen.getByText('purchase_record')).toBeInTheDocument();
    expect(screen.queryByText(/已删除/)).toBeNull();
  });

  it('空清单给空态文案而非报错', async () => {
    vi.mocked(api.listInterfaces).mockResolvedValue({
      connection: conn.name, database: conn.database, interfaces: [],
    });
    setup();
    expect(await screen.findByText('该连接下还没有接口')).toBeInTheDocument();
  });

  it('读取失败显示原因与重试；重试成功后恢复列表', async () => {
    vi.mocked(api.listInterfaces).mockRejectedValueOnce(new Error('接口清单无法解析'));
    setup();
    expect(await screen.findByText('接口清单无法解析')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '重 试' }));
    expect(await screen.findByText('查询采购记录')).toBeInTheDocument();
  });

  it('未选连接（conn=null）时不请求接口', () => {
    setup({ conn: null });
    expect(api.listInterfaces).not.toHaveBeenCalled();
  });
});

describe('InterfacesModal — 删除与同步表结构', () => {
  it('删除需二次确认：取消不调接口，确认后删除并刷新、通知容器', async () => {
    const props = setup();
    await screen.findByText('查询采购记录');

    fireEvent.click(screen.getAllByRole('button', { name: '删 除' })[0]);
    expect((await screen.findAllByText(/删除接口「query_purchase_record」/)).length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole('button', { name: '取 消' }));
    expect(api.deleteInterface).not.toHaveBeenCalled();

    fireEvent.click(screen.getAllByRole('button', { name: '删 除' })[0]);
    await screen.findAllByText(/删除接口「query_purchase_record」/);
    const confirmButtons = document.querySelectorAll('.ant-modal-confirm-btns button');
    fireEvent.click(confirmButtons[confirmButtons.length - 1] as HTMLElement);
    await waitFor(() => expect(api.deleteInterface).toHaveBeenCalledWith('onto_material', 'query_purchase_record'));
    await waitFor(() => expect(props.onChanged).toHaveBeenCalled());
    expect(api.listInterfaces).toHaveBeenCalledTimes(2);
  });

  it('删除后重启失败要提示「文件已写但服务没起来」', async () => {
    vi.mocked(api.deleteInterface).mockResolvedValue({
      removed: item.name, total: 0,
      restart: { service: 'business', running: false, message: '接口已写入，但 business-mcp 重启失败：超时' },
    });
    setup();
    await screen.findByText('查询采购记录');
    fireEvent.click(screen.getAllByRole('button', { name: '删 除' })[0]);
    await screen.findAllByText(/删除接口「query_purchase_record」/);
    const confirmButtons = document.querySelectorAll('.ant-modal-confirm-btns button');
    fireEvent.click(confirmButtons[confirmButtons.length - 1] as HTMLElement);
    expect(await screen.findByText(/重启失败/)).toBeInTheDocument();
  });

  async function confirmRegenerate() {
    fireEvent.click(screen.getByRole('button', { name: '同步表结构' }));
    await screen.findAllByText(/按最新表结构同步/);
    const buttons = document.querySelectorAll('.ant-modal-confirm-btns button');
    fireEvent.click(buttons[buttons.length - 1] as HTMLElement);
  }

  it('同步表结构需确认（会重算 schema），确认后调接口并刷新', async () => {
    const props = setup();
    await screen.findByText('查询采购记录');
    await confirmRegenerate();
    await waitFor(() => expect(api.regenerateInterface).toHaveBeenCalledWith('onto_material', 'query_purchase_record'));
    await waitFor(() => expect(props.onChanged).toHaveBeenCalled());
  });

  it('同步表结构失败时提示原因（如列已被删除）', async () => {
    setup();
    await screen.findByText('查询采购记录');
    vi.mocked(api.regenerateInterface).mockRejectedValueOnce(new Error('列不存在：arrivalQuantity'));
    await confirmRegenerate();
    expect(await screen.findByText(/列不存在/)).toBeInTheDocument();
  });

  it('页脚不出现「关闭 / 新建接口」按钮（只读视图，右上角 X 关闭）', async () => {
    setup();
    await screen.findByText('查询采购记录');
    expect(screen.queryByRole('button', { name: '新建接口' })).toBeNull();
    expect(screen.queryByRole('button', { name: '关 闭' })).toBeNull();
  });

  it('编辑按钮打开编辑弹窗并回显原配置；缺原始配置时按钮禁用', async () => {
    const editable: DatabaseInterface = {
      ...item,
      sql: {
        table: 'purchase_record', op: 'query',
        select: ['purchaseOrderId'], where: ['purchaseOrderId'],
      },
    };
    vi.mocked(api.listInterfaces).mockResolvedValue({
      connection: conn.name, database: conn.database, interfaces: [editable],
    });
    setup();
    await screen.findByText('查询采购记录');
    fireEvent.click(screen.getByRole('button', { name: /编\s*辑/ }));
    expect((await screen.findAllByText('编辑数据库接口 - query_purchase_record')).length).toBeGreaterThan(0);
    await waitFor(() => expect(api.getTableSchema).toHaveBeenCalledWith('onto_material', 'purchase_record'));
  });

  it('旧响应缺 sql 时编辑按钮禁用并给出原因（不打开空弹窗）', async () => {
    setup();
    await screen.findByText('查询采购记录');
    const editButton = screen.getByRole('button', { name: /编\s*辑/ });
    expect(editButton).toBeDisabled();
    expect(editButton.getAttribute('title')).toContain('无法编辑');
  });
});

describe('InterfacesModal — 事务接口（016）', () => {
  const scriptItem: DatabaseInterface = {
    ...item,
    name: 'tx_confirm',
    title: '确认到货',
    mode: 'script',
    op: 'query',
    missing_tables: [],
    param_count: 1,
    output_count: 1,
    steps: [
      { op: 'update', statement: 'UPDATE purchase_record SET arrivalQuantity = 1', expect_affected: 1 },
      { op: 'query', statement: 'SELECT id FROM purchase_record', expect_rows: 0 },
    ],
  };

  function setupScript() {
    vi.mocked(api.listInterfaces).mockResolvedValue({
      connection: conn.name, database: conn.database, interfaces: [scriptItem],
    });
    return setup();
  }

  it('操作列按 mode 标注「事务」（不把固定的 op=query 渲染成「查询」）', async () => {
    setupScript();
    expect(await screen.findByText('事务')).toBeInTheDocument();
    expect(screen.queryByText('查询')).toBeNull();
  });

  it('同步表结构对事务禁用（后端 400 的前置提示）', async () => {
    setupScript();
    await screen.findByText('确认到货');
    const button = screen.getByRole('button', { name: '同步表结构' });
    expect(button).toBeDisabled();
    expect(button.getAttribute('title')).toContain('不支持重新生成');
  });

  it('展开行展示步骤：序号 / 操作 / 期望行数 / 语句', async () => {
    setupScript();
    await screen.findByText('确认到货');
    const expander = document.querySelector('.ant-table-row-expand-icon-collapsed');
    expect(expander).not.toBeNull();
    fireEvent.click(expander as HTMLElement);

    expect(await screen.findByText('第 1 步 · 修改 · 影响 1 行')).toBeInTheDocument();
    expect(screen.getByText('第 2 步 · 守卫查询 · 返回 0 行（必须不存在）')).toBeInTheDocument();
    expect(screen.getByText('UPDATE purchase_record SET arrivalQuantity = 1')).toBeInTheDocument();
  });

  it('表/自定义条目不出现展开入口（不回归）', async () => {
    setup();
    await screen.findByText('查询采购记录');
    // antd 会给不可展开行渲染占位图标（spaced），真正可点的是 collapsed/expanded
    expect(document.querySelector('.ant-table-row-expand-icon-collapsed')).toBeNull();
    expect(document.querySelector('.ant-table-row-expand-icon-expanded')).toBeNull();
  });
});
