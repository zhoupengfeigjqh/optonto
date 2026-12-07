/**
 * 固定服务的「查看配置」片段 —— 纯函数，无 React 依赖。
 *
 * 2026-12-04 用户决策：平台内智能体下线，本平台只做「本体建模 + MCP/技能供给」，
 * 片段只服务**平台外的 AI 客户端**（Claude / Cursor / 外部编排器）。原先的第二段
 * 「容器内地址（粘进 MCP 配置，给本平台 Agent）」随「MCP 配置」页一并移除——
 * 没有平台内 Agent，那一段地址没有任何消费方。
 *
 * 语义分两类（不可混为一谈）：
 * - **对外工具面**（本体查询 / 公共函数 / 业务系统）→ 一段可粘贴的宿主地址片段；
 * - **零工具底座**（本体函数执行 8006 / 数据引擎执行 8005）→ **不给连接片段**，只说明内网执行端点。
 *   两者 `transport='none'`（2026-10-19 方案 B），没有 `/mcp` 也没有工具，给出片段只会让人
 *   照着一个连不上的地址去配客户端。
 *
 * 片段里的 `type`（`http` / `sse`）由 `catalog.ts` 的 `clientTypeOf(transport)` 推导——
 * 它是**客户端配置**用于区分连接方式的字段，与平台「传输模式」是同一件事的两种叫法：
 * `streamable → http`、`sse → sse`（写死 `"url"` 是自造值，客户端不认）。
 *
 * 平台管理字段（`enabled` / `builtin` / `business_data` / `allowed_tools`）**一律不进片段**：
 * 它们是平台存储语义（启停、身份、业务数据闸、工具范围），任何 MCP 客户端都不认。
 */
import { clientTypeOf, type FixedServiceDef } from './catalog';

export interface ConfigModalContent {
  title: string;
  json: string;
  note?: string;
}

/** 服务标识：优先声明里的稳定值，缺省回落到后端服务键 */
function clientKeyOf(def: FixedServiceDef): string {
  return def.clientKey || def.service;
}

/** 一段 `{mcpServers: {<服务标识>: {type, url[, headers]}}}` 片段 */
function snippetOf(def: FixedServiceDef, url: string, headers?: Record<string, string>): string {
  const entry: Record<string, unknown> = { type: clientTypeOf(def.transport), url };
  if (headers) entry.headers = headers;
  return JSON.stringify({ mcpServers: { [clientKeyOf(def)]: entry } }, null, 2);
}

/** 各对外工具面的说明文案（与卡片 role 分工：这里讲"怎么用"，卡片讲"这个服务是什么"） */
const OUTWARD_NOTES: Record<string, string> = {
  ontologyQuery:
    '平台内置对外工具面之一（另一个是公共函数 MCP 服务）：只发布本体语义查询（listOnto* 八件套），只读、无副作用。\n'
    + '给平台外的 AI 客户端（Claude / Cursor / 外部编排器）：把片段粘进其客户端配置即可。\n'
    + '本体函数与行为请用「自建发布」按本体切片对外提供。',
  commonFunction:
    '平台级通用算力：日期处理 / 数据过滤 / 聚合 / 分组 / 数据集关联共 14 个公共函数，跨本体共享、约定为纯计算（无副作用）。\n'
    + '给平台外的 AI 客户端（Claude / Cursor / 外部编排器）：把片段粘进其客户端配置即可。\n'
    + '本服务发布与执行一体（调用即在本服务内本地执行，无需转发）。',
  business:
    '业务侧集成边缘（非平台内置、外部形态）：把用户在「数据库配置」里设计的接口（按表生成 / 自定义 SQL）暴露为 MCP 工具，直连业务库执行。\n'
    + '给平台外的 AI 客户端（Claude / Cursor / 外部编排器）：把片段粘进其客户端配置即可。\n'
    + '本体行为对这些工具的调用走「接口映射」，本服务只是被映射的下游目标。',
};

/**
 * 固定服务的「查看配置」内容。
 *
 * 返回**非 null**：三个对外工具面给一段可粘贴片段；两个零工具底座给内网端点说明
 * （不是"缺数据"，是"没有片段"）。
 */
export function staticServiceConfig(def: FixedServiceDef, host: string): ConfigModalContent {
  // ── 零工具底座：无 /mcp、无工具，不产出连接片段（结构上不可连，而非约定） ──
  if (def.key === 'functionExecutor') {
    return {
      title: '本体函数执行服务（内网执行端点）',
      json: JSON.stringify({ internal: true, endpoint: 'http://optonto-ontology-function-executor:8006', endpoints: ['POST /execute-ontology-function'] }, null, 2),
      note: '零工具服务：不挂 /mcp 与 /sse，外部客户端误连直接 404。'
        + '只执行**本体函数**（执行前做归属一致性校验），调用方是 core 设计器测试与自建发布（函数类）。'
        + '公共函数执行不在这里——已迁至公共函数 MCP 服务（8007 /execute-common-function），该服务发布与执行一体。',
    };
  }
  if (def.key === 'dataEngine') {
    return {
      title: '数据引擎执行服务（内网执行端点）',
      json: JSON.stringify({ internal: true, endpoint: 'http://optonto-data-engine-executor:8005', endpoints: ['POST /call-behavior', 'POST /call-engine'] }, null, 2),
      note: '行为执行的唯一实现（映射翻译 → 下游 MCP）。**零工具**：不挂 /mcp。'
        + '对外暴露行为一律走「自建发布」（按本体切片 + 令牌）。',
    };
  }

  // ── 对外工具面：一段宿主地址片段 ──
  // 声明不完整（transport=none 却走到这里，通常是新增服务时漏填协议端点）：
  // 宁可给出"没有片段"的说明，也不产出一个连不上的地址。
  if (!clientTypeOf(def.transport)) {
    return {
      title: `${def.title}（内网执行端点）`,
      json: JSON.stringify({ internal: true, endpoint: def.endpoint, endpoints: [] }, null, 2),
      note: '该服务未声明可连接的协议端点（transport=none），不提供客户端配置片段。',
    };
  }

  const note = OUTWARD_NOTES[def.key] || `${def.title}：对外提供 MCP 工具。`;
  return {
    title: def.key === 'business' ? '业务系统 MCP（对外）' : `${def.title}（对外）`,
    json: snippetOf(def, def.endpoint.replace('{host}', host)),
    note,
  };
}
