/**
 * 新建接口弹窗单测（013，章程 III）。
 *
 * 覆盖：选表即取结构、默认 ops 载荷、预览（不保存）、冲突时覆盖、保存后重启失败提示、
 * 视图/无主键的操作禁用、自定义 SQL 分支载荷。
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import type { DatabaseConnection, DatabaseInterface, TableSchema } from '@/api/database-connections';

vi.mock('@/api/database-connections', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/database-connections')>();
  return {
    ...actual,
    listTables: vi.fn(),
    getTableSchema: vi.fn(),
    listInterfaces: vi.fn(),
    previewInterfaces: vi.fn(),
    createInterfaces: vi.fn(),
  };
});

// 自定义 SQL 编辑器有自己的单测；这里用桩验证「载荷怎么流出去」
vi.mock('./SqlQueryEditor', () => ({
  default: ({ onChange, initialDraft, lockName }: {
    onChange: (draft: unknown) => void;
    initialDraft?: unknown;
    lockName?: boolean;
  }) => (
    <div data-testid="sql-editor" data-initial={initialDraft ? 'yes' : 'no'} data-locked={lockName ? 'yes' : 'no'}>
      <button onClick={() => onChange({
        toolName: 'query_custom',
        tables: ['purchase_record'],
        statement: 'SELECT 1 AS x FROM purchase_record',
        params: [],
        requireAny: [],
        sampleValues: {},
        outputColumns: [{ name: 'x', type: 'integer' }],
      })}>stub-draft</button>
    </div>
  ),
}));

// 事务编辑器同理：只验证「草稿怎么流出去」，编辑器自身另有单测
vi.mock('./TransactionScriptEditor', () => ({
  default: ({ onChange, initialDraft, lockName }: {
    onChange: (draft: unknown) => void;
    initialDraft?: unknown;
    lockName?: boolean;
  }) => (
    <div data-testid="script-editor" data-initial={initialDraft ? 'yes' : 'no'} data-locked={lockName ? 'yes' : 'no'}>
      <button onClick={() => onChange({
        toolName: 'tx_confirm',
        title: '确认到货',
        tables: ['purchase_record'],
        params: [{ name: 'orderId', type: 'string', required: true }],
        steps: [{ op: 'update', statement: 'UPDATE purchase_record SET arrivalQuantity = 1 WHERE purchaseOrderId = :orderId', expectAffected: 1 }],
        outputStep: 1,
        outputColumns: [],
      })}>stub-script-draft</button>
    </div>
  ),
}));

import CreateInterfacesModal from './CreateInterfacesModal';
import * as api from '@/api/database-connections';
import { clickOption, selectOption } from '@/test/antd';

const conn: DatabaseConnection = {
  name: 'onto_material', db_type: 'mysql', host: 'h', port: 3306, username: 'u',
  database: 'onto_material', allow_custom_sql: true,
  created_at: '2026-12-06T00:00:00+00:00', updated_at: '2026-12-06T00:00:00+00:00',
};

const schema: TableSchema = {
  database: 'onto_material', table: 'purchase_record', type: 'BASE TABLE', comment: '',
  columns: [
    { name: 'purchaseOrderId', data_type: 'varchar', column_type: 'varchar(32)', nullable: false,
      column_default: null, column_key: 'PRI', auto_increment: false, comment: '采购单号', position: 1 },
    { name: 'arrivalQuantity', data_type: 'int', column_type: 'int(11)', nullable: true,
      column_default: null, column_key: '', auto_increment: false, comment: '数量', position: 2 },
  ],
  indexes: [], ddl: '',
};

const restartOk = { service: 'business', running: true, message: 'ok' };

function setup(overrides: Partial<React.ComponentProps<typeof CreateInterfacesModal>> = {}) {
  const props = { conn, open: true, onClose: vi.fn(), onCreated: vi.fn(), ...overrides };
  render(<CreateInterfacesModal {...props} />);
  return props;
}

async function pickTable() {
  await waitFor(() => expect(api.listTables).toHaveBeenCalled());
  selectOption('purchase_record');
  await waitFor(() => expect(api.getTableSchema).toHaveBeenCalledWith('onto_material', 'purchase_record'));
}

/** 展开带指定 aria-label 的 antd Select（按标签定位，避免多下拉时的序号漂移） */
function openSelectByLabel(label: string): void {
  // antd 把 aria-label 放在 role=combobox 的容器上（.ant-select），选择器是其子节点
  const holder = document.querySelector(`[aria-label="${label}"]`);
  const selector = (holder?.classList.contains('ant-select-selector')
    ? holder
    : holder?.querySelector('.ant-select-selector')) as HTMLElement | null;
  if (!selector) throw new Error(`未找到 aria-label=${label} 的 Select`);
  fireEvent.mouseDown(selector);
}

