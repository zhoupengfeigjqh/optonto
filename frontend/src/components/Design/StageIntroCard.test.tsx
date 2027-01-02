/**
 * StageIntroCard 单测（spec 018 / T020）：说明文案、开始按钮 loading/disabled 与点击回调。
 */
import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import type { StageDefinition } from '@/api/client';
import StageIntroCard from './StageIntroCard';

const STAGE: StageDefinition = {
  id: '阶段1B',
  name: '属性确认',
  unit: '按概念逐个确认属性',
  goal: '确认每个概念的属性清单',
  entry: '阶段1A 已完成',
  exit: '属性清单确认完毕',
};

describe('StageIntroCard', () => {
  it('渲染阶段说明四项内容与标题', () => {
    render(<StageIntroCard stage={STAGE} starting={false} onStart={vi.fn()} />);
    expect(screen.getByRole('region', { name: '阶段说明 阶段1B 属性确认' })).toBeInTheDocument();
    expect(screen.getByText('阶段说明 · 阶段1B 属性确认')).toBeInTheDocument();
    expect(screen.getByText('要做啥')).toBeInTheDocument();
    expect(screen.getByText('确认每个概念的属性清单')).toBeInTheDocument();
    expect(screen.getByText('进入条件')).toBeInTheDocument();
    expect(screen.getByText('阶段1A 已完成')).toBeInTheDocument();
    expect(screen.getByText('单元划分')).toBeInTheDocument();
    expect(screen.getByText('按概念逐个确认属性')).toBeInTheDocument();
    expect(screen.getByText('退出条件')).toBeInTheDocument();
    expect(screen.getByText('属性清单确认完毕')).toBeInTheDocument();
  });

  it('点击「开始本阶段对话」触发 onStart', () => {
    const onStart = vi.fn();
    render(<StageIntroCard stage={STAGE} starting={false} onStart={onStart} />);
    const button = screen.getByRole('button', { name: '开始本阶段对话' });
    fireEvent.click(button);
    expect(onStart).toHaveBeenCalledTimes(1);
  });

  it('starting 或 disabled 时按钮禁用', () => {
    const onStart = vi.fn();
    const { rerender } = render(<StageIntroCard stage={STAGE} starting onStart={onStart} />);
    expect(screen.getByRole('button', { name: /开始本阶段对话/ })).toBeDisabled();
    rerender(<StageIntroCard stage={STAGE} starting={false} disabled onStart={onStart} />);
    const button = screen.getByRole('button', { name: '开始本阶段对话' });
    expect(button).toBeDisabled();
    fireEvent.click(button);
    expect(onStart).not.toHaveBeenCalled();
  });
});
