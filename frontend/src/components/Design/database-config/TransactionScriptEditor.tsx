'use client';

/**
 * 事务接口编辑器（016，US1）：步骤表格 + 参数声明 + 输出步骤/输出列。
 *
 * 口径（contracts/rest-api.md §2）：
 * - 每步「一条语句」，`op` 必须与语句类型一致（后端用 sqlglot 判定，这里只负责把选择传下去）；
 * - 写步骤必填「期望影响行数」、守卫查询必填「期望返回行数」，默认都是 1——
 *   后端不做隐式缺省，留空会在创建期 400；
 * - 输出步骤为写步骤时可省略输出列（等价 `affected_rows`），为查询步骤时必须手工声明；
 * - 破坏性提示常驻可见（章程 V：写操作必须让用户看见风险，不能只在 toast 里闪过）。
 *
 * 内部状态即真源，父组件通过 `onChange` 拿最新草稿（与 `SqlQueryEditor` 同一范式）。
 */
import { useEffect, useMemo, useRef, useState } from 'react';
import { Alert, Button, Input, InputNumber, Select } from 'antd';
import type { SqlColumn, TableInfo } from '@/api/database-connections';
import { PARAM_TYPES, formatParamsText, parseParamsText } from './sql-query';
import {
  AFFECTED_ROWS_COLUMN,
  STEP_LABELS,
  SCRIPT_OPS,
  defaultScriptToolName,
  defaultStep,
  isWriteStep,
  withStepOp,
  type ScriptDraft,
  type ScriptStepDraft,
} from './transaction-script';

interface Props {
  tables: TableInfo[];
  /** 该连接下已存在的接口名：默认名避重 + 重名提示（同名保存即覆盖） */
  existingNames: string[];
  onChange: (draft: ScriptDraft) => void;
  /** 编辑模式回显草稿（缺省=新建） */
  initialDraft?: ScriptDraft | null;
  /** 编辑模式锁定工具名（避免改名导致映射失效） */
  lockName?: boolean;
}

const { TextArea } = Input;
// 走 CSS 变量而不是字面色值：与 tailwind 的 text-muted 同源，改 token 时不会漏改这里
const MUTED = { fontSize: 12, color: 'var(--text-muted)' } as const;
const INPUT_STYLE = { width: '100%' } as const;

