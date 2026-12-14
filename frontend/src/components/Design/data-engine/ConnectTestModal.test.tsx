/**
 * ConnectTestModal 单测（章程 III：属性传递 / 事件触发 / 边界条件）。
 *
 * 覆盖：目标接口展示（MCP 形态 / 未配置占位）、必填标记与参数展示名、
 * 按值形态选择输入控件、发送与关闭、引擎缺失与结果缺失时的空态。
 */
import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import ConnectTestModal, { failureNote } from './ConnectTestModal';
import type { DataEngine } from '@/api/client';

const mcpEngine = {
  name: 'QueryInventory', behavior_name: 'QueryInventory', title: '',
  target: { server_url: 'http://biz:8004/mcp', tool_name: 'query_inventories' },
  input_mapping: {}, output_mapping: {},
} as unknown as DataEngine;

/** 未配置目标（无 server_url / tool_name）的引擎：仅用于空态展示 */
const unconfiguredEngine = {
  name: 'Unconfigured', behavior_name: 'Unconfigured', title: '',
  target: {},
  input_mapping: {}, output_mapping: {},
} as unknown as DataEngine;

function setup(overrides: Record<string, unknown> = {}) {
  const props = {
    open: true,
    engine: mcpEngine,
    behaviorLabel: '查询库存',
    params: { 原材料编号: '' },
    required: { 原材料编号: true },
    result: null,
    loading: false,
    paramLabel: (k: string) => (k === '原材料编号' ? '原材料编号（中文名）' : k),
    onParamChange: vi.fn(),
    onSend: vi.fn(),
    onClose: vi.fn(),
    ...overrides,
  };
  render(<ConnectTestModal {...(props as any)} />);
  return props;
}

describe('ConnectTestModal — 属性传递', () => {
  it('标题带行为展示名', () => {
    setup();
    expect(screen.getByText('连接测试 - 查询库存')).toBeInTheDocument();
  });

  it('MCP 形态展示「MCP 工具名 @ 服务地址」', () => {
    setup();
    // 用正则：Testing Library 默认 normalizer 会把连续空格折叠为单个
    expect(screen.getByText(/MCP\s+query_inventories @ http:\/\/biz:8004\/mcp/)).toBeInTheDocument();
  });

  it('未配置目标时展示「(未配置)」占位', () => {
    setup({ engine: unconfiguredEngine });
    expect(screen.getByText('(未配置)')).toBeInTheDocument();
  });

  it('必填参数加星号，并用 paramLabel 展示中文名', () => {
    setup();
    expect(screen.getByText('原材料编号（中文名）')).toBeInTheDocument();
    expect(screen.getByText('*')).toBeInTheDocument();
  });

  it('非必填参数不加星号', () => {
    setup({ required: { 原材料编号: false } });
    expect(screen.queryByText('*')).not.toBeInTheDocument();
  });

  it('响应结果有 error 字段时按错误色展示', () => {
    setup({ result: { error: '下游不可达' } });
    expect(screen.getByText('下游不可达')).toBeInTheDocument();
  });

  it('响应成功时展示 JSON 全文', () => {
    setup({ result: { data: [{ rawMaterialId: 'RM-001' }] } });
    expect(screen.getByText(/RM-001/)).toBeInTheDocument();
  });
});

describe('ConnectTestModal — 事件触发', () => {
  it('普通字符串参数用单行输入，改动回传参数名与新值', () => {
    const props = setup();
    const input = document.querySelector('input.ant-input') as HTMLInputElement;
    fireEvent.change(input, { target: { value: 'RM-002' } });
    expect(props.onParamChange).toHaveBeenCalledWith('原材料编号', 'RM-002');
  });

  it('JSON 形态参数用多行输入（对象以 { 开头）', () => {
    setup({ params: { 明细: '{"a":1}' } });
    expect(document.querySelector('textarea.ant-input')).toBeTruthy();
  });

  it('点击发送触发 onSend', () => {
    const props = setup();
    fireEvent.click(screen.getByRole('button', { name: /发送请求/ }));
    expect(props.onSend).toHaveBeenCalledTimes(1);
  });

  it('关闭弹窗触发 onClose', () => {
    const props = setup();
    fireEvent.click(document.querySelector('.ant-modal-close') as HTMLElement);
    expect(props.onClose).toHaveBeenCalledTimes(1);
  });

  it('loading 时发送按钮进入加载态', () => {
    setup({ loading: true });
    expect(document.querySelector('.ant-btn-loading')).toBeTruthy();
  });
});

