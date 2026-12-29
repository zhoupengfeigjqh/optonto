import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import ModeSelector from './ModeSelector';
import { DEFAULT_OPTIONS } from './constants';

describe('ModeSelector 生成模式与自定义环节', () => {
  it('默认标准模式只展示模式选择与说明', () => {
    render(
      <ModeSelector
        mode="standard" options={DEFAULT_OPTIONS} disabled={false}
        onModeChange={vi.fn()} onOptionChange={vi.fn()}
      />,
    );
    expect(screen.getByLabelText('生成模式')).toHaveValue('standard');
    expect(screen.queryByText(/执行全部 8 个阶段与 6 项本地检查/)).toBeNull();
    expect(screen.queryByRole('group', { name: '自定义执行环节' })).toBeNull();
    expect(screen.queryByRole('checkbox')).toBeNull();
  });

  it('切换快速/自定义模式并展示自定义开关与关闭测试提示', async () => {
    const user = userEvent.setup();
    const onModeChange = vi.fn();
    const onOptionChange = vi.fn();
    const { rerender } = render(
      <ModeSelector
        mode="standard" options={DEFAULT_OPTIONS} disabled={false}
        onModeChange={onModeChange} onOptionChange={onOptionChange}
      />,
    );
    await user.selectOptions(screen.getByLabelText('生成模式'), 'fast');
    expect(onModeChange).toHaveBeenCalledWith('fast');

    rerender(
      <ModeSelector
        mode="fast" options={DEFAULT_OPTIONS} disabled={false}
        onModeChange={onModeChange} onOptionChange={onOptionChange}
      />,
    );
    expect(screen.getByText(/跳过测试生成与测试验证/)).toBeVisible();
    expect(screen.queryByRole('checkbox')).toBeNull();

    rerender(
      <ModeSelector
        mode="custom" options={DEFAULT_OPTIONS} disabled={false}
        onModeChange={onModeChange} onOptionChange={onOptionChange}
      />,
    );
    expect(screen.getByRole('group', { name: '自定义执行环节' })).toBeVisible();
    expect(screen.getAllByRole('checkbox')).toHaveLength(4);
    expect(screen.queryByLabelText('公理生成')).toBeNull();
    expect(screen.getByLabelText('问题拆解')).toBeChecked();
    expect(screen.getByLabelText('测试生成')).toBeChecked();
    expect(screen.queryByText(/已关闭测试验证/)).toBeNull();

    await user.click(screen.getByLabelText('测试生成'));
    expect(onOptionChange).toHaveBeenCalledWith('tests', false);
    await user.click(screen.getByLabelText('术语识别'));
    expect(onOptionChange).toHaveBeenCalledWith('identification', false);

    rerender(
      <ModeSelector
        mode="custom" options={{ ...DEFAULT_OPTIONS, tests: false }} disabled={false}
        onModeChange={onModeChange} onOptionChange={onOptionChange}
      />,
    );
    expect(screen.getByLabelText('测试生成')).not.toBeChecked();
    expect(screen.getByText(/已关闭测试验证/)).toBeVisible();
  });

  it('提交中禁用控件，未知模式回退标准说明', async () => {
    const user = userEvent.setup();
    const { rerender } = render(
      <ModeSelector
        mode="custom" options={{ ...DEFAULT_OPTIONS, atomic: false }} disabled
        onModeChange={vi.fn()} onOptionChange={vi.fn()}
      />,
    );
    expect(screen.getByLabelText('生成模式')).toBeDisabled();
    expect(screen.getByLabelText('问题拆解')).toBeDisabled();
    expect(screen.getByLabelText('问题拆解')).not.toBeChecked();
    await user.click(screen.getByLabelText('术语识别'));
    expect(screen.getByLabelText('术语识别')).toBeChecked();

    rerender(
      <ModeSelector
        mode="unknown" options={DEFAULT_OPTIONS} disabled={false}
        onModeChange={vi.fn()} onOptionChange={vi.fn()}
      />,
    );
    expect(screen.queryByText(/执行全部 8 个阶段与 6 项本地检查/)).toBeNull();
  });
});
