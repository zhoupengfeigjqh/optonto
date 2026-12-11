'use client';

/**
 * 新建 / 修改数据库连接弹窗（两种模式共用一个组件，FR-017）。
 *
 * 交互口径（`contracts/rest-api.md` + FR-008/009/018）：
 * - 「测试」未点之前「选择数据库」下拉禁用；测试通过才填充并激活，失败保持禁用并给出可读原因；
 * - 「确认」仅在「必填齐全 + 已选定数据库」时可点，且禁用原因可见（不静默失效）；
 * - 修改模式密码留空 = 保留原值；连接参数变更会清空已选库与已测试态，必须重测；
 *   只改名则无需重测即可保存（FR-018）；
 * - 测试用哪套凭据由 `testStrategy` 决定（新密码 → 表单参数；只换库 → 已保存凭据）。
 *
 * 保存动作交给父组件（`onSubmit`），本组件只负责表单状态、校验与反馈；
 * 失败文案直接透传后端分类（认证失败 / 不可达 / 超时 / 库不存在），不在此再翻译。
 */
import { useCallback, useEffect, useState } from 'react';
import { Button, Input, Modal, Select, Switch, message } from 'antd';
import type { ConnectionPayload, DatabaseConnection } from '@/api/database-connections';
import { testConnection, testSavedConnection } from '@/api/database-connections';
import {
  EMPTY_FORM,
  buildPayload,
  buildTestPayload,
  canSubmit,
  disabledReason,
  errorText,
  formFromConnection,
  testStrategy,
  type ConnectionFormState,
  type FormMode,
} from './connection-form';

/** 改动这些字段会让"已测试"失效：库列表与已选库必须重来 */
const ENDPOINT_FIELDS: readonly string[] = ['host', 'port', 'username', 'password'];

const isEndpointField = (field: keyof ConnectionFormState): boolean => ENDPOINT_FIELDS.includes(field);

interface Props {
  open: boolean;
  mode: FormMode;
  /** 修改模式回填来源；新建模式传 null */
  initial: DatabaseConnection | null;
  onCancel: () => void;
  /** 保存（创建或更新）：父组件负责调接口、提示成功与刷新；抛错由本组件提示 */
  onSubmit: (payload: ConnectionPayload) => Promise<void>;
}

