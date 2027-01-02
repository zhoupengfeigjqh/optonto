'use client';

/**
 * 人机定稿对话页（阶段分片加载）。
 *
 * - 阶段状态与动作编排委托 useConversationStage（start / advance / modify / 导出推进确认）
 * - 阶段条、阶段说明、阶段提示、消息列表、输入区、弹窗均为独立展示组件
 * - 本组件只保留线程加载、消息发送/删除/清空、校验与导出弹窗的页面级编排
 */
import { errorMessage } from '@/lib/values';
import { useEffect, useState, useRef, useCallback } from 'react';
import { Modal, message, Spin } from 'antd';
import { RobotOutlined } from '@ant-design/icons';
import {
  getThread, chatStream, clearChat, deleteRound, exportThread, validateAnalysis,
  listOntologyRefCandidates, listDraftRefCandidates,
  type ThreadMessage, type Thread, type OntologyRefSnapshot, type DraftRefSnapshot,
} from '@/api/client';
import { ApiError, extractErrorMessage } from '@/api/http-error';
import { consumeSseResponse } from '@/lib/sse';
import { isDeletedMessage, type MessageRound } from './conversation-rounds';
import { refIdentityKey } from './conversation-ontology-refs';
import { canExport, canSkip, canValidate, isInputLocked, isSelectionValid } from './conversation-stage';
import { useConversationStage } from './useConversationStage';
import StageStepper from './StageStepper';
import StageIntroCard from './StageIntroCard';
import StageNoticeCard from './StageNoticeCard';
import ConversationHeader from './ConversationHeader';
import ConversationMessages from './ConversationMessages';
import ConversationComposer from './ConversationComposer';
import ConversationExportModal from './ConversationExportModal';
import ConversationValidateModal from './ConversationValidateModal';
import StageChoiceModal from './StageChoiceModal';
import ConversationSummaryModal from './ConversationSummaryModal';

interface Props {
  threadId: string;
  onBack: () => void;
  ontologyId?: string;
  scenarioName?: string;
  ontologyName?: string;
}

