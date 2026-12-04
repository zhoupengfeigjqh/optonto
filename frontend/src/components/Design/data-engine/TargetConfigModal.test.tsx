/**
 * TargetConfigModal 单测（章程 III：属性传递 / 事件触发 / 边界条件）。
 *
 * 2026-12-04 方案 B：目标结构不再落盘——弹窗只实时预览工具声明的 inputSchema/outputSchema，
 * 工具未声明 outputSchema 时才以 output_fields（试调提取/手工）兜底。
 * 测试聚焦：打开即拉工具清单、结构只读预览、试调提取写兜底名单、保存载荷、
 * 历史第三方快照的只读兼容、未选齐时的拦截。
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';

vi.mock('@/components/JsonEditor', () => ({
  default: ({ value, onChange }: any) => (
    <textarea data-testid="json-editor" value={value} onChange={e => onChange(e.target.value)} />
  ),
}));
vi.mock('@/api/mcp', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/mcp')>();
  // 只替掉两条探针：常量（BUSINESS_MCP_URL / BUSINESS_MCP_NAME）保持真值，断言才有意义
  return { ...actual, listMCPTools: vi.fn(), callMCPTool: vi.fn() };
});

import TargetConfigModal from './TargetConfigModal';
import * as mcpApi from '@/api/mcp';
import { BUSINESS_MCP_NAME, BUSINESS_MCP_URL } from '@/api/mcp';
import { openSelect, optionTexts, clickOption } from '@/test/antd';
import { emptyTarget } from './data-engine-helpers';

const tools = [
  {
    name: 'query_inventories', description: '查询库存',
    inputSchema: { type: 'object', required: ['rawMaterialId'], properties: { rawMaterialId: { type: 'string' } } },
    outputSchema: { type: 'object', properties: { data: { type: 'array' } } },
  },
  { name: 'create_purchase_record', description: '创建采购单', inputSchema: { type: 'object', properties: { qty: { type: 'integer' } } } },
  {
    name: 'query_purchase_records', title: '查询原材料采购记录',
    description: '查询原材料采购记录（可按采购单号/原材料/关联订单过滤，无参返回全部）',
    inputSchema: { type: 'object', properties: {} }, outputSchema: { type: 'object', properties: {} },
  },
  {
    name: 'query_suppliers', description: '查询供应商（地址/联系人/电话/可供原材料/交期）',
    inputSchema: { type: 'object', properties: {} }, outputSchema: { type: 'object', properties: {} },
  },
];

function setup(overrides: Record<string, unknown> = {}) {
  // toolsResult 是工具清单的注入点：用例若要模拟拉取失败，从这里传
  const { toolsResult, ...rest } = overrides as { toolsResult?: unknown };
  vi.mocked(mcpApi.listMCPTools).mockResolvedValue((toolsResult ?? { success: true, tools }) as any);
  const props = {
    open: true,
    behaviorLabel: '查询库存',
    initialTarget: { ...emptyTarget },
    onCancel: vi.fn(),
    onSave: vi.fn().mockResolvedValue(undefined),
    ...rest,
  };
  render(<TargetConfigModal {...(props as any)} />);
  return props;
}

/**
 * 打开即自动拉工具清单（固定服务），直接选工具。
 * 工具下拉是索引 1（索引 0 是固定的目标服务下拉）。
 */
async function pickTool(toolName = 'query_inventories') {
  await waitFor(() => expect(vi.mocked(mcpApi.listMCPTools)).toHaveBeenCalledWith(BUSINESS_MCP_URL, undefined));
  await waitFor(() => {
    openSelect(1);
    expect(optionTexts().join(' ')).toContain(toolName);
  });
  clickOption(toolName);
}