export default function ConnectionFormModal({ open, mode, initial, onCancel, onSubmit }: Props) {
  const [form, setForm] = useState<ConnectionFormState>(EMPTY_FORM);
  const [databases, setDatabases] = useState<string[]>([]);
  const [testing, setTesting] = useState(false);
  const [saving, setSaving] = useState(false);

  // 每次打开按模式重置：取消不落任何状态（FR-010）
  useEffect(() => {
    if (!open) return;
    setForm(mode === 'edit' && initial ? formFromConnection(initial) : { ...EMPTY_FORM });
    setDatabases([]);
    setTesting(false);
    setSaving(false);
  }, [open, mode, initial]);

  const setField = useCallback((field: keyof ConnectionFormState, value: string) => {
    setForm(prev => {
      const next = { ...prev, [field]: value };
      // 连接参数一变，"已测出的库列表"与"已选库"都不再可信
      if (isEndpointField(field)) next.database = '';
      return next;
    });
    if (isEndpointField(field)) setDatabases([]);
  }, []);

  const handleTest = async () => {
    if (testing || saving) return; // 测试/保存进行中禁止重复提交（FR-020）
    const strategy = testStrategy(form, mode === 'edit' ? initial : null);
    if (strategy === 'need-password') {
      message.warning('修改了地址、端口或用户名，请先填写密码再测试');
      return;
    }
    setTesting(true);
    try {
      const result = strategy === 'saved' && initial
        ? await testSavedConnection(initial.name)
        : await testConnection(buildTestPayload(form));
      setDatabases(result.databases);
      if (result.databases.length === 0) {
        message.warning('该实例下没有可用的业务数据库');
      } else {
        message.success(`测试成功，共 ${result.databases.length} 个数据库`);
      }
    } catch (e) {
      setDatabases([]);
      message.error(errorText(e));
    } finally {
      setTesting(false);
    }
  };

  const handleOk = async () => {
    if (saving || testing) return; // 保存/测试进行中禁止重复提交（FR-020）
    if (!canSubmit(form, mode)) {
      message.warning(disabledReason(form, mode));
      return;
    }
    setSaving(true);
    try {
      await onSubmit(buildPayload(form));
    } catch (e) {
      message.error(errorText(e));
    } finally {
      setSaving(false);
    }
  };

  const submitReady = canSubmit(form, mode);
  const reason = disabledReason(form, mode);

  return (
    <Modal
      title={mode === 'edit' ? `修改数据库连接 - ${initial?.name ?? ''}` : '新建数据库连接'}
      open={open}
      onOk={handleOk}
      onCancel={onCancel}
      okText={mode === 'edit' ? '保存' : '确认'}
      cancelText="取消"
      width={620}
      confirmLoading={saving}
      okButtonProps={{ disabled: !submitReady || testing }}
      forceRender
    >
      <div className="space-y-3">
        <div className="flex gap-2">
          <div className="flex-1">
            <span className="text-text-muted text-xs">数据库类型</span>
            <Select
              value="mysql"
              options={[{ label: 'MySQL', value: 'mysql' }]}
              style={{ width: '100%' }}
              popupClassName="!bg-dark-card"
              aria-label="数据库类型"
            />
          </div>
          <div className="flex-1">
            <span className="text-text-muted text-xs">连接名称</span>
            <Input
              value={form.name}
              aria-label="连接名称"
              placeholder="如：生产库"
              onChange={e => setField('name', e.target.value)}
              className="bg-dark-bg border-dark-border text-text-primary"
            />
          </div>
        </div>

        <div className="flex gap-2">
          <div className="flex-[2]">
            <span className="text-text-muted text-xs">地址</span>
            <Input
              value={form.host}
              aria-label="地址"
              placeholder="主机地址或域名，如 10.0.0.12"
              onChange={e => setField('host', e.target.value)}
              className="bg-dark-bg border-dark-border text-text-primary"
            />
          </div>
          <div className="flex-1">
            <span className="text-text-muted text-xs">端口</span>
            <Input
              value={form.port}
              aria-label="端口"
              inputMode="numeric"
              placeholder="3306"
              onChange={e => setField('port', e.target.value)}
              className="bg-dark-bg border-dark-border text-text-primary"
            />
          </div>
        </div>

        <div className="flex gap-2">
          <div className="flex-1">
            <span className="text-text-muted text-xs">用户名</span>
            <Input
              value={form.username}
              aria-label="用户名"
              onChange={e => setField('username', e.target.value)}
              className="bg-dark-bg border-dark-border text-text-primary"
            />
          </div>
          <div className="flex-1">
            <span className="text-text-muted text-xs">密码</span>
            <Input.Password
              value={form.password}
              aria-label="密码"
              placeholder={mode === 'edit' ? '留空表示不修改密码' : ''}
              onChange={e => setField('password', e.target.value)}
              className="bg-dark-bg border-dark-border text-text-primary"
            />
          </div>
        </div>
        {mode === 'edit' && <p className="text-text-muted text-xs">密码留空表示不修改密码。</p>}

        <div>
          <span className="text-text-muted text-xs">选择数据库</span>
          <div className="flex gap-2 mt-0.5">
            <Select
              value={form.database || undefined}
              placeholder={databases.length > 0 ? '选择数据库' : '请先点右侧「测试」'}
              disabled={databases.length === 0 || testing}
              loading={testing}
              showSearch
              optionFilterProp="label"
              onChange={v => setField('database', v)}
              options={databases.map(name => ({ label: name, value: name }))}
              style={{ flex: 1 }}
              popupClassName="!bg-dark-card"
              aria-label="选择数据库"
            />
            <Button onClick={handleTest} loading={testing} disabled={saving || testing}>测试</Button>
          </div>
        </div>

        {/* 013：自定义 SQL 开关默认关闭；开启意味着该连接上可写任意 SELECT，故提示只读账号 */}
        <div className="flex items-start gap-2">
          <Switch
            checked={form.allowCustomSql}
            onChange={checked => setForm(prev => ({ ...prev, allowCustomSql: checked }))}
            aria-label="允许自定义 SQL"
          />
          <span className="text-text-muted text-xs">
            允许自定义 SQL（默认关闭）。开启后可创建手写/生成的查询接口；
            建议该连接使用<b>只读账号</b>，平台只放行单条 SELECT。
          </span>
        </div>

        {reason && <p className="text-text-muted text-xs">{reason}</p>}
      </div>
    </Modal>
  );
}
