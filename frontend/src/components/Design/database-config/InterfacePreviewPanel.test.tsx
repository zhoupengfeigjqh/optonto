/** 接口预览面板单测：工具标签/标题、入参摘要与必填口径、同名冲突与警告。 */
import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import InterfacePreviewPanel from './InterfacePreviewPanel';
import type { GeneratedInterface, InterfacePreview } from '@/api/database-connections';

function tool(overrides: Partial<GeneratedInterface> = {}): GeneratedInterface {
  return {
    name: 'query_purchase_record',
    title: '查询采购记录',
    description: '',
    sql: {},
    inputSchema: { type: 'object', properties: {} },
    outputSchema: { type: 'object', properties: {} },
    ...overrides,
  };
}

function preview(overrides: Partial<InterfacePreview> = {}): InterfacePreview {
  return { tools: [tool()], conflicts: [], warnings: [], ...overrides };
}

describe('InterfacePreviewPanel', () => {
  it('渲染工具名标签与标题', () => {
    render(<InterfacePreviewPanel preview={preview()} />);
    const name = screen.getByText('query_purchase_record');
    expect(name).toBeInTheDocument();
    expect(name).toHaveClass('ant-tag-blue');
    expect(screen.getByText('查询采购记录')).toBeInTheDocument();
  });

  it('无业务入参时显示占位文案与「全部可选」口径', () => {
    render(<InterfacePreviewPanel preview={preview()} />);
    expect(screen.getByText('无业务入参')).toBeInTheDocument();
    expect(screen.getByText('全部可选')).toBeInTheDocument();
  });

  it('入参按必填/至少传一个/可选区分，分页参数不计入业务入参', () => {
    const schema = {
      type: 'object',
      properties: {
        status: { type: 'string' },
        code: { type: 'string' },
        keyword: { type: 'string' },
        limit: { type: 'integer' },
      },
      required: ['status'],
      anyOf: [{ required: ['code'] }, { required: ['keyword'] }],
    };
    const { container } = render(
      <InterfacePreviewPanel preview={preview({ tools: [tool({ inputSchema: schema })] })} />,
    );
    const tags = Array.from(container.querySelectorAll('.ant-tag')).map(node => node.className);
    expect(tags.some(cls => cls.includes('orange') || cls.includes('red'))).toBe(true);
    const paramTags = container.querySelectorAll('.space-y-1 .flex-wrap.gap-1 .ant-tag');
    const tagOf = (name: string) => Array.from(paramTags).find(tag => tag.textContent?.startsWith(name));
    expect(tagOf('status')?.className).toMatch(/red/);
    expect(tagOf('code')?.className).toMatch(/geekblue|blue/);
    expect(tagOf('keyword')?.className).toMatch(/geekblue|blue/);
    expect(tagOf('status')?.textContent).toContain('string');
    expect(tagOf('limit')).toBeUndefined();
    expect(screen.queryByText('无业务入参')).toBeNull();
    expect(screen.getByText('必传：status；至少传一个：code/keyword')).toBeInTheDocument();
  });

  it('冲突工具名用橙色标签并在下方给出覆盖提示', () => {
    render(<InterfacePreviewPanel preview={preview({ conflicts: ['query_purchase_record'] })} />);
    const name = screen.getByText('query_purchase_record');
    expect(name).toHaveClass('ant-tag-orange');
    expect(screen.getByText(/同名接口：query_purchase_record/)).toBeInTheDocument();
  });

  it('无冲突时不显示覆盖提示', () => {
    render(<InterfacePreviewPanel preview={preview()} />);
    expect(screen.queryByText(/同名接口/)).toBeNull();
  });

  it('逐条展示警告并渲染多个工具', () => {
    const second = tool({
      name: 'update_purchase_record',
      title: '修改采购记录',
      inputSchema: { type: 'object', properties: { id: { type: 'integer' } }, required: ['id'] },
    });
    render(
      <InterfacePreviewPanel
        preview={preview({ tools: [tool(), second], warnings: ['视图仅支持查询', '无主键已禁用修改/删除'] })}
      />,
    );
    expect(screen.getByText('视图仅支持查询')).toBeInTheDocument();
    expect(screen.getByText('无主键已禁用修改/删除')).toBeInTheDocument();
    expect(screen.getByText('update_purchase_record')).toBeInTheDocument();
    expect(screen.getByText('必传：id')).toBeInTheDocument();
  });
});
