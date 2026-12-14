/** 事务接口纯逻辑单测（章程 III：预检文案逐条命中 + 载荷形状）。 */
import { describe, it, expect } from 'vitest';
import type { ScriptDraft } from './transaction-script';
import {
  AFFECTED_ROWS_COLUMN,
  MAX_SCRIPT_STEPS,
  buildScriptOp,
  defaultScriptToolName,
  defaultStep,
  effectiveOutputStep,
  emptyDraft,
  outputColumnError,
  validateDraft,
  withStepOp,
} from './transaction-script';

function draft(overrides: Partial<ScriptDraft> = {}): ScriptDraft {
  return {
    toolName: 'tx_confirm',
    title: '确认到货',
    tables: ['purchase_record'],
    params: [{ name: 'orderId', type: 'string', required: true }],
    steps: [{ op: 'update', statement: 'UPDATE purchase_record SET a = 1 WHERE id = :orderId', expectAffected: 1 }],
    outputStep: 1,
    outputColumns: [],
    ...overrides,
  };
}

describe('默认值', () => {
  it('写步骤默认期望影响 1 行，守卫查询默认期望 1 行（后端要求必填）', () => {
    expect(defaultStep('update')).toEqual({ op: 'update', statement: '', expectAffected: 1 });
    expect(defaultStep('query')).toEqual({ op: 'query', statement: '', expectRows: 1 });
  });

  it('切换类型时只保留对应期望字段，语句不丢', () => {
    const step = { op: 'update' as const, statement: 'UPDATE t SET a = 1', expectAffected: 2 };
    expect(withStepOp(step, 'query')).toEqual({ op: 'query', statement: 'UPDATE t SET a = 1', expectRows: 1 });
    expect(withStepOp({ op: 'query', statement: 'SELECT 1', expectRows: 0 }, 'delete'))
      .toEqual({ op: 'delete', statement: 'SELECT 1', expectAffected: 1 });
  });

  it('默认名避开已占用：tx_custom → tx_custom_2 → tx_custom_3', () => {
    expect(defaultScriptToolName([])).toBe('tx_custom');
    expect(defaultScriptToolName(['tx_custom'])).toBe('tx_custom_2');
    expect(defaultScriptToolName(['tx_custom', 'tx_custom_2'])).toBe('tx_custom_3');
  });

  it('空草稿带一个写步骤与默认名', () => {
    const result = emptyDraft(['tx_custom']);
    expect(result.toolName).toBe('tx_custom_2');
    expect(result.steps).toHaveLength(1);
    expect(result.outputStep).toBe(1);
  });

  it('输出步骤越界/未填回落到最后一步', () => {
    const twoSteps = draft({ steps: [defaultStep('update'), defaultStep('query')], outputStep: 9 });
    expect(effectiveOutputStep(twoSteps)).toBe(2);
    expect(effectiveOutputStep({ ...twoSteps, outputStep: 0 })).toBe(2);
  });
});

