'use client';

import { useState } from 'react';
import { Button, Input, Switch, Tooltip } from 'antd';
import { SendOutlined } from '@ant-design/icons';

interface ConversationComposerProps {
  grilling: boolean;
  inputLocked: boolean;
  sending: boolean;
  onChangeGrilling: (checked: boolean) => void;
  onSend: (text: string) => void;
}

/**
 * 对话输入区：拷问模式开关、输入框与发送按钮（锁定时置灰并提示）。
 *
 * 输入内容为组件内部状态：每次键入只重渲染输入区，不触发父级对话页与消息列表重渲染。
 */
export default function ConversationComposer({
  grilling,
  inputLocked,
  sending,
  onChangeGrilling,
  onSend,
}: ConversationComposerProps) {
  const [value, setValue] = useState('');

  const submit = () => {
    const text = value.trim();
    if (!text || sending || inputLocked) return;
    setValue('');
    onSend(text);
  };

  return (
    <div className="flex gap-2 items-end border-t border-dark-border pt-3">
      <div className="flex-1">
        <div className="flex items-center gap-1 mb-1 px-0.5">
          <Tooltip title="开启后，助手会先对模糊点、矛盾点和关键决策逐个发问（每题附推荐答案），收敛后再输出；同一小问题最多追问 3 轮">
            <span className="text-xs text-text-muted select-none">拷问模式</span>
          </Tooltip>
          <Switch aria-label="拷问模式" size="small" checked={grilling} onChange={onChangeGrilling} disabled={inputLocked} />
        </div>
        <Input.TextArea
          aria-label="需求或问题"
          value={value}
          onChange={(e) => setValue(e.target.value)}
          onPressEnter={(e) => { if (!e.shiftKey) { e.preventDefault(); submit(); } }}
          placeholder={inputLocked ? '当前阶段已锁定输入，请先按提示操作' : '输入您的需求或问题... (Shift+Enter 换行)'}
          rows={2}
          className="bg-dark-bg border-dark-border text-text-primary"
          disabled={sending || inputLocked}
        />
      </div>
      <Button
        type="primary"
        icon={<SendOutlined />}
        onClick={submit}
        loading={sending}
        disabled={!value.trim() || inputLocked}
        className="mb-0.5"
      >
        发送
      </Button>
    </div>
  );
}
