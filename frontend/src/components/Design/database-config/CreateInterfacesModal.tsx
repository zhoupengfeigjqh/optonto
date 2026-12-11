'use client';

/**
 * 「新建接口」弹窗（013，US1/US3）：选表 → 勾操作 → 选字段 → 预览 → 保存。
 *
 * 口径（contracts/rest-api.md §3/§4）：
 * - ops 缺省即「全部字段」：字段选择留空就交给后端默认，不逼用户逐个勾；
 * - 视图只能查、无主键不能改删：入口直接禁用并给出原因，不让用户点到 400 才知道；
 * - 预览只读（不落盘、不重启）；冲突要显式「覆盖」，默认不覆盖；
 * - 保存后 business-mcp 会重启，失败不回滚文件——重启结果原样提示（含日志指引）；
 * - 自定义 SQL 仅在连接开启 `allow_custom_sql` 时出现（FR-030）。
 *
 * 未选表 / 未选操作时保存禁用，且禁用原因可见（章程 IV：不静默失效）。
 */
import { useCallback, useEffect, useMemo, useState } from 'react';
import { Button, Checkbox, Modal, Select, Tag, message } from 'antd';
import type {
  DatabaseConnection,
  InterfaceCreatePayload,
  InterfaceOp,
  InterfacePreview,
  OpInput,
  TableInfo,
  TableSchema,
} from '@/api/database-connections';
import {
  createInterfaces,
  getTableSchema,
  listInterfaces,
  listTables,
  previewInterfaces,
} from '@/api/database-connections';
import { errorText } from './connection-form';
import SqlQueryEditor from './SqlQueryEditor';
import { buildCustomOp, type CustomDraft } from './sql-query';
import { summarizeInputSchema, describeRequirement } from './interface-schema-view';

const OP_ORDER: InterfaceOp[] = ['query', 'create', 'update', 'delete'];
const OP_LABELS: Record<InterfaceOp, string> = {
  query: '查询', create: '新增', update: '修改', delete: '删除',
};

/** 查询入参必填方式（and / or）：none=全部可选，all=全部必传，any=至少传一个 */
type RequireMode = 'none' | 'all' | 'any';
const REQUIRE_OPTIONS: { label: string; value: RequireMode }[] = [
  { label: '全部可选', value: 'none' },
  { label: '全部必传（and）', value: 'all' },
  { label: '至少传一个（or）', value: 'any' },
];
/** 每类操作需要选的两组字段（label 随操作变化；delete 不需要） */
const FIELD_LABELS: Record<InterfaceOp, { params: string; output: string } | null> = {
  query: { params: '过滤字段（可空=全部可选）', output: '返回字段（缺省=全列）' },
  create: { params: '写入字段（缺省=全部可写列）', output: '返回字段（留空只返回影响行数）' },
  update: { params: '可改字段（缺省=全部非主键列）', output: '' },
  delete: null,
};

interface Props {
  conn: DatabaseConnection | null;
  open: boolean;
  onClose: () => void;
  /** 保存成功（容器刷新列表与计数） */
  onCreated: () => void;
}

type FieldState = Record<InterfaceOp, { params: string[]; output: string[] }>;

const EMPTY_FIELDS: FieldState = {
  query: { params: [], output: [] },
  create: { params: [], output: [] },
  update: { params: [], output: [] },
  delete: { params: [], output: [] },
};

