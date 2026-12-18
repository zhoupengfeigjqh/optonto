/** 事务编辑器单测（016 US1）：初始态、步骤增删移、期望行数默认值、输出列、风险提示。 */
import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import type { ScriptDraft } from './transaction-script';
import TransactionScriptEditor from './TransactionScriptEditor';
import { clickOption } from '@/test/antd';

const TABLES = [
  { name: 'purchase_record', type: 'BASE TABLE' as const, comment: '' },
  { name: 'inventory', type: 'BASE TABLE' as const, comment: '' },
];

function setup(existingNames: string[] = []) {
  const onChange = vi.fn();
  render(<TransactionScriptEditor tables={TABLES} existingNames={existingNames} onChange={onChange} />);
  const latest = (): ScriptDraft => onChange.mock.calls.at(-1)?.[0] as ScriptDraft;
  return { onChange, latest };
}

/** 展开带指定 aria-label 的 antd Select（同 CreateInterfacesModal.test 的口径） */
function openSelectByLabel(label: string): void {
  const holder = document.querySelector(`[aria-label="${label}"]`);
  const selector = (holder?.classList.contains('ant-select-selector')
    ? holder
    : holder?.querySelector('.ant-select-selector')) as HTMLElement | null;
  if (!selector) throw new Error(`未找到 aria-label=${label} 的 Select`);
  fireEvent.mouseDown(selector);
}

describe('TransactionScriptEditor — 初始态', () => {
  it('默认接口名 tx_custom、一个写步骤、风险提示常驻、草稿含默认期望行数 1', () => {
    const { latest } = setup();
    expect(screen.getByDisplayValue('tx_custom')).toBeInTheDocument();
    expect(screen.getByText(/事务会执行写操作/)).toBeInTheDocument();
    expect(screen.getByLabelText('第 1 步语句')).toBeInTheDocument();
    expect(latest().steps).toEqual([{ op: 'update', statement: '', expectAffected: 1 }]);
    expect(latest().outputStep).toBe(1);
  });

  it('已有同名接口时默认名避重（tx_custom_2）', () => {
    const { latest } = setup(['tx_custom']);
    expect(screen.getByDisplayValue('tx_custom_2')).toBeInTheDocument();
    expect(latest().toolName).toBe('tx_custom_2');
  });

  it('写步骤输出提示 affected_rows，不要求输出列', () => {
    setup();
    expect(screen.getByText(/affected_rows/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '新增输出列' })).toBeNull();
  });
});

describe('TransactionScriptEditor — 步骤操作', () => {
  it('新增步骤；只有一步时删除禁用', () => {
    const { latest } = setup();
    expect(screen.getByRole('button', { name: '删除第 1 步' })).toBeDisabled();

    fireEvent.click(screen.getByRole('button', { name: '新增步骤' }));
    expect(latest().steps).toHaveLength(2);
    expect(screen.getByRole('button', { name: '删除第 1 步' })).not.toBeDisabled();

    fireEvent.click(screen.getByRole('button', { name: '删除第 2 步' }));
    expect(latest().steps).toHaveLength(1);
  });

  it('上移/下移边界：首步不能上移、末步不能下移', () => {
    setup();
    expect(screen.getByRole('button', { name: '上移第 1 步' })).toBeDisabled();
    expect(screen.getByRole('button', { name: '下移第 1 步' })).toBeDisabled();

    fireEvent.click(screen.getByRole('button', { name: '新增步骤' }));
    expect(screen.getByRole('button', { name: '下移第 1 步' })).not.toBeDisabled();
    expect(screen.getByRole('button', { name: '下移第 2 步' })).toBeDisabled();
  });

  it('下移交换顺序，输出步骤跟着该步走', () => {
    const { latest } = setup();
    // 第 1 步写语句，便于识别
    fireEvent.change(screen.getByLabelText('第 1 步语句'), { target: { value: 'UPDATE t SET a = 1' } });
    fireEvent.click(screen.getByRole('button', { name: '新增步骤' }));
    fireEvent.change(screen.getByLabelText('第 2 步语句'), { target: { value: 'UPDATE t SET b = 2' } });
    // 输出步骤选第 2 步后再下移它（等价上移第 1 步）
    fireEvent.click(screen.getByRole('button', { name: '下移第 1 步' }));

    expect(latest().steps.map(step => step.statement)).toEqual(['UPDATE t SET b = 2', 'UPDATE t SET a = 1']);
    expect(latest().outputStep).toBe(2);
  });

  it('切换步骤类型为守卫查询后，期望字段变 expect_rows 且默认 1', () => {
    const { latest } = setup();
    openSelectByLabel('第 1 步操作');
    clickOption('守卫查询');

    expect(latest().steps[0]).toMatchObject({ op: 'query', expectRows: 1 });
    expect(latest().steps[0].expectAffected).toBeUndefined();
  });
});

