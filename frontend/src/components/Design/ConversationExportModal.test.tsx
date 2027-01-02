/**
 * ConversationExportModal 单测（spec 018 / T027）：
 * 只读字段与提示文案、内容校验分支（空/保留名/超长/路径分隔符/缺版本）、确认回调与 loading 禁用。
 */
import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { message } from 'antd';
import ConversationExportModal from './ConversationExportModal';

interface Overrides {
  open?: boolean;
  ontologyName?: string;
  version?: string;
  loading?: boolean;
}

function setup(over: Overrides = {}) {
  const props = {
    open: true,
    ontologyName: '行为',
    version: 'v1.00',
    loading: false,
    onCancel: vi.fn(),
    onConfirm: vi.fn(),
    ...over,
  };
  const utils = render(<ConversationExportModal {...props} />);
  return { props, ...utils };
}

const contentInput = () => screen.getByPlaceholderText('例如：行为');

describe('ConversationExportModal', () => {
  it('渲染本体名/版本只读字段、内容占位与提示文案', () => {
    setup();
    expect(screen.getByText('导出需求文档')).toBeInTheDocument();
    const ontoInput = screen.getByLabelText('本体名');
    expect(ontoInput).toHaveValue('行为');
    expect(ontoInput).toHaveAttribute('readonly');
    const versionInput = screen.getByLabelText('版本');
    expect(versionInput).toHaveValue('v1.00');
    expect(versionInput).toHaveAttribute('readonly');
    expect(contentInput()).toHaveValue('');
    expect(screen.getByText('已选中 1 条助手回复 · 同名文件将覆盖 · 导出后请到需求汇总查看')).toBeInTheDocument();
  });

  it('输入内容后确认回传去除首尾空白的值', () => {
    const { props } = setup();
    fireEvent.change(contentInput(), { target: { value: '  行为  ' } });
    fireEvent.click(screen.getByRole('button', { name: '确认导出' }));
    expect(props.onConfirm).toHaveBeenCalledWith({ ontologyName: '行为', content: '行为' });
  });

  it('内容为空时 warning 且不确认', () => {
    const warn = vi.spyOn(message, 'warning');
    const { props } = setup();
    fireEvent.click(screen.getByRole('button', { name: '确认导出' }));
    expect(warn).toHaveBeenCalledWith('请输入内容');
    expect(props.onConfirm).not.toHaveBeenCalled();
  });

  it('本体名为空时 warning 请输入本体名', () => {
    const warn = vi.spyOn(message, 'warning');
    const { props } = setup({ ontologyName: '   ' });
    fireEvent.change(contentInput(), { target: { value: '行为' } });
    fireEvent.click(screen.getByRole('button', { name: '确认导出' }));
    expect(warn).toHaveBeenCalledWith('请输入本体名');
    expect(props.onConfirm).not.toHaveBeenCalled();
  });

  it('缺少版本号时 warning', () => {
    const warn = vi.spyOn(message, 'warning');
    const { props } = setup({ version: '' });
    fireEvent.change(contentInput(), { target: { value: '行为' } });
    fireEvent.click(screen.getByRole('button', { name: '确认导出' }));
    expect(warn).toHaveBeenCalledWith('当前对话缺少版本号');
    expect(props.onConfirm).not.toHaveBeenCalled();
  });

  it('路径分隔符 / 与 \\ 均被拦截', () => {
    const warn = vi.spyOn(message, 'warning');
    const { props } = setup();
    fireEvent.change(contentInput(), { target: { value: 'a/b' } });
    fireEvent.click(screen.getByRole('button', { name: '确认导出' }));
    fireEvent.change(contentInput(), { target: { value: 'a\\b' } });
    fireEvent.click(screen.getByRole('button', { name: '确认导出' }));
    expect(warn).toHaveBeenCalledTimes(2);
    expect(warn).toHaveBeenNthCalledWith(1, '本体名或内容包含非法字符');
    expect(warn).toHaveBeenNthCalledWith(2, '本体名或内容包含非法字符');
    expect(props.onConfirm).not.toHaveBeenCalled();
  });

  it('内容为保留名 data（大小写不敏感）被拦截', () => {
    const warn = vi.spyOn(message, 'warning');
    const { props } = setup();
    fireEvent.change(contentInput(), { target: { value: 'DATA' } });
    fireEvent.click(screen.getByRole('button', { name: '确认导出' }));
    expect(warn).toHaveBeenCalledWith('内容不能使用保留名 data（与线程元数据冲突）');
    expect(props.onConfirm).not.toHaveBeenCalled();
  });

  it('本体名+内容超过 120 字符被拦截', () => {
    const warn = vi.spyOn(message, 'warning');
    const { props } = setup();
    fireEvent.change(contentInput(), { target: { value: 'a'.repeat(118) } });
    fireEvent.click(screen.getByRole('button', { name: '确认导出' }));
    expect(warn).toHaveBeenCalledWith('本体名+内容过长（超过120字符）');
    expect(props.onConfirm).not.toHaveBeenCalled();
  });

  it('loading 时确认与取消按钮禁用且不触发回调', () => {
    const { props } = setup({ loading: true });
    const ok = screen.getByRole('button', { name: /确认导出/ });
    const cancel = screen.getByRole('button', { name: /取\s*消/ });
    expect(ok).toBeDisabled();
    expect(cancel).toBeDisabled();
    fireEvent.click(ok);
    fireEvent.click(cancel);
    expect(props.onConfirm).not.toHaveBeenCalled();
    expect(props.onCancel).not.toHaveBeenCalled();
  });

  it('点击取消回传 onCancel；重新打开时内容重置', () => {
    const { props, rerender } = setup();
    fireEvent.click(screen.getByRole('button', { name: /取\s*消/ }));
    expect(props.onCancel).toHaveBeenCalledTimes(1);

    fireEvent.change(contentInput(), { target: { value: '行为' } });
    expect(contentInput()).toHaveValue('行为');
    rerender(<ConversationExportModal {...props} open={false} />);
    rerender(<ConversationExportModal {...props} open />);
    expect(contentInput()).toHaveValue('');
  });
});