/** 多选下拉：展开后连续点选多个字段（antd 多选浮层保持展开） */
function pickColumns(label: string, columns: string[]): void {
  openSelectByLabel(label);
  for (const column of columns) clickOption(column);
}

function openRequireMode(): void {
  openSelectByLabel('查询必填方式');
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(api.listTables).mockResolvedValue({
    database: 'onto_material',
    tables: [{ name: 'purchase_record', type: 'BASE TABLE', comment: '' }],
  });
  vi.mocked(api.getTableSchema).mockResolvedValue(schema);
  vi.mocked(api.listInterfaces).mockResolvedValue({
    connection: 'onto_material', database: 'onto_material', interfaces: [],
  });
  vi.mocked(api.previewInterfaces).mockResolvedValue({
    tools: [{ name: 'query_purchase_record', title: '查询 purchase_record', description: '',
      sql: {}, inputSchema: { type: 'object' }, outputSchema: { type: 'object' } }],
    conflicts: [], warnings: [],
  });
  vi.mocked(api.createInterfaces).mockResolvedValue({
    created: ['query_purchase_record'], updated: [], total: 1, restart: restartOk,
  });
});

describe('CreateInterfacesModal — 表模式', () => {
  it('未选表时保存禁用且有可见原因；选表后可用', async () => {
    setup();
    const save = screen.getByRole('button', { name: '保 存' });
    expect(save).toBeDisabled();
    expect(screen.getByText('请先选择数据表')).toBeInTheDocument();

    await pickTable();
    await waitFor(() => expect(screen.getByRole('button', { name: '保 存' })).not.toBeDisabled());
  });

  it('默认只勾查询：预览载荷为 {table, ops:[{op:query}], overwrite:false}', async () => {
    setup();
    await pickTable();
    fireEvent.click(screen.getByRole('button', { name: '预 览' }));
    await waitFor(() => expect(api.previewInterfaces).toHaveBeenCalledWith('onto_material', {
      table: 'purchase_record', ops: [{ op: 'query' }], overwrite: false,
    }));
    expect(await screen.findByText('query_purchase_record')).toBeInTheDocument();
    // 预览不落盘
    expect(api.createInterfaces).not.toHaveBeenCalled();
  });

  it('冲突时按钮变为「覆盖并保存」且 overwrite=true', async () => {
    vi.mocked(api.previewInterfaces).mockResolvedValue({
      tools: [{ name: 'query_purchase_record', title: 't', description: '', sql: {},
        inputSchema: { type: 'object' }, outputSchema: { type: 'object' } }],
      conflicts: ['query_purchase_record'], warnings: [],
    });
    setup();
    await pickTable();
    fireEvent.click(screen.getByRole('button', { name: '预 览' }));
    const save = await screen.findByRole('button', { name: '覆盖并保存' });
    fireEvent.click(save);
    await waitFor(() => expect(api.createInterfaces).toHaveBeenCalledWith('onto_material',
      expect.objectContaining({ overwrite: true })));
  });

  it('保存成功：提示、通知容器、关闭弹窗；重启失败额外告警', async () => {
    vi.mocked(api.createInterfaces).mockResolvedValue({
      created: ['query_purchase_record'], updated: [], total: 1,
      restart: { service: 'business', running: false, message: '接口已写入，但 business-mcp 重启失败：超时' },
    });
    const props = setup();
    await pickTable();
    fireEvent.click(screen.getByRole('button', { name: '保 存' }));
    await waitFor(() => expect(props.onCreated).toHaveBeenCalled());
    expect(props.onClose).toHaveBeenCalled();
    expect(await screen.findByText(/新增 1 个，覆盖 0 个/)).toBeInTheDocument();
    expect(await screen.findByText(/重启失败/)).toBeInTheDocument();
  });

  it('勾选写操作后保存需二次确认，确认才提交', async () => {
    setup();
    await pickTable();
    // 勾「新增」（操作组第 2 个复选框）
    const inputs = document.querySelectorAll('.ant-checkbox-group .ant-checkbox-input');
    fireEvent.click(inputs[1]);

    fireEvent.click(screen.getByRole('button', { name: '保 存' }));
    // antd 的确认框会把标题渲染进多个节点（可见层 + 无障碍层），用 AllBy 断言存在
    expect((await screen.findAllByText('确认生成写接口？')).length).toBeGreaterThan(0);
    expect(api.createInterfaces).not.toHaveBeenCalled();

    const buttons = document.querySelectorAll('.ant-modal-confirm-btns button');
    fireEvent.click(buttons[buttons.length - 1] as HTMLElement);
    await waitFor(() => expect(api.createInterfaces).toHaveBeenCalledWith('onto_material',
      expect.objectContaining({
        ops: expect.arrayContaining([expect.objectContaining({ op: 'create' })]),
      })));
  });

  it('视图：新增/修改/删除复选框禁用', async () => {
    vi.mocked(api.getTableSchema).mockResolvedValue({ ...schema, type: 'VIEW' });
    setup();
    await pickTable();
    // 只看操作组内的复选框：[0]=查询 [1]=新增 [2]=修改 [3]=删除（自定义 SQL 开关在组外）
    const inputs = document.querySelectorAll('.ant-checkbox-group .ant-checkbox-input');
    expect((inputs[0] as HTMLInputElement).disabled).toBe(false);
    for (const index of [1, 2, 3]) {
      expect((inputs[index] as HTMLInputElement).disabled).toBe(true);
    }
    expect(screen.getByText('视图只能生成查询接口。')).toBeInTheDocument();
  });

  it('查询入参「至少传一个」：载荷带 require.mode=any', async () => {
    setup();
    await pickTable();
    pickColumns('查询参数字段', ['purchaseOrderId', 'arrivalQuantity']);
    openRequireMode();
    clickOption('至少传一个（or）');

    fireEvent.click(screen.getByRole('button', { name: '预 览' }));
    await waitFor(() => expect(api.previewInterfaces).toHaveBeenCalledWith('onto_material', {
      table: 'purchase_record',
      ops: [{
        op: 'query',
        params: ['purchaseOrderId', 'arrivalQuantity'],
        require: { mode: 'any' },
      }],
      overwrite: false,
    }));
  });

  it('未选过滤字段时必填方式禁用并给出原因', async () => {
    setup();
    await pickTable();
    expect(screen.getByText('先选过滤字段，再设置必填方式')).toBeInTheDocument();
    const selector = document.querySelector('[aria-label="查询必填方式"]')?.closest('.ant-select');
    expect(selector?.className).toContain('ant-select-disabled');
    expect((screen.getByLabelText('模糊查询') as HTMLInputElement).disabled).toBe(true);
  });

  it('查询接口开启模糊查询：载荷带 fuzzy=true', async () => {
    setup();
    await pickTable();
    pickColumns('查询参数字段', ['purchaseOrderId']);
    fireEvent.click(screen.getByLabelText('模糊查询'));
    fireEvent.click(screen.getByRole('button', { name: '预 览' }));
    await waitFor(() => expect(api.previewInterfaces).toHaveBeenCalledWith('onto_material', {
      table: 'purchase_record',
      ops: [{ op: 'query', params: ['purchaseOrderId'], fuzzy: true }],
      overwrite: false,
    }));
  });

  it('预览展示入参与必填口径（必传 / 至少传一个）', async () => {
    vi.mocked(api.previewInterfaces).mockResolvedValue({
      tools: [{
        name: 'query_purchase_record', title: '查询采购记录', description: '', sql: {},
        inputSchema: {
          type: 'object',
          properties: {
            purchaseOrderId: { type: 'string' },
            rawMaterialName: { type: 'string' },
            limit: { type: 'integer' },
          },
          anyOf: [{ required: ['purchaseOrderId'] }, { required: ['rawMaterialName'] }],
        },
        outputSchema: { type: 'object' },
      }],
      conflicts: [], warnings: [],
    });
    setup();
    await pickTable();
    fireEvent.click(screen.getByRole('button', { name: '预 览' }));
    expect(await screen.findByText('至少传一个：purchaseOrderId/rawMaterialName')).toBeInTheDocument();
    // 分页参数不进业务入参
    expect(screen.queryByText('limit')).toBeNull();
  });

  it('无主键：修改/删除禁用并给出原因', async () => {
    vi.mocked(api.getTableSchema).mockResolvedValue({
      ...schema,
      columns: schema.columns.map(column => ({ ...column, column_key: '' as const })),
    });
    setup();
    await pickTable();
    const inputs = document.querySelectorAll('.ant-checkbox-group .ant-checkbox-input');
    expect((inputs[1] as HTMLInputElement).disabled).toBe(false);
    expect((inputs[2] as HTMLInputElement).disabled).toBe(true);
    expect((inputs[3] as HTMLInputElement).disabled).toBe(true);
    expect(screen.getByText('表无主键：修改/删除接口不可用。')).toBeInTheDocument();
  });
});

