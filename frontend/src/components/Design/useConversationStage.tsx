'use client';

/**
 * 人机定稿阶段交互编排 Hook（start / advance / modify / 导出后推进确认）。
 *
 * 阶段相关状态与动作集中于此，ConversationChat 只做页面编排；
 * 所有阶段请求提交期间共用一把互斥提交锁（pendingAction + pendingRef），
 * 409 冲突统一提示并重新加载线程，400 展示服务端 message 且不改本地阶段状态。
 */
import { useRef, useState } from 'react';
import { Modal, message } from 'antd';
import {
  stageAction,
  type ExportThreadResult, type StageAction, type StageDefinition, type StageState, type Thread,
} from '@/api/client';
import { ApiError } from '@/api/http-error';
import { errorMessage } from '@/lib/values';
import { findStage, laterStages, nextStageOf, stageStatusOf } from './conversation-stage';

export type PendingAction = StageAction | 'export' | null;

export const STAGE_CONFLICT_TEXT = '线程阶段状态已变化，请刷新后重试';

interface UseConversationStageOptions {
  threadId: string;
  /** 重新加载线程（409 冲突时调用） */
  reload: () => Promise<void>;
  /** 清空消息选中态与只读查看态 */
  resetSelection: () => void;
}

export function useConversationStage({ threadId, reload, resetSelection }: UseConversationStageOptions) {
  const [stages, setStages] = useState<StageDefinition[]>([]);
  const [stageState, setStageState] = useState<StageState | null>(null);
  const [viewingStage, setViewingStage] = useState<string | null>(null);
  const [stageChoice, setStageChoice] = useState<StageDefinition | null>(null);
  const [pendingAction, setPendingAction] = useState<PendingAction>(null);
  const pendingRef = useRef<PendingAction>(null);

  const beginPending = (action: NonNullable<PendingAction>): boolean => {
    if (pendingRef.current) return false;
    pendingRef.current = action;
    setPendingAction(action);
    return true;
  };
  const endPending = () => {
    pendingRef.current = null;
    setPendingAction(null);
  };

  const handleActionError = async (e: unknown, fallback: string) => {
    if (e instanceof ApiError && e.status === 409) {
      message.error(STAGE_CONFLICT_TEXT);
      await reload();
      return;
    }
    message.error(errorMessage(e) || fallback);
  };

  /** 把线程响应中的阶段数据同步到本地（resetTransient 为真时同时退出查看态） */
  const applyThreadStage = (thread: Thread, resetTransient: boolean) => {
    setStageState(thread.stage_state);
    setStages(thread.stages || []);
    if (resetTransient) setViewingStage(null);
  };

  const start = async () => {
    if (!stageState || !beginPending('start')) return;
    try {
      const result = await stageAction(threadId, { action: 'start', revision: stageState.revision });
      setStageState(result.stage_state);
    } catch (e) {
      await handleActionError(e, '开始本阶段失败');
    } finally {
      endPending();
    }
  };

  const runAdvance = async (revision: number, fromStage: string) => {
    if (!beginPending('advance')) return;
    try {
      const result = await stageAction(threadId, { action: 'advance', revision, from_stage: fromStage });
      setStageState(result.stage_state);
      resetSelection();
      setViewingStage(null);
    } catch (e) {
      await handleActionError(e, '进入下一阶段失败');
    } finally {
      endPending();
    }
  };

  const advance = async () => {
    if (!stageState) return;
    await runAdvance(stageState.revision, stageState.current_stage);
  };

  const performModify = async (targetId: string) => {
    if (!stageState || !beginPending('modify')) return;
    try {
      const result = await stageAction(threadId, {
        action: 'modify', revision: stageState.revision, stage: targetId,
      });
      setStageState(result.stage_state);
      resetSelection();
      setViewingStage(null);
      message.success(`已进入修改：阶段 ${targetId}`);
      // 后端已删除失效阶段消息与需求文档，重新拉取线程以清空聊天区并同步最新消息下标
      await reload();
    } catch (e) {
      await handleActionError(e, '修改阶段失败');
    } finally {
      endPending();
    }
  };

  const confirmModify = (target: StageDefinition) => {
    setStageChoice(null);
    const later = laterStages(stages, target.id);
    Modal.confirm({
      title: <span style={{ color: '#fff' }}>确认修改阶段 {target.id} {target.name}</span>,
      content: (
        <div className="text-text-secondary">
          <p>确认后将从该阶段重新开始{later.length > 0 ? '，以下后续阶段全部失效：' : '；该阶段为最终阶段，无后续阶段失效。'}</p>
          {later.length > 0 && (
            <ul className="mt-1 list-disc pl-5">
              {later.map((stage) => <li key={stage.id}>{stage.id} {stage.name}</li>)}
            </ul>
          )}
        </div>
      ),
      okText: '确认修改',
      cancelText: '取消',
      okButtonProps: { danger: true },
      onOk: async () => { await performModify(target.id); },
    });
  };

  const handleStageClick = (stageId: string) => {
    if (!stageState || pendingRef.current) return;
    if (stageId === stageState.current_stage) {
      setViewingStage(null);
      return;
    }
    const stage = findStage(stages, stageId);
    if (!stage) return;
    const status = stageStatusOf(stage, stageState, viewingStage, stages);
    if (status === 'invalid') { message.warning('该阶段已失效，需按顺序重做'); return; }
    if (status === 'locked') { message.warning('该阶段尚未解锁，不可跳跃，请按顺序推进'); return; }
    if (stageState.exported_current && nextStageOf(stages, stageState.current_stage)) {
      message.warning('当前阶段已导出结束，请先进入下一阶段');
      return;
    }
    setStageChoice(stage);
  };

  const enterView = (stage: StageDefinition) => {
    setViewingStage(stage.id);
    resetSelection();
    setStageChoice(null);
  };

  /** 跳过当前阶段：不确认、不导出，对话消息保留，直接进入下一阶段。 */
  const performSkip = async () => {
    if (!stageState || !beginPending('skip')) return;
    const skipped = stageState.current_stage;
    try {
      const result = await stageAction(threadId, {
        action: 'skip', revision: stageState.revision, from_stage: skipped,
      });
      setStageState(result.stage_state);
      resetSelection();
      setViewingStage(null);
      message.success(`已跳过阶段 ${skipped}，进入下一阶段`);
    } catch (e) {
      await handleActionError(e, '跳过阶段失败');
    } finally {
      endPending();
    }
  };

  const confirmSkip = () => {
    if (!stageState || !currentStage) return;
    const nextDef = nextStage;
    Modal.confirm({
      title: <span style={{ color: '#fff' }}>确认跳过阶段 {currentStage.id} {currentStage.name}</span>,
      content: (
        <div className="text-text-secondary">
          <p>
            跳过后该阶段不做确认、不生成需求文档，对话将直接进入下一阶段
            {nextDef ? `（${nextDef.id} ${nextDef.name}）` : ''}；该阶段的对话内容仍保留，可随时查看。
          </p>
          <p>注意：后续阶段与最终汇总会缺少该阶段的产出。如需补做，可通过「修改阶段」回到该阶段（后续阶段将全部失效重做）。</p>
        </div>
      ),
      okText: '确认跳过',
      cancelText: '取消',
      okButtonProps: { danger: true },
      onOk: performSkip,
    });
  };

  /** 导出成功：先更新阶段状态，再按 next_stage 弹「是否进入下一阶段」确认 */
  const applyExportResult = (result: ExportThreadResult) => {
    resetSelection();
    setViewingStage(null);
    setStageState(result.stage_state);
    if (!result.next_stage) {
      message.success('需求已导出，全流程结束');
      return;
    }
    const nextDef = findStage(stages, result.next_stage);
    const nextLabel = nextDef ? `${nextDef.id} ${nextDef.name}` : result.next_stage;
    Modal.confirm({
      title: <span style={{ color: '#fff' }}>需求已导出 · 是否进入下一阶段？</span>,
      content: <span className="text-text-secondary">下一阶段：{nextLabel}。取消则留在当前阶段，可稍后手动进入。</span>,
      okText: '进入下一阶段',
      cancelText: '留在当前阶段',
      onOk: async () => {
        await runAdvance(result.stage_state.revision, result.stage_state.current_stage);
      },
    });
  };

  const currentStage = stageState ? findStage(stages, stageState.current_stage) : undefined;
  const viewingStageDef = viewingStage ? findStage(stages, viewingStage) : undefined;
  const nextStageId = stageState ? nextStageOf(stages, stageState.current_stage) : null;
  const nextStage = nextStageId ? findStage(stages, nextStageId) : undefined;
  const introNeeded = !!stageState && !!currentStage && !stageState.intro_shown && viewingStage === null;
  const exportedPending = !!stageState && stageState.exported_current && viewingStage === null && !!nextStage;
  const finished = !!stageState && stageState.exported_current && viewingStage === null && !nextStage;

  return {
    stages,
    stageState,
    viewingStage,
    setViewingStage,
    stageChoice,
    setStageChoice,
    pendingAction,
    beginPending,
    endPending,
    handleActionError,
    applyThreadStage,
    currentStage,
    viewingStageDef,
    nextStage,
    introNeeded,
    exportedPending,
    finished,
    start,
    advance,
    confirmSkip,
    confirmModify,
    enterView,
    handleStageClick,
    applyExportResult,
  };
}
