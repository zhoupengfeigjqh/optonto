/**
 * 连接弹窗单测（章程 III：属性传递 / 事件触发 / 边界条件）。
 *
 * 覆盖四组口径：
 * 1. 未测试前「选择数据库」禁用、确认按钮禁用且原因可见（FR-008/009）；
 * 2. 测试成功激活下拉、提交载荷正确（端口转数字、名称去空格、密码原样）；
 * 3. 修改模式：密码留空 = 不修改、仅改名可不测试直接保存、改参数后必须重查（FR-018）；
 * 4. 三态反馈：测试/保存进行中不重复提交，失败后可重试（FR-020）。
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import type { DatabaseConnection } from '@/api/database-connections';

vi.mock('@/api/database-connections', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/database-connections')>();
  return { ...actual, testConnection: vi.fn(), testSavedConnection: vi.fn() };
});

import ConnectionFormModal from './ConnectionFormModal';
import * as api from '@/api/database-connections';
import { openSelect, optionTexts, clickOption } from '@/test/antd';

const saved: DatabaseConnection = {
  name: '生产库', db_type: 'mysql', host: '10.0.0.12', port: 3306, username: 'readonly',
  database: 'onto_material', created_at: '2026-12-05T02:10:00+00:00', updated_at: '2026-12-05T02:10:00+00:00',
};

function setup(overrides: Partial<React.ComponentProps<typeof ConnectionFormModal>> = {}) {
  const props = {
    open: true,
    mode: 'create' as const,
    initial: null,
    onCancel: vi.fn(),
    onSubmit: vi.fn().mockResolvedValue(undefined),
    ...overrides,
  };
  render(<ConnectionFormModal {...props} />);
  return props;
}

/** 填满新建表单（不含选库） */
function fillForm() {
  fireEvent.change(screen.getByLabelText('连接名称'), { target: { value: '  生产库  ' } });
  fireEvent.change(screen.getByLabelText('地址'), { target: { value: ' 10.0.0.12 ' } });
  fireEvent.change(screen.getByLabelText('用户名'), { target: { value: 'root' } });
  fireEvent.change(screen.getByLabelText('密码'), { target: { value: 'p@ss' } });
}

const dbSelect = () => document.querySelectorAll('.ant-select-selector')[1] as HTMLElement | undefined;
const okButton = (label = '确 认') => screen.getByRole('button', { name: label });

beforeEach(() => {
  vi.clearAllMocks();
});

