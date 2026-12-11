/**
 * SQL 着色单测（章程 III：新增核心逻辑模块必须 co-located 测试并进门禁）。
 *
 * 锁两件事：词法归类（关键字/函数/字符串/参数/数字/注释/普通）与输入行为不被覆盖层挡住。
 */
import { describe, it, expect, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import SqlCodeArea, { tokenizeSql } from './sql-highlight';

const kindsOf = (pieces: { text: string; kind: string }[], text: string) =>
  pieces.find(item => item.text === text)?.kind;

describe('tokenizeSql', () => {
  it('关键字区分大小写归一（SELECT / from 都算关键字）', () => {
    const tokens = tokenizeSql('SELECT a FROM t');
    expect(kindsOf(tokens, 'SELECT')).toBe('kw');
    expect(kindsOf(tokens, 'FROM')).toBe('kw');
  });

  it('函数名与关键字分色（紧跟左括号视为函数）', () => {
    const tokens = tokenizeSql('SELECT SUM(qty), COUNT(*) FROM t');
    expect(kindsOf(tokens, 'SUM')).toBe('fn');
    expect(kindsOf(tokens, 'COUNT')).toBe('fn');
  });

  it('参数、字符串、数字、注释各自归类', () => {
    const tokens = tokenizeSql("SELECT * FROM t WHERE t.x = :startDate AND t.s = 'a;b' LIMIT 100 -- 注释");
    expect(kindsOf(tokens, ':startDate')).toBe('param');
    expect(kindsOf(tokens, "'a;b'")).toBe('str');
    expect(kindsOf(tokens, '100')).toBe('num');
    expect(kindsOf(tokens, '-- 注释')).toBe('cmt');
  });

  it('普通标识符与空白不染色', () => {
    const tokens = tokenizeSql('SELECT raw_material_id FROM purchase_record');
    expect(kindsOf(tokens, 'raw_material_id')).toBe('plain');
    expect(kindsOf(tokens, ' ')).toBe('plain');
  });

  it('不丢字符：拼接结果与原文完全一致（含换行与中文）', () => {
    const sql = "SELECT a,\n  '中文' AS 名称\nFROM t\nWHERE b = :p\nLIMIT 10;\n";
    expect(tokenizeSql(sql).map(item => item.text).join('')).toBe(sql);
  });

  it('空串不抛错', () => {
    expect(tokenizeSql('')).toEqual([]);
  });
});

describe('SqlCodeArea', () => {
  it('输入透传 onChange，且彩色层渲染同样的文本', () => {
    const onChange = vi.fn();
    const { container } = render(
      <SqlCodeArea value="SELECT 1" onChange={onChange} ariaLabel="SQL 语句" />,
    );
    fireEvent.change(screen.getByLabelText('SQL 语句'), { target: { value: 'SELECT 2' } });
    expect(onChange).toHaveBeenCalledWith('SELECT 2');
    expect(container.querySelector('pre')?.textContent).toContain('SELECT 1');
  });

  it('着色层不接收指针事件（不能挡住光标与选区）', () => {
    const { container } = render(<SqlCodeArea value="SELECT 1" onChange={() => {}} />);
    expect(container.querySelector('pre')?.className).toContain('pointer-events-none');
  });

  it('滚动时同步着色层的滚动位置（长语句不脱影）', () => {
    const { container } = render(<SqlCodeArea value={'SELECT 1\n'.repeat(30)} onChange={() => {}} />);
    const area = container.querySelector('textarea') as HTMLTextAreaElement;
    const pre = container.querySelector('pre') as HTMLPreElement;
    Object.defineProperty(area, 'scrollTop', { value: 42, writable: true });
    fireEvent.scroll(area);
    expect(pre.scrollTop).toBe(42);
  });
});
