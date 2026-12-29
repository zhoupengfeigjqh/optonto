'use client';

/** 人机定稿 Header 的本体草稿参考标签组（方案 B）。 */
import { Tag, Tooltip } from 'antd';
import type { DraftRefSnapshot } from '@/api/ontology-refs';
import {
  formatDraftSnapshotTime, isDraftMissing,
} from './conversation-draft-refs';

interface Props {
  snapshot: DraftRefSnapshot;
  /** 当前仍存在的草稿 run_id 集合；缺省表示无法判定（不显示缺失态） */
  candidateRunIds?: ReadonlySet<string>;
}

export default function OntologyDraftRefTags({ snapshot, candidateRunIds }: Props) {
  const missing = isDraftMissing(snapshot, candidateRunIds);
  const name = snapshot.display_name || snapshot.name || 'AI 初稿草稿';
  const counts = snapshot.counts;
  return (
    <div className="flex items-center gap-1 flex-wrap" aria-label="已引用的本体草稿">
      <Tooltip
        title={missing
          ? '原草稿已不存在；本定稿仍按创建时的快照生效，内容不会缺失'
          : `概念 ${counts.concepts} / 属性 ${counts.attributes} / 关系 ${counts.relations} / 约束 ${counts.constraints} / 原始 CQ ${counts.cqs}（参考建议，非硬约束）`}
      >
        <Tag color={missing ? undefined : 'purple'} style={missing ? { opacity: 0.55 } : undefined}>
          草稿：{name}
          {missing ? '（原草稿已不存在）' : ''}
        </Tag>
      </Tooltip>
      <Tooltip title={`引用内容约 ${snapshot.token_estimate} / ${snapshot.max_tokens} tokens`}>
        <Tag>快照 {formatDraftSnapshotTime(snapshot.snapshot_at)}</Tag>
      </Tooltip>
    </div>
  );
}
