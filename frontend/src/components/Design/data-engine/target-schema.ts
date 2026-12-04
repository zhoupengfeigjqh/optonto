/**
 * 目标接口结构（设计期实时探询，不落盘）。
 *
 * 2026-12-04 方案 B：`data_engines[].target` 只记「调哪个工具的哪个端点」，
 * 字段结构唯一权威是工具自身的 `inputSchema` / `outputSchema`。映射、连接测试、智能映射
 * 每次使用时向该 MCP 服务 listTools，不把结构副本写进 YAML——副本无法自我校验，
 * 工具改字段后只会静默过期。
 *
 * 工具未声明 `outputSchema` 时退回 `target.output_fields`（试调提取/手工录入的字段路径名单）。
 */
import type { TargetApiConfig } from '@/api/client';
import { BUSINESS_MCP_URL, listMCPTools, type MCPToolInfo } from '@/api/mcp';
import { schemaToParams } from './data-engine-helpers';

/** 目标接口结构（平台形态 `{field: {type, required, properties/items}}`，供 flattenFields 消费） */
export interface TargetSchema {
  params: Record<string, unknown>;
  response: Record<string, unknown>;
}

/** 目标服务地址：未落 URL 的引擎按平台固定业务系统 MCP 兜底（与目标设置弹窗同口径）。 */
export function targetServerUrl(target: TargetApiConfig): string {
  return target.server_url || BUSINESS_MCP_URL;
}

/**
 * 工具 schema → 目标结构（纯函数）。
 * 输出取 `dataSchema`（探针剥掉 {success,data,error} 后的 data 结构，映射发生在两个 data 之间）；
 * 无 dataSchema 时退回 `outputSchema`，再退回 `output_fields`（字段路径名单，类型未知）。
 */
export function toolToTargetSchema(
  tool: MCPToolInfo | null | undefined,
  outputFields?: string[],
): TargetSchema {
  const outputSchema = tool?.dataSchema || tool?.outputSchema;
  const response: Record<string, unknown> = outputSchema
    ? schemaToParams(outputSchema)
    : Object.fromEntries((outputFields || []).map(path => [path, { type: '' }]));
  return { params: schemaToParams(tool?.inputSchema), response };
}

/**
 * 实时读取目标工具结构（只读探询，不写平台状态）。
 * 失败抛错由调用方决定降级文案：映射页给空结构 + 提示，连接测试仅丢必填标记。
 */
export async function fetchTargetSchema(target: TargetApiConfig): Promise<TargetSchema> {
  if (!target.tool_name) throw new Error('目标接口未选择工具');
  const result = await listMCPTools(targetServerUrl(target), target.headers);
  if (!result.success) throw new Error(result.error || '目标 MCP 服务不可达');
  const tool = (result.tools || []).find(t => t.name === target.tool_name);
  if (!tool) throw new Error(`目标服务未提供工具: ${target.tool_name}`);
  return toolToTargetSchema(tool, target.output_fields);
}
