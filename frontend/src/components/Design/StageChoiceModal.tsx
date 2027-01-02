'use client';

import { Button, Modal } from 'antd';
import type { StageDefinition } from '@/api/client';

interface StageChoiceModalProps {
  stage: StageDefinition | null;
  modifying: boolean;
  pending: boolean;
  onCancel: () => void;
  onView: () => void;
  onModify: () => void;
}

/** 点击已完成阶段后的二选一弹窗：仅查看（只读瞬态）或修改（后续阶段失效）。 */
export default function StageChoiceModal({
  stage,
  modifying,
  pending,
  onCancel,
  onView,
  onModify,
}: StageChoiceModalProps) {
  return (
    <Modal
      title="选择阶段操作"
      open={!!stage}
      onCancel={onCancel}
      footer={[
        <Button key="cancel" onClick={onCancel}>取消</Button>,
        <Button key="view" onClick={onView}>仅查看</Button>,
        <Button
          key="modify"
          danger
          loading={modifying}
          disabled={pending}
          onClick={onModify}
        >
          修改（后续阶段失效）
        </Button>,
      ]}
    >
      {stage && (
        <div className="text-text-secondary text-sm">
          <p className="text-text-primary">阶段 {stage.id} {stage.name}</p>
          <p className="mt-1">仅查看为只读瞬态，不改变阶段状态；修改并确认后，该阶段之后的阶段将全部失效，需从该阶段按顺序重做。</p>
        </div>
      )}
    </Modal>
  );
}
