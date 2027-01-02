'use client';

import { memo, useMemo } from 'react';
import { Spin, Tooltip } from 'antd';
import {
  CheckCircleFilled, CheckCircleOutlined, DeleteOutlined, RobotOutlined, UserOutlined,
} from '@ant-design/icons';
import type { ThreadMessage } from '@/api/client';
import { renderMarkdown } from '@/lib/markdown';
import { isArchivedRound, isDeletedMessage, messageRounds, type MessageRound } from './conversation-rounds';
import { canToggleSelect } from './conversation-stage';

/** Markdown 正文按内容缓存：消息列表其他变化不重复解析长回复。 */
const MessageMarkdown = memo(function MessageMarkdown({ content }: { content: string }) {
  const html = useMemo(() => renderMarkdown(content), [content]);
  return (
    <div
      className="prose prose-invert max-w-full min-w-0 text-sm"
      dangerouslySetInnerHTML={{ __html: html }}
    />
  );
});

interface ConversationMessagesProps {
  messages: ThreadMessage[];
  selectedIndex: number | null;
  viewingStage: string | null;
  sending: boolean;
  deleting: boolean;
  archivedUntil: number;
  onToggleSelect: (index: number) => void;
  onDeleteRound: (round: MessageRound) => void;
}

/** 消息列表：阶段标签、删除态、助手消息单选按钮与查看态只读。 */
export default function ConversationMessages({
  messages,
  selectedIndex,
  viewingStage,
  sending,
  deleting,
  archivedUntil,
  onToggleSelect,
  onDeleteRound,
}: ConversationMessagesProps) {
  const rounds = useMemo(() => messageRounds(messages), [messages]);
  const roundByStart = useMemo(() => new Map(rounds.map((r) => [r.start, r])), [rounds]);
  const lastVisibleIndex = messages.reduce((acc, m, i) => (isDeletedMessage(m) ? acc : i), -1);

  return (
    <div className="space-y-4">
      {messages.map((msg, idx) => {
        if (isDeletedMessage(msg)) return null;
        const isAssistant = msg.role === 'assistant';
        const isSelected = selectedIndex === idx;
        const hasContent = !!msg.content.trim();
        const round = roundByStart.get(idx);
        const archivedRound = round ? isArchivedRound(round, archivedUntil) : false;
        const deleteDisabled = !round || !msg.id || sending || deleting || archivedRound || viewingStage !== null;
        const deleteTitle = viewingStage !== null
          ? '只读查看中不可删除对话'
          : archivedRound
            ? '已归档的轮次不支持删除'
            : sending
              ? '正在生成回复，暂不可删除'
              : '删除本轮对话';
        const selectable = canToggleSelect(msg, viewingStage);
        const selectDisabledReason = viewingStage !== null
          ? '只读查看中不可选择消息'
          : '选择助手回复';

        return (
          <div key={msg.id ?? idx} data-msg-stage={msg.stage || ''} className={`flex gap-3 ${isAssistant ? 'justify-start' : 'justify-end'}`}>
            {isAssistant && (
              <div className="w-8 h-8 rounded-full bg-accent-blue/20 flex items-center justify-center shrink-0">
                <RobotOutlined style={{ color: '#3b82f6', fontSize: 16 }} />
              </div>
            )}
            <div className={`relative max-w-[75%] min-w-0 rounded-xl px-4 py-2.5 text-sm ${
              isAssistant
                ? 'bg-dark-card border border-dark-border text-text-primary'
                : 'bg-accent-blue text-white'
            }`}>
              {msg.stage && (
                <div className="flex items-center gap-1.5 mb-1 text-xs">
                  <span className="rounded bg-dark-bg/80 px-1.5 py-0.5 text-text-muted">{msg.stage}</span>
                </div>
              )}
              {isAssistant && msg.content ? (
                sending && idx === lastVisibleIndex ? (
                  <div className="whitespace-pre-wrap break-words text-sm">{msg.content}</div>
                ) : (
                  <MessageMarkdown content={msg.content} />
                )
              ) : (
                <div className="whitespace-pre-wrap break-words">{msg.content || (idx === lastVisibleIndex && isAssistant ? <Spin size="small" /> : '')}</div>
              )}
              {msg.timestamp && (
                <div className={`text-xs mt-1 ${isAssistant ? 'text-text-muted' : 'text-white/60'}`}>
                  {new Date(msg.timestamp).toLocaleTimeString()}
                </div>
              )}
              {isAssistant && hasContent && (
                <Tooltip title={selectDisabledReason}>
                  <button
                    type="button"
                    aria-label={`选择第 ${idx + 1} 条消息中的助手回复`}
                    aria-pressed={isSelected}
                    disabled={!selectable}
                    className={`absolute -bottom-2 -right-2 rounded-full w-6 h-6 grid place-items-center focus-visible:ring-2 focus-visible:ring-blue-400 ${
                      selectable ? '' : 'cursor-not-allowed opacity-40'
                    }`}
                    onClick={(e) => {
                      e.stopPropagation();
                      if (selectable) onToggleSelect(idx);
                    }}
                  >
                    {isSelected ? (
                      <CheckCircleFilled style={{ color: '#3b82f6', fontSize: 18, background: '#0a0a0f', borderRadius: '50%' }} />
                    ) : (
                      <CheckCircleOutlined style={{ color: '#64748b', fontSize: 18, background: '#0a0a0f', borderRadius: '50%' }} />
                    )}
                  </button>
                </Tooltip>
              )}
            </div>
            {!isAssistant && round && (
              <Tooltip title={deleteTitle}>
                <button
                  type="button"
                  aria-label={`删除第 ${round.ordinal} 轮对话`}
                  disabled={deleteDisabled}
                  onClick={(e) => { e.stopPropagation(); onDeleteRound(round); }}
                  className={`self-center shrink-0 rounded p-1 transition-colors focus-visible:ring-2 focus-visible:ring-blue-400 ${
                    deleteDisabled ? 'text-text-muted/30 cursor-not-allowed' : 'text-text-muted hover:text-red-400'
                  }`}
                >
                  <DeleteOutlined style={{ fontSize: 14 }} />
                </button>
              </Tooltip>
            )}
            {!isAssistant && (
              <div className="w-8 h-8 rounded-full bg-accent-green/20 flex items-center justify-center shrink-0">
                <UserOutlined style={{ color: '#10b981', fontSize: 16 }} />
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}
