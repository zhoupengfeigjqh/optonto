/** 固定 MCP 服务管控 + 自建发布 + 设计期探针 接口（MCP发布 / 接口映射页用）。
 *
 * 固定服务键即角色（2026-10-04 语义统一）：
 * - ontology-query   本体查询 MCP 服务（内置对外工具面，只读 list* 查询）
 * - common-function  公共函数 MCP 服务（平台通用算力：发布 + 执行一体，无令牌只读计算）
 * - function-executor 本体函数执行服务（零工具、仅内网）
 * - data-engine      数据引擎执行服务（行为/引擎执行唯一实现，工具面仅内网）
 *
 * 自建发布（用户创建的动态容器）走 /api/mcp/published 独立端点，不进固定服务白名单。
 */
import { request } from './http';

/** 平台可管控的 MCP 服务键（core mcp_ctl 白名单）；business 只读 */
/** 固定服务键即角色：本体查询（对外工具面）/ 函数执行（零工具）/ 数据引擎执行（内网）/ 业务系统 */
export type McpServiceKey = 'ontology-query' | 'common-function' | 'function-executor' | 'data-engine' | 'business';

/**
 * 业务系统 MCP（平台固定服务，8004）的容器内地址——**接口映射「目标接口」的默认值**。
 *
 * 2026-12-06 用户决策：目标服务改为手填地址（便于接外部 MCP），本常量降级为
 * 「输入框默认值 + 无快照时的兜底」；是否业务 MCP 由 `TargetConfigModal.isBusinessServer` 判定
 * （业务 MCP 无鉴权，不展示请求头/信封选项）。
 *
 * 单一来源：`mcp-publish/catalog.ts` 的 business 卡片与 `TargetConfigModal` 均引用此处，
 * 不在组件里另写字面量。改端口/地址只改这里 + docker-compose 的服务端口。
 */
export const BUSINESS_MCP_URL = 'http://optonto-business-mcp:8004/mcp';
/** 业务系统 MCP 的展示名 */
export const BUSINESS_MCP_NAME = '业务系统 MCP';

/**
 * 「连接测试」超时（秒）：填错地址不该让人等满 60s。
 * 后端 `services/mcp_probe._resolve_timeout` 会再与全局上限取小，客户端值不可越权放大。
 */
export const MCP_TEST_TIMEOUT_S = 10;

export interface McpStatus {
  status: string;
  running: boolean;
  container: string;
}

export interface McpActionResult {
  message: string;
  running: boolean;
}

export const getMcpStatus = (service: McpServiceKey = 'ontology-query') =>
  request<McpStatus>(`/api/mcp/${service}/status`);

/** 业务系统 MCP 状态已并入通用口径：getMcpStatus('business') */

// 经 Nginx /mcp/ 代理到 optonto-ontology-query-mcp:8002，不直连端口（端口可不对外发布）
export const getMcpTools = async () => {
  const resp = await fetch('/mcp/tools');
  if (!resp.ok) {
    throw new Error(`获取 MCP 工具失败 (${resp.status})`);
  }
  return resp.json() as Promise<{ name: string; description: string }[]>;
};

export const startMcp = (service: McpServiceKey = 'ontology-query') =>
  request<McpActionResult>(`/api/mcp/${service}/start`, { method: 'POST' });

/** 业务系统 MCP 的工具清单（对外发布于 :8004，浏览器可直连其 /tools） */
export const getBusinessMcpTools = async () => {
  const resp = await fetch(`http://${window.location.hostname}:8004/tools`);
  if (!resp.ok) {
    throw new Error(`获取业务系统 MCP 工具失败 (${resp.status})`);
  }
  return resp.json() as Promise<{ name: string; description: string }[]>;
};

export const stopMcp = (service: McpServiceKey = 'ontology-query') =>
  request<McpActionResult>(`/api/mcp/${service}/stop`, { method: 'POST' });

// ─── 设计期探针（接口映射「目标接口设置」用；2026-12-04 自 agent-backend 迁入 core）─────

/** MCP 工具元信息（`/api/mcp-probe/tools` 返回，与发布快照同构） */
export interface MCPToolInfo {
  name: string;
  /** 协议 Tool.title（中文名）；老服务缺省，前端从 description 去括号兜底 */
  title?: string | null;
  description: string;
  inputSchema: Record<string, unknown>;
  /** 输出 schema（可空；业务系统强制声明，第三方远程通常没有 → 走试调/手工降级链） */
  outputSchema?: Record<string, unknown> | null;
  /** 剥掉 {success,data,error} 后的 data 结构（映射与展示只认这一层；无信封时等于 outputSchema） */
  dataSchema?: Record<string, unknown> | null;
}

export interface MCPTestResult {
  success: boolean;
  tools: MCPToolInfo[];
  error?: string;
}

/**
 * 只读列出某服务下的工具（临时连接一次，不读平台配置、不写状态）。
 * `timeout` 供「连接测试」用短超时；不传则用后端 60s 调用上限。
 */
export const listMCPTools = (
  url: string, headers?: Record<string, string>, timeout?: number
): Promise<MCPTestResult> =>
  request<MCPTestResult>(
    `/api/mcp-probe/tools`,
    { method: 'POST', body: JSON.stringify({ url, headers, timeout }) },
  );

