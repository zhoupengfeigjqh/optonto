/**
 * 自定义 SQL 编辑器单测（013，章程 III）。
 *
 * 覆盖：草稿上报、校验（含参数解析错误的本地早退）、探测输出回填、AI 生成填语句、
 * 以及「失败必须可读」的三类反馈（本地校验 / 后端 400 / 503）。
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import type { DatabaseConnection } from '@/api/database-connections';

vi.mock('@/api/database-connections', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/database-connections')>();
  return {
    ...actual,
    validateCustomSql: vi.fn(),
    probeCustomSql: vi.fn(),
    generateCustomSql: vi.fn(),
  };
});

import SqlQueryEditor from './SqlQueryEditor';
import * as api from '@/api/database-connections';
import { selectOption } from '@/test/antd';

const conn: DatabaseConnection = {
  name: 'onto_material', db_type: 'mysql', host: 'h', port: 3306, username: 'u',
  database: 'onto_material', allow_custom_sql: true,
  created_at: '2026-12-06T00:00:00+00:00', updated_at: '2026-12-06T00:00:00+00:00',
};

const tables = [{ name: 'purchase_record', type: 'BASE TABLE' as const, comment: '' }];

function setup() {
  const onChange = vi.fn();
  render(<SqlQueryEditor connection={conn} tables={tables} onChange={onChange} />);
  return onChange;
}

function fillSql() {
  selectOption('purchase_record');
  fireEvent.change(screen.getByLabelText('SQL 语句'), {
    target: { value: 'SELECT x FROM purchase_record WHERE x = :p' },
  });
  fireEvent.change(screen.getByLabelText('参数声明'), { target: { value: 'p: string:required'.replace(' ', '') } });
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(api.validateCustomSql).mockResolvedValue({
    ok: true, tables: ['purchase_record'], params: ['p'], warnings: [],
  });
  vi.mocked(api.probeCustomSql).mockResolvedValue({
    columns: [{ name: 'x', type: 'string' }],
    outputSchema: { type: 'object' },
    warnings: [],
  });
  vi.mocked(api.generateCustomSql).mockResolvedValue({
    statement: 'SELECT x FROM purchase_record LIMIT 10', warnings: [],
  });
});

describe('SqlQueryEditor — 本地状态与草稿', () => {
  it('输入后通过 onChange 上报草稿（表 / 语句 / 参数 / 示例 / 输出列）', async () => {
    const onChange = setup();
    fillSql();
    fireEvent.change(screen.getByLabelText('示例值'), { target: { value: '{"p":"v"}' } });

    await waitFor(() => expect(onChange).toHaveBeenCalled());
    const draft = onChange.mock.calls[onChange.mock.calls.length - 1][0];
    expect(draft).toMatchObject({
      tables: ['purchase_record'],
      statement: 'SELECT x FROM purchase_record WHERE x = :p',
      params: [{ name: 'p', type: 'string', required: true }],
      sampleValues: { p: 'v' },
    });
  });

  it('参数行非法时本地早退，不打后端', async () => {
    setup();
    fillSql();
    fireEvent.change(screen.getByLabelText('参数声明'), { target: { value: '1bad:string' } });
    fireEvent.click(screen.getByRole('button', { name: '校 验' }));
    expect(await screen.findByText(/参数名不合法/)).toBeInTheDocument();
    expect(api.validateCustomSql).not.toHaveBeenCalled();
  });
});

describe('SqlQueryEditor — 校验', () => {
  it('校验通过提示参数个数；后端警告逐条提示', async () => {
    vi.mocked(api.validateCustomSql).mockResolvedValue({
      ok: true, tables: ['purchase_record'], params: ['p'], warnings: ['未指定 LIMIT，运行期将强制 500 行上限'],
    });
    setup();
    fillSql();
    fireEvent.click(screen.getByRole('button', { name: '校 验' }));
    expect(await screen.findByText('校验通过：参数 1 个')).toBeInTheDocument();
    expect(await screen.findByText(/未指定 LIMIT/)).toBeInTheDocument();
    expect(api.validateCustomSql).toHaveBeenCalledWith('onto_material', {
      tables: ['purchase_record'],
      statement: 'SELECT x FROM purchase_record WHERE x = :p',
      params: [{ name: 'p', type: 'string', required: true }],
    });
  });

  it('后端拒绝（400）透传可读原因', async () => {
    vi.mocked(api.validateCustomSql).mockRejectedValue(new Error('只允许 SELECT / WITH 查询'));
    setup();
    fillSql();
    fireEvent.click(screen.getByRole('button', { name: '校 验' }));
    expect(await screen.findByText('只允许 SELECT / WITH 查询')).toBeInTheDocument();
  });
});

describe('SqlQueryEditor — 探测输出', () => {
  it('探测成功后回填输出列标签', async () => {
    setup();
    fillSql();
    fireEvent.click(screen.getByRole('button', { name: '探测输出' }));
    await waitFor(() => expect(api.probeCustomSql).toHaveBeenCalled());
    expect(await screen.findByText('x: string')).toBeInTheDocument();
    expect(screen.getByText('输出列（1）')).toBeInTheDocument();
  });

  it('示例值非法 JSON 本地早退', async () => {
    setup();
    fillSql();
    fireEvent.change(screen.getByLabelText('示例值'), { target: { value: '{oops}' } });
    fireEvent.click(screen.getByRole('button', { name: '探测输出' }));
    expect(await screen.findByText(/不是合法 JSON/)).toBeInTheDocument();
    expect(api.probeCustomSql).not.toHaveBeenCalled();
  });

  it('探测失败（缺示例值）提示后端原因', async () => {
    vi.mocked(api.probeCustomSql).mockRejectedValue(new Error('参数 p 缺少示例值（sample_values），无法探测输出'));
    setup();
    fillSql();
    fireEvent.click(screen.getByRole('button', { name: '探测输出' }));
    expect(await screen.findByText(/缺少示例值/)).toBeInTheDocument();
  });
});

describe('SqlQueryEditor — AI 生成', () => {
  it('未填描述本地早退，不调模型', async () => {
    setup();
    selectOption('purchase_record');
    fireEvent.click(screen.getByRole('button', { name: 'AI 生成' }));
    expect(await screen.findByText('请先填写查询描述')).toBeInTheDocument();
    expect(api.generateCustomSql).not.toHaveBeenCalled();
  });

  it('生成成功把语句填进编辑器（不自动保存）', async () => {
    setup();
    selectOption('purchase_record');
    fireEvent.change(screen.getByLabelText('查询描述'), { target: { value: '查采购记录' } });
    fireEvent.click(screen.getByRole('button', { name: 'AI 生成' }));
    await waitFor(() => expect(api.generateCustomSql).toHaveBeenCalledWith('onto_material', {
      tables: ['purchase_record'], description: '查采购记录',
    }));
    await waitFor(() => {
      const textarea = screen.getByLabelText('SQL 语句') as HTMLTextAreaElement;
      expect(textarea.value).toBe('SELECT x FROM purchase_record LIMIT 10');
    });
  });

  it('未配置模型（503）透传原因', async () => {
    vi.mocked(api.generateCustomSql).mockRejectedValue(new Error('未配置 LLM_API_KEY，无法生成 SQL，请手写'));
    setup();
    selectOption('purchase_record');
    fireEvent.change(screen.getByLabelText('查询描述'), { target: { value: '查采购记录' } });
    fireEvent.click(screen.getByRole('button', { name: 'AI 生成' }));
    expect(await screen.findByText(/未配置 LLM_API_KEY/)).toBeInTheDocument();
  });
});
