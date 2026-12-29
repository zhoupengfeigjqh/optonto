import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { AlertBox, Btn, PanelCard, SpinDot, ToneTag } from './ui';

describe('ui 原子组件', () => {
  it('ToneTag 按色调渲染标签内容', () => {
    render(<ToneTag tone="green" big>通过</ToneTag>);
    expect(screen.getByText('通过').className).toContain('text-emerald-400');
    expect(screen.getByText('通过').className).toContain('text-xs');
  });

  it('AlertBox 红色告警带 alert 角色，支持图标、标题、正文与操作', async () => {
    const user = userEvent.setup();
    const onClick = vi.fn();
    render(
      <AlertBox tone="red" icon="✕" title="错误标题" actions={<button type="button" onClick={onClick}>重试</button>}>
        错误详情
      </AlertBox>,
    );
    const alert = screen.getByRole('alert');
    expect(alert).toHaveTextContent('错误标题');
    expect(alert).toHaveTextContent('错误详情');
    expect(alert).toHaveTextContent('✕');
    await user.click(screen.getByRole('button', { name: '重试' }));
    expect(onClick).toHaveBeenCalledTimes(1);
  });

  it('AlertBox 非红色不带 alert 角色且允许无标题', () => {
    render(<AlertBox tone="gray" icon="i">仅正文</AlertBox>);
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(screen.getByText('仅正文')).toBeVisible();
  });

  it('PanelCard 渲染标题、副标题、右侧操作与子内容', () => {
    render(
      <PanelCard title="面板标题" sub="副标题" right={<span>右侧</span>} className="extra">
        <p>面板正文</p>
      </PanelCard>,
    );
    expect(screen.getByRole('heading', { name: '面板标题' })).toBeVisible();
    expect(screen.getByText('副标题')).toBeVisible();
    expect(screen.getByText('右侧')).toBeVisible();
    expect(screen.getByText('面板正文')).toBeVisible();
  });

  it('Btn 支持变体、尺寸、禁用与点击；SpinDot 对读屏隐藏', async () => {
    const user = userEvent.setup();
    const onClick = vi.fn();
    render(
      <div>
        <Btn variant="primary" size="lg" onClick={onClick}>主要按钮</Btn>
        <Btn variant="danger" size="sm" disabled>禁用按钮</Btn>
        <SpinDot />
      </div>,
    );
    await user.click(screen.getByRole('button', { name: '主要按钮' }));
    expect(onClick).toHaveBeenCalledTimes(1);
    expect(screen.getByRole('button', { name: '禁用按钮' })).toBeDisabled();
    expect(document.querySelector('.animate-spin')).toHaveAttribute('aria-hidden', 'true');
  });
});
