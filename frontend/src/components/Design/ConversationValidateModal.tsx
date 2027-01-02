'use client';

import { Button, Modal, Spin } from 'antd';

interface ConversationValidateModalProps {
  open: boolean;
  loading: boolean;
  result: string;
  time: string;
  onClose: () => void;
}

/** 定稿验证结果弹窗（验证中 loading / 结果展示 / 关闭）。 */
export default function ConversationValidateModal({
  open,
  loading,
  result,
  time,
  onClose,
}: ConversationValidateModalProps) {
  return (
    <Modal
      title="定稿验证结果"
      open={open}
      onCancel={onClose}
      footer={<Button onClick={onClose}>关闭</Button>}
      width={700}
    >
      <div className="py-3">
        {loading ? (
          <div className="flex flex-col items-center py-6 gap-3">
            <Spin size="large" />
            <p className="text-text-secondary text-sm">正在进行一致性和逻辑自洽性检查...</p>
            <p className="text-text-muted text-xs">从本体建模角度检查概念重叠、规则冲突等问题</p>
          </div>
        ) : (
          <div>
            {time && (
              <div className="text-text-muted text-xs mb-2">分析时间：{new Date(time).toLocaleString()}</div>
            )}
            <div className="text-text-secondary text-sm whitespace-pre-wrap max-h-96 overflow-y-auto">
              {result || '无验证结果'}
            </div>
          </div>
        )}
      </div>
    </Modal>
  );
}