describe('ConnectionFormModal — 新建：测试与确认的联动', () => {
  it('打开即回填默认端口 3306；未测试时数据库下拉禁用、确认禁用且有原因文案', () => {
    setup();
    expect((screen.getByLabelText('端口') as HTMLInputElement).value).toBe('3306');
    expect(dbSelect()?.parentElement?.className).toContain('ant-select-disabled');
    expect(okButton()).toBeDisabled();
    expect(screen.getByText('请填写连接名称')).toBeInTheDocument();
  });

  it('测试成功激活下拉并列出业务库；选库后确认可点', async () => {
    vi.mocked(api.testConnection).mockResolvedValue({ databases: ['mes', 'onto_material'] });
    setup();
    fillForm();
    fireEvent.click(screen.getByRole('button', { name: '测 试' }));

    await waitFor(() => expect(vi.mocked(api.testConnection)).toHaveBeenCalledTimes(1));
    expect(vi.mocked(api.testConnection).mock.calls[0][0]).toEqual({
      db_type: 'mysql', host: '10.0.0.12', port: 3306, username: 'root', password: 'p@ss',
    });
    await screen.findByText(/测试成功，共 2 个数据库/);

    await waitFor(() => expect(dbSelect()?.parentElement?.className).not.toContain('ant-select-disabled'));
    openSelect(1);
    expect(optionTexts().join('|')).toContain('onto_material');
    clickOption('onto_material');

    await waitFor(() => expect(okButton()).not.toBeDisabled());
    expect(screen.queryByText('请先点「测试」并选择数据库')).toBeNull();
  });

  it('提交载荷：端口转数字、名称与地址去空格、密码原样', async () => {
    vi.mocked(api.testConnection).mockResolvedValue({ databases: ['onto_material'] });
    const props = setup();
    fillForm();
    fireEvent.click(screen.getByRole('button', { name: '测 试' }));
    await waitFor(() => expect(screen.getByText(/测试成功/)).toBeInTheDocument());
    openSelect(1);
    clickOption('onto_material');
    await waitFor(() => expect(okButton()).not.toBeDisabled());

    fireEvent.click(okButton());
    await waitFor(() => expect(props.onSubmit).toHaveBeenCalledTimes(1));
    expect(vi.mocked(props.onSubmit).mock.calls[0][0]).toEqual({
      db_type: 'mysql', name: '生产库', host: '10.0.0.12', port: 3306,
      username: 'root', password: 'p@ss', database: 'onto_material', allow_custom_sql: false,
    });
  });

  it('自定义 SQL 开关默认关闭；打开后提交载荷带 allow_custom_sql=true', async () => {
    vi.mocked(api.testConnection).mockResolvedValue({ databases: ['onto_material'] });
    const props = setup();
    fillForm();
    fireEvent.click(screen.getByRole('button', { name: '测 试' }));
    await waitFor(() => expect(screen.getByText(/测试成功/)).toBeInTheDocument());
    openSelect(1);
    clickOption('onto_material');
    await waitFor(() => expect(okButton()).not.toBeDisabled());

    const toggle = screen.getByRole('switch', { name: '允许自定义 SQL' });
    expect(toggle.getAttribute('aria-checked')).toBe('false');
    fireEvent.click(toggle);
    expect(screen.getByRole('switch', { name: '允许自定义 SQL' }).getAttribute('aria-checked')).toBe('true');

    fireEvent.click(okButton());
    await waitFor(() => expect(props.onSubmit).toHaveBeenCalledTimes(1));
    expect(vi.mocked(props.onSubmit).mock.calls[0][0].allow_custom_sql).toBe(true);
  });

  it('测试失败：提示可区分原因，下拉保持禁用，确认仍不可点', async () => {
    vi.mocked(api.testConnection).mockRejectedValue(new Error('数据库认证失败：用户名或密码错误'));
    setup();
    fillForm();
    fireEvent.click(screen.getByRole('button', { name: '测 试' }));

    expect(await screen.findByText(/数据库认证失败：用户名或密码错误/)).toBeInTheDocument();
    expect(dbSelect()?.parentElement?.className).toContain('ant-select-disabled');
    expect(okButton()).toBeDisabled();
  });

  it('改地址会清空已选库与库列表（旧列表不再可信）；端口非法时确认禁用', async () => {
    vi.mocked(api.testConnection).mockResolvedValue({ databases: ['onto_material'] });
    setup();
    fillForm();
    fireEvent.click(screen.getByRole('button', { name: '测 试' }));
    await waitFor(() => expect(screen.getByText(/测试成功/)).toBeInTheDocument());
    openSelect(1);
    clickOption('onto_material');
    await waitFor(() => expect(okButton()).not.toBeDisabled());

    fireEvent.change(screen.getByLabelText('端口'), { target: { value: '70000' } });
    await waitFor(() => expect(okButton()).toBeDisabled());
    expect(screen.getByText('端口必须是 1–65535 的整数')).toBeInTheDocument();
    expect(dbSelect()?.parentElement?.className).toContain('ant-select-disabled');
  });
});