describe('CreateInterfacesModal — 自定义 SQL 分支', () => {
  it('连接未开启 allow_custom_sql 时两个自定义入口都不出现', () => {
    setup({ conn: { ...conn, allow_custom_sql: false } });
    expect(screen.queryByText(/使用自定义 SQL 查询/)).toBeNull();
    expect(screen.queryByText(/使用自定义事务/)).toBeNull();
  });

  it('勾选后走自定义载荷（mode=custom，无需选表）', async () => {
    setup();
    fireEvent.click(screen.getByText(/使用自定义 SQL 查询/));
    expect(await screen.findByTestId('sql-editor')).toBeInTheDocument();
    // 未产生草稿前保存禁用
    expect(screen.getByRole('button', { name: '保 存' })).toBeDisabled();

    fireEvent.click(screen.getByRole('button', { name: 'stub-draft' }));
    await waitFor(() => expect(screen.getByRole('button', { name: '保 存' })).not.toBeDisabled());

    fireEvent.click(screen.getByRole('button', { name: '保 存' }));
    await waitFor(() => expect(api.createInterfaces).toHaveBeenCalledWith('onto_material',
      expect.objectContaining({
        ops: [expect.objectContaining({ mode: 'custom', statement: 'SELECT 1 AS x FROM purchase_record' })],
      })));
  });
});

