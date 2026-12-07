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
import { useEffect, useMemo, useState } from 'react';
import { Button, Input, Select, Tag, message } from 'antd';
import type {
  DatabaseConnection,
  SqlColumn,
  TableInfo,
} from '@/api/database-connections';
import { generateCustomSql, probeCustomSql, validateCustomSql } from '@/api/database-connections';
import { errorText } from './connection-form';
import {
  PARAM_TYPES,
  parseParamsText,
  parseSampleValues,
  sqlPayload,
  type CustomDraft,
} from './sql-query';

interface Props {
  connection: DatabaseConnection;
  tables: TableInfo[];
  onChange: (draft: CustomDraft) => void;
}

const { TextArea } = Input;

export default function SqlQueryEditor({ connection, tables, onChange }: Props) {
  const [selectedTables, setSelectedTables] = useState<string[]>([]);
  const [description, setDescription] = useState('');
  const [statement, setStatement] = useState('');
  const [paramsText, setParamsText] = useState('');
  const [samplesText, setSamplesText] = useState('');
  const [columns, setColumns] = useState<SqlColumn[]>([]);
  const [validating, setValidating] = useState(false);
  const [probing, setProbing] = useState(false);
  const [generating, setGenerating] = useState(false);

  const parsedParams = useMemo(() => parseParamsText(paramsText), [paramsText]);
  const parsedSamples = useMemo(() => parseSampleValues(samplesText), [samplesText]);

  useEffect(() => {
    onChange({
      tables: selectedTables,
      statement,
      params: parsedParams.params,
      requireAny: parsedParams.requireAny,
      sampleValues: parsedSamples.values,
      outputColumns: columns,
    });
  }, [onChange, selectedTables, statement, parsedParams, parsedSamples, columns]);

  const tableOptions = tables.map(item => ({ label: item.name, value: item.name }));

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

      <div>
        <span className="text-text-muted text-xs">SQL（只允许单条 SELECT，参数写成 :name）</span>
        <TextArea
          value={statement}
          onChange={e => setStatement(e.target.value)}
          rows={6}
          spellCheck={false}
          placeholder="SELECT rawMaterialName, SUM(arrivalQuantity) AS qty FROM purchase_record WHERE createdAt >= :startDate GROUP BY rawMaterialName LIMIT 100"
          aria-label="SQL 语句"
          className="bg-dark-bg border-dark-border text-text-primary font-mono"
        />
      </div>

      <div className="flex gap-2">
        <div className="flex-1">
          <span className="text-text-muted text-xs">参数声明（一行一条：name:type[:required]）</span>
          <TextArea
            value={paramsText}
            onChange={e => setParamsText(e.target.value)}
            rows={4}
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
        </div>
        <div className="flex-1">
          <span className="text-text-muted text-xs">示例值（探测输出用，JSON 对象）</span>
          <TextArea
            value={samplesText}
            onChange={e => setSamplesText(e.target.value)}
            rows={3}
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

      <div>
        <span className="text-text-muted text-xs">输出列（{columns.length}）</span>
        <div className="flex flex-wrap gap-1 mt-1">
          {columns.length === 0
            ? <span className="text-text-muted text-xs">尚未探测：保存前必须探测成功或手工声明</span>
            : columns.map(column => (
              <Tag key={column.name}>{`${column.name}: ${column.type}`}</Tag>
            ))}
        </div>
      </div>
    </div>
  );
}
