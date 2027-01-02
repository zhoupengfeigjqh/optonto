/**
 * ConceptAttributeModal 单测：status 生命周期属性为可选项（spec 003 FR-004/FR-005 调整 2027-01-02）。
 *
 * 覆盖：未定义 status / 已定义但未填枚举值 → 展示非阻断提示且保存仍可提交；
 * 已定义（含继承）且枚举非空 → 不提示；类型非 string / 多个 status 仍阻断保存。
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react';
import { message } from 'antd';

vi.mock('@/api/client', () => ({
  updateAttributes: vi.fn(),
}));

import ConceptAttributeModal from './ConceptAttributeModal';
import * as api from '@/api/client';
import type { Concept } from '@/api/client';

const concept = (over: Partial<Concept> = {}): Concept => ({
  name: 'RawMaterial',
  title: '原材料',
  attributes: [{ name: 'rawMaterialId', type: 'string' }],
  ...over,
} as Concept);

function setup(over: Partial<Concept> = {}) {
  const onSaved = vi.fn();
  render(
    <ConceptAttributeModal
      open
      concept={concept(over)}
      parentAttrs={[]}
      ontologyId="o1"
      onClose={vi.fn()}
      onSaved={onSaved}
    />,
  );
  return { onSaved };
}

beforeEach(() => {
  vi.mocked(api.updateAttributes).mockReset().mockResolvedValue([]);
  message.destroy();
});

describe('ConceptAttributeModal — status 可选', () => {
  it('未定义 status：展示非阻断提示，保存仍提交并给出 warning', async () => {
    const warn = vi.spyOn(message, 'warning');
    const { onSaved } = setup();
    expect(screen.getByText(/该概念未定义 status（生命周期状态）属性：不阻断保存/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /保\s*存/ }));
    await waitFor(() => expect(api.updateAttributes).toHaveBeenCalledWith(
      'o1',
      'RawMaterial',
      expect.any(Array),
      {},
    ));
    expect(warn).toHaveBeenCalledWith('该概念未定义 status（生命周期状态）属性，已继续保存；如需声明行为状态跃迁请补充');
    await waitFor(() => expect(onSaved).toHaveBeenCalled());
  });

  it('status 已定义但未填枚举值：提示但不阻断保存', async () => {
    const warn = vi.spyOn(message, 'warning');
    const { onSaved } = setup({ attributes: [{ name: 'status', type: 'string' }] });
    expect(screen.getByText(/status（生命周期状态）属性未填写枚举值：不阻断保存/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /保\s*存/ }));
    await waitFor(() => expect(warn).toHaveBeenCalledWith('status（生命周期状态）属性未填写枚举值，已继续保存；如需声明行为状态跃迁请补充'));
    await waitFor(() => expect(api.updateAttributes).toHaveBeenCalled());
    await waitFor(() => expect(onSaved).toHaveBeenCalled());
  });

  it('自有 status 已定义且枚举非空：不出现提示', async () => {
    setup({
      attributes: [
        { name: 'status', type: 'string', constraint: { enum: ['在用', '停用'] } },
      ],
    });
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).queryByText(/该概念未定义 status/)).toBeNull();
    expect(within(dialog).queryByText(/未填写枚举值/)).toBeNull();
  });

  it('status 继承自父概念：同样不出现提示', async () => {
    setup({
      inherited_attributes: [{ name: 'status', type: 'string', constraint: { enum: ['草稿', '已发布'] } }],
    });
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).queryByText(/该概念未定义 status/)).toBeNull();
    expect(within(dialog).queryByText(/未填写枚举值/)).toBeNull();
  });

  it('status 类型非 string 仍阻断保存（格式错误，不属于未填）', async () => {
    const warn = vi.spyOn(message, 'warning');
    setup({ attributes: [{ name: 'status', type: 'number' }] });
    fireEvent.click(screen.getByRole('button', { name: /保\s*存/ }));
    await waitFor(() => expect(warn).toHaveBeenCalledWith('status（生命周期状态）属性的类型必须是 string'));
    expect(api.updateAttributes).not.toHaveBeenCalled();
  });

  it('多个 status 仍阻断保存（同名属性先行拦下）', async () => {
    const warn = vi.spyOn(message, 'warning');
    setup({
      attributes: [
        { name: 'status', type: 'string', constraint: { enum: ['A'] } },
        { name: 'status', type: 'string', constraint: { enum: ['B'] } },
      ],
    });
    fireEvent.click(screen.getByRole('button', { name: /保\s*存/ }));
    await waitFor(() => expect(warn).toHaveBeenCalled());
    expect(api.updateAttributes).not.toHaveBeenCalled();
  });
});