describe('CreateInterfacesModal — 自定义事务分支', () => {
  it('勾选后切到事务编辑器（隐藏表字段与 SQL 编辑器）', async () => {
    setup();
    fireEvent.click(screen.getByText(/使用自定义事务/));
    expect(await screen.findByTestId('script-editor')).toBeInTheDocument();
    expect(screen.queryByTestId('sql-editor')).toBeNull();
    expect(screen.queryByText('数据表')).toBeNull();
  });

  it('无草稿时保存禁用；有草稿后保存需二次确认且载荷为 mode=script', async () => {
    setup();
    fireEvent.click(screen.getByText(/使用自定义事务/));
    expect(screen.getByRole('button', { name: '保 存' })).toBeDisabled();

    fireEvent.click(await screen.findByRole('button', { name: 'stub-script-draft' }));
    await waitFor(() => expect(screen.getByRole('button', { name: '保 存' })).not.toBeDisabled());

    fireEvent.click(screen.getByRole('button', { name: '保 存' }));
    // 事务属破坏性操作：必须先二次确认
    expect((await screen.findAllByText('确认生成写接口？')).length).toBeGreaterThan(0);
    expect(api.createInterfaces).not.toHaveBeenCalled();

    const buttons = document.querySelectorAll('.ant-modal-confirm-btns button');
    fireEvent.click(buttons[buttons.length - 1] as HTMLElement);
    await waitFor(() => expect(api.createInterfaces).toHaveBeenCalledWith('onto_material', {
      ops: [{
        op: 'query',
        mode: 'script',
        tool_name: 'tx_confirm',
        title: '确认到货',
        tables: ['purchase_record'],
        sql_params: [{ name: 'orderId', type: 'string', required: true }],
        steps: [{
          op: 'update',
          statement: 'UPDATE purchase_record SET arrivalQuantity = 1 WHERE purchaseOrderId = :orderId',
          expect_affected: 1,
        }],
        output_step: 1,
      }],
      overwrite: false,
    }));
  });

  it('预览冲突后「覆盖并保存」使 overwrite=true（与另两种模式同口径）', async () => {
    vi.mocked(api.previewInterfaces).mockResolvedValue({
      tools: [{ name: 'tx_confirm', title: '确认到货', description: '', sql: { mode: 'script' },
        inputSchema: { type: 'object' }, outputSchema: { type: 'object' } }],
      conflicts: ['tx_confirm'], warnings: [],
    });
    setup();
    fireEvent.click(screen.getByText(/使用自定义事务/));
    fireEvent.click(await screen.findByRole('button', { name: 'stub-script-draft' }));
    fireEvent.click(screen.getByRole('button', { name: '预 览' }));

    const save = await screen.findByRole('button', { name: '覆盖并保存' });
    fireEvent.click(save);
    await screen.findAllByText('确认生成写接口？');
    const buttons = document.querySelectorAll('.ant-modal-confirm-btns button');
    fireEvent.click(buttons[buttons.length - 1] as HTMLElement);
    await waitFor(() => expect(api.createInterfaces).toHaveBeenCalledWith('onto_material',
      expect.objectContaining({ overwrite: true })));
  });

  it('两个入口互斥：勾事务会取消 SQL，反向同理且草稿被清空', async () => {
    setup();
    fireEvent.click(screen.getByText(/使用自定义 SQL 查询/));
    expect(await screen.findByTestId('sql-editor')).toBeInTheDocument();

    fireEvent.click(screen.getByText(/使用自定义事务/));
    expect(await screen.findByTestId('script-editor')).toBeInTheDocument();
    expect(screen.queryByTestId('sql-editor')).toBeNull();

    // 切回 SQL：事务草稿清空，未产生新草稿前保存禁用
    fireEvent.click(screen.getByText(/使用自定义 SQL 查询/));
    expect(await screen.findByTestId('sql-editor')).toBeInTheDocument();
    expect(screen.queryByTestId('script-editor')).toBeNull();
    expect(screen.getByRole('button', { name: '保 存' })).toBeDisabled();
  });

  it('改动草稿后预览作废：不再沿用旧的冲突结论', async () => {
    vi.mocked(api.previewInterfaces).mockResolvedValue({
      tools: [{ name: 'tx_confirm', title: '确认到货', description: '', sql: { mode: 'script' },
        inputSchema: { type: 'object' }, outputSchema: { type: 'object' } }],
      conflicts: ['tx_confirm'], warnings: [],
    });
    setup();
    fireEvent.click(screen.getByText(/使用自定义事务/));
    fireEvent.click(await screen.findByRole('button', { name: 'stub-script-draft' }));
    fireEvent.click(screen.getByRole('button', { name: '预 览' }));
    await screen.findByRole('button', { name: '覆盖并保存' });

    // 改了草稿（例如改名）：旧预览必须失效，否则会按旧冲突结论发 overwrite
    fireEvent.click(screen.getByRole('button', { name: 'stub-script-draft' }));
    await waitFor(() => expect(screen.getByRole('button', { name: '保 存' })).toBeInTheDocument());
    expect(screen.queryByRole('button', { name: '覆盖并保存' })).toBeNull();
  });

  it('再点一次已选中的入口回到表模式，载荷与改造前逐字一致', async () => {
    setup();
    await pickTable();
    fireEvent.click(screen.getByText(/使用自定义事务/));
    fireEvent.click(screen.getByText(/使用自定义事务/));

    expect(screen.getByText('数据表')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '预 览' }));
    await waitFor(() => expect(api.previewInterfaces).toHaveBeenCalledWith('onto_material', {
      table: 'purchase_record', ops: [{ op: 'query' }], overwrite: false,
    }));
  });
});