/** 顶层可见弹窗里的唯一编辑器（试调样例参数在嵌套弹窗内） */
function visibleEditor(): HTMLTextAreaElement {
  const wraps = Array.from(document.querySelectorAll('.ant-modal-wrap'))
    .filter(w => (w as HTMLElement).style.display !== 'none');
  const top = wraps[wraps.length - 1] as HTMLElement | undefined;
  return (top?.querySelector('[data-testid="json-editor"]') ?? document.createElement('textarea')) as HTMLTextAreaElement;
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe('TargetConfigModal — 属性传递', () => {
  it('标题带行为展示名', () => {
    setup();
    expect(screen.getByText(/目标接口设置 - 查询库存/)).toBeInTheDocument();
  });

  it('目标服务固定为业务系统 MCP（下拉仅一项，不再读 MCP 配置）', async () => {
    setup();
    await waitFor(() => expect(vi.mocked(mcpApi.listMCPTools)).toHaveBeenCalled());
    openSelect(0);
    const texts = optionTexts().join(' | ');
    expect(texts).toContain(BUSINESS_MCP_NAME);
    // 方案 A 的硬约束：平台已无「MCP 配置」聚合接口，探针也不得回头读配置
    // （用 in 判断：vi 的模块代理在读取不存在的导出时会直接抛错，而不是返回 undefined）
    expect('getMCPConfig' in mcpApi).toBe(false);
  });

  it('打开即按固定 URL 自动拉取工具清单', async () => {
    setup();
    await waitFor(() =>
      expect(vi.mocked(mcpApi.listMCPTools)).toHaveBeenCalledWith(BUSINESS_MCP_URL, undefined));
  });

  it('工具下拉只显示英文名与中文名（title 优先，无 title 时去括号）', async () => {
    setup();
    await pickTool('query_purchase_records');
    await waitFor(() => {
      openSelect(1);
      const texts = optionTexts().join(' | ');
      expect(texts).toContain('query_purchase_records — 查询原材料采购记录');
      expect(texts).not.toContain('可按采购单号');
      expect(texts).toContain('query_suppliers — 查询供应商');
      expect(texts).not.toContain('地址/联系人');
    });
  });

  it('回显初值：已配 server_url + tool_name 时拉取工具清单并选中', async () => {
    setup({
      initialTarget: { ...emptyTarget, server_url: BUSINESS_MCP_URL, tool_name: 'query_inventories' },
    });
    await waitFor(() => expect(vi.mocked(mcpApi.listMCPTools)).toHaveBeenCalled());
    await waitFor(() => {
      const selected = Array.from(document.querySelectorAll('.ant-select-selection-item')).map(el => el.textContent || '');
      expect(selected.join(' ')).toContain(BUSINESS_MCP_NAME);
      expect(selected.join(' ')).toContain('query_inventories');
    });
  });
});

describe('TargetConfigModal — 结构实时预览（不落盘）', () => {
  it('选中工具后以双栏只读 JSON 展示输入结构与输出结构', async () => {
    setup();
    await pickTool();
    await waitFor(() => expect(screen.getByText(/输入结构（工具 inputSchema/)).toBeInTheDocument());
    expect(screen.getByText(/输出结构（data 内容/)).toBeInTheDocument();
    // 结构层级完整呈现（JSON 文本），不再是逗号拼接的顶层字段名
    expect(document.body.textContent).toContain('rawMaterialId');
  });

  it('工具未声明 outputSchema 时给出兜底输入区与提示', async () => {
    setup();
    await pickTool('create_purchase_record');
    expect(await screen.findByText(/该工具未声明 outputSchema，请用下方/)).toBeInTheDocument();
    expect(screen.getByPlaceholderText(/每行一个字段路径/)).toBeInTheDocument();
  });

  it('工具已声明 outputSchema 时不出现兜底输入区（工具即权威）', async () => {
    setup();
    await pickTool();
    await waitFor(() => expect(screen.getByText(/输入结构（工具 inputSchema/)).toBeInTheDocument());
    expect(screen.queryByPlaceholderText(/每行一个字段路径/)).not.toBeInTheDocument();
  });

  it('选中工具时把固定服务名与工具名带入数据源/接口名称（仍可手改）', async () => {
    setup();
    await pickTool();
    const inputs = Array.from(document.querySelectorAll('input.ant-input')) as HTMLInputElement[];
    const values = inputs.map(i => i.value);
    expect(values).toContain(BUSINESS_MCP_NAME);
    expect(values).toContain('query_inventories');
  });
});

describe('TargetConfigModal — 保存载荷', () => {
  it('保存时组装固定服务形态的 target（server_url 固定、无鉴权 headers、结构不落盘）', async () => {
    const props = setup();
    await pickTool();
    fireEvent.click(screen.getByRole('button', { name: '保 存' }));
    await waitFor(() => expect(props.onSave).toHaveBeenCalledTimes(1));
    const [target] = vi.mocked(props.onSave).mock.calls[0];
    expect(target).toMatchObject({
      server_url: BUSINESS_MCP_URL,
      tool_name: 'query_inventories',
      headers: undefined,
      output_fields: [],
    });
    expect(target).not.toHaveProperty('params');
    expect(target).not.toHaveProperty('response');
  });

  it('工具无 outputSchema 时保存手工填写的输出字段名单', async () => {
    const props = setup();
    await pickTool('create_purchase_record');
    const area = await screen.findByPlaceholderText(/每行一个字段路径/);
    fireEvent.change(area, { target: { value: 'data\n\ndata[*].stock  ' } });
    fireEvent.click(screen.getByRole('button', { name: '保 存' }));
    await waitFor(() => expect(props.onSave).toHaveBeenCalledTimes(1));
    const [target] = vi.mocked(props.onSave).mock.calls[0];
    expect(target).toMatchObject({ output_fields: ['data', 'data[*].stock'] });
  });
});

describe('TargetConfigModal — 试调提取（无 outputSchema 的降级链）', () => {
  it('按输入 schema 生成样例参数并打开试调弹窗', async () => {
    setup();
    await pickTool('create_purchase_record');
    fireEvent.click(screen.getByRole('button', { name: /试调提取/ }));
    expect(await screen.findByText(/试调提取 - create_purchase_record/)).toBeInTheDocument();
    expect(visibleEditor().value).toContain('"qty"');
  });

  it('试调成功时用响应样本反推输出字段名单', async () => {
    setup();
    vi.mocked(mcpApi.callMCPTool).mockResolvedValue({ success: true, data: { data: [{ stock: 35 }] } } as any);
    await pickTool('create_purchase_record');
    fireEvent.click(screen.getByRole('button', { name: /试调提取/ }));
    await screen.findByText(/试调提取 - create_purchase_record/);
    fireEvent.click(screen.getByRole('button', { name: /发送试调/ }));
    await waitFor(() => expect(vi.mocked(mcpApi.callMCPTool)).toHaveBeenCalledTimes(1));
    await waitFor(() => {
      const area = screen.getByPlaceholderText(/每行一个字段路径/) as HTMLTextAreaElement;
      expect(area.value).toContain('data[*].stock');
    });
  });

  it('试调失败时告警（工具返回 success=false）', async () => {
    setup();
    vi.mocked(mcpApi.callMCPTool).mockResolvedValue({ success: false, error: '鉴权失败' } as any);
    await pickTool('create_purchase_record');
    fireEvent.click(screen.getByRole('button', { name: /试调提取/ }));
    await screen.findByText(/试调提取 - create_purchase_record/);
    fireEvent.click(screen.getByRole('button', { name: /发送试调/ }));
    expect(await screen.findByText(/试调失败: 鉴权失败/)).toBeInTheDocument();
  });
});

describe('TargetConfigModal — 历史第三方快照兼容', () => {
  const legacy = 'http://biz:8004/mcp';
  const legacyHeaders = { Authorization: 'Bearer old' };

  it('按快照 URL 与 headers 回显，下拉同时给出固定项与历史项', async () => {
    setup({
      initialTarget: { ...emptyTarget, server_url: legacy, tool_name: 'query_inventories', headers: legacyHeaders },
    });
    await waitFor(() =>
      expect(vi.mocked(mcpApi.listMCPTools)).toHaveBeenCalledWith(legacy, legacyHeaders));
    openSelect(0);
    const texts = optionTexts().join(' | ');
    expect(texts).toContain(BUSINESS_MCP_NAME);
    expect(texts).toContain('历史目标');
  });

  it('保存历史目标时保留原 URL 与 headers（不强制迁移、不断鉴权）', async () => {
    const props = setup({
      initialTarget: { ...emptyTarget, server_url: legacy, tool_name: 'query_inventories', headers: legacyHeaders },
    });
    await waitFor(() => expect(vi.mocked(mcpApi.listMCPTools)).toHaveBeenCalled());
    fireEvent.click(screen.getByRole('button', { name: '保 存' }));
    await waitFor(() => expect(props.onSave).toHaveBeenCalledTimes(1));
    const [target] = vi.mocked(props.onSave).mock.calls[0];
    expect(target).toMatchObject({ server_url: legacy, headers: legacyHeaders });
  });
});

describe('TargetConfigModal — 边界条件', () => {
  it('未选工具时保存按钮禁用', async () => {
    setup();
    await waitFor(() => expect(vi.mocked(mcpApi.listMCPTools)).toHaveBeenCalled());
    expect(screen.getByRole('button', { name: '保 存' })).toBeDisabled();
  });

  it('取消触发 onCancel', () => {
    const props = setup();
    fireEvent.click(screen.getByRole('button', { name: '取 消' }));
    expect(props.onCancel).toHaveBeenCalledTimes(1);
  });

  it('拉取工具清单失败时告警且不崩溃', async () => {
    setup({ toolsResult: { success: false, tools: [], error: '服务未响应' } });
    expect(await screen.findByText(/拉取工具清单失败: 服务未响应/)).toBeInTheDocument();
  });
});
