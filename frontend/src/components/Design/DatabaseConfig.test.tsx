/**
 * 数据库配置容器单测（章程 III：属性传递 / 事件触发 / 边界条件）。
 *
 * 容器只负责：拉清单 → 开弹窗 → 编排 CRUD → 刷新。两个弹窗的内部交互已在各自单测覆盖，
 * 这里用窄桩替掉，聚焦「传对了什么参数、点了以后调了哪个接口、失败是否有重试」。
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import type { ConnectionPayload, DatabaseConnection } from '@/api/database-connections';

vi.mock('@/api/database-connections', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/database-connections')>();
  return {
    ...actual,
    listDatabaseConnections: vi.fn(),
    createDatabaseConnection: vi.fn(),
    updateDatabaseConnection: vi.fn(),
    deleteDatabaseConnection: vi.fn(),
    // 013：接口计数一次汇总 + 接口列表（点「接口」才打）
    getInterfaceSummary: vi.fn(),
    listInterfaces: vi.fn(),
  };
});

// 表单弹窗桩：暴露 mode / initial，并提供「提交」「取消」两个触发器
vi.mock('./database-config/ConnectionFormModal', () => ({
  default: ({ open, mode, initial, onCancel, onSubmit }: {
    open: boolean; mode: string; initial: { name: string } | null;
    onCancel: () => void; onSubmit: (p: ConnectionPayload) => Promise<void>;
  }) => (open ? (
    <div data-testid="form-modal" data-mode={mode} data-initial={initial?.name ?? ''}>
      <button onClick={() => {
        // 真实弹窗会 catch 并提示；桩不关心提示，这里吞掉拒绝以免测试出现未处理拒绝
        onSubmit({
          db_type: 'mysql', name: '新连接', host: '10.0.0.9', port: 3306,
          username: 'root', password: 'p', database: 'mes',
        }).catch(() => {});
      }}>stub-submit</button>
      <button onClick={onCancel}>stub-cancel</button>
    </div>
  ) : null),
}));

// 查看表弹窗桩：回显收到的连接名与库名
vi.mock('./database-config/TablesModal', () => ({
  default: ({ data, onClose }: { data: { name: string; database: string } | null; onClose: () => void }) => (
    data ? (
      <div data-testid="tables-modal">
        <span>{`tables:${data.name}/${data.database}`}</span>
        <button onClick={onClose}>stub-close</button>
      </div>
    ) : null
  ),
}));

// 新建接口弹窗桩：只回显「是否打开 + 哪条连接」，内部交互另有单测
vi.mock('./database-config/CreateInterfacesModal', () => ({
  default: ({ conn, open }: { conn: { name: string } | null; open: boolean }) => (
    open && conn ? <div data-testid="create-modal">{`create:${conn.name}`}</div> : null
  ),
}));

import DatabaseConfig from './DatabaseConfig';
import * as api from '@/api/database-connections';

const conn: DatabaseConnection = {
  name: '生产库', db_type: 'mysql', host: '10.0.0.12', port: 3306, username: 'readonly',
  database: 'onto_material', created_at: '2026-12-05T02:10:00+00:00', updated_at: '2026-12-05T02:10:00+00:00',
};

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(api.listDatabaseConnections).mockResolvedValue([conn]);
  vi.mocked(api.createDatabaseConnection).mockResolvedValue(conn);
  vi.mocked(api.updateDatabaseConnection).mockResolvedValue(conn);
  vi.mocked(api.deleteDatabaseConnection).mockResolvedValue({
    name: conn.name, message: '已删除',
  } as Awaited<ReturnType<typeof api.deleteDatabaseConnection>>);
  vi.mocked(api.getInterfaceSummary).mockResolvedValue({
    connections: [{
      connection: conn.name, total: 2,
      by_op: { query: 1, create: 1, update: 0, delete: 0 },
    }],
  });
  vi.mocked(api.listInterfaces).mockResolvedValue({
    connection: conn.name, database: conn.database, interfaces: [],
  });
});

describe('DatabaseConfig — 列表与说明文案', () => {
  it('挂载即拉清单，说明文案含连接条数与配置位置 .data/database', async () => {
    render(<DatabaseConfig />);
    await waitFor(() => expect(api.listDatabaseConnections).toHaveBeenCalledTimes(1));
    expect(await screen.findByText(/共 1 个数据库连接/)).toBeInTheDocument();
    expect(screen.getByText('.data/database')).toBeInTheDocument();
    // 未加载完不给空态（避免闪烁成"没有连接"）
    expect(screen.queryByText(/还没有数据库连接/)).toBeNull();
  });

  it('有连接时渲染卡片、四个主入口与右上角删除；新建卡片恒为第一项', async () => {
    render(<DatabaseConfig />);
    const connName = await screen.findByText('生产库');
    const newCard = screen.getByRole('button', { name: /新建数据库连接/ });
    // 新建卡片在连接卡片之前（DOM 顺序决定视觉顺序）
    expect(newCard.compareDocumentPosition(connName) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    for (const name of ['修 改', '查看表', '查看接口', '新建接口', '删 除']) {
      expect(screen.getByRole('button', { name })).toBeInTheDocument();
    }
  });

  it('接口计数来自一次汇总请求：卡片展示总数与操作构成', async () => {
    render(<DatabaseConfig />);
    await screen.findByText('生产库');
    expect(api.getInterfaceSummary).toHaveBeenCalledTimes(1);
    expect(await screen.findByText('2 个（查1 增1）')).toBeInTheDocument();
  });

  it('汇总失败只降级为「—」并给重试，不阻断连接列表', async () => {
    vi.mocked(api.getInterfaceSummary).mockRejectedValueOnce(new Error('汇总接口挂了'));
    render(<DatabaseConfig />);
    expect(await screen.findByText('—')).toBeInTheDocument();
    expect(screen.getByText('生产库')).toBeInTheDocument();
    expect(document.body.textContent).toContain('汇总接口挂了');
  });

  it('点「查看接口」打开接口弹窗（该连接），关闭后不再显示', async () => {
    render(<DatabaseConfig />);
    await screen.findByText('生产库');
    fireEvent.click(screen.getByRole('button', { name: '查看接口' }));
    expect(await screen.findByText('数据库接口 - 生产库')).toBeInTheDocument();
    await waitFor(() => expect(api.listInterfaces).toHaveBeenCalledWith('生产库'));
    expect(await screen.findByText('该连接下还没有接口')).toBeInTheDocument();
  });

  it('卡片「新建接口」直接打开新建弹窗（不必先进接口列表）', async () => {
    render(<DatabaseConfig />);
    await screen.findByText('生产库');
    fireEvent.click(screen.getByRole('button', { name: '新建接口' }));
    expect(await screen.findByTestId('create-modal')).toHaveTextContent('create:生产库');
    expect(api.listInterfaces).not.toHaveBeenCalled();
  });

  it('空清单给空态引导文案', async () => {
    vi.mocked(api.listDatabaseConnections).mockResolvedValue([]);
    render(<DatabaseConfig />);
    expect(await screen.findByText(/共 0 个数据库连接/)).toBeInTheDocument();
    expect(screen.getByText(/还没有数据库连接/)).toBeInTheDocument();
  });
});

describe('DatabaseConfig — CRUD 编排', () => {
  it('新建：打开 create 弹窗 → 提交调创建接口 → 成功提示并刷新列表', async () => {
    render(<DatabaseConfig />);
    await screen.findByText('生产库');

    fireEvent.click(screen.getByRole('button', { name: /新建数据库连接/ }));
    const modal = screen.getByTestId('form-modal');
    expect(modal.getAttribute('data-mode')).toBe('create');
    expect(modal.getAttribute('data-initial')).toBe('');

    fireEvent.click(screen.getByRole('button', { name: 'stub-submit' }));
    await waitFor(() => expect(api.createDatabaseConnection).toHaveBeenCalledTimes(1));
    expect(vi.mocked(api.createDatabaseConnection).mock.calls[0][0]).toMatchObject({ name: '新连接', database: 'mes' });
    expect(await screen.findByText(/数据库连接已创建/)).toBeInTheDocument();
    await waitFor(() => expect(api.listDatabaseConnections).toHaveBeenCalledTimes(2));
    // 成功后关闭弹窗
    expect(screen.queryByTestId('form-modal')).toBeNull();
  });

  it('修改：打开 edit 弹窗并回填已保存连接名 → 提交调更新接口（以原名定位）', async () => {
    render(<DatabaseConfig />);
    await screen.findByText('生产库');

    fireEvent.click(screen.getByRole('button', { name: '修 改' }));
    const modal = screen.getByTestId('form-modal');
    expect(modal.getAttribute('data-mode')).toBe('edit');
    expect(modal.getAttribute('data-initial')).toBe('生产库');

    fireEvent.click(screen.getByRole('button', { name: 'stub-submit' }));
    await waitFor(() => expect(api.updateDatabaseConnection).toHaveBeenCalledTimes(1));
    expect(vi.mocked(api.updateDatabaseConnection).mock.calls[0]).toEqual(['生产库', expect.objectContaining({ name: '新连接' })]);
    await waitFor(() => expect(api.listDatabaseConnections).toHaveBeenCalledTimes(2));
  });

  it('取消弹窗不调任何写接口', async () => {
    render(<DatabaseConfig />);
    await screen.findByText('生产库');
    fireEvent.click(screen.getByRole('button', { name: /新建数据库连接/ }));
    fireEvent.click(screen.getByRole('button', { name: 'stub-cancel' }));
    await waitFor(() => expect(screen.queryByTestId('form-modal')).toBeNull());
    expect(api.createDatabaseConnection).not.toHaveBeenCalled();
    expect(api.updateDatabaseConnection).not.toHaveBeenCalled();
  });

  it('删除：二次确认含连接名；确认后调接口并刷新，取消则不动', async () => {
    render(<DatabaseConfig />);
    await screen.findByText('生产库');

    // 先取消
    fireEvent.click(screen.getByRole('button', { name: '删 除' }));
    expect(await screen.findByText(/删除数据库连接「/)).toBeInTheDocument();
    expect(document.body.textContent).toContain('生产库');
    fireEvent.click(screen.getByRole('button', { name: '取 消' }));
    await waitFor(() => expect(api.deleteDatabaseConnection).not.toHaveBeenCalled());

    // 再确认
    fireEvent.click(screen.getByRole('button', { name: '删 除' }));
    fireEvent.click(await screen.findByRole('button', { name: '确认删除' }));
    await waitFor(() => expect(api.deleteDatabaseConnection).toHaveBeenCalledWith('生产库'));
    expect(await screen.findByText(/数据库连接已删除/)).toBeInTheDocument();
    await waitFor(() => expect(api.listDatabaseConnections).toHaveBeenCalledTimes(2));
  });

  it('查看表：把连接名与库名传给表结构弹窗，关闭后清空', async () => {
    render(<DatabaseConfig />);
    await screen.findByText('生产库');
    fireEvent.click(screen.getByRole('button', { name: '查看表' }));
    expect(await screen.findByText('tables:生产库/onto_material')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'stub-close' }));
    await waitFor(() => expect(screen.queryByTestId('tables-modal')).toBeNull());
  });
});

describe('DatabaseConfig — 失败态', () => {
  it('列表读取失败显示错误与重试入口（不是空白页），重试成功后恢复卡片区', async () => {
    vi.mocked(api.listDatabaseConnections).mockRejectedValueOnce(new Error('服务器内部错误'));
    render(<DatabaseConfig />);
    expect(await screen.findByText('服务器内部错误')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: '重 试' }));
    await waitFor(() => expect(screen.getByText('生产库')).toBeInTheDocument());
    expect(screen.queryByText('服务器内部错误')).toBeNull();
  });

  it('创建失败时弹窗保留（错误交给弹窗提示），列表不再刷新', async () => {
    vi.mocked(api.createDatabaseConnection).mockRejectedValue(new Error('数据库认证失败：用户名或密码错误'));
    render(<DatabaseConfig />);
    await screen.findByText('生产库');
    fireEvent.click(screen.getByRole('button', { name: /新建数据库连接/ }));
    fireEvent.click(screen.getByRole('button', { name: 'stub-submit' }));

    await waitFor(() => expect(api.createDatabaseConnection).toHaveBeenCalledTimes(1));
    expect(screen.getByTestId('form-modal')).toBeInTheDocument();
    expect(api.listDatabaseConnections).toHaveBeenCalledTimes(1);
  });
});