describe('CreateInterfacesModal — 编辑模式', () => {
  const baseItem: DatabaseInterface = {
    name: 'query_purchase_record', title: '查询采购记录', description: '',
    op: 'query', mode: 'table', tables: ['purchase_record'], connection: 'onto_material',
    param_count: 1, output_count: 1, created_at: '', updated_at: '',
    inputSchema: { type: 'object' }, outputSchema: { type: 'object' },
  };

  it('表模式：回显原配置与标题，保存走同名覆盖并带 tool_name/title', async () => {
    const editTarget: DatabaseInterface = {
      ...baseItem,
      sql: {
        table: 'purchase_record', op: 'query',
        select: ['purchaseOrderId'], where: ['arrivalQuantity'], require_all: ['arrivalQuantity'],
      },
    };
    setup({ editTarget });
    expect(await screen.findByText('编辑数据库接口 - query_purchase_record')).toBeInTheDocument();
    expect(screen.queryByText(/使用自定义 SQL 查询/)).toBeNull();
    await waitFor(() => expect(api.getTableSchema).toHaveBeenCalledWith('onto_material', 'purchase_record'));

    const titleInput = screen.getByLabelText('接口标题') as HTMLInputElement;
    expect(titleInput.value).toBe('查询采购记录');
    expect((screen.getByLabelText('接口名') as HTMLInputElement).disabled).toBe(true);
    expect(screen.getByText('所选过滤字段全部必传')).toBeInTheDocument();

    const save = screen.getByRole('button', { name: '保存修改' });
    await waitFor(() => expect(save).not.toBeDisabled());
    fireEvent.click(save);
    await waitFor(() => expect(api.createInterfaces).toHaveBeenCalledWith('onto_material', {
      table: 'purchase_record',
      ops: [{
        op: 'query',
        tool_name: 'query_purchase_record',
        title: '查询采购记录',
        params: ['arrivalQuantity'],
        output_fields: ['purchaseOrderId'],
        require: { mode: 'all' },
      }],
      overwrite: true,
    }));
  });

  it('表模式：回显模糊查询开关，保存时原样带回 fuzzy=true', async () => {
    const editTarget: DatabaseInterface = {
      ...baseItem,
      sql: {
        table: 'purchase_record', op: 'query',
        select: ['purchaseOrderId'], where: ['arrivalQuantity'],
        fuzzy: true, fuzzy_fields: ['arrivalQuantity'],
      },
    };
    setup({ editTarget });
    await waitFor(() => expect(api.getTableSchema).toHaveBeenCalledWith('onto_material', 'purchase_record'));
    const checkbox = await waitFor(() => {
      const input = screen.getByLabelText('模糊查询') as HTMLInputElement;
      expect(input.checked).toBe(true);
      return input;
    });
    expect(checkbox.checked).toBe(true);
    const save = screen.getByRole('button', { name: '保存修改' });
    await waitFor(() => expect(save).not.toBeDisabled());
    fireEvent.click(save);
    await waitFor(() => expect(api.createInterfaces).toHaveBeenCalledWith('onto_material',
      expect.objectContaining({
        ops: [expect.objectContaining({ op: 'query', params: ['arrivalQuantity'], fuzzy: true })],
        overwrite: true,
      })));
  });

  it('自定义 SQL：传入初始草稿并锁定名称，保存固定 overwrite=true', async () => {
    const editTarget: DatabaseInterface = {
      ...baseItem,
      name: 'query_custom', title: '自定义查询', mode: 'custom',
      sql: { mode: 'custom', tables: ['purchase_record'], statement: 'SELECT 1 AS x FROM purchase_record' },
    };
    setup({ editTarget });
    const editor = await screen.findByTestId('sql-editor');
    expect(editor.getAttribute('data-initial')).toBe('yes');
    expect(editor.getAttribute('data-locked')).toBe('yes');
    expect(screen.queryByText(/使用自定义 SQL 查询/)).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: 'stub-draft' }));
    fireEvent.click(screen.getByRole('button', { name: '保存修改' }));
    await waitFor(() => expect(api.createInterfaces).toHaveBeenCalledWith('onto_material',
      expect.objectContaining({ overwrite: true })));
  });

  it('事务：传入初始草稿并锁定名称，写操作修改需二次确认后覆盖保存', async () => {
    const editTarget: DatabaseInterface = {
      ...baseItem,
      name: 'tx_confirm', title: '确认到货', mode: 'script',
      sql: {
        mode: 'script', tables: ['purchase_record'], params: [],
        steps: [{ op: 'update', statement: 'UPDATE purchase_record SET arrivalQuantity = 1', expect_affected: 1 }],
        output_step: 1, output_columns: [{ name: 'affected_rows', type: 'integer' }],
      },
    };
    setup({ editTarget });
    const editor = await screen.findByTestId('script-editor');
    expect(editor.getAttribute('data-initial')).toBe('yes');
    expect(editor.getAttribute('data-locked')).toBe('yes');
    expect(screen.queryByText(/使用自定义事务/)).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: '保存修改' }));
    expect((await screen.findAllByText('确认保存接口修改？')).length).toBeGreaterThan(0);
    expect(api.createInterfaces).not.toHaveBeenCalled();
    const buttons = document.querySelectorAll('.ant-modal-confirm-btns button');
    fireEvent.click(buttons[buttons.length - 1] as HTMLElement);
    await waitFor(() => expect(api.createInterfaces).toHaveBeenCalledWith('onto_material',
      expect.objectContaining({ overwrite: true })));
  });
});
