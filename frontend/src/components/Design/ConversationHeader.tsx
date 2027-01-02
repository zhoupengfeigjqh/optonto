'use client';

import { Button, Space, Tooltip } from 'antd';
import {
  ArrowLeftOutlined, ClearOutlined, FileSearchOutlined, FileTextOutlined, HistoryOutlined, AuditOutlined, FastForwardOutlined,
} from '@ant-design/icons';
import type { DraftRefSnapshot, OntologyRefSnapshot } from '@/api/client';
import OntologyRefTags from './OntologyRefTags';
import OntologyDraftRefTags from './OntologyDraftRefTags';

interface ConversationHeaderProps {
  title: string;
  version: string;
  refSnapshot: OntologyRefSnapshot | null;
  refCandidateKeys?: Set<string>;
  draftSnapshot: DraftRefSnapshot | null;
  draftCandidateRunIds?: Set<string>;
  archived: { rounds: number; summary: string; tokens?: number } | null;
  savedValidate: { result: string; updated_at: string } | null;
  skipEnabled: boolean;
  skipTooltip: string;
  validateEnabled: boolean;
  validateTooltip: string;
  exportEnabled: boolean;
  exportTooltip: string;
  clearEnabled: boolean;
  onBack: () => void;
  onShowSummary: () => void;
  onSkip: () => void;
  onValidate: () => void;
  onViewValidate: () => void;
  onExport: () => void;
  onClear: () => void;
}

/** 人机定稿顶部栏：返回、标题/版本、引用标签、归档徽标与跳过/验证/分析结果/导出/清空按钮。 */
export default function ConversationHeader({
  title,
  version,
  refSnapshot,
  refCandidateKeys,
  draftSnapshot,
  draftCandidateRunIds,
  archived,
  savedValidate,
  skipEnabled,
  skipTooltip,
  validateEnabled,
  validateTooltip,
  exportEnabled,
  exportTooltip,
  clearEnabled,
  onBack,
  onShowSummary,
  onSkip,
  onValidate,
  onViewValidate,
  onExport,
  onClear,
}: ConversationHeaderProps) {
  return (
    <div className="flex items-center justify-between mb-4">
      <div className="flex items-center gap-3">
        <Button aria-label="返回定稿列表" type="text" icon={<ArrowLeftOutlined />} onClick={onBack} className="text-text-muted hover:text-text-primary" />
        <h3 className="text-base font-semibold text-text-primary truncate max-w-md">{title || '新定稿'}</h3>
        {version && <span className="text-sm text-text-secondary">{version}</span>}
        {refSnapshot && <OntologyRefTags snapshot={refSnapshot} candidateKeys={refCandidateKeys} />}
        {draftSnapshot && <OntologyDraftRefTags snapshot={draftSnapshot} candidateRunIds={draftCandidateRunIds} />}
        {archived && (
          <Tooltip title="早期对话已压缩为摘要注入上下文，原文仍完整保留，可正常导出与验证">
            <button
              type="button"
              onClick={onShowSummary}
              className="flex items-center gap-1 rounded-full border border-dark-border px-2 py-0.5 text-xs text-text-muted hover:text-text-primary transition-colors"
            >
              <HistoryOutlined style={{ fontSize: 12 }} />
              前 {archived.rounds} 轮已归档
            </button>
          </Tooltip>
        )}
      </div>
      <Space>
        <Tooltip title={skipTooltip}>
          <Button icon={<FastForwardOutlined />} onClick={onSkip} disabled={!skipEnabled} size="small">跳过阶段</Button>
        </Tooltip>
        <Tooltip title={validateTooltip}>
          <Button icon={<AuditOutlined />} onClick={onValidate} disabled={!validateEnabled} size="small">验证</Button>
        </Tooltip>
        <Tooltip title={savedValidate ? '查看最近一次验证的分析结果' : '暂无分析结果，请先选中助手回复并点击「验证」'}>
          <Button icon={<FileSearchOutlined />} onClick={onViewValidate} disabled={!savedValidate} size="small">分析结果</Button>
        </Tooltip>
        <Tooltip title={exportTooltip}>
          <Button icon={<FileTextOutlined />} onClick={onExport} disabled={!exportEnabled} size="small">导出需求</Button>
        </Tooltip>
        <Tooltip title="清空当前对话的所有消息，此操作不可恢复">
          <Button icon={<ClearOutlined />} onClick={onClear} disabled={!clearEnabled} size="small">清空对话</Button>
        </Tooltip>
      </Space>
    </div>
  );
}
