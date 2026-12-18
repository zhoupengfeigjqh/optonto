'use client';

/**
 * 「新建接口」弹窗（013，US1/US3）：选表 → 勾操作 → 选字段 → 预览 → 保存。
 *
 * 口径（contracts/rest-api.md §3/§4）：
 * - ops 缺省即「全部字段」：字段选择留空就交给后端默认，不逼用户逐个勾；
 * - 视图只能查、无主键不能改删：入口直接禁用并给出原因，不让用户点到 400 才知道；
 * - 预览只读（不落盘、不重启）；冲突要显式「覆盖」，默认不覆盖；
 * - 保存后 business-mcp 会重启，失败不回滚文件——重启结果原样提示（含日志指引）；
 * - 自定义 SQL / 自定义事务仅在连接开启 `allow_custom_sql` 时出现（013 FR-030、016 FR-021）；
 * - 三种模式互斥，载荷组装在 `interface-payload.ts`（弹窗只留状态与交互）。
 *
 * 未选表 / 未选操作时保存禁用，且禁用原因可见（章程 IV：不静默失效）。
 */
import { useCallback, useEffect, useMemo, useState } from 'react';
import { Button, Checkbox, Input, Modal, Select, message } from 'antd';
import type {
  DatabaseConnection,
  DatabaseInterface,
  InterfaceCreatePayload,
  InterfaceOp,
  InterfacePreview,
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
import InterfaceModeSelector, { type InterfaceMode } from './InterfaceModeSelector';
import TransactionScriptEditor from './TransactionScriptEditor';
import { buildCustomPayload, buildScriptPayload, buildTablePayload } from './interface-payload';
import type { CustomDraft } from './sql-query';
import type { ScriptDraft } from './transaction-script';
import InterfacePreviewPanel from './InterfacePreviewPanel';
import QueryOptionsFields from './QueryOptionsFields';
import { customEditDraft, scriptEditDraft, tableEditState } from './interface-edit';
import {
  EMPTY_FIELDS, FIELD_LABELS, OP_LABELS, OP_ORDER,
  type FieldState, type RequireMode,
} from './interface-options';

interface Props {
  conn: DatabaseConnection | null;
  open: boolean;
  onClose: () => void;
  /** 保存成功（容器刷新列表与计数） */
  onCreated: () => void;
  /** 编辑目标（非空 = 编辑模式：回显原配置、锁定工具名、覆盖保存） */
  editTarget?: DatabaseInterface | null;
}

export default function CreateInterfacesModal({
  conn, open, onClose, onCreated, editTarget = null,
}: Props) {
  const isEdit = Boolean(editTarget);
  const [tables, setTables] = useState<TableInfo[]>([]);
  const [tablesLoading, setTablesLoading] = useState(false);
  const [table, setTable] = useState('');
  const [schema, setSchema] = useState<TableSchema | null>(null);
  const [schemaLoading, setSchemaLoading] = useState(false);
  const [ops, setOps] = useState<InterfaceOp[]>(['query']);
  const [fields, setFields] = useState<FieldState>(EMPTY_FIELDS);
  const [requireMode, setRequireMode] = useState<RequireMode>('none');
  const [queryFuzzy, setQueryFuzzy] = useState(false);
  const [tableTitle, setTableTitle] = useState('');
  /** 三种模式互斥：`none` = 原有表操作流程（016） */
  const [editorMode, setEditorMode] = useState<InterfaceMode>('none');
  const [customDraft, setCustomDraft] = useState<CustomDraft | null>(null);
  const [scriptDraft, setScriptDraft] = useState<ScriptDraft | null>(null);
  /** 该连接下已有的接口名：自定义 SQL 的默认名避重 + 重名提示 */
  const [existingNames, setExistingNames] = useState<string[]>([]);
  const [preview, setPreview] = useState<InterfacePreview | null>(null);
  const [previewing, setPreviewing] = useState(false);
  const [saving, setSaving] = useState(false);

  // 编辑回显草稿从目标同步推导（不依赖渲染后的 effect）；子编辑器按打开态换 key 强制重挂载
  const editCustomDraft = useMemo(
    () => (editTarget ? customEditDraft(editTarget) : null), [editTarget],
  );
  const editScriptDraft = useMemo(
    () => (editTarget ? scriptEditDraft(editTarget) : null), [editTarget],
  );
  const editTable = useMemo(
    () => (editTarget ? tableEditState(editTarget) : null), [editTarget],
  );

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

  // 打开即重置：取消不落任何状态（与连接弹窗同一口径）；编辑模式按目标回显原配置
  useEffect(() => {
    if (!open || !conn) return;
    setTables([]);
    setTable('');
    setSchema(null);
    setOps(['query']);
    setFields(EMPTY_FIELDS);
    setRequireMode('none');
    setQueryFuzzy(false);
    setTableTitle('');
    setEditorMode('none');
    setCustomDraft(null);
    setScriptDraft(null);
    setExistingNames([]);
    setPreview(null);
    setPreviewing(false);
    setSaving(false);
    if (editTarget?.mode === 'custom' && editCustomDraft) {
      setEditorMode('custom');
      setCustomDraft(editCustomDraft);
      return;
    }
    if (editTarget?.mode === 'script' && editScriptDraft) {
      setEditorMode('script');
      setScriptDraft(editScriptDraft);
      return;
    }
    if (editTable) {
      setTable(editTable.table);
      setOps([editTable.op]);
      setFields(editTable.fields);
      setRequireMode(editTable.requireMode);
      setQueryFuzzy(editTable.fuzzy);
      setTableTitle(editTable.title);
    }
  }, [open, conn, editTarget, editCustomDraft, editScriptDraft, editTable]);

  // 编辑表模式：打开时自动加载原表结构（过滤/返回字段选项依赖它）
  useEffect(() => {
    if (!open || !conn || !editTable) return;
    void loadSchema(editTable.table);
  }, [open, conn, editTable, loadSchema]);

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

  const handleTableChange = (value: string) => {
    if (isEdit) return;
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
    if (isEdit) return;
    setOps(next);
    setPreview(null);
  };

  const setField = (op: InterfaceOp, key: 'params' | 'output', value: string[]) => {
    setFields(prev => ({ ...prev, [op]: { ...prev[op], [key]: value } }));
    setPreview(null);
  };

  /** 切换模式时清空另一模式的草稿：避免「切走再切回」拿到上一次的残留 */
  const handleModeChange = (mode: InterfaceMode) => {
    if (isEdit) return;
    setEditorMode(mode);
    setPreview(null);
    if (mode !== 'custom') setCustomDraft(null);
    if (mode !== 'script') setScriptDraft(null);
  };

  // 回调保持稳定：子编辑器 effect 依赖 onChange，每次渲染换函数会反复上报草稿
  const handleCustomChange = useCallback((draft: CustomDraft) => {
    setCustomDraft(draft);
    setPreview(null);
  }, []);
  const handleScriptChange = useCallback((draft: ScriptDraft) => {
    setScriptDraft(draft);
    setPreview(null);
  }, []);

  const buildPayload = (): { payload: InterfaceCreatePayload | null; error: string | null } => {
    // 编辑模式固定覆盖同名接口；新建由预览冲突决定，三种模式同口径
    const overwrite = isEdit || (preview?.conflicts.length ?? 0) > 0;
    if (editorMode === 'custom') return buildCustomPayload({ draft: customDraft, overwrite });
    if (editorMode === 'script') return buildScriptPayload({ draft: scriptDraft, overwrite });
    return buildTablePayload({
      schemaTable: schema?.table ?? null,
      ops,
      fields,
      requireMode,
      fuzzy: queryFuzzy,
      overwrite,
      identity: isEdit && editTarget ? { tool_name: editTarget.name, title: tableTitle } : undefined,
    });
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
    const writeOps = editorMode === 'none' ? ops.filter(op => op !== 'query') : [];
    const destructive = editorMode === 'script' || writeOps.length > 0;
    if (destructive) {
      Modal.confirm({
        title: <span style={{ color: '#fff' }}>{isEdit ? '确认保存接口修改？' : '确认生成写接口？'}</span>,
        content: (
          <span style={{ color: '#fff' }}>
            {isEdit && '保存将覆盖同名接口并重启 business-mcp。'}
            {editorMode === 'script'
              ? '该事务接口按步骤顺序执行写操作，任一步失败（含期望行数不符）整体回滚。'
              : `该接口会写入业务数据（${writeOps.map(op => OP_LABELS[op]).join('、')}），`}
            {isEdit ? '修改后的配置将生效。' : '发布后经映射即可被 Agent 调用。'}
          </span>
        ),
        okText: isEdit ? '确认保存' : '确认生成',
        cancelText: '取消',
        okButtonProps: { danger: true },
        onOk: () => submit(payload),
      });
      return;
    }
    void submit(payload);
  };

  const { payload: built, error: buildError } = buildPayload();
  const reason = editorMode === 'none'
    ? (!schema ? '请先选择数据表' : (ops.length === 0 ? '请至少选择一个操作' : null))
    : null;

  return (
    <Modal
      title={editTarget ? `编辑数据库接口 - ${editTarget.name}` : (conn ? `新建数据库接口 - ${conn.name}` : '新建数据库接口')}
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
          {isEdit ? '保存修改' : (preview && preview.conflicts.length > 0 ? '覆盖并保存' : '保存')}
        </Button>,
      ]}
      forceRender
    >
      <div className="space-y-3">
        {!isEdit && (
          <InterfaceModeSelector
            allowCustomSql={Boolean(conn?.allow_custom_sql)}
            value={editorMode}
            onChange={handleModeChange}
          />
        )}

        {editorMode === 'custom' ? (
          conn && (
            <SqlQueryEditor
              key={`custom-${open ? (editTarget?.name ?? 'new') : 'closed'}`}
              connection={conn}
              tables={tables}
              existingNames={existingNames}
              initialDraft={editCustomDraft}
              lockName={isEdit}
              // 改内容即失效预览：否则「预览时无冲突 → 改成已存在的名字 → 保存」会按 overwrite=false 撞 409
              onChange={handleCustomChange}
            />
          )
        ) : editorMode === 'script' ? (
          conn && (
            <TransactionScriptEditor
              key={`script-${open ? (editTarget?.name ?? 'new') : 'closed'}`}
              tables={tables}
              existingNames={existingNames}
              initialDraft={editScriptDraft}
              lockName={isEdit}
              onChange={handleScriptChange}
            />
          )
        ) : (
          <>
            {isEdit && (
              <div className="flex gap-2">
                <div className="flex-1">
                  <span className="text-text-muted text-xs">接口名（工具名，编辑时不可修改）</span>
                  <Input
                    value={editTarget?.name ?? ''}
                    disabled
                    aria-label="接口名"
                    className="bg-dark-bg border-dark-border text-text-primary font-mono"
                  />
                </div>
                <div className="flex-1">
                  <span className="text-text-muted text-xs">标题</span>
                  <Input
                    value={tableTitle}
                    onChange={e => { setTableTitle(e.target.value); setPreview(null); }}
                    placeholder="接口标题"
                    aria-label="接口标题"
                    className="bg-dark-bg border-dark-border text-text-primary"
                  />
                </div>
              </div>
            )}

            <div>
              <span className="text-text-muted text-xs">数据表</span>
              <Select
                value={table || undefined}
                onChange={handleTableChange}
                disabled={isEdit}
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
                    disabled: isEdit || (opDisabled(op) !== null && !ops.includes(op)),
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
                </div>
              );
            })}

            {ops.includes('query') && (
              <QueryOptionsFields
                requireMode={requireMode}
                hasFilterFields={fields.query.params.length > 0}
                fuzzy={queryFuzzy}
                onRequireModeChange={value => { setRequireMode(value); setPreview(null); }}
                onFuzzyChange={value => { setQueryFuzzy(value); setPreview(null); }}
              />
            )}
          </>
        )}

        {reason && <p className="text-text-muted text-xs">{reason}</p>}
        {!reason && buildError && <p className="text-text-muted text-xs">{buildError}</p>}

        {preview && <InterfacePreviewPanel preview={preview} />}
      </div>
    </Modal>
  );
}