describe('ConnectionFormModal — 修改模式（回填与重查口径）', () => {
  it('回填已保存参数，密码留空并提示"留空表示不修改密码"', () => {
    setup({ mode: 'edit', initial: saved });
    expect(screen.getByText(/修改数据库连接 - 生产库/)).toBeInTheDocument();
    expect((screen.getByLabelText('密码') as HTMLInputElement).value).toBe('');
    expect(screen.getByText('密码留空表示不修改密码。')).toBeInTheDocument();
    // 只改名也能保存：库沿用已保存值，无需重新测试
    expect(okButton('保 存')).not.toBeDisabled();
  });

  it('仅改名保存：不带密码、不触发任何测试（FR-018）', async () => {
    const props = setup({ mode: 'edit', initial: saved });
    fireEvent.change(screen.getByLabelText('连接名称'), { target: { value: '改名后' } });
    fireEvent.click(okButton('保 存'));

    await waitFor(() => expect(props.onSubmit).toHaveBeenCalledTimes(1));
    expect(vi.mocked(props.onSubmit).mock.calls[0][0]).toMatchObject({
      name: '改名后', password: '', database: 'onto_material', port: 3306,
    });
    expect(vi.mocked(api.testConnection)).not.toHaveBeenCalled();
    expect(vi.mocked(api.testSavedConnection)).not.toHaveBeenCalled();
  });

  it('只换库时测试走已保存凭据（密码不回填，只能用后端存的密码）', async () => {
    vi.mocked(api.testSavedConnection).mockResolvedValue({ databases: ['mes', 'onto_material'] });
    setup({ mode: 'edit', initial: saved });
    fireEvent.click(screen.getByRole('button', { name: '测 试' }));

    await waitFor(() => expect(vi.mocked(api.testSavedConnection)).toHaveBeenCalledWith('生产库'));
    expect(vi.mocked(api.testConnection)).not.toHaveBeenCalled();
    await screen.findByText(/测试成功/);
  });

  it('改了地址但没填密码 → 测试被拦下并提示先填密码；填了新密码则改用表单参数测试', async () => {
    vi.mocked(api.testConnection).mockResolvedValue({ databases: ['onto_material'] });
    setup({ mode: 'edit', initial: saved });

    fireEvent.change(screen.getByLabelText('地址'), { target: { value: '10.0.0.99' } });
    fireEvent.click(screen.getByRole('button', { name: '测 试' }));
    expect(await screen.findByText(/请先填写密码再测试/)).toBeInTheDocument();
    expect(vi.mocked(api.testSavedConnection)).not.toHaveBeenCalled();

    fireEvent.change(screen.getByLabelText('密码'), { target: { value: 'newpass' } });
    fireEvent.click(screen.getByRole('button', { name: '测 试' }));
    await waitFor(() => expect(vi.mocked(api.testConnection)).toHaveBeenCalledTimes(1));
    expect(vi.mocked(api.testConnection).mock.calls[0][0]).toMatchObject({ host: '10.0.0.99', password: 'newpass' });
  });

  it('改端口后已选库被清空，必须先重查重选库才能保存', async () => {
    setup({ mode: 'edit', initial: saved });
    fireEvent.change(screen.getByLabelText('端口'), { target: { value: '3307' } });
    await waitFor(() => expect(okButton('保 存')).toBeDisabled());
    expect(screen.getByText('请先点「测试」并选择数据库')).toBeInTheDocument();
  });
});

describe('ConnectionFormModal — 三态反馈与重复提交', () => {
  it('测试进行中按钮进入 loading 且不可再次触发', async () => {
    let release: (v: { databases: string[] }) => void = () => {};
    vi.mocked(api.testConnection).mockImplementation(() => new Promise(resolve => { release = resolve; }));
    setup();
    fillForm();
    const testBtn = screen.getByRole('button', { name: '测 试' });
    fireEvent.click(testBtn);
    await waitFor(() => expect(testBtn.className).toContain('ant-btn-loading'));
    fireEvent.click(testBtn);
    expect(vi.mocked(api.testConnection)).toHaveBeenCalledTimes(1);

    release({ databases: ['onto_material'] });
    await waitFor(() => expect(testBtn.className).not.toContain('ant-btn-loading'));
  });

  it('保存失败提示后端原因，按钮恢复可再次提交', async () => {
    vi.mocked(api.testConnection).mockResolvedValue({ databases: ['onto_material'] });
    const onSubmit = vi.fn().mockRejectedValue(new Error('数据库 不可达（10.0.0.12:3306），请确认服务已启动'));
    setup({ onSubmit });
    fillForm();
    fireEvent.click(screen.getByRole('button', { name: '测 试' }));
    await waitFor(() => expect(screen.getByText(/测试成功/)).toBeInTheDocument());
    openSelect(1);
    clickOption('onto_material');
    await waitFor(() => expect(okButton()).not.toBeDisabled());

    fireEvent.click(okButton());
    expect(await screen.findByText(/不可达（10.0.0.12:3306）/)).toBeInTheDocument();
    await waitFor(() => expect(okButton()).not.toBeDisabled());
    expect(onSubmit).toHaveBeenCalledTimes(1);
  });

  it('取消回调父组件（不提交、不落任何状态）', () => {
    const props = setup();
    fireEvent.click(screen.getByRole('button', { name: '取 消' }));
    expect(props.onCancel).toHaveBeenCalledTimes(1);
    expect(props.onSubmit).not.toHaveBeenCalled();
  });
});
