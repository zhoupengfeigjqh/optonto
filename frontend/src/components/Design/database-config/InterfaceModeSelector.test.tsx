/** 模式入口单测（016 US2）：互斥、可取消、开关受控、键盘可达。 */
import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import InterfaceModeSelector from './InterfaceModeSelector';

function setup(value: 'none' | 'custom' | 'script', allowCustomSql = true) {
  const onChange = vi.fn();
  const view = render(
    <InterfaceModeSelector allowCustomSql={allowCustomSql} value={value} onChange={onChange} />,
  );
  return { onChange, view };
}

describe('InterfaceModeSelector', () => {
  it('开关关闭时整体不渲染（两个入口都不出现）', () => {
    const { view } = setup('none', false);
    expect(view.container.textContent).toBe('');
    expect(screen.queryByRole('checkbox')).toBeNull();
  });

  it('勾选事务 → 回调 script（互斥由弹窗按值渲染保证）', () => {
    const { onChange } = setup('none');
    fireEvent.click(screen.getByLabelText('使用自定义事务'));
    expect(onChange).toHaveBeenCalledTimes(1);
    expect(onChange).toHaveBeenCalledWith('script');
  });

  it('已选事务时再点一次 = 取消，回到 none', () => {
    const { onChange } = setup('script');
    fireEvent.click(screen.getByLabelText('使用自定义事务'));
    expect(onChange).toHaveBeenCalledWith('none');
  });

  it('已选 SQL 时点事务 → 直接切到 script（不先回退）', () => {
    const { onChange } = setup('custom');
    fireEvent.click(screen.getByLabelText('使用自定义事务'));
    expect(onChange).toHaveBeenCalledTimes(1);
    expect(onChange).toHaveBeenCalledWith('script');
  });

  it('已选事务时点 SQL → 切到 custom', () => {
    const { onChange } = setup('script');
    fireEvent.click(screen.getByLabelText('使用自定义 SQL 查询'));
    expect(onChange).toHaveBeenCalledWith('custom');
  });

  it('两个入口在组内、可聚焦（Tab 可达）', () => {
    setup('custom');
    const group = screen.getByRole('group', { name: '接口模式' });
    expect(group).toBeInTheDocument();
    const boxes = screen.getAllByRole('checkbox');
    expect(boxes).toHaveLength(2);
    boxes.forEach(box => expect(box).not.toHaveAttribute('tabindex', '-1'));
  });
});