describe('ConnectTestModal — 边界条件', () => {
  it('engine 为 null 时不渲染内容（仅空壳弹窗）', () => {
    setup({ engine: null });
    expect(screen.queryByText(/目标接口：/)).not.toBeInTheDocument();
    expect(screen.queryByText(/发送请求/)).not.toBeInTheDocument();
  });

  it('无请求参数时不渲染「请求参数」区块', () => {
    setup({ params: {} });
    expect(screen.queryByText('请求参数')).not.toBeInTheDocument();
  });

  it('无响应结果时不渲染「响应结果」区块', () => {
    setup({ result: null });
    expect(screen.queryByText('响应结果')).not.toBeInTheDocument();
  });

  it('boolean 参数不渲染输入控件（避免用户改出非法值）', () => {
    setup({ params: { 是否加急: false } });
    expect(document.querySelectorAll('input.ant-input').length).toBe(0);
  });

  it('多行（JSON 形态）参数改动同样回传参数名与新值', () => {
    const props = setup({ params: { 明细: '{"a":1}' } });
    const textarea = document.querySelector('textarea.ant-input') as HTMLTextAreaElement;
    fireEvent.change(textarea, { target: { value: '{"a":2}' } });
    expect(props.onParamChange).toHaveBeenCalledWith('明细', '{"a":2}');
  });

  it('target 缺失时同样按未配置展示（防御空 target）', () => {
    setup({ engine: { ...mcpEngine, target: undefined } });
    expect(screen.getByText('(未配置)')).toBeInTheDocument();
  });
});

describe('failureNote（016 事务失败的结构化补充）', () => {
  it('普通失败（字符串/无扩展字段）不产生补充文案', () => {
    expect(failureNote(undefined)).toBe('');
    expect(failureNote(null)).toBe('');
    expect(failureNote('网络错误')).toBe('');
    expect(failureNote({ message: '调用失败' })).toBe('');
  });

  it('断言失败：第几步 + 原因 + 已回滚 + 不可重试', () => {
    expect(failureNote({ reason: 'assert_failed', step: 2, rolled_back: true, retryable: false }))
      .toBe('第 2 步 · 原因：assert_failed · 已回滚 · 不可重试');
  });

  it('参数非法：零执行（rolled_back=false）且不显示步骤', () => {
    expect(failureNote({ reason: 'param_invalid', rolled_back: false, retryable: false }))
      .toBe('原因：param_invalid · 未执行写入 · 不可重试');
  });

  it('锁等待超时可重试', () => {
    expect(failureNote({ reason: 'lock_timeout', step: 1, rolled_back: true, retryable: true }))
      .toBe('第 1 步 · 原因：lock_timeout · 已回滚 · 可重试');
  });

  it('提交阶段断连：没有 rolled_back → 提示结果不确定（不得按已回滚展示）', () => {
    expect(failureNote({ reason: 'upstream_error', retryable: false }))
      .toBe('原因：upstream_error · 事务结果不确定，请核对数据 · 不可重试');
  });
});

describe('ConnectTestModal — 事务失败展示', () => {
  it('失败信封带扩展字段时，在错误信息下追加第几步/已回滚/可重试', () => {
    setup({
      result: {
        success: false,
        error: {
          code: '400', reason: 'assert_failed', step: 2,
          message: '第 2 步期望影响 1 行，实际 0 行（条件不满足）',
          rolled_back: true, retryable: false,
        },
      },
    });
    expect(screen.getByText(/第 2 步期望影响 1 行/)).toBeInTheDocument();
    expect(screen.getByText('第 2 步 · 原因：assert_failed · 已回滚 · 不可重试')).toBeInTheDocument();
  });

  it('普通失败（无扩展字段）不出现补充行（不回归）', () => {
    setup({ result: { success: false, error: { message: '连接超时' } } });
    expect(screen.getByText('连接超时')).toBeInTheDocument();
    expect(screen.queryByText(/已回滚/)).toBeNull();
  });
});
