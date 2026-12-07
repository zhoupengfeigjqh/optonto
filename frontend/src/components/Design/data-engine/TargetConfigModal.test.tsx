/**
 * TargetConfigModal 单测（章程 III：属性传递 / 事件触发 / 边界条件）。
 *
 * 2026-12-06 用户决策：目标服务改为手填地址（便于接外部 MCP），且**必须先「连接测试」
 * 成功，工具下拉才可选**；业务系统 MCP 仍是默认地址，仅它不展示请求头/信封选项。
 *
 * 2026-12-04 方案 B：目标结构不再落盘——弹窗只实时预览工具声明的 inputSchema/outputSchema，
 * 工具未声明 outputSchema 时才以 output_fields（试调提取/手工）兜底。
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
import { BUSINESS_MCP_NAME, BUSINESS_MCP_URL, MCP_TEST_TIMEOUT_S } from '@/api/mcp';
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
 * 打开即自动对默认地址做一次连接测试，成功后再选工具。
 * 业务 MCP 下只有工具一个 Select（索引 0）；外部地址时另有「信封」Select（索引 1）。
 */
async function pickTool(toolName = 'query_inventories') {
  await waitFor(() => expect(vi.mocked(mcpApi.listMCPTools))
    .toHaveBeenCalledWith(BUSINESS_MCP_URL, undefined, MCP_TEST_TIMEOUT_S));
  await waitFor(() => {
    openSelect(0);
    expect(optionTexts().join(' ')).toContain(toolName);
  });
  clickOption(toolName);
}

