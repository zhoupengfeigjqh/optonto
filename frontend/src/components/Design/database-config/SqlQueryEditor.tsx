'use client';

/**
 * 自定义 SQL 编辑器（013，US3）：写语句 → 校验 → 探测输出 → AI 生成。
 *
 * 口径（contracts/rest-api.md §8）：
 * - 校验与探测**不落盘、不重启**，只是把结果回填到编辑器；保存仍走「生成接口」；
 * - 参数一行一条（`name:type[:required]`）：未声明类型的参数会被后端拒绝，这里先解析再提示；
 * - AI 生成只填语句不保存（生成失败 503/504 直接透传后端文案），生成的语句同样要过校验；
 * - 手工声明是兜底：探测失败（无示例值/驱动拿不到列）时仍可继续。
 *
 * 内部状态即真源，父组件通过 `onChange` 拿最新草稿（避免受控值双向同步的抖动）。
 */
import { useEffect, useMemo, useRef, useState } from 'react';
import { Alert, Button, Input, Select, message } from 'antd';
import type {
  DatabaseConnection,
  SqlColumn,
  TableInfo,
} from '@/api/database-connections';
import { generateCustomSql, probeCustomSql, validateCustomSql } from '@/api/database-connections';
import { errorText } from './connection-form';
import {
  PARAM_TYPES,
  TOOL_NAME_RE,
  defaultToolName,
  formatParamsText,
  parseParamsText,
  parseSampleValues,
  sqlPayload,
  type CustomDraft,
} from './sql-query';
import SqlCodeArea from './sql-highlight';
import { QueryFuzzyOption } from './QueryOptionsFields';

interface Props {
  connection: DatabaseConnection;
  tables: TableInfo[];
  /** 该连接下已存在的接口名：用于默认名避重 + 重名提示（同名保存即覆盖） */
  existingNames: string[];
  onChange: (draft: CustomDraft) => void;
  /** 编辑模式回显草稿（缺省=新建） */
  initialDraft?: CustomDraft | null;
  /** 编辑模式锁定工具名（避免改名导致映射失效） */
  lockName?: boolean;
}

const { TextArea } = Input;

