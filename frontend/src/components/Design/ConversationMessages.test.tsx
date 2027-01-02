/**
 * ConversationMessages 单测（spec 018 / T034）：
 * 消息渲染（阶段标签、跳过软删）、助手单选按钮可用条件、查看态只读、删除轮次回调。
 */
import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import type { ThreadMessage } from '@/api/client';
import ConversationMessages from './ConversationMessages';

vi.mock('@/lib/markdown', () => ({ renderMarkdown: (text: string) => `<p>${text}</p>` }));

const baseProps = {
  selectedIndex: null as number | null,
  viewingStage: null as string | null,
  sending: false,
  deleting: false,
  archivedUntil: 0,
  onToggleSelect: vi.fn(),
  onDeleteRound: vi.fn(),
};

const msgs = (): ThreadMessage[] => [
  { id: 'u1', role: 'user', content: '第一问', timestamp: '', stage: '阶段1B' },
  { id: 'a1', role: 'assistant', content: '第一答', timestamp: '', stage: '阶段1B' },
];

describe('ConversationMessages', () => {
  it('渲染消息与阶段标签，软删消息不展示', () => {
    render(
      <ConversationMessages
        {...baseProps}
        messages={[
          ...msgs(),
          { id: 'u2', role: 'user', content: '已删问', timestamp: '', deleted_at: '2026-12-01T00:00:00Z' },
        ]}
      />,
    );
    expect(screen.getByText('第一问')).toBeInTheDocument();
    expect(screen.getByText('第一答')).toBeInTheDocument();
    expect(screen.getAllByText('阶段1B')).toHaveLength(2);
    expect(screen.queryByText('已删问')).toBeNull();
  });

  it('点击助手单选按钮切换选中并回传原始下标', () => {
    const onToggleSelect = vi.fn();
    render(<ConversationMessages {...baseProps} messages={msgs()} onToggleSelect={onToggleSelect} />);
    const select = screen.getByRole('button', { name: '选择第 2 条消息中的助手回复' });
    expect(select).toHaveAttribute('aria-pressed', 'false');
    fireEvent.click(select);
    expect(onToggleSelect).toHaveBeenCalledWith(1);
    // 用户消息不提供选择按钮
    expect(screen.queryByRole('button', { name: /选择第 1 条消息/ })).toBeNull();
  });

  it('已选中的助手按钮 aria-pressed 为 true', () => {
    render(<ConversationMessages {...baseProps} messages={msgs()} selectedIndex={1} />);
    expect(screen.getByRole('button', { name: '选择第 2 条消息中的助手回复' })).toHaveAttribute('aria-pressed', 'true');
  });

  it('查看态下选择与删除按钮均禁用且不触发回调', () => {
    const onToggleSelect = vi.fn();
    const onDeleteRound = vi.fn();
    render(
      <ConversationMessages
        {...baseProps}
        messages={msgs()}
        viewingStage="阶段1A"
        onToggleSelect={onToggleSelect}
        onDeleteRound={onDeleteRound}
      />,
    );
    const select = screen.getByRole('button', { name: '选择第 2 条消息中的助手回复' });
    const remove = screen.getByRole('button', { name: '删除第 1 轮对话' });
    expect(select).toBeDisabled();
    expect(remove).toBeDisabled();
    fireEvent.click(select);
    fireEvent.click(remove);
    expect(onToggleSelect).not.toHaveBeenCalled();
    expect(onDeleteRound).not.toHaveBeenCalled();
  });

  it('点击删除按钮回传所在轮次', () => {
    const onDeleteRound = vi.fn();
    render(<ConversationMessages {...baseProps} messages={msgs()} onDeleteRound={onDeleteRound} />);
    fireEvent.click(screen.getByRole('button', { name: '删除第 1 轮对话' }));
    expect(onDeleteRound).toHaveBeenCalledTimes(1);
    expect(onDeleteRound.mock.calls[0][0]).toMatchObject({ ordinal: 1, start: 0, end: 2 });
  });

  it('已归档轮次、发送中、删除中时删除按钮禁用', () => {
    const { rerender } = render(
      <ConversationMessages {...baseProps} messages={msgs()} archivedUntil={1} />,
    );
    expect(screen.getByRole('button', { name: '删除第 1 轮对话' })).toBeDisabled();

    rerender(<ConversationMessages {...baseProps} messages={msgs()} sending />);
    expect(screen.getByRole('button', { name: '删除第 1 轮对话' })).toBeDisabled();

    rerender(<ConversationMessages {...baseProps} messages={msgs()} deleting />);
    expect(screen.getByRole('button', { name: '删除第 1 轮对话' })).toBeDisabled();
  });

  it('流式生成中的空助手消息展示加载态', () => {
    render(
      <ConversationMessages
        {...baseProps}
        sending
        messages={[
          { id: 'u1', role: 'user', content: '问题', timestamp: '' },
          { id: 'a1', role: 'assistant', content: '', timestamp: '' },
        ]}
      />,
    );
    expect(document.querySelector('.ant-spin')).toBeTruthy();
  });
});
