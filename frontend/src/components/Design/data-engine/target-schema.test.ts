/**
 * 目标结构实时探询单测（方案 B：结构不落盘）。
 *
 * 覆盖：工具 schema → 平台结构转换、output_fields 兜底、服务地址兜底、
 * 失败语义（未选工具 / 服务报错 / 工具不存在）——调用方据此决定降级文案。
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';

vi.mock('@/api/mcp', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/mcp')>();
  // 常量（BUSINESS_MCP_URL）保持真值，只替替换探针
  return { ...actual, listMCPTools: vi.fn() };
});

import * as mcpApi from '@/api/mcp';
import { BUSINESS_MCP_URL } from '@/api/mcp';
import { fetchTargetSchema, targetServerUrl, toolToTargetSchema } from './target-schema';
import { emptyTarget, flattenFields } from './data-engine-helpers';

const tool = {
  name: 'query_inventories',
  description: '查询库存',
  inputSchema: {
    type: 'object',
    required: ['rawMaterialId'],
    properties: {
      rawMaterialId: { type: 'string', description: '原材料编号' },
      rawMaterialName: { type: 'string' },
    },
  },
  outputSchema: {
    type: 'object',
    properties: { result: { type: 'array', items: { type: 'object', properties: { stock: { type: 'integer' } } } } },
  },
};

beforeEach(() => {
  vi.clearAllMocks();
});

describe('toolToTargetSchema — schema 转换', () => {
  it('属性传递：inputSchema 转 params（required 落到字段级）', () => {
    const { params } = toolToTargetSchema(tool as any);
    expect(params).toEqual({
      rawMaterialId: { type: 'string', description: '原材料编号', required: true },
      rawMaterialName: { type: 'string' },
    });
  });

  it('属性传递：outputSchema 转 response，数组元素字段带 [*] 路径', () => {
    const { response } = toolToTargetSchema(tool as any);
    expect(flattenFields(response)).toContain('result[*].stock');
  });

  it('降级：工具无 outputSchema 时用 output_fields 名单作 response', () => {
    const bare = { ...tool, outputSchema: undefined };
    const { response } = toolToTargetSchema(bare as any, ['data', 'data[*].stock']);
    expect(flattenFields(response)).toEqual(['data', 'data[*].stock']);
  });

  it('边界：工具缺失（服务未连通/未选工具）返回空结构', () => {
    expect(toolToTargetSchema(null)).toEqual({ params: {}, response: {} });
    expect(toolToTargetSchema(undefined, undefined)).toEqual({ params: {}, response: {} });
  });
});

describe('targetServerUrl — 服务地址兜底', () => {
  it('已落 URL 用原值；缺省按平台固定业务系统 MCP', () => {
    expect(targetServerUrl({ ...emptyTarget, server_url: 'http://x/mcp' })).toBe('http://x/mcp');
    expect(targetServerUrl({ ...emptyTarget })).toBe(BUSINESS_MCP_URL);
  });
});

describe('fetchTargetSchema — 实时探询', () => {
  const target = { ...emptyTarget, server_url: 'http://biz:8004/mcp', tool_name: 'query_inventories' };

  it('属性传递：按目标 URL 与 headers 拉工具清单并取匹配工具', async () => {
    vi.mocked(mcpApi.listMCPTools).mockResolvedValue({ success: true, tools: [tool] } as any);
    const headers = { Authorization: 'Bearer t' };
    const schema = await fetchTargetSchema({ ...target, headers });
    expect(vi.mocked(mcpApi.listMCPTools)).toHaveBeenCalledWith('http://biz:8004/mcp', headers);
    expect(schema.params).toHaveProperty('rawMaterialId');
  });

  it('边界：未选工具直接拒绝（不发起网络请求）', async () => {
    await expect(fetchTargetSchema({ ...emptyTarget })).rejects.toThrow('目标接口未选择工具');
    expect(vi.mocked(mcpApi.listMCPTools)).not.toHaveBeenCalled();
  });

  it('失败：服务返回 success=false 时抛服务错误原因', async () => {
    vi.mocked(mcpApi.listMCPTools).mockResolvedValue({ success: false, tools: [], error: '服务未响应' } as any);
    await expect(fetchTargetSchema(target)).rejects.toThrow('服务未响应');
  });

  it('失败：清单里没有目标工具时抛明确错误', async () => {
    vi.mocked(mcpApi.listMCPTools).mockResolvedValue({ success: true, tools: [] } as any);
    await expect(fetchTargetSchema(target)).rejects.toThrow('目标服务未提供工具: query_inventories');
  });
});
