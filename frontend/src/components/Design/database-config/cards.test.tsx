/** 数据库配置卡片单测（章程 III：属性传递 / 事件触发 / 边界条件）。 */
import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import type { DatabaseConnection } from '@/api/database-connections';
import { ConnectionCard, InfoRow, NewConnectionCard } from './cards';

const conn: DatabaseConnection = {
  name: '生产库', db_type: 'mysql', host: '10.0.0.12', port: 3306, username: 'readonly',
  database: 'onto_material', created_at: '2026-12-05T02:10:00+00:00', updated_at: '2026-12-05T02:10:00+00:00',
};

describe('ConnectionCard', () => {
  it('展示名称/地址/端口/数据库与三个入口，并按点击回调对应动作', () => {
    const onEdit = vi.fn();
    const onDelete = vi.fn();
    const onShowTables = vi.fn();
    render(<ConnectionCard conn={conn} onEdit={onEdit} onDelete={onDelete} onShowTables={onShowTables} />);

    expect(screen.getByText('生产库')).toBeTruthy();
    // 2026-12-05 用户调整：卡片上"地址"改称"主机"（host 才是准确叫法）
    expect(screen.getByText('主机：')).toBeTruthy();
    expect(screen.getByText('10.0.0.12')).toBeTruthy();
    expect(screen.getByText('3306')).toBeTruthy();
    expect(screen.getByText('onto_material')).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: '修 改' }));
    expect(onEdit).toHaveBeenCalledWith(conn);
    fireEvent.click(screen.getByRole('button', { name: '查看表' }));
    expect(onShowTables).toHaveBeenCalledWith(conn);
    fireEvent.click(screen.getByRole('button', { name: '删 除' }));
    expect(onDelete).toHaveBeenCalledWith(conn);
  });

  it('长名称与长地址单行截断 + title 悬停显示全量', () => {
    const longName = '生产库'.repeat(30);
    const longHost = 'very-long-host-name.' .concat('x'.repeat(80));
    render(<ConnectionCard conn={{ ...conn, name: longName, host: longHost }} onEdit={vi.fn()} onDelete={vi.fn()} onShowTables={vi.fn()} />);

    const name = screen.getByText(longName);
    expect(name.getAttribute('title')).toBe(longName);
    expect(name.className).toContain('truncate');
    expect(screen.getByText(longHost).getAttribute('title')).toBe(longHost);
  });

  it('未知 db_type 原样展示且不报错（FR-006：展示只依赖字段本身）', () => {
    render(<ConnectionCard conn={{ ...conn, db_type: 'postgresql' }} onEdit={vi.fn()} onDelete={vi.fn()} onShowTables={vi.fn()} />);
    expect(screen.getByText('postgresql')).toBeTruthy();
  });

  it('卡片上不出现密码（FR-023）', () => {
    const { container } = render(
      <ConnectionCard conn={conn} onEdit={vi.fn()} onDelete={vi.fn()} onShowTables={vi.fn()} />,
    );
    expect(container.textContent).not.toContain('password');
    expect(container.textContent).not.toContain('p@ss');
  });
});

describe('NewConnectionCard', () => {
  it('点击回调（卡片中央为加号 + 说明文字）', () => {
    const onClick = vi.fn();
    render(<NewConnectionCard onClick={onClick} />);
    const btn = screen.getByRole('button', { name: /新建数据库连接/ });
    expect(btn.className).toContain('border-dashed');
    fireEvent.click(btn);
    expect(onClick).toHaveBeenCalledTimes(1);
  });
});

describe('InfoRow', () => {
  it('字符串值带 title（截断后可悬停看全量），节点值不加 title', () => {
    render(<InfoRow label="地址">10.0.0.12</InfoRow>);
    expect(screen.getByText('地址：')).toBeTruthy();
    expect(screen.getByText('10.0.0.12').getAttribute('title')).toBe('10.0.0.12');

    const { container: withNode } = render(<InfoRow label="端点"><code>http://h:3306</code></InfoRow>);
    expect(withNode.querySelector('code')?.getAttribute('title')).toBeNull();
  });
});