export default function ConversationChat({ threadId, onBack, ontologyId, scenarioName, ontologyName }: Props) {
  const [messages, setMessages] = useState<ThreadMessage[]>([]);
  const [loading, setLoading] = useState(true);
  const [sending, setSending] = useState(false);
  const [title, setTitle] = useState('');
  const [version, setVersion] = useState('');
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const abortRef = useRef<AbortController | null>(null);
  const [selectedIndex, setSelectedIndex] = useState<number | null>(null);
  const [showExportModal, setShowExportModal] = useState(false);
  const [validating, setValidating] = useState(false);
  const [validateResult, setValidateResult] = useState('');
  const [showValidateModal, setShowValidateModal] = useState(false);
  const [validateTime, setValidateTime] = useState('');
  const [savedValidate, setSavedValidate] = useState<{ result: string; updated_at: string } | null>(null);
  const [grilling, setGrilling] = useState(true);
  const [deleting, setDeleting] = useState(false);
  const [archived, setArchived] = useState<{ rounds: number; summary: string; tokens?: number } | null>(null);
  const [archivedUntil, setArchivedUntil] = useState(0);
  const [showSummary, setShowSummary] = useState(false);
  const [statusText, setStatusText] = useState('');
  const [errorText, setErrorText] = useState('');
  const [refSnapshot, setRefSnapshot] = useState<OntologyRefSnapshot | null>(null);
  const [refCandidateKeys, setRefCandidateKeys] = useState<Set<string> | undefined>(undefined);
  const [draftSnapshot, setDraftSnapshot] = useState<DraftRefSnapshot | null>(null);
  const [draftCandidateRunIds, setDraftCandidateRunIds] = useState<Set<string> | undefined>(undefined);

  const {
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
  } = useConversationStage({
    threadId,
    reload: () => load(),
    resetSelection: () => setSelectedIndex(null),
  });

  const applyArchive = (ctx?: { summary?: string; covered_until?: number; archived_rounds?: number; summary_tokens?: number } | null) => {
    const coveredUntil = ctx?.covered_until || 0;
    setArchivedUntil(coveredUntil);
    if (ctx && coveredUntil > 0) {
      setArchived({ rounds: ctx.archived_rounds || 0, summary: ctx.summary || '', tokens: ctx.summary_tokens });
    } else {
      setArchived(null);
    }
  };

  function applyThread(thread: Thread, resetTransient: boolean) {
    setTitle(thread.title || '');
    setVersion(thread.version || '');
    setMessages(thread.messages || []);
    setSavedValidate(thread.validate_result || null);
    applyArchive(thread.context);
    applyThreadStage(thread, resetTransient);
    if (resetTransient) {
      setSelectedIndex(null);
      // 上次生成失败已持久化在服务端：刷新/重进页面时补显错误横幅，用户可手动关闭
      setErrorText(thread.last_error?.message || '');
    }
  }

  async function load() {
    setLoading(true);
    try {
      const thread = await getThread(threadId, scenarioName, ontologyName);
      applyThread(thread, true);
      const snapshot = thread.ontology_refs ?? null;
      setRefSnapshot(snapshot);
      if (snapshot?.refs?.length) {
        listOntologyRefCandidates()
          .then((res) => setRefCandidateKeys(new Set(res.candidates.map(refIdentityKey))))
          .catch(() => setRefCandidateKeys(undefined));
      }
      const draft = thread.draft_refs ?? null;
      setDraftSnapshot(draft);
      if (draft) {
        if (ontologyId) {
          listDraftRefCandidates(ontologyId)
            .then((res) => setDraftCandidateRunIds(new Set(res.candidates.map((c) => c.run_id))))
            .catch(() => setDraftCandidateRunIds(undefined));
        } else {
          setDraftCandidateRunIds(undefined);
        }
      }
    } catch (e) {
      message.error('加载对话失败: ' + errorMessage(e));
    } finally {
      setLoading(false);
    }
  }

  /** 发送完成后重新拉取线程：同步最新消息、归档状态与阶段状态 */
  async function refreshThread() {
    try {
      const thread = await getThread(threadId, scenarioName, ontologyName);
      applyThread(thread, false);
      setViewingStage(null);
      setSelectedIndex((prev) => (prev !== null && isSelectionValid(thread.messages || [], prev) ? prev : null));
    } catch { /* 刷新失败不影响本轮对话 */ }
  }

  useEffect(() => { load(); }, [threadId]);

  // 离开页面时中断仍在进行的对话流
  useEffect(() => () => { abortRef.current?.abort(); }, []);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'auto' });
  }, [messages]);

  // 查看历史阶段：滚动到该阶段第一条可见消息；返回当前阶段：滚回底部
  useEffect(() => {
    if (viewingStage) {
      document.querySelector(`[data-msg-stage="${viewingStage}"]`)?.scrollIntoView({ block: 'start' });
    } else {
      messagesEndRef.current?.scrollIntoView({ behavior: 'auto' });
    }
  }, [viewingStage]);

  const handleSend = async (rawText: string) => {
    const text = rawText.trim();
    if (!text || sending || !stageState || isInputLocked(stageState, viewingStage)) return;
    setSending(true);
    setErrorText('');
    const userMsg: ThreadMessage = {
      role: 'user', content: text, timestamp: new Date().toISOString(), stage: stageState.current_stage,
    };
    setMessages((prev) => [...prev, userMsg]);
    const assistantMsg: ThreadMessage = {
      role: 'assistant', content: '', timestamp: '', stage: stageState.current_stage,
    };
    setMessages((prev) => [...prev, assistantMsg]);

    const controller = new AbortController();
    abortRef.current = controller;
    try {
      const response = await chatStream(threadId, text, grilling, controller.signal);
      if (!response.ok) {
        let body: unknown = null;
        try { body = await response.json(); } catch { /* 非 JSON 错误体按状态码兜底 */ }
        throw new ApiError(extractErrorMessage(body, response.status), response.status, body);
      }
      await consumeSseResponse(response, (dataText) => {
        try {
          const data = JSON.parse(dataText);
          if (data.status) setStatusText(data.status);
          if (data.error) setErrorText(String(data.error));
          if (typeof data.token === 'string' && data.token) {
            setMessages((prev) => {
              const updated = [...prev];
              const last = updated[updated.length - 1];
              if (last.role === 'assistant') {
                updated[updated.length - 1] = { ...last, content: last.content + data.token };
              }
              return updated;
            });
          }
        } catch { /* skip parse errors */ }
      });
    } catch (e) {
      if (!(e instanceof Error && e.name === 'AbortError')) setErrorText(errorMessage(e) || '对话请求失败');
    } finally {
      setSending(false);
      setStatusText('');
      abortRef.current = null;
      // 已中断（离开页面）时不再刷新线程
      if (!controller.signal.aborted) await refreshThread();
    }
  };

  const handleConfirmExport = async (payload: { ontologyName: string; content: string }) => {
    if (!stageState || !beginPending('export')) return;
    try {
      const selectedList = selectedIndex !== null ? [selectedIndex] : [];
      const result = await exportThread(
        threadId, payload.ontologyName, payload.content, selectedList, stageState.revision,
      );
      message.success(`文档已生成: ${result.filename}`);
      setShowExportModal(false);
      applyExportResult(result);
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) setShowExportModal(false);
      await handleActionError(e, '导出失败');
    } finally {
      endPending();
    }
  };

  const handleExport = () => {
    if (!canExportNow) return;
    setShowExportModal(true);
  };

  const handleValidate = async () => {
    if (!validateEnabled) return;
    setValidating(true);
    setValidateResult('');
    setValidateTime('');
    setShowValidateModal(true);
    try {
      const selectedList = selectedIndex !== null ? [selectedIndex] : [];
      const result = await validateAnalysis(threadId, selectedList);
      setValidateResult(result.result);
      const saved = { result: result.result, updated_at: new Date().toISOString() };
      setSavedValidate(saved);
      setValidateTime(saved.updated_at);
    } catch (e) {
      setValidateResult(`验证失败: ${errorMessage(e)}`);
    } finally {
      setValidating(false);
    }
  };

  const handleViewValidate = () => {
    if (!savedValidate) return;
    setValidating(false);
    setValidateResult(savedValidate.result);
    setValidateTime(savedValidate.updated_at);
    setShowValidateModal(true);
  };

  const handleClear = () => {
    Modal.confirm({
      title: <span style={{ color: '#fff' }}>确认清空</span>,
      content: <span className="text-text-secondary">清空当前对话的所有消息，此操作不可恢复。</span>,
      okText: '确认清空', cancelText: '取消', okButtonProps: { danger: true },
      onOk: async () => {
        try {
          await clearChat(threadId);
          setMessages([]);
          setSelectedIndex(null);
          setArchived(null);
          setArchivedUntil(0);
          setSavedValidate(null);
          setErrorText('');
          message.success('对话已清空');
        } catch (e) { message.error(errorMessage(e)); }
      },
    });
  };

  const handleDeleteRound = useCallback((round: MessageRound) => {
    const roundMsg = round.startMessage;
    if (!roundMsg.id) return;
    Modal.confirm({
      title: <span style={{ color: '#fff' }}>确认删除本轮对话</span>,
      content: <span className="text-text-secondary">删除后，本轮提问与助手回复将不再展示，也不会进入后续对话上下文，此操作不可恢复。</span>,
      okText: '确认删除', cancelText: '取消', okButtonProps: { danger: true },
      onOk: async () => {
        setDeleting(true);
        try {
          const updated = await deleteRound(threadId, roundMsg.id as string);
          setMessages(updated.messages || []);
          applyArchive(updated.context);
          setSavedValidate(updated.validate_result ?? null);
          setSelectedIndex((prev) => (
            prev !== null && isSelectionValid(updated.messages || [], prev) ? prev : null
          ));
          message.success('本轮对话已删除');
        } catch (e) {
          message.error('删除失败: ' + errorMessage(e));
        } finally {
          setDeleting(false);
        }
      },
    });
  }, [threadId]);

  const handleToggleSelect = useCallback((idx: number) => {
    setSelectedIndex((prev) => (prev === idx ? null : idx));
  }, []);

  const inputLocked = stageState ? isInputLocked(stageState, viewingStage) : true;
  const selectionValid = isSelectionValid(messages, selectedIndex);
  const validateEnabled = canValidate(selectedIndex, messages, viewingStage);
  const skipEnabled = canSkip(stageState, viewingStage, sending || pendingAction !== null, stages);
  const skipTooltip = viewingStage !== null
    ? '只读查看中，请先返回当前阶段'
    : skipEnabled
      ? '跳过当前阶段：不确认、不导出，直接进入下一阶段（对话内容保留）'
      : stageState && !nextStage
        ? '已是最终阶段，无可跳过'
        : '正在处理中，请稍候';
  const canExportNow = !!stageState && canExport(
    stageState, viewingStage, selectedIndex, messages, sending, pendingAction !== null,
  );
  const visibleCount = messages.filter((m) => !isDeletedMessage(m)).length;
  const exportTooltip = viewingStage !== null
    ? '只读查看中，请先返回当前阶段'
    : stageState && !stageState.intro_shown
      ? '请先点击「开始本阶段对话」'
      : stageState?.exported_current
        ? '当前阶段已导出结束，请进入下一阶段'
        : pendingAction !== null
          ? '正在处理中，请稍候'
          : selectionValid
            ? '将选中的助手回复导出为需求文档（保存到需求汇总）'
            : '请先点击助手回复右下角的 ○ 选中内容';
  const validateTooltip = viewingStage !== null
    ? '只读查看中，请先返回当前阶段'
    : validateEnabled
      ? '对选中的助手回复做一致性和逻辑自洽性检查'
      : '请先点击助手回复右下角的 ○ 选中内容';

  if (loading) {
    return <div className="flex items-center justify-center h-64"><Spin /></div>;
  }

  return (
    <div className="flex flex-col h-full">
      <ConversationHeader
        title={title}
        version={version}
        refSnapshot={refSnapshot}
        refCandidateKeys={refCandidateKeys}
        draftSnapshot={draftSnapshot}
        draftCandidateRunIds={draftCandidateRunIds}
        archived={archived}
        savedValidate={savedValidate}
        skipEnabled={skipEnabled}
        skipTooltip={skipTooltip}
        validateEnabled={validateEnabled}
        validateTooltip={validateTooltip}
        exportEnabled={canExportNow}
        exportTooltip={exportTooltip}
        clearEnabled={visibleCount > 0 && viewingStage === null && !sending && pendingAction === null}
        onBack={onBack}
        onShowSummary={() => setShowSummary(true)}
        onSkip={confirmSkip}
        onValidate={handleValidate}
        onViewValidate={handleViewValidate}
        onExport={handleExport}
        onClear={handleClear}
      />

      {stages.length > 0 && stageState && (
        <StageStepper stages={stages} state={stageState} viewingStage={viewingStage} onStageClick={handleStageClick} />
      )}

      {viewingStage && viewingStageDef && (
        <StageNoticeCard
          variant="viewing"
          stage={viewingStageDef}
          modifying={pendingAction === 'modify'}
          onBackToCurrent={() => setViewingStage(null)}
          onModify={() => confirmModify(viewingStageDef)}
        />
      )}
      {!viewingStage && introNeeded && currentStage && (
        <StageIntroCard
          stage={currentStage}
          starting={pendingAction === 'start'}
          disabled={pendingAction !== null}
          onStart={start}
        />
      )}
      {exportedPending && nextStage && (
        <StageNoticeCard
          variant="exported-pending"
          nextStage={nextStage}
          advancing={pendingAction === 'advance'}
          onAdvance={advance}
        />
      )}
      {finished && <StageNoticeCard variant="finished" />}

      <div className="flex-1 min-h-0 overflow-y-auto space-y-4 mb-3 pr-2">
        {visibleCount === 0 ? (
          <div className="flex flex-col items-center justify-center h-48 text-text-muted">
            <RobotOutlined style={{ fontSize: 48, marginBottom: 16 }} />
            <p className="text-sm">开始一段新的人机协同定稿</p>
            <p className="text-xs mt-1">输入您的问题或需求描述，如 DB schema、API 文档和业务需求等，AI 将协助您逐阶段确认并定稿</p>
          </div>
        ) : (
          <ConversationMessages
            messages={messages}
            selectedIndex={selectedIndex}
            viewingStage={viewingStage}
            sending={sending}
            deleting={deleting}
            archivedUntil={archivedUntil}
            onToggleSelect={handleToggleSelect}
            onDeleteRound={handleDeleteRound}
          />
        )}
        {statusText && (
          <div className="flex items-center gap-2 px-1 text-xs text-text-muted">
            <Spin size="small" />
            <span>{statusText}</span>
          </div>
        )}
        <div ref={messagesEndRef} />
      </div>

      {visibleCount > 0 && !selectionValid && (
        <div className="text-center text-text-muted text-xs mb-2">
          {viewingStage ? '只读查看中：可返回当前阶段后选择助手回复'
            : inputLocked ? '点击「开始本阶段对话」或进入下一阶段后继续'
              : '点击助手回复右下角的 ○ 选中内容，然后点击「导出需求」'}
        </div>
      )}

      {errorText && (
        <div className="mb-2 flex items-start justify-between gap-3 rounded-lg border border-red-500/40 bg-red-500/10 px-3 py-2 text-xs text-red-300">
          <span role="alert" className="break-all">调用出错：{errorText}</span>
          <button type="button" onClick={() => setErrorText('')} className="shrink-0 text-text-muted hover:text-text-primary">
            关闭
          </button>
        </div>
      )}

      <ConversationComposer
        grilling={grilling}
        inputLocked={inputLocked}
        sending={sending}
        onChangeGrilling={setGrilling}
        onSend={handleSend}
      />

      <ConversationExportModal
        open={showExportModal}
        ontologyName={ontologyName || ''}
        version={version}
        loading={pendingAction === 'export'}
        onCancel={() => setShowExportModal(false)}
        onConfirm={handleConfirmExport}
      />

      <ConversationValidateModal
        open={showValidateModal}
        loading={validating}
        result={validateResult}
        time={validateTime}
        onClose={() => setShowValidateModal(false)}
      />

      <StageChoiceModal
        stage={stageChoice}
        modifying={pendingAction === 'modify'}
        pending={pendingAction !== null}
        onCancel={() => setStageChoice(null)}
        onView={() => { if (stageChoice) enterView(stageChoice); }}
        onModify={() => { if (stageChoice) confirmModify(stageChoice); }}
      />

      <ConversationSummaryModal open={showSummary} archived={archived} onClose={() => setShowSummary(false)} />
    </div>
  );
}
