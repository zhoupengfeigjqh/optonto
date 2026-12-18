/** 本体（Ontology）与本体文件接口 —— 自原 client.ts 拆出，行为不变。 */
import { request } from './http';
import type { Behavior, Concept, ConceptRelation, Function, ObjectRelation, Rule, Security } from './design';
import type { DataEngine } from './data-engines';

export interface Ontology {
  id: string;
  scenario_id: string;
  name: string;
  description: string;
  creator: string;
  scenario_name?: string;
  has_version?: boolean;
  active_version?: string | null;
  /** 已部署版本（从 ontology.yaml metadata.deployed_version 解析，空串表示未部署） */
  deployed_version?: string;
  created_at: string;
  updated_at: string;
}

// 旧接口缺少版本字段，不能用空的部署版本判断是否待构建。
export function hasVersion(ontology: Ontology) {
  return ontology.has_version !== false && ontology.active_version !== null;
}

export interface OntologyData {
  concepts: Concept[];
  /** 概念关系（类级公理）：SubClassOf / EquivalentClass / DisjointWith */
  concept_relations?: ConceptRelation[];
  /** 对象关系（实例级有向边） */
  object_relations: ObjectRelation[];
  behaviors: Behavior[];
  rules: Rule[];
  securities: Security[];
  data_engines: DataEngine[];
  functions?: Function[];
}

export const getOntologies = (scenarioId: string) =>
  request<Ontology[]>(`/api/ontologies/by-scenario/${scenarioId}`);

/** 跨场景全量本体列表（智能体对话的本体范围选择器用；条目含 scenario_name/ontology_name） */
export interface OntologyScopeOption {
  id: string;
  scenario_name: string;
  ontology_name: string;
  description?: string;
}
export const listAllOntologies = () =>
  request<OntologyScopeOption[]>('/api/ontologies');

export const createOntology = (data: { scenario_id: string; name: string; description?: string; creator?: string }) =>
  request<Ontology>('/api/ontologies', { method: 'POST', body: JSON.stringify(data) });

export const deleteOntology = (id: string) =>
  request<{ message: string }>(`/api/ontologies/${id}`, { method: 'DELETE' });

export const getOntology = (id: string) =>
  request<Ontology>(`/api/ontologies/${id}`);

export const updateOntology = (id: string, data: { name?: string; description?: string; creator?: string }) =>
  request<Ontology>(`/api/ontologies/${id}`, { method: 'PUT', body: JSON.stringify(data) });

export const getOntologyData = (id: string) =>
  request<OntologyData>(`/api/ontologies/${id}/data`);

// ─── 本体 YAML 文件 ───────────────────────────────────────────────────────

export interface YamlFile {
  path: string;
  content: string;
  updated_at?: string;
}

export const getFileContent = (ontologyId: string) =>
  request<YamlFile>(`/api/ontologies/${ontologyId}/files/content`);

export const saveFileContent = (ontologyId: string, data: YamlFile) =>
  request<{ message: string }>(`/api/ontologies/${ontologyId}/files/content`, { method: 'PUT', body: JSON.stringify(data) });