/** 试调 MCP 工具（无 outputSchema 时真实调一次，从响应反推字段结构） */
export const callMCPTool = (
  url: string, toolName: string, args: Record<string, unknown>, headers?: Record<string, string>
): Promise<{ success: boolean; data?: unknown; error?: string }> =>
  request(
    `/api/mcp-probe/call-tool`,
    { method: 'POST', body: JSON.stringify({ url, tool_name: toolName, arguments: args, headers }) },
  );

// ─── 自建发布（动态 MCP 容器；core 侧唯一创建路径，镜像白名单收口）─────────────

/** 发布类型：本体函数（转发本体函数执行服务）/ 本体行为（转发数据引擎执行服务） */
export type PublishKind = 'ontology_function' | 'behavior';
/** 传输模式：streamable-http（单端点 /mcp）/ sse（双通道 /sse + /messages/） */
export type PublishTransport = 'streamable' | 'sse';

/**
 * 发布类型/传输模式的**编译期清单**（与上面的联合类型同处维护，只作类型与默认值使用）。
 * 表单选项以 `/api/mcp/published/meta` 下发的运行时值为准——后端新增类型时前端无需改代码。
 */
export const ALL_PUBLISH_KINDS: PublishKind[] = ['ontology_function', 'behavior'];
export const ALL_PUBLISH_TRANSPORTS: PublishTransport[] = ['streamable', 'sse'];

export interface PublishedService {
  name: string;
  kind: PublishKind;
  ontology_id: string;
  ontology_name: string;
  items: string[];
  tool_count: number;
  host_port: number;
  transport: PublishTransport;
  /** 访问令牌：连同时须带 X-MCP-Token 请求头（客户端配置片段里会给） */
  token: string;
  container_name: string;
  created_at: string;
  /** 容器实时状态：running / exited / not_found / unknown */
  status: string;
  running: boolean;
}

/**
 * MCP 工具声明 —— **唯一形状**（固定服务 `/tools` 与自建发布工具快照同构）。
 * 展示层（`mcp-publish/catalog.ts`）只再导出它，避免两处各写一份后漂移。
 */
export interface ToolInfo {
  name: string;
  description: string;
  inputSchema?: {
    type?: string;
    properties?: Record<string, { type?: string; description?: string }>;
    required?: string[];
  };
}

/** 自建发布的工具快照：`tools.length` 与列表接口的 `tool_count` 同源 */
export interface PublishedToolsResponse {
  name: string;
  kind: PublishKind;
  ontology_name: string;
  tools: ToolInfo[];
}

/**
 * 发布时冻结的工具清单（只读注册表，不探测容器）：
 * 停机也能看；条目不存在返回 404，绝不返回空清单冒充成功。
 */
export const getPublishedTools = (name: string) =>
  request<PublishedToolsResponse>(`/api/mcp/published/${encodeURIComponent(name)}/tools`);

export interface PublishMeta {
  kinds: PublishKind[];
  transports: PublishTransport[];
  host_port_min: number;
  host_port_max: number;
}

export interface CreatePublishPayload {
  ontology_id: string;
  name: string;
  kind: PublishKind;
  items: string[];
  host_port: number;
  transport: PublishTransport;
}

export const listPublished = () =>
  request<{ services: PublishedService[] }>('/api/mcp/published');

export const getPublishMeta = () =>
  request<PublishMeta>('/api/mcp/published/meta');

export const createPublished = (payload: CreatePublishPayload) =>
  request<PublishedService>('/api/mcp/published', { method: 'POST', body: JSON.stringify(payload) });

export const startPublished = (name: string) =>
  request<PublishedService>(`/api/mcp/published/${encodeURIComponent(name)}/start`, { method: 'POST' });

export const stopPublished = (name: string) =>
  request<PublishedService>(`/api/mcp/published/${encodeURIComponent(name)}/stop`, { method: 'POST' });

export const deletePublished = (name: string) =>
  request<{ message: string; name: string }>(`/api/mcp/published/${encodeURIComponent(name)}`, { method: 'DELETE' });

/**
 * 可粘贴连接片段：`{"mcpServers": {"<名字>": {"type":"http","url":"…","headers":{"X-MCP-Token":"…"}}}}`。
 * `type` 取客户端认的取值（`http` = Streamable HTTP / `sse`），不是平台传输模式名，也不是自造的 `url`。
 */
export type McpClientSnippet = Record<string, { type: string; url: string; headers: Record<string, string> }>;

/** 生成可直接粘进外部 MCP 客户端的配置片段（host 省略时用占位符） */
export const getPublishedClientConfig = (name: string, host?: string) =>
  request<{
    /** 宿主地址：给平台外的 AI 客户端（Claude / Cursor 等） */
    mcpServers: McpClientSnippet;
  }>(
    `/api/mcp/published/${encodeURIComponent(name)}/client-config${host ? `?host=${encodeURIComponent(host)}` : ''}`,
  );

/** 公共函数 MCP 的工具清单（对外发布于 :8007，经 nginx /mcp-common-function/ 代理） */
export const getCommonFunctionMcpTools = async () => {
  const resp = await fetch('/mcp-common-function/tools');
  if (!resp.ok) {
    throw new Error(`获取公共函数 MCP 工具失败 (${resp.status})`);
  }
  return resp.json() as Promise<{ name: string; description: string }[]>;
};