export default function SqlQueryEditor({
  connection, tables, existingNames, onChange, initialDraft, lockName = false,
}: Props) {
  const initial = initialDraft ?? null;
  const [toolName, setToolName] = useState(() => initial?.toolName ?? defaultToolName(existingNames));
  const autoToolName = useRef(defaultToolName(existingNames));
  const [title, setTitle] = useState(() => initial?.title ?? '');
  const [selectedTables, setSelectedTables] = useState<string[]>(() => (initial?.tables ?? []));
  const [description, setDescription] = useState('');
  const [statement, setStatement] = useState(() => initial?.statement ?? '');
  const [paramsText, setParamsText] = useState(() => formatParamsText(
    initial?.params ?? [], initial?.requireAny ?? [],
  ));
  const [fuzzy, setFuzzy] = useState(() => initial?.fuzzy ?? false);
  const [samplesText, setSamplesText] = useState('');
  const [columns, setColumns] = useState<SqlColumn[]>(() => (initial?.outputColumns ?? []));
  const [validating, setValidating] = useState(false);
  const [probing, setProbing] = useState(false);
  const [generating, setGenerating] = useState(false);
  /** 最近一次校验/探测/生成的警告：toast 一闪而过，这里留成可读的常驻提示 */
  const [notes, setNotes] = useState<string[]>([]);

  const parsedParams = useMemo(() => parseParamsText(paramsText), [paramsText]);
  const parsedSamples = useMemo(() => parseSampleValues(samplesText), [samplesText]);
  const stringParamCount = parsedParams.params.filter(param => param.type === 'string').length;
  const fuzzyAvailable = stringParamCount > 0;

  // 接口名默认值跟随「已有接口」变化，但用户一旦手改（或编辑锁定）就不再覆盖
  useEffect(() => {
    if (lockName) return;
    const next = defaultToolName(existingNames);
    if (toolName === autoToolName.current) setToolName(next);
    autoToolName.current = next;
  }, [existingNames, toolName, lockName]);

  useEffect(() => {
    onChange({
      toolName,
      title,
      tables: selectedTables,
      statement,
      params: parsedParams.params,
      requireAny: parsedParams.requireAny,
      fuzzy,
      sampleValues: parsedSamples.values,
      outputColumns: columns,
    });
  }, [onChange, toolName, title, selectedTables, statement, parsedParams, parsedSamples, fuzzy, columns]);

  const trimmedToolName = toolName.trim();
  const toolNameError = !trimmedToolName
    ? '请填写接口名'
    : (!TOOL_NAME_RE.test(trimmedToolName)
        ? '接口名不合法（只允许字母、数字与下划线，且不以数字开头）'
        : '');
  const toolNameTaken = !toolNameError && !lockName && existingNames.includes(trimmedToolName);

  const tableOptions = tables.map(item => ({ label: item.name, value: item.name }));
  const lineCount = statement ? statement.split('\n').length : 0;

  const handleValidate = async () => {
    if (validating || probing || generating) return;
    if (parsedParams.error) {
      message.warning(parsedParams.error);
      return;
    }
    setValidating(true);
    try {
      const result = await validateCustomSql(connection.name, sqlPayload({
        tables: selectedTables, statement, params: parsedParams.params,
      }));
      const warnings = result.warnings ?? [];
      setNotes(warnings);
      message.success(`校验通过：参数 ${result.params.length} 个`);
      warnings.forEach(item => message.warning(item));
    } catch (e) {
      message.error(errorText(e));
    } finally {
      setValidating(false);
    }
  };

  const handleProbe = async () => {
    if (validating || probing || generating) return;
    if (parsedParams.error) {
      message.warning(parsedParams.error);
      return;
    }
    if (parsedSamples.error) {
      message.warning(parsedSamples.error);
      return;
    }
    setProbing(true);
    try {
      const result = await probeCustomSql(connection.name, {
        ...sqlPayload({ tables: selectedTables, statement, params: parsedParams.params }),
        sample_values: parsedSamples.values,
      });
      setColumns(result.columns);
      setNotes(result.warnings ?? []);
      message.success(`已获取 ${result.columns.length} 个输出列`);
      (result.warnings ?? []).forEach(item => message.warning(item));
    } catch (e) {
      message.error(errorText(e));
    } finally {
      setProbing(false);
    }
  };

  const handleGenerate = async () => {
    if (validating || probing || generating) return;
    if (!description.trim()) {
      message.warning('请先填写查询描述');
      return;
    }
    if (selectedTables.length === 0) {
      message.warning('请至少勾选一张表');
      return;
    }
    setGenerating(true);
    try {
      const result = await generateCustomSql(connection.name, {
        tables: selectedTables,
        description: description.trim(),
      });
      setStatement(result.statement);
      setNotes(result.warnings ?? []);
      message.success('已生成 SQL，请校验后保存');
      (result.warnings ?? []).forEach(item => message.warning(item));
    } catch (e) {
      message.error(errorText(e));
    } finally {
      setGenerating(false);
    }
  };

  const busy = validating || probing || generating;

  return (
    <div className="space-y-3">
      <div className="flex gap-2">
        <div className="flex-1">
          <span className="text-text-muted text-xs">接口名（工具名，同名保存会覆盖已有接口）</span>
          <Input
            value={toolName}
            onChange={e => setToolName(e.target.value)}
            disabled={lockName}
            placeholder="如 query_purchase_summary"
            aria-label="接口名"
            status={toolNameError ? 'error' : undefined}
            className="bg-dark-bg border-dark-border text-text-primary font-mono"
          />
          {toolNameError
            ? <p className="text-red-400 text-xs mt-1">{toolNameError}</p>
            : toolNameTaken
              ? <p className="text-red-400 text-xs mt-1">已存在同名接口：保存会覆盖它（想保留请改名）</p>
              : <p className="text-text-muted text-xs mt-1">发布后 agent 用它调用该接口，建议带上业务语义</p>}
        </div>
        <div className="flex-1">
          <span className="text-text-muted text-xs">标题（缺省「自定义 SQL 查询」）</span>
          <Input
            value={title}
            onChange={e => setTitle(e.target.value)}
            placeholder="如 按原材料汇总到货数量"
            aria-label="查询标题"
            className="bg-dark-bg border-dark-border text-text-primary"
          />
        </div>
      </div>

      <div>
        <span className="text-text-muted text-xs">涉及的库表（必选，用于表白名单与安全判定）</span>
        <Select
          mode="multiple"
          value={selectedTables}
          onChange={setSelectedTables}
          options={tableOptions}
          style={{ width: '100%' }}
          popupClassName="!bg-dark-card"
          placeholder="选择本次查询会读到的表"
          aria-label="自定义 SQL 涉及的库表"
        />
      </div>

      <div>
        <span className="text-text-muted text-xs">用自然语言描述（可选，AI 只填语句不保存）</span>
        <div className="flex gap-2 mt-0.5">
          <Input
            value={description}
            onChange={e => setDescription(e.target.value)}
            placeholder="如：按原材料汇总近 30 天到货数量"
            aria-label="查询描述"
            className="bg-dark-bg border-dark-border text-text-primary"
          />
          <Button onClick={handleGenerate} loading={generating} disabled={validating || probing}>
            AI 生成
          </Button>
        </div>
      </div>

      <div className="rounded-md border border-dark-border bg-dark-bg overflow-hidden focus-within:border-accent-blue">
        <div className="flex items-center justify-between gap-2 px-2 py-1 bg-dark-card border-b border-dark-border">
          <span className="text-text-muted text-xs">SQL（只允许单条 SELECT，参数写成 :name）</span>
          <span className="text-text-muted text-xs font-mono">
            {lineCount} 行 · {statement.length} 字符
            {parsedParams.params.length > 0 ? ` · ${parsedParams.params.length} 个参数` : ''}
          </span>
        </div>
        <SqlCodeArea
          value={statement}
          onChange={setStatement}
          placeholder={'SELECT raw_material_id, SUM(arrival_quantity) AS qty\nFROM purchase_record\nWHERE arrival_time >= :startDate\nGROUP BY raw_material_id\nLIMIT 100'}
          ariaLabel="SQL 语句"
          minRows={8}
          maxRows={20}
        />
      </div>

      <div className="flex gap-2">
        <div className="flex-1">
          <span className="text-text-muted text-xs">参数声明（一行一条：name:type[:required]）</span>
          <TextArea
            value={paramsText}
            onChange={e => setParamsText(e.target.value)}
            autoSize={{ minRows: 4, maxRows: 10 }}
            spellCheck={false}
            placeholder={`startDate:string:required\nkeyword:string\n# any: startDate, keyword`}
            aria-label="参数声明"
            className="bg-dark-bg border-dark-border text-text-primary font-mono"
          />
          <p className="text-text-muted text-xs mt-1">
            类型：{PARAM_TYPES.join(' / ')}；`:required` = 必传，`# any: a, b` = 至少传一个
          </p>
          {parsedParams.requireAny.length > 0 && (
            <p className="text-text-muted text-xs">
              至少传一个：{parsedParams.requireAny.join(' / ')}（语句里请写成
              <code> (:a IS NULL OR col = :a)</code>，未传的参数按 NULL 绑定）
            </p>
          )}
          <div className="mt-2">
            <QueryFuzzyOption
              checked={fuzzy}
              disabled={!fuzzyAvailable}
              hint={fuzzyAvailable
                ? '开启后所有 string 参数按包含匹配（语句中 = 或 LIKE 的 :参数 自动改写；空串跳过），非 string 参数保持精确匹配'
                : '至少声明一个 string 参数后可用'}
              onChange={setFuzzy}
            />
          </div>
        </div>
        <div className="flex-1">
          <span className="text-text-muted text-xs">示例值（探测输出用，JSON 对象）</span>
          <TextArea
            value={samplesText}
            onChange={e => setSamplesText(e.target.value)}
            autoSize={{ minRows: 3, maxRows: 8 }}
            spellCheck={false}
            placeholder={'{"startDate": "2026-01-01"}'}
            aria-label="示例值"
            className="bg-dark-bg border-dark-border text-text-primary font-mono"
          />
        </div>
      </div>

      <div className="flex items-center gap-2">
        <Button onClick={handleValidate} loading={validating} disabled={busy && !validating}>校验</Button>
        <Button onClick={handleProbe} loading={probing} disabled={busy && !probing}>探测输出</Button>
        <span className="text-text-muted text-xs">
          探测只执行 <code>SELECT * FROM (...) LIMIT 0</code>，不取数据
        </span>
      </div>

      {notes.length > 0 && (
        <Alert
          type="warning"
          showIcon
          closable
          onClose={() => setNotes([])}
          message="校验 / 探测提示"
          description={(
            <ul className="m-0 pl-4">
              {notes.map((item, index) => <li key={`${index}-${item}`}>{item}</li>)}
            </ul>
          )}
        />
      )}

      <div aria-label="输出列" className="rounded-md border border-dark-border overflow-hidden">
        <div className="flex items-center justify-between gap-2 px-2 py-1 bg-dark-card">
          <span className="text-text-muted text-xs">输出列（{columns.length}）</span>
          <span className="text-text-muted text-xs">探测结果只读，保存时写入接口声明的输出字段</span>
        </div>
        {columns.length === 0 ? (
          <p className="px-2 py-2 text-text-muted text-xs border-t border-dark-border">
            尚未探测：保存前必须探测成功或手工声明
          </p>
        ) : (
          <div className="max-h-56 overflow-auto border-t border-dark-border">
            {columns.map((column, index) => (
              <div key={column.name}
                className="flex items-center gap-3 px-2 py-1 border-b border-dark-border last:border-b-0 hover:bg-dark-hover">
                <span className="text-text-muted text-xs w-5 shrink-0 text-right tabular-nums">{index + 1}</span>
                <span className="text-text-primary text-xs font-mono flex-1 break-all">{column.name}</span>
                <span className="text-accent-blue text-xs font-mono shrink-0">{column.type}</span>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
