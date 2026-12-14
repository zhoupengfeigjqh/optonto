/** 数据库配置卡片单测（章程 III：属性传递 / 事件触发 / 边界条件）。 */
import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import type { DatabaseConnection, InterfaceSummaryItem } from '@/api/database-connections';
import { ConnectionCard, InfoRow, NewConnectionCard, interfaceCountText, titleText, typeSuffix } from './cards';

const conn: DatabaseConnection = {
  name: '生产库', db_type: 'mysql', host: '10.0.0.12', port: 3306, username: 'readonly',
  database: 'onto_material', created_at: '2026-12-05T02:10:00+00:00', updated_at: '2026-12-05T02:10:00+00:00',
};

const summary: InterfaceSummaryItem = {
  connection: '生产库', total: 3, by_op: { query: 2, create: 0, update: 1, delete: 0 },
  by_mode: { table: 3, custom: 0, script: 0 },
};

function renderCard(overrides: Partial<React.ComponentProps<typeof ConnectionCard>> = {}) {
  const props = {
    conn,
    summary,
    onEdit: vi.fn(),
    onDelete: vi.fn(),
    onShowTables: vi.fn(),
    onShowInterfaces: vi.fn(),
    onCreateInterface: vi.fn(),
    ...overrides,
  };
  render(<ConnectionCard {...props} />);
  return props;
}

describe('interfaceCountText', () => {
  it('未加载（null/undefined）显示「—」而不是 0，避免误读成"确认没有接口"', () => {
    expect(interfaceCountText(null)).toBe('—');
    expect(interfaceCountText(undefined)).toBe('—');
  });

  it('0 个明确显示 0 个；非 0 展示总数与操作构成（只列非零项）', () => {
    expect(interfaceCountText({ connection: 'a', total: 0, by_op: { query: 0, create: 0, update: 0, delete: 0 } }))
      .toBe('0 个');
    expect(interfaceCountText(summary)).toBe('3 个（查2 改1）');
  });

  it('by_op 缺键不抛错（后端新增操作类型时保持向后兼容）', () => {
    expect(interfaceCountText({ connection: 'a', total: 1, by_op: {} as never })).toBe('1 个');
  });

  it('有事务接口时单独追加「事务 s」（016：事务不计入 by_op）', () => {
    expect(interfaceCountText({
      connection: 'a', total: 4,
      by_op: { query: 1, create: 0, update: 1, delete: 0 },
      by_mode: { table: 3, custom: 0, script: 1 },
    })).toBe('4 个（查1 改1；事务1）');
  });

  it('只有事务接口时也能给出文案（by_op 全 0）', () => {
    expect(interfaceCountText({
      connection: 'a', total: 2,
      by_op: { query: 0, create: 0, update: 0, delete: 0 },
      by_mode: { table: 0, custom: 0, script: 2 },
    })).toBe('2 个（事务2）');
  });

  it('旧 summary（无 by_mode）降级为原文案，不显示事务段', () => {
    const legacy = { connection: 'a', total: 2, by_op: { query: 1, create: 0, update: 1, delete: 0 } };
    expect(interfaceCountText(legacy)).toBe('2 个（查1 改1）');
  });

  it('total 与 by_mode 不一致时不抛错（以 total 为准展示）', () => {
    expect(interfaceCountText({
      connection: 'a', total: 5,
      by_op: { query: 1, create: 0, update: 0, delete: 0 },
      by_mode: { table: 1, custom: 0, script: 1 },
    })).toBe('5 个（查1；事务1）');
  });
});

describe('typeSuffix / titleText', () => {
  it('类型入标题括号，空串/空白不写括号', () => {
    expect(typeSuffix('mysql')).toBe('（mysql）');
    expect(typeSuffix('')).toBe('');
    expect(typeSuffix('   ')).toBe('');
    expect(typeSuffix(undefined)).toBe('');
    expect(titleText('生产库', 'mysql')).toBe('生产库（mysql）');
    expect(titleText('生产库', '')).toBe('生产库');
  });
});

describe('ConnectionCard', () => {
  it('标题按「连接名称（数据库类型）」展示，信息行与四个入口齐全，点击回调对应动作', () => {
    const props = renderCard();

    expect(screen.getByText('生产库')).toBeTruthy();
    expect(screen.getByText('（mysql）')).toBeTruthy();
    expect(screen.getByText('主机：')).toBeTruthy();
    expect(screen.getByText('10.0.0.12')).toBeTruthy();
    expect(screen.getByText('3306')).toBeTruthy();
    expect(screen.getByText('onto_material')).toBeTruthy();
    expect(screen.getByText('3 个（查2 改1）')).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: '修 改' }));
    expect(props.onEdit).toHaveBeenCalledWith(conn);
    fireEvent.click(screen.getByRole('button', { name: '查看表' }));
    expect(props.onShowTables).toHaveBeenCalledWith(conn);
    fireEvent.click(screen.getByRole('button', { name: '查看接口' }));
    expect(props.onShowInterfaces).toHaveBeenCalledWith(conn);
    fireEvent.click(screen.getByRole('button', { name: '新建接口' }));
    expect(props.onCreateInterface).toHaveBeenCalledWith(conn);
    fireEvent.click(screen.getByRole('button', { name: '删 除' }));
    expect(props.onDelete).toHaveBeenCalledWith(conn);
  });

  it('未提供计数时显示「—」', () => {
    renderCard({ summary: null });
    expect(screen.getByText('—')).toBeTruthy();
  });

  it('长名称与长地址单行截断 + title 悬停显示全量（含类型）', () => {
    const longName = '生产库'.repeat(30);
    const longHost = 'very-long-host-name.'.concat('x'.repeat(80));
    renderCard({ conn: { ...conn, name: longName, host: longHost } });

    const name = screen.getByText(longName);
    // 截断与悬停作用在「名称（类型）」整体上
    const titleHolder = name.parentElement as HTMLElement;
    expect(titleHolder.getAttribute('title')).toBe(`${longName}（mysql）`);
    expect(titleHolder.className).toContain('truncate');
    expect(screen.getByText(longHost).getAttribute('title')).toBe(longHost);
  });

  it('右上角是删除入口，未知类型原样展示在标题括号里（FR-006）', () => {
    const unknownType = { ...conn, db_type: 'postgresql' };
    const props = renderCard({ conn: unknownType });
    expect(screen.getByText('（postgresql）')).toBeTruthy();
    // 删除按钮只有一个，点击仍回调 onDelete
    const buttons = screen.getAllByRole('button', { name: '删 除' });
    expect(buttons).toHaveLength(1);
    fireEvent.click(buttons[0]);
    expect(props.onDelete).toHaveBeenCalledWith(unknownType);
  });

  it('db_type 缺失时不写括号，也不崩', () => {
    renderCard({ conn: { ...conn, db_type: '' } });
    expect(screen.getByText('生产库')).toBeTruthy();
    expect(screen.queryByText('（）')).toBeNull();
  });

  it('卡片上不出现密码（FR-023）', () => {
    const { container } = render(
      <ConnectionCard conn={{ ...conn }} summary={null} onEdit={vi.fn()} onDelete={vi.fn()}
        onShowTables={vi.fn()} onShowInterfaces={vi.fn()} onCreateInterface={vi.fn()} />,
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