describe('validateDraft — 预检文案', () => {
  it('接口名为空/非法', () => {
    expect(validateDraft(draft({ toolName: '  ' }))).toBe('请填写接口名（工具名）');
    expect(validateDraft(draft({ toolName: '1bad' }))).toBe('接口名不合法（只允许字母、数字与下划线，且不以数字开头）');
  });

  it('未勾选表报错；表清单重复不报错（去重口径与后端一致）', () => {
    expect(validateDraft(draft({ tables: [] }))).toBe('请至少勾选一张表');
    expect(validateDraft(draft({ tables: ['purchase_record', 'purchase_record'] }))).toBeNull();
  });

  it('空步骤 / 超过 20 步', () => {
    expect(validateDraft(draft({ steps: [] }))).toBe('自定义事务至少需要一个步骤');
    const many = Array.from({ length: MAX_SCRIPT_STEPS + 1 }, () => defaultStep('update'));
    expect(validateDraft(draft({ steps: many }))).toBe('自定义事务最多 20 个步骤');
  });

  it('缺期望行数：写步骤/守卫查询分别给出对应文案', () => {
    expect(validateDraft(draft({
      steps: [{ op: 'update', statement: 'UPDATE t SET a = 1' }],
    }))).toBe('第 1 步：写步骤必须声明期望影响行数');

    expect(validateDraft(draft({
      steps: [{ op: 'update', statement: 'UPDATE t SET a = 1', expectAffected: 1 },
        { op: 'query', statement: 'SELECT 1 FROM t' }],
      outputStep: 2,
      outputColumns: [{ name: 'id', type: 'string' }],
    }))).toBe('第 2 步：守卫查询必须声明期望返回行数（0 表示必须不存在）');
  });

  it('语句为空 / 期望行数为负或非整数', () => {
    expect(validateDraft(draft({ steps: [{ op: 'update', statement: '  ', expectAffected: 1 }] })))
      .toBe('第 1 步：请填写 SQL 语句');
    expect(validateDraft(draft({ steps: [{ op: 'update', statement: 'UPDATE t SET a = 1', expectAffected: -1 }] })))
      .toBe('第 1 步：期望行数必须是非负整数');
    expect(validateDraft(draft({ steps: [{ op: 'query', statement: 'SELECT 1', expectRows: 1.5 }], outputStep: 1,
      outputColumns: [{ name: 'id', type: 'string' }] })))
      .toBe('第 1 步：期望行数必须是非负整数');
  });

  it('没有写步骤', () => {
    expect(validateDraft(draft({
      steps: [{ op: 'query', statement: 'SELECT 1 FROM t', expectRows: 1 }],
      outputStep: 1,
      outputColumns: [{ name: 'id', type: 'string' }],
    }))).toBe('事务至少需要一个写步骤（insert/update/delete）');
  });

  it('输出步骤越界', () => {
    expect(validateDraft(draft({ outputStep: 9 }))).toBe('输出步骤超出范围：9（共 1 步）');
  });

  it('输出步骤是查询但没有输出列', () => {
    expect(validateDraft(draft({
      steps: [{ op: 'update', statement: 'UPDATE t SET a = 1', expectAffected: 1 },
        { op: 'query', statement: 'SELECT 1 FROM t', expectRows: 1 }],
      outputStep: 2,
      outputColumns: [],
    }))).toBe('输出步骤是查询步骤，请声明输出列');
  });

  it('合法草稿返回 null', () => {
    expect(validateDraft(draft())).toBeNull();
  });
});

describe('buildScriptOp — 载荷形状', () => {
  it('写步骤输出：不传 output_columns，步骤只带 expect_affected', () => {
    const { op, error } = buildScriptOp(draft({ tables: ['purchase_record', 'inventory', 'purchase_record'] }));
    expect(error).toBeNull();
    expect(op).toEqual({
      op: 'query',
      mode: 'script',
      tool_name: 'tx_confirm',
      title: '确认到货',
      tables: ['purchase_record', 'inventory'],
      sql_params: [{ name: 'orderId', type: 'string', required: true }],
      steps: [{ op: 'update', statement: 'UPDATE purchase_record SET a = 1 WHERE id = :orderId', expect_affected: 1 }],
      output_step: 1,
    });
    expect(op).not.toHaveProperty('output_columns');
  });

  it('查询输出步骤：带手工输出列，守卫步骤只带 expect_rows', () => {
    const { op, error } = buildScriptOp(draft({
      steps: [
        { op: 'update', statement: 'UPDATE t SET a = 1', expectAffected: 1 },
        { op: 'query', statement: 'SELECT id FROM t', expectRows: 1 },
      ],
      outputStep: 2,
      outputColumns: [{ name: 'id', type: 'string' }],
    }));
    expect(error).toBeNull();
    expect(op?.steps).toEqual([
      { op: 'update', statement: 'UPDATE t SET a = 1', expect_affected: 1 },
      { op: 'query', statement: 'SELECT id FROM t', expect_rows: 1 },
    ]);
    expect(op?.output_step).toBe(2);
    expect(op?.output_columns).toEqual([{ name: 'id', type: 'string' }]);
  });

  it('标题为空时不落 title（由后端取「自定义事务」）', () => {
    const { op } = buildScriptOp(draft({ title: '   ' }));
    expect(op).not.toHaveProperty('title');
  });

  it('非法草稿返回 error 且不产出载荷', () => {
    const { op, error } = buildScriptOp(draft({ steps: [] }));
    expect(op).toBeNull();
    expect(error).toBe('自定义事务至少需要一个步骤');
  });
});

describe('outputColumnError', () => {
  it('缺名称/缺类型/重名都拒绝，合法清单返回 null', () => {
    expect(outputColumnError([{ name: ' ', type: 'string' }])).toBe('输出列必须同时给出名称与类型');
    expect(outputColumnError([{ name: 'a', type: '' }])).toBe('输出列必须同时给出名称与类型');
    expect(outputColumnError([{ name: 'a', type: 'string' }, { name: 'a', type: 'integer' }]))
      .toBe('输出列重复：a');
    expect(outputColumnError([AFFECTED_ROWS_COLUMN])).toBeNull();
  });
});
