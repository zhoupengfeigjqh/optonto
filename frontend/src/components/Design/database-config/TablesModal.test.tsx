/**
 * 查看表弹窗单测（章程 III：属性传递 / 事件触发 / 边界条件）。
 *
 * 对齐 `contracts/table-schema.md`：默认选第一张表、左侧计数含视图、搜索不区分大小写、
 * 右侧三段只读、失败可重试/可改选、无任何写操作入口。
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import type { TableInfo, TableSchema } from '@/api/database-connections';

vi.mock('@/api/database-connections', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/database-connections')>();
  return { ...actual, listTables: vi.fn(), getTableSchema: vi.fn() };
});

import TablesModal from './TablesModal';
import * as api from '@/api/database-connections';

const tables: TableInfo[] = [
  { name: 'purchase_order', type: 'BASE TABLE', comment: '采购订单' },
  { name: 'order_item', type: 'BASE TABLE', comment: '' },
  { name: 'V_Order_Summary', type: 'VIEW', comment: '汇总视图' },
];

const schema: TableSchema = {
  database: 'onto_material', table: 'purchase_order', type: 'BASE TABLE', comment: '采购订单',
  columns: [
    { name: 'id', data_type: 'bigint', column_type: 'bigint unsigned', nullable: false, column_default: null,
      column_key: 'PRI', auto_increment: true, comment: '主键', position: 1 },
    { name: 'order_no', data_type: 'varchar', column_type: 'varchar(64)', nullable: false, column_default: '',
      column_key: 'UNI', auto_increment: false, comment: '单号', position: 2 },
    { name: 'memo', data_type: 'text', column_type: 'text', nullable: true, column_default: null,
      column_key: '', auto_increment: false, comment: '', position: 3 },
  ],
  indexes: [
    { name: 'PRIMARY', unique: true, columns: ['id'] },
    { name: 'idx_pair', unique: false, columns: ['order_no', 'memo'] },
  ],
  ddl: 'CREATE TABLE `purchase_order` (\n  `id` bigint unsigned NOT NULL AUTO_INCREMENT\n)',
};

function setup(overrides: Partial<React.ComponentProps<typeof TablesModal>> = {}) {
  const props = { data: { name: '生产库', database: 'onto_material' }, onClose: vi.fn(), ...overrides };
  render(<TablesModal {...props} />);
  return props;
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(api.listTables).mockResolvedValue({ database: 'onto_material', tables });
  vi.mocked(api.getTableSchema).mockResolvedValue(schema);
});

describe('TablesModal — 打开与默认选中', () => {
  it('标题带连接名与库名，打开即拉表清单并默认加载第一张表', async () => {
    setup();
    expect(screen.getByText(/查看表 — 生产库 \/ onto_material/)).toBeInTheDocument();
    await waitFor(() => expect(vi.mocked(api.listTables)).toHaveBeenCalledWith('生产库'));
    await waitFor(() => expect(vi.mocked(api.getTableSchema)).toHaveBeenCalledWith('生产库', 'purchase_order'));
  });

  it('左侧计数据含视图，视图带标签，选中项 aria-current=true', async () => {
    setup();
    expect(await screen.findByText('表（3）')).toBeInTheDocument();
    expect(screen.getByText('视图')).toBeInTheDocument();
    const first = await screen.findByRole('button', { name: /purchase_order/ });
    await waitFor(() => expect(first.getAttribute('aria-current')).toBe('true'));
  });

  it('右侧三段只读：字段（含自增/主键标记）、索引（复合字段按序）、DDL', async () => {
    setup();
    expect(await screen.findByRole('heading', { name: '字段' })).toBeInTheDocument();
    expect(screen.getByText('bigint unsigned')).toBeInTheDocument();
    expect(screen.getByText('自增')).toBeInTheDocument();
    expect(screen.getAllByText('主键').length).toBeGreaterThan(0);
    expect(screen.getAllByText('唯一').length).toBeGreaterThan(0);
    expect(screen.getByText("''（空串）")).toBeInTheDocument();
    expect(screen.getByText('idx_pair')).toBeInTheDocument();
    expect(screen.getByText('order_no, memo')).toBeInTheDocument();
    // 建表语句默认收起（2026-12-05 用户调整），展开后才渲染
    expect(screen.queryByText(/CREATE TABLE `purchase_order`/)).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /建表语句/ }));
    expect(await screen.findByText(/CREATE TABLE `purchase_order`/)).toBeInTheDocument();
  });

  it('不提供任何写操作入口（只读）', async () => {
    setup();
    await screen.findByRole('heading', { name: '字段' });
    for (const name of [/保\s*存/, /执\s*行/, /新\s*建/, /修\s*改/]) {
      expect(screen.queryByRole('button', { name })).toBeNull();
    }
  });

  it('data 为 null（关闭态）时不发请求', () => {
    setup({ data: null });
    expect(vi.mocked(api.listTables)).not.toHaveBeenCalled();
  });
});

describe('TablesModal — 搜索与切换', () => {
  it('按表名不区分大小写过滤；清空恢复全部', async () => {
    setup();
    await screen.findByText('表（3）');
    const search = screen.getByLabelText('搜索表名');
    fireEvent.change(search, { target: { value: 'V_ORDER' } });
    await waitFor(() => {
      expect(screen.queryByRole('button', { name: /purchase_order/ })).toBeNull();
      expect(screen.getByRole('button', { name: /V_Order_Summary/ })).toBeInTheDocument();
    });
    fireEvent.change(search, { target: { value: '' } });
    await waitFor(() => expect(screen.getByRole('button', { name: /purchase_order/ })).toBeInTheDocument());
  });

  it('无匹配时给出提示（不清空已有右侧内容）', async () => {
    setup();
    await screen.findByRole('heading', { name: '字段' });
    fireEvent.change(screen.getByLabelText('搜索表名'), { target: { value: 'zzz' } });
    expect(await screen.findByText('没有匹配的表')).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: '字段' })).toBeInTheDocument();
  });

  it('点击其它表切换右侧内容，仅替换右栏', async () => {
    vi.mocked(api.getTableSchema).mockImplementation(async (_name, table) => ({ ...schema, table }));
    setup();
    await screen.findByRole('heading', { name: '字段' });
    fireEvent.click(screen.getByRole('button', { name: /order_item/ }));
    await waitFor(() => expect(vi.mocked(api.getTableSchema)).toHaveBeenCalledWith('生产库', 'order_item'));
    await waitFor(() => expect(screen.getByRole('heading', { name: 'order_item' })).toBeInTheDocument());
  });
});

describe('TablesModal — 建表语句折叠区', () => {
  it('默认收起；展开后出现 DDL 与复制按钮，再点收起', async () => {
    setup();
    await screen.findByRole('heading', { name: '字段' });
    const toggle = () => screen.getByRole('button', { name: /建表语句/ });
    expect(toggle().getAttribute('aria-expanded')).toBe('false');
    expect(screen.queryByText(/CREATE TABLE/)).toBeNull();

    fireEvent.click(toggle());
    expect(await screen.findByText(/CREATE TABLE/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '复 制' })).toBeInTheDocument();
    expect(toggle().getAttribute('aria-expanded')).toBe('true');

    fireEvent.click(toggle());
    await waitFor(() => expect(screen.queryByText(/CREATE TABLE/)).toBeNull());
  });

  it('复制成功有提示；剪贴板不可用时给可操作兜底（不静默失败）', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.assign(navigator, { clipboard: { writeText } });
    setup();
    await screen.findByRole('heading', { name: '字段' });
    fireEvent.click(screen.getByRole('button', { name: /建表语句/ }));
    fireEvent.click(await screen.findByRole('button', { name: '复 制' }));
    expect(await screen.findByText('建表语句已复制')).toBeInTheDocument();
    expect(writeText).toHaveBeenCalledWith(schema.ddl);

    writeText.mockRejectedValueOnce(new Error('denied'));
    fireEvent.click(screen.getByRole('button', { name: '复 制' }));
    expect(await screen.findByText('复制失败，请手动选中复制')).toBeInTheDocument();
  });

  it('换表后回到收起态（不把上一张表的展开态带过去）', async () => {
    vi.mocked(api.getTableSchema).mockImplementation(async (_name, table) => ({ ...schema, table }));
    setup();
    await screen.findByRole('heading', { name: '字段' });
    fireEvent.click(screen.getByRole('button', { name: /建表语句/ }));
    expect(await screen.findByText(/CREATE TABLE/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /order_item/ }));
    await waitFor(() => expect(screen.getByRole('heading', { name: 'order_item' })).toBeInTheDocument());
    expect(screen.queryByText(/CREATE TABLE/)).toBeNull();
  });
});

describe('TablesModal — 空态与失败', () => {
  it('空库：左侧「该数据库下没有表」，右侧空态说明', async () => {
    vi.mocked(api.listTables).mockResolvedValue({ database: 'onto_material', tables: [] });
    setup();
    expect(await screen.findByText('该数据库下没有表')).toBeInTheDocument();
    expect(screen.getByText('请选择左侧的表查看结构')).toBeInTheDocument();
    expect(vi.mocked(api.getTableSchema)).not.toHaveBeenCalled();
  });

  it('表清单失败 → 错误可读 + 重试可恢复', async () => {
    vi.mocked(api.listTables).mockRejectedValueOnce(new Error('数据库 不可达（10.0.0.12:3306），请确认服务已启动'));
    setup();
    expect(await screen.findByText(/不可达（10.0.0.12:3306）/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: '重 试' }));
    await waitFor(() => expect(screen.getByText('表（3）')).toBeInTheDocument());
  });

  it('单表结构失败 → 右栏报错且可改选其它表恢复', async () => {
    vi.mocked(api.getTableSchema)
      .mockRejectedValueOnce(new Error('数据表不存在：purchase_order'))
      .mockResolvedValueOnce({ ...schema, table: 'order_item' });
    setup();
    expect(await screen.findByText('数据表不存在：purchase_order')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /order_item/ }));
    await waitFor(() => expect(screen.getByRole('heading', { name: '字段' })).toBeInTheDocument());
    expect(screen.queryByText('数据表不存在：purchase_order')).toBeNull();
  });
});
