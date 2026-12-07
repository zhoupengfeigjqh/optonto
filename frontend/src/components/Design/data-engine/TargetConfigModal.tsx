'use client';

/**
 * 目标接口设置弹窗（自 DataEngineTable.tsx 抽取）。
 *
 * 设计：把「表单状态」整体收进本组件，对外只暴露窄接口（初值 + 保存回调），
 * 使父组件不再持有 10 余个只与弹窗相关的状态，也不再关心 MCP 服务/工具的拉取细节。
 *
 * 目标接口 = **任意 MCP 服务地址** + 该服务下的工具（2026-12-06 用户决策：原先固定为
 * 业务系统 MCP 8004，现改为手填地址，便于接外部 MCP）。
 * 交互硬约束：**必须先「连接测试」成功，工具下拉才可选**——避免拿一个连不上的地址去配映射。
 * 平台固定业务 MCP 仍是默认值，鉴权头仅对非业务地址展示（业务 MCP 无鉴权）。
 *
 * 2026-12-04 用户决策（方案 B）：目标结构（输入/输出字段）**不再落盘**——唯一权威是工具
 * 自身声明的 schema，本弹窗只做实时预览；工具未声明 outputSchema 时，输出字段以
 * `target.output_fields`（试调提取/手工录入的路径名单）兜底，供输出映射下拉使用。
 *
 * 持久化（ensureEngine / updateDataEngine / 行为落盘）由父组件经 onSave 完成，
 * 本组件只负责组装出编辑后的 TargetApiConfig。
 */
import { useCallback, useEffect, useState } from 'react';
import { Button, Input, Modal, Select, message } from 'antd';
import type { MCPToolInfo } from '@/api/mcp';
import {
  listMCPTools, callMCPTool, BUSINESS_MCP_NAME, BUSINESS_MCP_URL, MCP_TEST_TIMEOUT_S,
} from '@/api/mcp';
import type { TargetApiConfig } from '@/api/client';
import JsonEditor from '@/components/JsonEditor';
import {
  emptyTarget, schemaToParams, inferFromSample, seedArgsFromParamSchema, flattenFields,
} from './data-engine-helpers';

/** 工具下拉显示名：优先协议 Tool.title（中文名），缺失时从 description 去括号兜底（老服务只有补充说明） */
function toolDisplayName(tool: MCPToolInfo): string {
  const title = (tool.title || tool.inputSchema?.['x-title'] || '').trim();
  if (title) return title;
  return (tool.description || '').replace(/[（(][^）)]*[）)]/g, '').trim();
}

/** 输出字段名单（每行一个路径）→ 数组 */
function parseFieldLines(text: string): string[] {
  return text.split('\n').map(s => s.trim()).filter(Boolean);
}

/** 请求头 JSON 文本 → 对象；空串视为无头；非法 JSON 返回错误文案（不抛） */
export function parseHeaders(text: string): { headers?: Record<string, string>; error?: string } {
  const raw = (text || '').trim();
  if (!raw) return { headers: undefined };
  try {
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      return { error: '请求头必须是 JSON 对象，如 {"Authorization": "Bearer xxx"}' };
    }
    return { headers: parsed as Record<string, string> };
  } catch {
    return { error: '请求头不是合法 JSON' };
  }
}

/** 地址是否就是平台固定业务 MCP（尾部斜杠不影响判定） */
export function isBusinessServer(url: string): boolean {
  return url.trim().replace(/\/+$/, '') === BUSINESS_MCP_URL;
}

/** 连接测试状态：idle 未测 / testing 测试中 / ok 可选用 / fail 失败 */
type TestState = 'idle' | 'testing' | 'ok' | 'fail';

interface Props {
  open: boolean;
  /** 标题中的行为展示名 */
  behaviorLabel: string;
  /** 打开时的回显初值（当前引擎的 target） */
  initialTarget: TargetApiConfig;
  onCancel: () => void;
  /** 保存：编辑后的 target（server_url 落下用户填写的地址） */
  onSave: (target: TargetApiConfig) => Promise<void>;
}