export default function CreateInterfacesModal({ conn, open, onClose, onCreated }: Props) {
  const [tables, setTables] = useState<TableInfo[]>([]);
  const [tablesLoading, setTablesLoading] = useState(false);
  const [table, setTable] = useState('');
  const [schema, setSchema] = useState<TableSchema | null>(null);
  const [schemaLoading, setSchemaLoading] = useState(false);
  const [ops, setOps] = useState<InterfaceOp[]>(['query']);
  const [fields, setFields] = useState<FieldState>(EMPTY_FIELDS);
  const [requireMode, setRequireMode] = useState<RequireMode>('none');
  const [customMode, setCustomMode] = useState(false);
  const [customDraft, setCustomDraft] = useState<CustomDraft | null>(null);
  /** 该连接下已有的接口名：自定义 SQL 的默认名避重 + 重名提示 */
  const [existingNames, setExistingNames] = useState<string[]>([]);
  const [preview, setPreview] = useState<InterfacePreview | null>(null);
  const [previewing, setPreviewing] = useState(false);
  const [saving, setSaving] = useState(false);

  // 打开即重置：取消不落任何状态（与连接弹窗同一口径）
  useEffect(() => {
    if (!open || !conn) return;
    setTables([]);
    setTable('');
    setSchema(null);
    setOps(['query']);
    setFields(EMPTY_FIELDS);
    setRequireMode('none');
    setCustomMode(false);
    setCustomDraft(null);
    setExistingNames([]);
    setPreview(null);
    setPreviewing(false);
    setSaving(false);
  }, [open, conn]);

  useEffect(() => {
    if (!open || !conn) return;
    let cancelled = false;
    setTablesLoading(true);
    listTables(conn.name)
      .then(result => { if (!cancelled) setTables(result.tables); })
      .catch(e => { if (!cancelled) message.error(errorText(e)); })
      .finally(() => { if (!cancelled) setTablesLoading(false); });
    // 已有接口名只为「自定义 SQL 默认名避重」服务：取不到就退回空列表（不阻断建接口）
    listInterfaces(conn.name)
      .then(result => { if (!cancelled) setExistingNames(result.interfaces.map(item => item.name)); })
      .catch(() => { if (!cancelled) setExistingNames([]); });
    return () => { cancelled = true; };
  }, [open, conn]);

  const loadSchema = useCallback(async (target: string) => {
    if (!conn || !target) {
      setSchema(null);
      return;
    }
    setSchemaLoading(true);
    setPreview(null);
    try {
      setSchema(await getTableSchema(conn.name, target));
    } catch (e) {
      setSchema(null);
      message.error(errorText(e));
    } finally {
      setSchemaLoading(false);
    }
  }, [conn]);

  const handleTableChange = (value: string) => {
    setTable(value);
    setFields(EMPTY_FIELDS);
    setRequireMode('none');
    setPreview(null);
    void loadSchema(value);
  };

  const isView = schema?.type === 'VIEW';
  const hasPk = (schema?.columns ?? []).some(column => column.column_key === 'PRI');
  const columnOptions = useMemo(
    () => (schema?.columns ?? []).map(column => ({ label: column.name, value: column.name })),
    [schema],
  );

  const opDisabled = (op: InterfaceOp): string | null => {
    if (isView) return '视图只能生成查询接口';
    // 新增不需要主键定位；只有修改/删除要按主键命中行（FR-005）
    if (op === 'query' || op === 'create') return null;
    if (!hasPk) return '表无主键，无法安全定位行';
    return null;
  };

  const toggleOp = (next: InterfaceOp[]) => {
    setOps(next);
    setPreview(null);
  };

  const setField = (op: InterfaceOp, key: 'params' | 'output', value: string[]) => {
    setFields(prev => ({ ...prev, [op]: { ...prev[op], [key]: value } }));
    setPreview(null);
  };

  const buildPayload = (): { payload: InterfaceCreatePayload | null; error: string | null } => {
    if (customMode) {
      if (!customDraft) return { payload: null, error: '请填写自定义 SQL' };
      const { op, error } = buildCustomOp(customDraft);
      if (!op) return { payload: null, error };
      return { payload: { ops: [op], overwrite: (preview?.conflicts.length ?? 0) > 0 }, error: null };
    }
    if (!schema) return { payload: null, error: '请先选择数据表' };
    if (ops.length === 0) return { payload: null, error: '请至少选择一个操作' };

    const list: OpInput[] = ops.map(op => {
      const item: OpInput = { op };
      const picked = fields[op];
      if (picked.params.length > 0) item.params = picked.params;
      if (picked.output.length > 0) item.output_fields = picked.output;
      // 查询入参必填方式：只在选了过滤字段且非「全部可选」时下发（缺省即全可选）
      if (op === 'query' && requireMode !== 'none' && picked.params.length > 0) {
        item.require = { mode: requireMode };
      }
      return item;
    });
    return {
      payload: { table: schema.table, ops: list, overwrite: (preview?.conflicts.length ?? 0) > 0 },
      error: null,
    };
  };

  const handlePreview = async () => {
    if (!conn || previewing || saving) return;
    const { payload, error } = buildPayload();
    if (!payload) {
      message.warning(error ?? '请先补全配置');
      return;
    }
    setPreviewing(true);
    try {
      const result = await previewInterfaces(conn.name, payload);
      setPreview(result);
      if (result.conflicts.length > 0) {
        message.warning(`有 ${result.conflicts.length} 个同名接口，保存将覆盖`);
      } else {
        message.success(`已生成 ${result.tools.length} 个接口`);
      }
    } catch (e) {
      message.error(errorText(e));
    } finally {
      setPreviewing(false);
    }
  };

  const submit = async (payload: InterfaceCreatePayload) => {
    if (!conn) return;
    setSaving(true);
    try {
      const result = await createInterfaces(conn.name, payload);
      const created = result.created.length;
      const updated = result.updated.length;
      message.success(`已保存：新增 ${created} 个，覆盖 ${updated} 个`);
      if (!result.restart.running) message.warning(result.restart.message);
      onCreated();
      onClose();
    } catch (e) {
      message.error(errorText(e));
    } finally {
      setSaving(false);
    }
  };

  const handleSave = () => {
    if (!conn || saving || previewing) return;
    const { payload, error } = buildPayload();
    if (!payload) {
      message.warning(error ?? '请先补全配置');
      return;
    }
    // 写操作二次确认（章程 V：破坏性操作必须二次确认）；自定义 SQL 只读，不打扰
    const writeOps = customMode ? [] : ops.filter(op => op !== 'query');
    if (writeOps.length > 0) {
      Modal.confirm({
        title: <span style={{ color: '#fff' }}>确认生成写接口？</span>,
        content: (
          <span style={{ color: '#fff' }}>
            将生成会写入业务数据的接口（{writeOps.map(op => OP_LABELS[op]).join('、')}），
            发布后经映射即可被 Agent 调用。
          </span>
        ),
        okText: '确认生成',
        cancelText: '取消',
        okButtonProps: { danger: true },
        onOk: () => submit(payload),
      });
      return;
    }
    void submit(payload);
  };

  const { payload: built, error: buildError } = buildPayload();
  const reason = customMode ? null : (!schema ? '请先选择数据表' : (ops.length === 0 ? '请至少选择一个操作' : null));

  return (
    <Modal
      title={conn ? `新建数据库接口 - ${conn.name}` : '新建数据库接口'}
      open={open}
      onCancel={onClose}
      width={860}
      footer={[
        <Button key="cancel" onClick={onClose}>取消</Button>,
        <Button key="preview" onClick={handlePreview} loading={previewing} disabled={!built || saving}>
          预览
        </Button>,
        <Button key="save" type="primary" onClick={handleSave} loading={saving}
          disabled={!built || previewing}>
          {preview && preview.conflicts.length > 0 ? '覆盖并保存' : '保存'}
        </Button>,
      ]}
      forceRender
    >
      <div className="space-y-3">
        {conn?.allow_custom_sql && (
          <Checkbox
            checked={customMode}
            style={{ fontSize: 12, color: '#64748b' }}
            onChange={e => { setCustomMode(e.target.checked); setPreview(null); }}
          >
            使用自定义 SQL 查询（不走表字段生成）
          </Checkbox>
        )}

        {customMode ? (
          conn && (
            <SqlQueryEditor
              connection={conn}
              tables={tables}
              existingNames={existingNames}
              onChange={setCustomDraft}
            />
          )
        ) : (
          <>
            <div>
              <span className="text-text-muted text-xs">数据表</span>
              <Select
                value={table || undefined}
                onChange={handleTableChange}
                loading={tablesLoading || schemaLoading}
                showSearch
                optionFilterProp="label"
                options={tables.map(item => ({
                  label: item.type === 'VIEW' ? `${item.name}（视图）` : item.name,
                  value: item.name,
                }))}
                style={{ width: '100%' }}
                popupClassName="!bg-dark-card"
                placeholder="选择要生成接口的表或视图"
                aria-label="数据表"
              />
            </div>

            <div>
              <span className="text-text-muted text-xs">操作（同类接口最多一个）</span>
              <div className="mt-1">
                <Checkbox.Group
                  value={ops}
                  onChange={values => toggleOp(values as InterfaceOp[])}
                  options={OP_ORDER.map(op => ({
                    // 与「查询·过滤字段（可空=全部可选）」等标签同口径：12px / text-muted
                    label: <span style={{ fontSize: 12, color: '#64748b' }}>{OP_LABELS[op]}</span>,
                    value: op,
                    disabled: opDisabled(op) !== null && !ops.includes(op),
                  }))}
                />
              </div>
              {isView && <p className="text-text-muted text-xs">视图只能生成查询接口。</p>}
              {!isView && schema && !hasPk && (
                <p className="text-text-muted text-xs">表无主键：修改/删除接口不可用。</p>
              )}
            </div>

            {ops.filter(op => FIELD_LABELS[op]).map(op => {
              const labels = FIELD_LABELS[op]!;
              return (
                <div key={op} className="flex gap-2">
                  <div className="flex-1">
                    <span className="text-text-muted text-xs">{OP_LABELS[op]}·{labels.params}</span>
                    <Select
                      mode="multiple"
                      value={fields[op].params}
                      onChange={value => setField(op, 'params', value)}
                      options={columnOptions}
                      style={{ width: '100%' }}
                      popupClassName="!bg-dark-card"
                      placeholder="缺省=全部字段"
                      aria-label={`${OP_LABELS[op]}参数字段`}
                    />
                  </div>
                  {labels.output && (
                    <div className="flex-1">
                      <span className="text-text-muted text-xs">{OP_LABELS[op]}·{labels.output}</span>
                      <Select
                        mode="multiple"
                        value={fields[op].output}
                        onChange={value => setField(op, 'output', value)}
                        options={columnOptions}
                        style={{ width: '100%' }}
                        popupClassName="!bg-dark-card"
                        placeholder="缺省=全部字段"
                        aria-label={`${OP_LABELS[op]}返回字段`}
                      />
                    </div>
                  )}
                  {op === 'query' && (
                    <div className="flex-1">
                      <span className="text-text-muted text-xs">查询·必填方式</span>
                      <Select
                        value={requireMode}
                        onChange={value => { setRequireMode(value); setPreview(null); }}
                        options={REQUIRE_OPTIONS}
                        disabled={fields.query.params.length === 0}
                        style={{ width: '100%' }}
                        popupClassName="!bg-dark-card"
                        aria-label="查询必填方式"
                      />
                      <p className="text-text-muted text-xs mt-1">
                        {fields.query.params.length === 0
                          ? '先选过滤字段，再设置必填方式'
                          : requireMode === 'any'
                            ? '所选过滤字段至少需传一个'
                            : requireMode === 'all'
                              ? '所选过滤字段全部必传'
                              : '所选过滤字段均可选'}
                      </p>
                    </div>
                  )}
                </div>
              );
            })}
          </>
        )}

        {reason && <p className="text-text-muted text-xs">{reason}</p>}
        {!reason && buildError && <p className="text-text-muted text-xs">{buildError}</p>}

        {preview && (
          <div className="border border-dark-border rounded-lg p-3 space-y-2">
            {preview.tools.map(tool => {
              const summary = summarizeInputSchema(tool.inputSchema);
              return (
                <div key={tool.name} className="space-y-1">
                  <div className="flex flex-wrap items-center gap-1">
                    <Tag color={preview.conflicts.includes(tool.name) ? 'orange' : 'blue'}>{tool.name}</Tag>
                    <span className="text-text-muted text-xs">{tool.title}</span>
                  </div>
                  {/* 入参可见：必填标红、至少传一个标蓝，保存前就能核对口径 */}
                  <div className="flex flex-wrap gap-1">
                    {summary.params.length === 0 ? (
                      <span className="text-text-muted text-xs">无业务入参</span>
                    ) : (
                      summary.params.map(param => (
                        <Tag
                          key={param.name}
                          color={param.required ? 'red' : param.inAnyGroup ? 'geekblue' : 'default'}
                          className="mb-0.5"
                        >
                          {param.name}
                          <span className="text-text-muted ml-1 text-xs">{param.type}</span>
                        </Tag>
                      ))
                    )}
                  </div>
                  <p className="text-text-muted text-xs">{describeRequirement(summary)}</p>
                </div>
              );
            })}
            {preview.conflicts.length > 0 && (
              <p className="text-text-muted text-xs">
                同名接口：{preview.conflicts.join('、')}（保存会覆盖，工具名与描述以本次为准）
              </p>
            )}
            {preview.warnings.map(item => (
              <p key={item} className="text-text-muted text-xs">{item}</p>
            ))}
          </div>
        )}
      </div>
    </Modal>
  );
}
