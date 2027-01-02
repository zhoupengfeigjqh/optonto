'use client';

import { Button, Modal } from 'antd';

interface ConversationSummaryModalProps {
  open: boolean;
  archived: { rounds: number; summary: string; tokens?: number } | null;
  onClose: () => void;
}

/** 已归档历史摘要弹窗。 */
export default function ConversationSummaryModal({ open, archived, onClose }: ConversationSummaryModalProps) {
  return (
    <Modal
      title="已归档的历史摘要"
      open={open}
      onCancel={onClose}
      footer={<Button onClick={onClose}>关闭</Button>}
      width={720}
    >
      <div className="py-3">
        <p className="text-text-muted text-xs mb-2">
          前 {archived?.rounds || 0} 轮对话已压缩为摘要注入上下文（约 {archived?.tokens || 0} tokens）。
          原始消息仍完整保留，可正常导出与验证。
        </p>
        <div className="text-text-secondary text-sm whitespace-pre-wrap max-h-96 overflow-y-auto rounded-lg border border-dark-border bg-dark-bg p-3">
          {archived?.summary || '暂无摘要'}
        </div>
      </div>
    </Modal>
  );
}
