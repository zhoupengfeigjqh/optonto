'use client';

import { useEffect, useId, useState } from 'react';
import { Input, Modal, message } from 'antd';

interface ConversationExportModalProps {
  open: boolean;
  ontologyName: string;
  version: string;
  loading: boolean;
  onCancel: () => void;
  onConfirm: (payload: { ontologyName: string; content: string }) => void;
}

/** 导出需求弹窗：本体名/版本只读、内容必填并做文件名前置校验。 */
export default function ConversationExportModal({
  open,
  ontologyName,
  version,
  loading,
  onCancel,
  onConfirm,
}: ConversationExportModalProps) {
  const formId = useId();
  const [content, setContent] = useState('');

  useEffect(() => {
    if (open) setContent('');
  }, [open]);

  const handleConfirm = () => {
    if (loading) return;
    const onto = ontologyName.trim();
    const value = content.trim();
    // 以下为 UX 前置校验：权威校验在服务端 thread_store.build_export_doc_name，两侧规则需保持一致
    if (!onto) { message.warning('请输入本体名'); return; }
    if (!value) { message.warning('请输入内容'); return; }
    if (!version) { message.warning('当前对话缺少版本号'); return; }
    const docName = `${onto}_${value}`;
    if (docName.includes('/') || docName.includes('\\')) {
      message.warning('本体名或内容包含非法字符');
      return;
    }
    if (value.toLowerCase() === 'data') {
      message.warning('内容不能使用保留名 data（与线程元数据冲突）');
      return;
    }
    if (docName.length > 120) {
      message.warning('本体名+内容过长（超过120字符）');
      return;
    }
    onConfirm({ ontologyName: onto, content: value });
  };

  return (
    <Modal
      title="导出需求文档"
      open={open}
      onOk={handleConfirm}
      onCancel={() => { if (!loading) onCancel(); }}
      okText="确认导出"
      cancelText="取消"
      confirmLoading={loading}
      okButtonProps={{ disabled: loading }}
      cancelButtonProps={{ disabled: loading }}
    >
      <div className="py-3">
        <label htmlFor={formId + '-ontology'} className="text-text-secondary text-sm block mb-2">本体名</label>
        <Input
          id={formId + '-ontology'}
          value={ontologyName}
          readOnly
          className="bg-dark-bg border-dark-border text-text-primary mb-4"
        />
        <label htmlFor={formId + '-content'} className="text-text-secondary text-sm block mb-2">内容</label>
        <Input
          id={formId + '-content'}
          placeholder="例如：行为"
          value={content}
          onChange={(e) => setContent(e.target.value)}
          className="bg-dark-bg border-dark-border text-text-primary mb-4"
          autoFocus
        />
        <label htmlFor={formId + '-version'} className="text-text-secondary text-sm block mb-2">版本</label>
        <Input
          id={formId + '-version'}
          value={version}
          readOnly
          className="bg-dark-bg border-dark-border text-text-primary"
        />
        <p className="text-text-muted text-xs mt-2">已选中 1 条助手回复 · 同名文件将覆盖 · 导出后请到需求汇总查看</p>
      </div>
    </Modal>
  );
}