export default function TargetConfigModal({ open, behaviorLabel, initialTarget, onCancel, onSave }: Props) {
  const [targetData, setTargetData] = useState<TargetApiConfig>({ ...emptyTarget });
  const [mcpTools, setMcpTools] = useState<MCPToolInfo[]>([]);
  const [serverUrl, setServerUrl] = useState('');
  const [headersText, setHeadersText] = useState('');
  const [testState, setTestState] = useState<TestState>('idle');
  const [testError, setTestError] = useState('');
  const [selectedToolName, setSelectedToolName] = useState('');
  const [outputFieldsStr, setOutputFieldsStr] = useState('');

  const [trialOpen, setTrialOpen] = useState(false);
  const [trialArgs, setTrialArgs] = useState('{}');
  const [trialLoading, setTrialLoading] = useState(false);

  const selectedTool = mcpTools.find(t => t.name === selectedToolName);
  // 输出结构取 data 内容（探针已剥掉 {success,data,error}）：映射发生在两个 data 之间
  const outputSchema = selectedTool?.dataSchema || selectedTool?.outputSchema;
  const inputPreview = selectedTool ? schemaToParams(selectedTool.inputSchema) : {};
  const outputPreview = outputSchema ? schemaToParams(outputSchema) : {};

  /**
   * 连接测试：成功才填充工具清单并解锁下拉；失败保留原因（不静默）。
   * `silent`：打开弹窗时的自动探测用——**成功不弹 toast**（状态已渲染在地址下方，
   * 否则每次打开都刷一条「连接成功，共 N 个工具」）；**失败仍告警**，因为打开就失败
   * 属于异常，需要明确提示。手动点「连接测试」两种结果都弹。
   */
  const runTest = useCallback(async (
    url: string, headers?: Record<string, string>, options?: { silent?: boolean },
  ) => {
    const silent = options?.silent ?? false;
    const target = (url || '').trim();
    if (!target) {
      message.warning('请先填写 MCP 服务地址');
      return;
    }
    setTestState('testing');
    setTestError('');
    try {
      const r = await listMCPTools(target, headers, MCP_TEST_TIMEOUT_S);
      if (r.success) {
        setMcpTools(r.tools);
        setTestState('ok');
        if (!silent) message.success(`连接成功，共 ${r.tools.length} 个工具`);
      } else {
        setMcpTools([]);
        setTestState('fail');
        setTestError(r.error || '连接失败');
        message.warning('连接测试失败: ' + (r.error || '连接失败'));
      }
    } catch (e: unknown) {
      setMcpTools([]);
      setTestState('fail');
      const text = e instanceof Error ? e.message : String(e);
      setTestError(text);
      message.warning('连接测试失败: ' + text);
    }
  }, []);

  // 每次打开按 initialTarget 重置表单，并自动对当前地址做一次连接测试
  // （存量快照带了第三方 URL/headers 时同样适用，无需用户重填）。
  // 自动探测成功不弹 toast（结果就在地址下方）；失败仍告警，避免打开后无声失效。
  useEffect(() => {
    if (!open) return;
    const t = initialTarget || { ...emptyTarget };
    setTargetData({ ...emptyTarget, ...t });
    setOutputFieldsStr((t.output_fields || []).join('\n'));
    const url = (t.server_url || BUSINESS_MCP_URL).trim();
    setServerUrl(url);
    setHeadersText(t.headers && Object.keys(t.headers).length > 0 ? JSON.stringify(t.headers, null, 2) : '');
    setSelectedToolName(t.tool_name || '');
    setMcpTools([]);
    setTestState('idle');
    setTestError('');
    void runTest(url, t.headers, { silent: true });
    // 仅在打开时重置：initialTarget 由父组件在打开前置好，避免编辑中被回写覆盖
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  /** 地址或请求头变更 → 之前测出的工具清单作废，必须重新测试 */
  const handleUrlChange = (value: string) => {
    setServerUrl(value);
    setMcpTools([]);
    setSelectedToolName('');
    setTestState('idle');
    setTestError('');
  };

  const handleManualTest = () => {
    const parsed = parseHeaders(headersText);
    if (parsed.error) {
      message.warning(parsed.error);
      return;
    }
    // 地址改了就要重选工具：清空旧选择，避免"测的是新地址、存的还是旧工具"
    setSelectedToolName('');
    void runTest(serverUrl, parsed.headers);
  };

  /** 选中工具 → 实时展示该工具声明的结构（不落盘）；工具未声明 outputSchema 时提示走兜底 */
  const handleSelectTool = (toolName: string) => {
    setSelectedToolName(toolName);
    const tool = mcpTools.find(t => t.name === toolName);
    if (!tool) return;
    if (tool.dataSchema || tool.outputSchema) {
      // 工具权威优先：兜底名单不再参与，清空避免陈旧残留
      setOutputFieldsStr('');
      message.success('已读取该工具的输入/输出结构（实时来自工具 schema）');
    } else {
      message.info('该工具未声明输出 schema，请用"试调提取"或手工填写输出字段');
    }
    // 数据源/接口名称自动带入（仍可手改）
    setTargetData(p => ({
      ...p,
      data_source_name: p.data_source_name
        || (isBusinessServer(serverUrl) ? BUSINESS_MCP_NAME : ''),
      api_name: toolName,
    }));
  };

  const handleTrial = async () => {
    let args: Record<string, unknown>;
    try { args = JSON.parse(trialArgs || '{}'); } catch { message.warning('样例参数 JSON 格式错误'); return; }
    const parsedHeaders = parseHeaders(headersText);
    if (parsedHeaders.error) { message.warning(parsedHeaders.error); return; }
    // 固定服务无鉴权；外部服务的鉴权头来自上方输入
    const headers = isBusinessServer(serverUrl) ? undefined : parsedHeaders.headers;
    setTrialLoading(true);
    try {
      const r = await callMCPTool(serverUrl.trim(), selectedToolName, args, headers);
      if (!r.success) { message.error('试调失败: ' + (r.error || '')); return; }
      // 目标是平台统一信封时先剥壳：输出字段路径必须相对 data，不能把 success/data/error 带进映射
      const raw = r.data as any;
      const sample = raw && typeof raw === 'object' && typeof raw.success === 'boolean' && 'data' in raw
        ? raw.data
        : raw;
      const inferred = inferFromSample(sample);
      if (Object.keys(inferred).length === 0) {
        message.warning('响应不是对象/数组，无法反推字段，请手工填写输出字段');
        return;
      }
      setOutputFieldsStr(flattenFields(inferred).join('\n'));
      message.success('试调提取完成，请确认输出字段');
      setTrialOpen(false);
    } catch (e: any) {
      message.error('试调失败: ' + e.message);
    } finally {
      setTrialLoading(false);
    }
  };

  const handleSave = async () => {
    const parsedHeaders = parseHeaders(headersText);
    if (parsedHeaders.error) {
      message.warning(parsedHeaders.error);
      return;
    }
    // 工具已声明 outputSchema 时以工具为准，不保留兜底名单；未声明时以手工/试调名单为准
    const outputFields = outputSchema ? [] : parseFieldLines(outputFieldsStr);
    // 引擎唯一形态=MCP：server_url+tool_name 落盘自包含（运行期 data-engine-executor 只读它）。
    // 业务 MCP 无鉴权 → headers 清空；外部服务保留用户填写的请求头。
    await onSave({
      ...targetData,
      server_url: serverUrl.trim(),
      tool_name: selectedToolName,
      output_fields: outputFields,
      headers: isBusinessServer(serverUrl) ? undefined : parsedHeaders.headers,
    });
  };

  const business = isBusinessServer(serverUrl);

  return (
    <Modal title={`目标接口设置 - ${behaviorLabel}`} open={open} onOk={handleSave} onCancel={onCancel}
      okText="保存" cancelText="取消" width={700}
      okButtonProps={{ disabled: !serverUrl.trim() || !selectedToolName }}>
      <div className="space-y-3">
        <div>
          <span className="text-text-muted text-xs">目标 MCP 服务地址</span>
          <div className="flex gap-2 mt-0.5">
            <Input
              value={serverUrl}
              aria-label="目标 MCP 服务地址"
              placeholder="http://optonto-business-mcp:8004/mcp"
              onChange={e => handleUrlChange(e.target.value)}
              className="bg-dark-bg border-dark-border text-text-primary flex-1"
            />
            <Button
              onClick={handleManualTest}
              loading={testState === 'testing'}
              disabled={!serverUrl.trim()}
            >
              连接测试
            </Button>
          </div>
          <p className="text-text-muted text-xs mt-1">
            {testState === 'ok' && `连接成功，共 ${mcpTools.length} 个工具`}
            {testState === 'fail' && `连接失败：${testError}（可修改地址或请求头后重试）`}
            {testState === 'testing' && '正在连接并读取工具清单...'}
            {testState === 'idle' && 'Streamable HTTP 填 .../mcp，SSE 服务填 .../sse；测试成功后才可选择工具'}
          </p>
        </div>

        {/* 外部服务才需要鉴权头；平台固定业务 MCP 无鉴权，不展示 */}
        {!business && (
          <div>
            <span className="text-text-muted text-xs">请求头（可选，JSON 对象）</span>
            <Input.TextArea
              rows={2}
              value={headersText}
              aria-label="请求头"
              placeholder={'{"Authorization": "Bearer xxx"}'}
              onChange={e => {
                setHeadersText(e.target.value);
                // 请求头变了，之前的测试结果不再可信
                setTestState('idle');
                setTestError('');
                setMcpTools([]);
                setSelectedToolName('');
              }}
              className="bg-dark-bg border-dark-border text-text-primary font-mono text-xs"
            />
          </div>
        )}

        <div className="flex gap-2">
          <div className="flex-1">
            <span className="text-text-muted text-xs">接口（该服务下的工具）</span>
            <Select
              value={selectedToolName || undefined}
              placeholder={testState === 'ok' ? '选择工具' : '请先连接测试'}
              loading={testState === 'testing'}
              disabled={testState !== 'ok'}
              onChange={handleSelectTool}
              options={mcpTools.map(t => {
                const display = toolDisplayName(t);
                return { label: display && display !== t.name ? `${t.name} — ${display}` : t.name, value: t.name };
              })}
              style={{ width: '100%' }} popupClassName="!bg-dark-card"
              showSearch optionFilterProp="label"
            />
          </div>
          <div className="flex-1">
            <span className="text-text-muted text-xs">数据源名称</span>
            <Input value={targetData.data_source_name}
              onChange={e => setTargetData(p => ({ ...p, data_source_name: e.target.value }))}
              className="bg-dark-bg border-dark-border text-text-primary" />
          </div>
        </div>
        <div className="flex gap-2">
          <div className="flex-1">
            <span className="text-text-muted text-xs">接口名称</span>
            <Input value={targetData.api_name}
              onChange={e => setTargetData(p => ({ ...p, api_name: e.target.value }))}
              className="bg-dark-bg border-dark-border text-text-primary" />
          </div>
        </div>

        {/* ─── 第三方目标的信箱口径（内置业务系统 MCP 恒为信封，不显示） ─── */}
        {!business && (
          <div>
            <span className="text-text-muted text-xs">目标返回信封（第三方形状不受控时用）</span>
            <Select
              value={targetData.envelope || 'auto'}
              onChange={v => setTargetData(p => ({ ...p, envelope: v as TargetApiConfig['envelope'] }))}
              options={[
                { label: '自动识别（默认，顶层 success 为布尔才认）', value: 'auto' },
                { label: '已包 {success, data, error}', value: 'success_data_error' },
                { label: '无信封（整包即 data）', value: 'none' },
              ]}
              style={{ width: '100%' }} popupClassName="!bg-dark-card"
            />
          </div>
        )}

        {/* ─── 结构预览：双栏只读 JSON（实时探询工具 schema，不落盘） ─── */}
        {!selectedTool && (
          <div className="bg-dark-bg border border-dark-border rounded p-3">
            <p className="text-text-muted text-xs">
              {selectedToolName
                ? `未能读取工具 ${selectedToolName} 的结构（服务未响应或工具已下线）；保存不会写入任何结构`
                : '连接测试通过并选择工具后，在此查看输入结构与输出结构（data 内容，每次打开实时读取，不写入配置）'}
            </p>
          </div>
        )}
        {selectedTool && (
          <div className="grid grid-cols-2 gap-2">
            <div>
              <span className="text-text-muted text-xs">输入结构（工具 inputSchema，可滚动查看）</span>
              <div className="mt-1 border border-dark-border rounded overflow-hidden" style={{ height: 200 }}>
                <JsonEditor
                  value={JSON.stringify(inputPreview, null, 2)}
                  onChange={() => {}}
                  readOnly
                  className="h-full"
                />
              </div>
            </div>
            <div>
              <span className="text-text-muted text-xs">输出结构（data 内容，可滚动查看）</span>
              <div className="mt-1 border border-dark-border rounded overflow-hidden" style={{ height: 200 }}>
                <JsonEditor
                  value={JSON.stringify(outputPreview, null, 2)}
                  onChange={() => {}}
                  readOnly
                  className="h-full"
                />
              </div>
              {!outputSchema && (
                <p className="text-text-muted text-xs mt-1">该工具未声明 outputSchema，请用下方「试调提取」或手工填写</p>
              )}
            </div>
          </div>
        )}

        {/* ─── 输出字段兜底（工具未声明 outputSchema，或结构读不到时仍需可编辑） ─── */}
        {!outputSchema && (
          <div className="space-y-1">
            <div className="flex items-center gap-2">
              <span className="text-text-muted text-xs">输出字段（每行一个，供输出映射下拉）</span>
              <Button size="small" disabled={!selectedTool} onClick={() => {
                // 用工具声明的输入 schema 预填样例参数（类型默认值），用户改值后真实试调
                setTrialArgs(JSON.stringify(
                  seedArgsFromParamSchema(JSON.stringify(schemaToParams(selectedTool?.inputSchema))), null, 2));
                setTrialOpen(true);
              }}>试调提取</Button>
            </div>
            <Input.TextArea rows={4} value={outputFieldsStr} onChange={e => setOutputFieldsStr(e.target.value)}
              placeholder={'每行一个字段路径，如：\ndata[*].rawMaterialId\ndata[*].stock'}
              className="bg-dark-bg border-dark-border text-text-primary font-mono text-xs" />
          </div>
        )}
      </div>

      {/* ─── 试调提取 Modal（§九.2 降级链：无 outputSchema → 真实 callTool 反推字段） ─── */}
      <Modal title={`试调提取 - ${selectedToolName}`} open={trialOpen} onOk={handleTrial}
        onCancel={() => setTrialOpen(false)} okText="发送试调" cancelText="取消" width={700} confirmLoading={trialLoading}>
        <p className="text-text-muted text-xs mb-3">用样例参数真实调用一次该工具，从响应反推输出字段（查询类工具适用；写操作工具请手工填写输出字段，避免试调产生真实数据）</p>
        <span className="text-text-muted text-xs mb-1 block">样例参数 (JSON)</span>
        <div className="border border-dark-border rounded overflow-hidden" style={{ minHeight: 260 }}>
          <JsonEditor value={trialArgs} onChange={setTrialArgs} />
        </div>
      </Modal>
    </Modal>
  );
}
