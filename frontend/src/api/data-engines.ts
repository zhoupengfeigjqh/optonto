/** 数据引擎（映射执行配置）接口 —— 自原 client.ts 拆出，行为不变。 */
import { request } from './http';

/** 目标接口配置：只记「调哪个工具的哪个端点」，不记工具的字段结构。
 *
 * 结构（输入/输出字段）唯一权威是工具自身的 inputSchema/outputSchema，
 * 设计期由 `/api/mcp-probe/tools` 实时探询（见 data-engine/target-schema.ts），
 * 不落盘、不手改；工具未声明 outputSchema 时才用 `output_fields` 作输出字段兜底。
 */
export interface TargetApiConfig {
  /** MCP 型引擎：下游 MCP 服务地址（Streamable HTTP 端点，选中即落盘） */
  server_url?: string;
  /** MCP 型引擎：下游工具名 */
  tool_name?: string;
  /** 工具未声明 outputSchema 时的输出字段名单（试调提取/手工录入，供输出映射下拉） */
  output_fields?: string[];
  /** 目标返回信封口径：auto（默认，顶层 success 为布尔才认）/ success_data_error / none（整包即 data） */
  envelope?: 'auto' | 'success_data_error' | 'none';
  /** 连接下游 MCP 携带的 HTTP 头（远程鉴权） */
  headers?: Record<string, string>;
}

export interface DataEngine {
  name: string;
  /** 中文名：恒等于所属行为的中文名（保存时由后端按 behavior_name 同步，前端不单独编辑） */
  title?: string;
  behavior_name: string;
  target: TargetApiConfig;
  input_mapping: Record<string, string>;
  output_mapping: Record<string, string>;
}

export const getDataEngines = (ontologyId: string) =>
  request<DataEngine[]>(`/api/ontologies/${ontologyId}/data-engines`);

export const createDataEngine = (ontologyId: string, data: DataEngine) =>
  request<DataEngine>(`/api/ontologies/${ontologyId}/data-engines`, { method: 'POST', body: JSON.stringify(data) });

export const deleteDataEngine = (ontologyId: string, name: string) =>
  request<{ message: string }>(`/api/ontologies/${ontologyId}/data-engines/${encodeURIComponent(name)}`, { method: 'DELETE' });

export const updateDataEngine = (ontologyId: string, name: string, data: DataEngine) =>
  request<DataEngine>(`/api/ontologies/${ontologyId}/data-engines/${encodeURIComponent(name)}`, { method: 'PUT', body: JSON.stringify(data) });

export interface MappingAnalysis {
  status: string;
  message: string;
  issues: string[];
}

export interface BehaviorResult {
  success: boolean;
  data: unknown;
  error: { code: string; message: string } | null;
}

export const analyzeMapping = (ontologyId: string, name: string, body?: {
  onto_input_fields: string[];
  target_input_fields: string[];
  onto_output_fields: string[];
  target_output_fields: string[];
}) =>
  request<MappingAnalysis & { input_mapping: Record<string, string>; output_mapping: Record<string, string> }>(
    `/api/ontologies/${ontologyId}/data-engines/${encodeURIComponent(name)}/analyze-mapping`,
    { method: 'POST', body: body ? JSON.stringify(body) : undefined }
  );

export const callBehavior = (ontologyId: string, name: string, params: Record<string, unknown>) =>
  // 统一信封（2026-12-04）：失败是 success=false + error，不再有 status_code/headers
  request<BehaviorResult>(
    `/api/ontologies/${ontologyId}/behaviors/${encodeURIComponent(name)}/call`,
    { method: 'POST', body: JSON.stringify({ params }) }
  );


