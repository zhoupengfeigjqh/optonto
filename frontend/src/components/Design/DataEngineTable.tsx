'use client';

/**
 * API 映射页（本体行为 → MCP 目标接口 → 字段映射）。
 *
 * 本文件只做三件事：加载数据、编排流程（打开哪个弹窗、保存到哪）、渲染表格与弹窗。
 * 拆分后的职责边界（章程 I：组件化与代码质量）：
 * - `data-engine/data-engine-helpers.ts`：纯判据与表单初值（可直接单测）
 * - `data-engine/TargetConfigModal.tsx`：目标接口设置（自持表单状态 + MCP 服务/工具拉取）
 * - `data-engine/MappingModal.tsx`：输入/输出映射（同构弹窗，两处复用）
 * - `data-engine/ConnectTestModal.tsx`：连接测试
 * - `data-engine/BehaviorEditModal.tsx`：行为参数/返回结构编辑
 * - `data-engine/SmartActionModals.tsx`：智能映射的确认与结论
 */
import { parseFieldMap } from './schema-field';
import type { BehaviorResult, MappingAnalysis } from '@/api/data-engines';
import { errorMessage, isRecord } from '@/lib/values';
import { useCallback, useEffect, useRef, useState } from 'react';
import { Button, Modal, message } from 'antd';
import { EditOutlined, PlayCircleOutlined } from '@ant-design/icons';
import {
  getDataEngines, createDataEngine, updateDataEngine, deleteDataEngine, analyzeMapping, callBehavior,
  getBehaviors, getSecurities, updateBehavior, DataEngine, TargetApiConfig, Behavior,
} from '@/api/client';
import { restrictedBehaviors } from '@/lib/behavior-scope';
import { groupEngines } from './mcp-publish/readiness';
import ResizableTable from '@/components/ResizableTable';
import { clickableProps } from '@/utils/a11y';
import {
  flattenFields, flattenFieldTypes, emptyEngine, emptyTarget,
  hasTargetTool, countMappedFields,
  buildConnectFormValues, coerceConnectParams,
} from './data-engine/data-engine-helpers';
import { fetchTargetSchema, type TargetSchema } from './data-engine/target-schema';
import TargetConfigModal from './data-engine/TargetConfigModal';
import MappingModal from './data-engine/MappingModal';
import ConnectTestModal from './data-engine/ConnectTestModal';
import BehaviorEditModal from './data-engine/BehaviorEditModal';
import { AnalyzeResultModal, SmartActionConfirmModal } from './data-engine/SmartActionModals';
import { validateBehaviorResponse } from './behavior-response';

interface Props { ontologyId: string; activeTab?: string; }

// ─── component ───────────────────────────────────────────────────────────────