describe('TransactionScriptEditor — 输出步骤与输出列', () => {
  it('输出步骤为查询时要求输出列，可增删', () => {
    const { latest } = setup();
    openSelectByLabel('第 1 步操作');
    clickOption('守卫查询');

    expect(screen.getByRole('button', { name: '新增输出列' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '新增输出列' }));
    fireEvent.change(screen.getByLabelText('输出列 1 名称'), { target: { value: 'id' } });

    expect(latest().outputColumns).toEqual([{ name: 'id', type: 'string' }]);

    fireEvent.click(screen.getByRole('button', { name: '删除输出列 1' }));
    expect(latest().outputColumns).toEqual([]);
  });

  it('参数声明按行解析并进入草稿', () => {
    const { latest } = setup();
    fireEvent.change(screen.getByLabelText('事务参数声明'), {
      target: { value: 'orderId:string:required\nqty:number' },
    });
    expect(latest().params).toEqual([
      { name: 'orderId', type: 'string', required: true },
      { name: 'qty', type: 'number' },
    ]);
  });

  it('参数声明非法时给出可读提示（第几行）', () => {
    setup();
    fireEvent.change(screen.getByLabelText('事务参数声明'), { target: { value: '1bad:string' } });
    expect(screen.getByText(/第 1 行：参数名不合法/)).toBeInTheDocument();
  });

  it('关键控件都可聚焦（Tab 可达）', () => {
    setup();
    const controls = [
      screen.getByLabelText('事务接口名'),
      screen.getByLabelText('第 1 步语句'),
      screen.getByLabelText('第 1 步期望影响行数'),
      screen.getByRole('button', { name: '新增步骤' }),
    ];
    controls.forEach(control => expect(control).not.toHaveAttribute('tabindex', '-1'));
  });
});

describe('TransactionScriptEditor — 编辑回显', () => {
  const initialDraft: ScriptDraft = {
    toolName: 'tx_confirm',
    title: '确认到货',
    tables: ['purchase_record'],
    params: [{ name: 'orderId', type: 'string', required: true }],
    steps: [
      { op: 'update', statement: 'UPDATE purchase_record SET arrivalQuantity = 1', expectAffected: 2 },
      { op: 'query', statement: 'SELECT id FROM purchase_record', expectRows: 0 },
    ],
    outputStep: 2,
    outputColumns: [{ name: 'id', type: 'string' }],
  };

  it('回显名称/标题/表/参数/步骤/输出列，并锁定接口名', () => {
    const onChange = vi.fn();
    render(
      <TransactionScriptEditor
        tables={TABLES}
        existingNames={[]}
        initialDraft={initialDraft}
        lockName
        onChange={onChange}
      />,
    );
    const nameInput = screen.getByLabelText('事务接口名') as HTMLInputElement;
    expect(nameInput.value).toBe('tx_confirm');
    expect(nameInput.disabled).toBe(true);
    expect((screen.getByLabelText('事务标题') as HTMLInputElement).value).toBe('确认到货');
    expect((screen.getByLabelText('事务参数声明') as HTMLTextAreaElement).value)
      .toBe('orderId:string:required');
    expect(screen.getByDisplayValue('UPDATE purchase_record SET arrivalQuantity = 1')).toBeInTheDocument();
    expect(screen.getByLabelText('输出列 1 名称')).toHaveValue('id');
    const latest = onChange.mock.calls.at(-1)?.[0] as ScriptDraft;
    expect(latest.toolName).toBe('tx_confirm');
    expect(latest.outputStep).toBe(2);
  });
});