/** 工具下拉是否处于禁用态（未测试 / 测试失败时） */
function toolSelectDisabled(): boolean {
  const selector = document.querySelector('.ant-select-selector');
  return Boolean(selector?.parentElement?.className.includes('ant-select-disabled'));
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

  it('目标服务地址默认填业务系统 MCP，且可自由编辑（不再固定下拉）', async () => {
    setup();
    const urlInput = screen.getByLabelText('目标 MCP 服务地址') as HTMLInputElement;
    expect(urlInput.value).toBe(BUSINESS_MCP_URL);
    // 平台已无「MCP 配置」聚合接口，探针也不得回头读配置
    // （用 in 判断：vi 的模块代理在读取不存在的导出时会直接抛错，而不是返回 undefined）
    expect('getMCPConfig' in mcpApi).toBe(false);
  });

  it('打开即按当前地址自动做连接测试（短超时 10s）', async () => {
    setup();
    await waitFor(() =>
      expect(vi.mocked(mcpApi.listMCPTools))
        .toHaveBeenCalledWith(BUSINESS_MCP_URL, undefined, MCP_TEST_TIMEOUT_S));
    expect(await screen.findByText(/连接成功，共 4 个工具/)).toBeInTheDocument();
  });

  it('自动测试不弹 toast（结果只在地址下方），手动点「连接测试」才弹', async () => {
    setup();
    // 自动探测完成：结果落成地址下方的状态文案
    await screen.findByText(/连接成功，共 4 个工具/);
    expect(document.querySelector('.ant-message')).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: '连接测试' }));
    await waitFor(() => expect(document.querySelector('.ant-message')).not.toBeNull());
  });

  it('工具下拉只显示英文名与中文名（title 优先，无 title 时去括号）', async () => {
    setup();
    await pickTool('query_purchase_records');
    await waitFor(() => {
      openSelect(0);
      const texts = optionTexts().join(' | ');
      expect(texts).toContain('query_purchase_records — 查询原材料采购记录');
      expect(texts).not.toContain('可按采购单号');
      expect(texts).toContain('query_suppliers — 查询供应商');
      expect(texts).not.toContain('地址/联系人');
    });
  });

  it('回显初值：已配 server_url + tool_name 时地址回填并选中工具', async () => {
    setup({
      initialTarget: { ...emptyTarget, server_url: BUSINESS_MCP_URL, tool_name: 'query_inventories' },
    });
    expect((screen.getByLabelText('目标 MCP 服务地址') as HTMLInputElement).value).toBe(BUSINESS_MCP_URL);
    await waitFor(() => expect(vi.mocked(mcpApi.listMCPTools)).toHaveBeenCalled());
    await waitFor(() => {
      const selected = Array.from(document.querySelectorAll('.ant-select-selection-item')).map(el => el.textContent || '');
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

describe('TargetConfigModal — 外部（历史快照）目标', () => {
  const legacy = 'http://biz:8004/mcp';
  const legacyHeaders = { Authorization: 'Bearer old' };

  it('按快照 URL 与 headers 回显，并展示请求头与信封选项', async () => {
    setup({
      initialTarget: { ...emptyTarget, server_url: legacy, tool_name: 'query_inventories', headers: legacyHeaders },
    });
    expect((screen.getByLabelText('目标 MCP 服务地址') as HTMLInputElement).value).toBe(legacy);
    await waitFor(() =>
      expect(vi.mocked(mcpApi.listMCPTools)).toHaveBeenCalledWith(legacy, legacyHeaders, MCP_TEST_TIMEOUT_S));
    const headers = screen.getByLabelText('请求头') as HTMLTextAreaElement;
    expect(headers.value).toContain('Bearer old');
    expect(screen.getByText(/目标返回信封/)).toBeInTheDocument();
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

  it('连接测试失败时告警且工具下拉保持禁用', async () => {
    setup({ toolsResult: { success: false, tools: [], error: '服务未响应' } });
    expect(await screen.findByText(/连接测试失败: 服务未响应/)).toBeInTheDocument();
    expect(await screen.findByText(/连接失败：服务未响应/)).toBeInTheDocument();
    expect(toolSelectDisabled()).toBe(true);
  });
});

describe('TargetConfigModal — 地址与连接测试门禁', () => {
  it('改地址后工具下拉立即禁用，必须重新测试才能选工具', async () => {
    setup();
    await pickTool();
    // 回到未测试态：旧清单作废、已选工具清空
    fireEvent.change(screen.getByLabelText('目标 MCP 服务地址'), { target: { value: 'http://other:9000/mcp' } });
    await waitFor(() => expect(toolSelectDisabled()).toBe(true));
    expect(screen.getByRole('button', { name: '保 存' })).toBeDisabled();

    // 手工测试通过后解锁
    vi.mocked(mcpApi.listMCPTools).mockResolvedValue({ success: true, tools } as any);
    fireEvent.click(screen.getByRole('button', { name: '连接测试' }));
    await waitFor(() => expect(vi.mocked(mcpApi.listMCPTools))
      .toHaveBeenCalledWith('http://other:9000/mcp', undefined, MCP_TEST_TIMEOUT_S));
    await waitFor(() => expect(toolSelectDisabled()).toBe(false));
  });

  it('外部地址可填请求头，测试时按 JSON 解析后透传', async () => {
    setup();
    fireEvent.change(screen.getByLabelText('目标 MCP 服务地址'), { target: { value: 'http://ext:9000/mcp' } });
    fireEvent.change(screen.getByLabelText('请求头'), {
      target: { value: '{"Authorization": "Bearer abc"}' },
    });
    fireEvent.click(screen.getByRole('button', { name: '连接测试' }));
    await waitFor(() => expect(vi.mocked(mcpApi.listMCPTools))
      .toHaveBeenCalledWith('http://ext:9000/mcp', { Authorization: 'Bearer abc' }, MCP_TEST_TIMEOUT_S));
  });

  it('请求头不是合法 JSON 时拦下并提示，不发请求', async () => {
    setup();
    await pickTool();
    fireEvent.change(screen.getByLabelText('目标 MCP 服务地址'), { target: { value: 'http://ext:9000/mcp' } });
    fireEvent.change(screen.getByLabelText('请求头'), { target: { value: 'not-json' } });
    vi.mocked(mcpApi.listMCPTools).mockClear();
    fireEvent.click(screen.getByRole('button', { name: '连接测试' }));
    expect(await screen.findByText('请求头不是合法 JSON')).toBeInTheDocument();
    expect(vi.mocked(mcpApi.listMCPTools)).not.toHaveBeenCalled();
  });

  it('业务 MCP 地址保存时清空请求头（无鉴权）', async () => {
    const props = setup();
    await pickTool();
    fireEvent.click(screen.getByRole('button', { name: '保 存' }));
    await waitFor(() => expect(props.onSave).toHaveBeenCalledTimes(1));
    expect(vi.mocked(props.onSave).mock.calls[0][0]).toMatchObject({ headers: undefined });
  });
});
