/**
 * ConversationValidateModal 单测（spec 018 / T028）：
 * 验证中 loading 文案、结果与时间展示、无结果占位、关闭回调。
 */
import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import ConversationValidateModal from './ConversationValidateModal';

function setup(over: Partial<{
  open: boolean; loading: boolean; result: string; time: string; onClose: () => void;
}> = {}) {
  const props = {
    open: true,
    loading: false,
    result: '验证通过：无冲突',
    time: '2026-12-30T10:00:00.000Z',
    onClose: vi.fn(),
    ...over,
  };
  render(<ConversationValidateModal {...props} />);
  return props;
}

describe('ConversationValidateModal', () => {
  it('loading 时展示进行中提示，不展示结果', () => {
    setup({ loading: true });
    expect(screen.getByText('定稿验证结果')).toBeInTheDocument();
    expect(screen.getByText('正在进行一致性和逻辑自洽性检查...')).toBeInTheDocument();
    expect(screen.getByText('从本体建模角度检查概念重叠、规则冲突等问题')).toBeInTheDocument();
    expect(screen.queryByText('验证通过：无冲突')).toBeNull();
  });

  it('展示验证结果与分析时间', () => {
    setup();
    expect(screen.getByText('验证通过：无冲突')).toBeInTheDocument();
    expect(screen.getByText(/分析时间：/)).toBeInTheDocument();
  });

  it('结果为空时展示占位，时间为空时不展示分析时间', () => {
    setup({ result: '', time: '' });
    expect(screen.getByText('无验证结果')).toBeInTheDocument();
    expect(screen.queryByText(/分析时间：/)).toBeNull();
  });

  it('点击底部关闭按钮回传 onClose', () => {
    const props = setup();
    fireEvent.click(screen.getByRole('button', { name: /关\s*闭/ }));
    expect(props.onClose).toHaveBeenCalledTimes(1);
  });
});