export default function TransactionScriptEditor({
  tables, existingNames, onChange, initialDraft, lockName = false,
}: Props) {
  const initial = initialDraft ?? null;
  const [toolName, setToolName] = useState(() => initial?.toolName ?? defaultScriptToolName(existingNames));
  const autoToolName = useRef(defaultScriptToolName(existingNames));
  const [title, setTitle] = useState(() => initial?.title ?? '');
  const [selectedTables, setSelectedTables] = useState<string[]>(() => (initial?.tables ?? []));
  const [paramsText, setParamsText] = useState(() => formatParamsText(initial?.params ?? []));
  const [steps, setSteps] = useState<ScriptStepDraft[]>(() => (
    initial?.steps?.length ? initial.steps : [defaultStep('update')]
  ));
  const [outputStep, setOutputStep] = useState(() => initial?.outputStep ?? 1);
  const [columns, setColumns] = useState<SqlColumn[]>(() => (initial?.outputColumns ?? []));

  const parsed = useMemo(() => parseParamsText(paramsText), [paramsText]);

  // 默认名跟随已有接口变化；用户手改（或编辑锁定）后不再覆盖
  useEffect(() => {
    if (lockName) return;
    const next = defaultScriptToolName(existingNames);
    if (toolName === autoToolName.current) setToolName(next);
    autoToolName.current = next;
  }, [existingNames, toolName, lockName]);

  // 步骤增删后输出步骤可能越界：收敛到最后一步
  useEffect(() => {
    setOutputStep(current => (current > steps.length ? Math.max(steps.length, 1) : current));
  }, [steps.length]);

  useEffect(() => {
    onChange({
      toolName,
      title,
      tables: selectedTables,
      params: parsed.params,
      steps,
      outputStep,
      outputColumns: columns,
    });
  }, [onChange, toolName, title, selectedTables, parsed, steps, outputStep, columns]);

  const updateStep = (index: number, patch: Partial<ScriptStepDraft>) => {
    setSteps(prev => prev.map((step, i) => (i === index ? { ...step, ...patch } : step)));
  };

  /** 换类型必须整体替换步骤：合并会留下另一侧的期望字段（写步骤残留 expect_affected） */
  const changeStepOp = (index: number, op: ScriptStepDraft['op']) => {
    setSteps(prev => prev.map((step, i) => (i === index ? withStepOp(step, op) : step)));
  };

  const moveStep = (index: number, delta: number) => {
    const target = index + delta;
    if (target < 0 || target >= steps.length) return;
    setSteps(prev => {
      const next = [...prev];
      [next[index], next[target]] = [next[target], next[index]];
      return next;
    });
    // 输出步骤跟着被移动的那一步走，避免「移动后输出对象悄悄变了」
    setOutputStep(current => {
      if (current === index + 1) return target + 1;
      if (current === target + 1) return index + 1;
      return current;
    });
  };

  const removeStep = (index: number) => {
    setSteps(prev => prev.filter((_, i) => i !== index));
  };

  const updateColumn = (index: number, patch: Partial<SqlColumn>) => {
    setColumns(prev => prev.map((column, i) => (i === index ? { ...column, ...patch } : column)));
  };

  const outputIsWrite = isWriteStep(steps[outputStep - 1]?.op ?? 'update');
  const tableOptions = tables.map(item => ({ label: item.name, value: item.name }));

  return (
    <div className="space-y-3">
      <Alert
        type="warning"
        showIcon
        message="事务会执行写操作：任一步失败（含期望行数不符）整体回滚，请使用具备写权限的数据库账号。"
      />

      <div className="flex gap-2">
        <div className="flex-1">
          <span style={MUTED}>接口名（工具名）</span>
          <Input value={toolName} onChange={e => setToolName(e.target.value)}
            disabled={lockName}
            aria-label="事务接口名" placeholder="tx_xxx" />
        </div>
        <div className="flex-1">
          <span style={MUTED}>标题（缺省「自定义事务」）</span>
          <Input value={title} onChange={e => setTitle(e.target.value)} aria-label="事务标题" />
        </div>
      </div>

      <div>
        <span style={MUTED}>涉及表（步骤语句只允许引用这些表）</span>
        <Select
          mode="multiple"
          value={selectedTables}
          onChange={setSelectedTables}
          options={tableOptions}
          style={INPUT_STYLE}
          popupClassName="!bg-dark-card"
          placeholder="选择本次事务涉及的表"
          aria-label="涉及表"
        />
      </div>

      <div>
        <span style={MUTED}>参数声明（一行一个：name:type[:required]）</span>
        <TextArea
          value={paramsText}
          onChange={e => setParamsText(e.target.value)}
          rows={3}
          placeholder={'materialId:string:required\nqty:number:required'}
          aria-label="事务参数声明"
        />
        {parsed.error && <p style={MUTED}>{parsed.error}</p>}
      </div>

      <div>
        <div className="flex items-center justify-between">
          <span style={MUTED}>步骤（按顺序执行，最多 20 步）</span>
          <Button size="small" onClick={() => setSteps(prev => [...prev, defaultStep('update')])}
            aria-label="新增步骤">
            新增步骤
          </Button>
        </div>
        <div className="space-y-2 mt-1">
          {steps.map((step, index) => (
            <div key={index} className="border border-dark-border rounded-lg p-2 space-y-1">
              <div className="flex items-center gap-2">
                <span style={MUTED}>第 {index + 1} 步</span>
                <Select
                  size="small"
                  value={step.op}
                  onChange={(value) => changeStepOp(index, value)}
                  options={SCRIPT_OPS.map(op => ({ label: STEP_LABELS[op], value: op }))}
                  style={{ width: 110 }}
                  popupClassName="!bg-dark-card"
                  aria-label={`第 ${index + 1} 步操作`}
                />
                <InputNumber
                  size="small"
                  min={0}
                  precision={0}
                  value={isWriteStep(step.op) ? step.expectAffected : step.expectRows}
                  onChange={value => updateStep(index,
                    isWriteStep(step.op)
                      ? { expectAffected: value ?? undefined }
                      : { expectRows: value ?? undefined })}
                  aria-label={isWriteStep(step.op)
                    ? `第 ${index + 1} 步期望影响行数`
                    : `第 ${index + 1} 步期望返回行数`}
                />
                <span style={MUTED}>{isWriteStep(step.op) ? '期望影响行数' : '期望返回行数（0=必须不存在）'}</span>
                <span className="flex-1" />
                <Button size="small" type="text" disabled={index === 0}
                  onClick={() => moveStep(index, -1)} aria-label={`上移第 ${index + 1} 步`}>↑</Button>
                <Button size="small" type="text" disabled={index === steps.length - 1}
                  onClick={() => moveStep(index, 1)} aria-label={`下移第 ${index + 1} 步`}>↓</Button>
                <Button size="small" type="text" danger disabled={steps.length === 1}
                  onClick={() => removeStep(index)} aria-label={`删除第 ${index + 1} 步`}>删除</Button>
              </div>
              <TextArea
                value={step.statement}
                onChange={e => updateStep(index, { statement: e.target.value })}
                rows={2}
                placeholder="单条 SQL，用 :name 引用参数"
                aria-label={`第 ${index + 1} 步语句`}
              />
            </div>
          ))}
        </div>
      </div>

      <div className="flex gap-2 items-start">
        <div style={{ width: 200 }}>
          <span style={MUTED}>输出步骤</span>
          <Select
            value={outputStep}
            onChange={setOutputStep}
            options={steps.map((step, index) => ({
              label: `第 ${index + 1} 步（${STEP_LABELS[step.op]}）`,
              value: index + 1,
            }))}
            style={INPUT_STYLE}
            popupClassName="!bg-dark-card"
            aria-label="输出步骤"
          />
        </div>
        <div className="flex-1">
          {outputIsWrite ? (
            <p style={{ ...MUTED, marginTop: 22 }}>
              写步骤默认输出 affected_rows（{AFFECTED_ROWS_COLUMN.name}: {AFFECTED_ROWS_COLUMN.type}），无需手工声明
            </p>
          ) : (
            <div>
              <div className="flex items-center justify-between">
                <span style={MUTED}>输出列（查询步骤必填）</span>
                <Button size="small" onClick={() => setColumns(prev => [...prev, { name: '', type: 'string' }])}
                  aria-label="新增输出列">
                  新增输出列
                </Button>
              </div>
              {columns.map((column, index) => (
                <div key={index} className="flex gap-1 mt-1">
                  <Input size="small" value={column.name} placeholder="列名"
                    onChange={e => updateColumn(index, { name: e.target.value })}
                    aria-label={`输出列 ${index + 1} 名称`} />
                  <Select
                    size="small"
                    value={column.type}
                    onChange={value => updateColumn(index, { type: value })}
                    options={PARAM_TYPES.map(type => ({ label: type, value: type }))}
                    style={{ width: 120 }}
                    popupClassName="!bg-dark-card"
                    aria-label={`输出列 ${index + 1} 类型`}
                  />
                  <Button size="small" type="text" danger
                    onClick={() => setColumns(prev => prev.filter((_, i) => i !== index))}
                    aria-label={`删除输出列 ${index + 1}`}>删除</Button>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
