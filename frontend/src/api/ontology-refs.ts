/**
 * 存量本体引用接口（spec 010）：候选清单 + 创建前预检。
 *
 * 契约见 `specs/010-ontology-reuse-context/contracts/ontology-refs.md` A.1 / A.2。
 * 预检是**纯计算**（不落盘），创建才是权威校验点——前端不得据此跳过创建侧校验。
 */
import { request } from './http';

/** 三类顶层条目数（概念不展开属性） */
export interface RefCandidateCounts {
  concepts: number;
  functions: number;
  behaviors: number;
}

export interface OntologyRefCandidate {
  ontology_id: string;
  scenario_id: string;
  scenario_name: string;
  ontology_name: string;
  description: string;
  deployed_version: string;
  counts: RefCandidateCounts;
  referenceable: boolean;
  skip_reason: string | null;
}

export type ConflictKind = 'concept_attribute_mismatch' | 'cross_category_duplicate';

export interface RefConflictParticipant {
  scenario_name: string;
  ontology_name: string;
  detail: string;
}

export interface RefConflict {
  kind: ConflictKind;
  name: string;
  /** 仅跨类目冲突给出涉及的类目（concept / function / behavior） */
  category?: string[] | null;
  participants: RefConflictParticipant[];
  /** 仅同名概念属性不一致时非空，句式由后端固定 */
  differences: string[];
}

export interface PrecheckResult {
  allowed: boolean;
  max_tokens: number;
  token_estimate: number;
  conflicts: RefConflict[];
  reason: string | null;
}

export interface OntologyRefInput {
  scenario_name: string;
  ontology_name: string;
}

export const listOntologyRefCandidates = (params?: {
  excludeScenario?: string;
  excludeOntology?: string;
}) => {
  const search = new URLSearchParams();
  // 二者必须同时给出才生效（后端契约 A.1）
  if (params?.excludeScenario && params?.excludeOntology) {
    search.set('exclude_scenario', params.excludeScenario);
    search.set('exclude_ontology', params.excludeOntology);
  }
  const query = search.toString();
  return request<{ candidates: OntologyRefCandidate[]; max_count: number }>(
    `/api/ontology-refs/candidates${query ? '?' + query : ''}`,
  );
};

export const precheckOntologyRefs = (refs: OntologyRefInput[]) =>
  request<PrecheckResult>('/api/ontology-refs/precheck', {
    method: 'POST',
    body: JSON.stringify({ refs }),
  });

// ─── 本体草稿引用（方案 B：当前本体 AI 初稿，参考建议非硬约束） ──────────────────

export interface DraftRefCounts {
  concepts: number;
  attributes: number;
  relations: number;
  constraints: number;
  /** 草稿的原始 CQ 条数（一并引入，仅作建模目标参考） */
  cqs: number;
}

export interface DraftRefCandidate {
  run_id: string;
  name: string;
  display_name: string;
  topic: string;
  created_at: string;
  status: string;
  delivery_status: string | null;
  delivery_label: string | null;
  question_count: number;
  parent_run_id: string | null;
  referenceable: boolean;
  skip_reason: string | null;
}

export interface DraftRefPrecheckResult {
  allowed: boolean;
  max_tokens: number;
  token_estimate: number;
  reason: string | null;
  name: string;
  display_name: string;
  counts: DraftRefCounts;
}

/** 线程顶层定格的草稿参考快照（创建时生成，草稿后续变化不漂移） */
export interface DraftRefSnapshot {
  snapshot_at: string;
  max_tokens: number;
  token_estimate: number;
  run_id: string;
  name: string;
  display_name: string;
  created_at: string;
  counts: DraftRefCounts;
  prompt_text: string;
}

export const listDraftRefCandidates = (ontologyId: string) =>
  request<{ candidates: DraftRefCandidate[] }>(
    `/api/ontology-refs/draft-candidates?${new URLSearchParams({ ontology_id: ontologyId })}`,
  );

export const precheckDraftRef = (ontologyId: string, runId: string) =>
  request<DraftRefPrecheckResult>('/api/ontology-refs/draft-precheck', {
    method: 'POST',
    body: JSON.stringify({ ontology_id: ontologyId, run_id: runId }),
  });