export default function DataEngineTable({ ontologyId, activeTab }: Props) {
  const [restricted, setRestricted] = useState(new Set<string>());
  const [engines, setEngines] = useState<DataEngine[]>([]);
  const [behaviors, setBehaviors] = useState<Behavior[]>([]);
  const [loading, setLoading] = useState(false);

  // target config modal
  const [currentBehavior, setCurrentBehavior] = useState('');
  const [targetOpen, setTargetOpen] = useState(false);

  // mapping modals
  const [inputMappingOpen, setInputMappingOpen] = useState(false);
  const [outputMappingOpen, setOutputMappingOpen] = useState(false);
  const [inputMapping, setInputMapping] = useState<Record<string, string>>({});
  const [outputMapping, setOutputMapping] = useState<Record<string, string>>({});
  const [mappingOntoFields, setMappingOntoFields] = useState<string[]>([]);
  const [mappingTargetFields, setMappingTargetFields] = useState<string[]>([]);
  const [ontoFieldTypes, setOntoFieldTypes] = useState<Record<string, string>>({});
  const [targetFieldTypes, setTargetFieldTypes] = useState<Record<string, string>>({});

  // analyze result
  const [analyzeResult, setAnalyzeResult] = useState<MappingAnalysis | null>(null);
  const [analyzeOpen, setAnalyzeOpen] = useState(false);

  // data engine call
  const [connectOpen, setConnectOpen] = useState(false);
  const [connectEngine, setConnectEngine] = useState<DataEngine | null>(null);
  const [connectParams, setConnectParams] = useState<Record<string, string | boolean>>({});
  const [connectRequired, setConnectRequired] = useState<Record<string, boolean>>({});
  const [connectResult, setConnectResult] = useState<BehaviorResult | null>(null);
  const [connectLoading, setConnectLoading] = useState(false);

  // smart mapping confirm modal
  const [smartMappingOpen, setSmartMappingOpen] = useState(false);
  const [smartMappingBehaviorName, setSmartMappingBehaviorName] = useState('');
  const [smartMappingLoading, setSmartMappingLoading] = useState(false);

  // behavior params/response edit modal
  const [behaviorEditOpen, setBehaviorEditOpen] = useState(false);
  const [behaviorEditName, setBehaviorEditName] = useState('');
  const [behaviorParamsStr, setBehaviorParamsStr] = useState('{}');
  const [behaviorResponseStr, setBehaviorResponseStr] = useState('{}');
  const [behaviorEditLoading, setBehaviorEditLoading] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [eng, beh, scopes] = await Promise.all([
        getDataEngines(ontologyId), getBehaviors(ontologyId), getSecurities(ontologyId),
      ]);
      setRestricted(restrictedBehaviors(scopes));
      setEngines(eng); setBehaviors(beh);
    } catch (e) { message.error('加载失败: ' + errorMessage(e)); } finally { setLoading(false); }
  }, [ontologyId]);

  const pendingDialog = useRef<symbol | null>(null);
  useEffect(() => {
    if (activeTab === 'data-engines' || activeTab === 'api-mapping') load();
    return () => { pendingDialog.current = null; };
  }, [load, activeTab]);

  const behaviorTitle = (behaviorName: string) =>
    behaviors.find(b => b.name === behaviorName)?.title || '';

  const grouped = groupEngines(engines);
  const getEngine = (behaviorName: string): DataEngine =>
    grouped.get(behaviorName)?.[0]
    || emptyEngine(behaviorName, behaviorTitle(behaviorName));

  // 打开弹窗只读取草稿；提交成功后才写入列表，失败保留用户输入。
  const persistEngine = async (updated: DataEngine) => {
    const existing = engines.find(e => e.behavior_name === updated.behavior_name);
    const saved = existing
      ? await updateDataEngine(ontologyId, existing.name, updated)
      : await createDataEngine(ontologyId, updated);
    setEngines(prev => existing
      ? prev.map(e => e.name === existing.name ? saved : e)
      : [...prev, saved]);
  };

  // ─── target config ───────────────────────────────────────────────────────

  /** 弹窗自身负责表单回显与 MCP 服务/工具拉取；父组件只标记「在给哪个行为配」 */
  const openTargetConfig = (behaviorName: string) => {
    pendingDialog.current = null;
    setCurrentBehavior(behaviorName);
    setTargetOpen(true);
  };

  /**
   * 实时读取目标工具结构（2026-12-04 方案 B：结构不落盘，唯一权威是工具 schema）。
   * 失败降级为空结构并提示——映射/连接测试仍可打开，只是目标侧无可选字段。
   */
  const loadTargetSchema = async (target: TargetApiConfig, action: string): Promise<TargetSchema> => {
    try {
      return await fetchTargetSchema(target);
    } catch (e) {
      message.warning(`无法读取目标工具结构（${action}）：${errorMessage(e)}`);
      return { params: {}, response: {} };
    }
  };

  const saveTargetConfig = async (target: TargetApiConfig) => {
    try {
      await persistEngine({ ...getEngine(currentBehavior), target });
      message.success('目标接口已保存');
      setTargetOpen(false);
    } catch (e) { message.error('保存目标接口失败: ' + errorMessage(e)); }
  };

  const handleSmartMappingConfirm = async () => {
    const behaviorName = smartMappingBehaviorName;
    setSmartMappingLoading(true);
    try {
      const de = getEngine(behaviorName);
      const beh = behaviors.find(b => b.name === behaviorName);
      // 目标字段实时取自工具 schema（读不到则抛错 → 下方 catch 把原因作为结论展示）
      const targetSchema = await fetchTargetSchema(de.target);
      const body = {
        onto_input_fields: flattenFields(beh?.params || {}),
        target_input_fields: flattenFields(targetSchema.params),
        onto_output_fields: flattenFields(beh?.response || {}),
        target_output_fields: flattenFields(targetSchema.response),
      };
      const result = await analyzeMapping(ontologyId, de.name, body);
      setAnalyzeResult(result);
      setSmartMappingOpen(false);
      setAnalyzeOpen(true);
      await load();
    } catch (e) {
      setAnalyzeResult({ status: 'error', message: errorMessage(e), issues: [] });
      setSmartMappingOpen(false);
      setAnalyzeOpen(true);
    } finally {
      setSmartMappingLoading(false);
    }
  };

  // ─── behavior edit ──────────────────────────────────────────────────────

  const openBehaviorEdit = (behaviorName: string) => {
    pendingDialog.current = null;
    const beh = behaviors.find(b => b.name === behaviorName);
    if (!beh) return;
    setBehaviorEditName(behaviorName);
    setBehaviorParamsStr(JSON.stringify(beh.params || {}, null, 2));
    setBehaviorResponseStr(JSON.stringify(beh.response || {}, null, 2));
    setBehaviorEditOpen(true);
  };

  const saveBehaviorEdit = async () => {
    let parsedParams: Record<string, unknown> = {};
    let parsedResponse: Record<string, unknown> = {};
    try { parsedParams = parseFieldMap(behaviorParamsStr); } catch { message.warning('参数 JSON 格式错误'); return; }
    try { parsedResponse = parseFieldMap(behaviorResponseStr); } catch { message.warning('返回结构 JSON 格式错误'); return; }
    setBehaviorEditLoading(true);
    try {
      const beh = behaviors.find(b => b.name === behaviorEditName);
      if (!beh) { message.error('行为不存在'); return; }
      // 返回结构契约：数据引擎面同样要过闸（否则保存时才被后端 400 打回）
      const responseError = validateBehaviorResponse({ ...beh, response: parsedResponse });
      if (responseError) { message.warning(responseError); return; }
      await updateBehavior(ontologyId, behaviorEditName, { ...beh, params: parsedParams, response: parsedResponse });
      message.success('行为数据已更新');
      setBehaviorEditOpen(false);
      await load();
    } catch (e) { message.error('保存失败: ' + errorMessage(e)); }
    finally { setBehaviorEditLoading(false); }
  };

  // ─── mapping ─────────────────────────────────────────────────────────────

  const openMapping = async (behaviorName: string, direction: 'input' | 'output') => {
    const request = pendingDialog.current = Symbol();
    const input = direction === 'input';
    const behavior = behaviors.find(b => b.name === behaviorName);
    const engine = getEngine(behaviorName);
    const schema = await loadTargetSchema(engine.target, input ? '输入映射' : '输出映射');
    if (request !== pendingDialog.current) return;
    const key = input ? 'params' : 'response';
    const sourceTypes = flattenFieldTypes(behavior?.[key] ?? {});
    const targetTypes = flattenFieldTypes(schema[key]);
    setCurrentBehavior(behaviorName);
    setMappingOntoFields(Object.keys(sourceTypes));
    setMappingTargetFields(Object.keys(targetTypes));
    setOntoFieldTypes(sourceTypes);
    setTargetFieldTypes(targetTypes);
    if (input) {
      setInputMapping(engine.input_mapping || {});
      setInputMappingOpen(true);
    } else {
      setOutputMapping(engine.output_mapping || {});
      setOutputMappingOpen(true);
    }
  };

  const saveMapping = async (type: 'input' | 'output') => {
    const de = getEngine(currentBehavior);
    try {
      await persistEngine(type === 'input'
        ? { ...de, input_mapping: { ...inputMapping } }
        : { ...de, output_mapping: { ...outputMapping } });
      if (type === 'input') setInputMappingOpen(false);
      else setOutputMappingOpen(false);
      message.success('映射已保存');
    } catch (error) {
      message.error('映射保存失败：' + (error instanceof Error ? error.message : String(error)));
    }
  };

  const getBehaviorDisplay = (behaviorName: string) => {
    const b = behaviors.find(be => be.name === behaviorName);
    return b ? (b.title || b.name) : behaviorName;
  };

  const getParamDisplay = (behaviorName: string, paramKey: string) => {
    const b = behaviors.find(be => be.name === behaviorName);
    if (!b) return paramKey;
    const paramDef = b.params?.[paramKey];
    if (isRecord(paramDef) && typeof paramDef.title === 'string' && paramDef.title) {
      return paramDef.title;
    }
    return paramKey;
  };

  // ─── data engine call ────────────────────────────────────────────────────

  const openConnect = async (behaviorName: string) => {
    const request = pendingDialog.current = Symbol();
    const de = getEngine(behaviorName);
    const beh = behaviors.find(b => b.name === behaviorName);
    // 必填判据实时取自目标工具 schema（经输入映射换名后查找）；读不到时仅丢必填标记，仍可测试
    const targetSchema = await loadTargetSchema(de.target, '连接测试');
    if (request !== pendingDialog.current) return;
    setConnectEngine(de);
    setConnectResult(null);
    const { params, required } = buildConnectFormValues(
      beh?.params || {},
      targetSchema.params,
      de.input_mapping || {},
    );
    setConnectParams(params);
    setConnectRequired(required);
    setConnectOpen(true);
  };

  const executeConnect = async () => {
    if (!connectEngine) return;
    setConnectLoading(true);
    try {
      // 字符串形态的 JSON 字面量还原为结构后再提交（数字等标量原样透传）
      const result = await callBehavior(ontologyId, connectEngine.behavior_name, coerceConnectParams(connectParams));
      setConnectResult(result);
    } catch (e) { setConnectResult({ success: false, data: null, error: { code: 'REQUEST_FAILED', message: errorMessage(e) } }); }
    finally { setConnectLoading(false); }
  };

  // ─── render ──────────────────────────────────────────────────────────────

  const conflicts = behaviors.map(b => ({
    behavior: b.name, matches: grouped.get(b.name) ?? [],
  })).filter(group => group.matches.length > 1);
  const blocked = new Set(conflicts.map(group => group.behavior));
  const dataSource = behaviors.filter(b => !blocked.has(b.name)).map(b => {
    const de = getEngine(b.name);
    return { ...de, _key: b.name, _behavior: b };
  });

  const columns = [
    { title: '本体行为', dataIndex: 'behavior_name', key: 'behavior_name', width: 160, render: (_: unknown, r: (typeof dataSource)[number]) => {
      const b = r._behavior as Behavior;
      return <span className="cursor-pointer hover:text-accent-blue transition-colors" {...clickableProps(() => openBehaviorEdit(b.name), '编辑行为')}>{b.title || b.name}</span>;
    }},
    { title: '目标接口设置', key: 'target', width: 100, render: (_: unknown, r: (typeof dataSource)[number]) => {
      const de = getEngine(r._behavior.name);
      const hasConfig = hasTargetTool(de.target);
      return <Button size="small" icon={<EditOutlined />} onClick={() => openTargetConfig(r._behavior.name)}>{hasConfig ? '已设置' : '编辑'}</Button>;
    }},
    { title: '输入映射', key: 'input_mapping', width: 80, render: (_: unknown, r: (typeof dataSource)[number]) => {
      const de = getEngine(r._behavior.name);
      const count = countMappedFields(de.input_mapping);
      return <Button size="small" icon={<EditOutlined />} onClick={() => openMapping(r._behavior.name, 'input')}>{count > 0 ? `已映射${count}` : '编辑'}</Button>;
    }},
    { title: '输出映射', key: 'output_mapping', width: 80, render: (_: unknown, r: (typeof dataSource)[number]) => {
      const de = getEngine(r._behavior.name);
      const count = countMappedFields(de.output_mapping);
      return <Button size="small" icon={<EditOutlined />} onClick={() => openMapping(r._behavior.name, 'output')}>{count > 0 ? `已映射${count}` : '编辑'}</Button>;
    }},
    {
      title: '操作', key: 'actions', width: 220,
      render: (_: unknown, r: (typeof dataSource)[number]) => {
        const de = getEngine(r._behavior.name);
        const hasTarget = hasTargetTool(de.target);
        return (
        <div className="flex gap-1 items-center">
          <Button type="link" size="small" disabled={!hasTarget} style={{ color: hasTarget ? undefined : '#64748b' }} onClick={() => { pendingDialog.current = null; setSmartMappingBehaviorName(r._behavior.name); setSmartMappingOpen(true); }}>智能映射</Button>
          <Button type="link" size="small" icon={<PlayCircleOutlined />} disabled={!hasTarget || restricted.has(r._behavior.name)}
            title={restricted.has(r._behavior.name) ? '权限范围不允许调用' : undefined} onClick={() => openConnect(r._behavior.name)}>连接测试</Button>
        </div>
        );
      },
    },
  ];

  return (
    <div>
      <div className="flex items-center justify-between mb-4">
        <div>
          <h3 className="text-base font-semibold text-text-primary">API映射</h3>
          <p className="text-text-muted text-xs mt-0.5">管理本体行为和业务系统接口的数据字段映射</p>
        </div>
        <div className="flex items-center gap-2">
        </div>
      </div>

      {conflicts.map(({ behavior, matches }) => (
        <div key={behavior} role="alert" className="mb-3 text-amber-400">
          行为「{behavior}」存在多个引擎，暂停映射和调用。请确认需要移除的绑定。
          {matches.map((engine, i) => (
            <div key={i}>{engine.name} → {engine.target?.tool_name || '未配置'}
              <Button type="link" danger disabled={matches.filter(m => m.name === engine.name).length > 1}
                onClick={() => Modal.confirm({
                  title: '移除引擎绑定',
                  content: `将删除「${engine.name}」的目标设置和字段映射，保留行为「${behavior}」。`,
                  okText: '确认移除', cancelText: '取消',
                  onOk: async () => {
                    try {
                      await deleteDataEngine(ontologyId, engine.name);
                      await load();
                    } catch (error) {
                      message.error(error instanceof Error ? error.message : '移除失败');
                      throw error;
                    }
                  },
                })}>移除绑定</Button>
            </div>
          ))}
        </div>
      ))}
      <ResizableTable dataSource={dataSource} columns={columns} rowKey="_key" loading={loading} pagination={false} />

      {/* ─── Target Config Modal ──────────────────────────────────────────── */}
      <TargetConfigModal
        open={targetOpen}
        behaviorLabel={getBehaviorDisplay(currentBehavior)}
        initialTarget={getEngine(currentBehavior).target || { ...emptyTarget }}
        onSave={saveTargetConfig}
        onCancel={() => setTargetOpen(false)}
      />

      {/* ─── Input / Output Mapping Modals ────────────────────────────────── */}
      <MappingModal
        open={inputMappingOpen}
        title={`输入映射 - ${getBehaviorDisplay(currentBehavior)}`}
        ontoFields={mappingOntoFields}
        targetFields={mappingTargetFields}
        ontoFieldTypes={ontoFieldTypes}
        targetFieldTypes={targetFieldTypes}
        mapping={inputMapping}
        emptyHint="本体行为未定义输入参数"
        selectPlaceholder="选择目标参数"
        direction="输入"
        onMappingChange={(field, value) => setInputMapping(p => ({ ...p, [field]: value }))}
        onSave={() => saveMapping('input')}
        onCancel={() => setInputMappingOpen(false)}
      />
      <MappingModal
        open={outputMappingOpen}
        title={`输出映射 - ${getBehaviorDisplay(currentBehavior)}`}
        ontoFields={mappingOntoFields}
        targetFields={mappingTargetFields}
        ontoFieldTypes={ontoFieldTypes}
        targetFieldTypes={targetFieldTypes}
        mapping={outputMapping}
        emptyHint="本体行为未定义返回结构"
        selectPlaceholder="选择目标字段"
        direction="输出"
        onMappingChange={(field, value) => setOutputMapping(p => ({ ...p, [field]: value }))}
        onSave={() => saveMapping('output')}
        onCancel={() => setOutputMappingOpen(false)}
      />

      {/* ─── Analyze Result Modal ─────────────────────────────────────────── */}
      <AnalyzeResultModal
        open={analyzeOpen}
        title={`智能映射-${getBehaviorDisplay(smartMappingBehaviorName)}`}
        result={analyzeResult}
        onClose={() => { setAnalyzeOpen(false); setAnalyzeResult(null); }}
      />

      {/* ─── Data Engine Call Modal ───────────────────────────────────────── */}
      <ConnectTestModal
        open={connectOpen}
        engine={connectEngine}
        behaviorLabel={connectEngine ? getBehaviorDisplay(connectEngine.behavior_name) : ''}
        params={connectParams}
        required={connectRequired}
        result={connectResult}
        loading={connectLoading}
        paramLabel={k => getParamDisplay(connectEngine?.behavior_name || '', k)}
        onParamChange={(k, value) => setConnectParams(p => ({ ...p, [k]: value }))}
        onSend={executeConnect}
        onClose={() => { setConnectOpen(false); setConnectResult(null); }}
      />

      {/* ─── Behavior Params/Response Edit Modal ────────────────────────── */}
      <BehaviorEditModal
        open={behaviorEditOpen}
        title={`编辑行为参数 - ${behaviors.find(b => b.name === behaviorEditName)?.title || behaviorEditName}`}
        paramsStr={behaviorParamsStr}
        responseStr={behaviorResponseStr}
        loading={behaviorEditLoading}
        onParamsChange={setBehaviorParamsStr}
        onResponseChange={setBehaviorResponseStr}
        onSave={saveBehaviorEdit}
        onCancel={() => setBehaviorEditOpen(false)}
      />

      {/* ─── Smart Mapping Confirm Modal ───────────────────────────────── */}
      <SmartActionConfirmModal
        open={smartMappingOpen}
        title={`智能映射 - ${getBehaviorDisplay(smartMappingBehaviorName)}`}
        okText="确认映射"
        loading={smartMappingLoading}
        onConfirm={handleSmartMappingConfirm}
        onCancel={() => setSmartMappingOpen(false)}
      >
        <p className="text-text-primary text-sm">将本体行为的输入输出字段，与目标系统API接口的字段进行智能匹配。</p>
        <p className="text-text-muted text-xs mt-2">匹配仅建立字段对应关系，不会修改任何字段的名称、类型、描述以及是否必要等。匹配完成后可在输入/输出映射弹窗中手动调整。</p>
      </SmartActionConfirmModal>

    </div>
  );
}
