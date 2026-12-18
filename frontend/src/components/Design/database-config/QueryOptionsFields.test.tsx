/** 查询选项控件单测：必填方式/模糊查询的可用态、提示文案与回调。 */
import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import QueryOptionsFields, { QueryFuzzyOption } from './QueryOptionsFields';

describe('QueryOptionsFields', () => {
  it('有过滤字段时可切换模糊查询，并展示必填方式提示', () => {
    const onRequireModeChange = vi.fn();
    const onFuzzyChange = vi.fn();
    render(
      <QueryOptionsFields
        requireMode="none"
        hasFilterFields
        fuzzy={false}
        onRequireModeChange={onRequireModeChange}
        onFuzzyChange={onFuzzyChange}
      />,
    );
    expect(screen.getByText('所选过滤字段均可选')).toBeInTheDocument();
    expect(screen.getByText('所选过滤字段中字符串列按包含匹配，非字符串列保持精确匹配；空串跳过')).toBeInTheDocument();
    fireEvent.click(screen.getByLabelText('模糊查询'));
    expect(onFuzzyChange).toHaveBeenCalledWith(true);
  });

  it('无过滤字段时禁用必填方式与模糊查询，并给出原因', () => {
    render(
      <QueryOptionsFields
        requireMode="none"
        hasFilterFields={false}
        fuzzy={false}
        onRequireModeChange={vi.fn()}
        onFuzzyChange={vi.fn()}
      />,
    );
    expect(screen.getByText('先选过滤字段，再设置必填方式')).toBeInTheDocument();
    expect(screen.getByText('先选过滤字段，再开启模糊查询')).toBeInTheDocument();
    expect((screen.getByLabelText('模糊查询') as HTMLInputElement).disabled).toBe(true);
  });
});

describe('QueryFuzzyOption', () => {
  it('展示传入提示并由父级控制选中态', () => {
    const onChange = vi.fn();
    render(<QueryFuzzyOption checked disabled={false} hint="已开启" onChange={onChange} />);
    expect(screen.getByText('已开启')).toBeInTheDocument();
    expect((screen.getByLabelText('模糊查询') as HTMLInputElement).checked).toBe(true);
    fireEvent.click(screen.getByLabelText('模糊查询'));
    expect(onChange).toHaveBeenCalledWith(false);
  });
});
