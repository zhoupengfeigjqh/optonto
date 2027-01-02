/**
 * 本体视图（OntologyGraph）的模型层：常量、节点/边类型与纯函数 `buildOntologyGraph`。
 *
 * 视图组件只负责状态与交互，图数据口径在此收口，便于单独补测。
 *
 * 连线口径（2026-12-08 起）：
 * - 行为 → 关联概念（标量 `behavior.related_concept`）
 * - 规则 → 绑定行为（标量 `rule.behavior`）
 * - 函数 → 关联概念（`functions[].related_concepts`，仅图内存在的概念）
 * - 概念 → 概念（`object_relations`，带关系名标签）
 * - 规则**不再**与函数连线（原 `rule.related_functions` 连线已移除）
 */
import { effectiveAttributes } from '@/api/client';
import type { Concept, OntologyData } from '@/api/client';
import { isManyToManyCardinality } from '@/utils/cardinality';
import { escapeHtml } from './graph-chart-shared';

// ─── 属性展示名：优先中文 title，缺失回退英文属性名 ──────────────────

export const attrLabel = (a: { name: string; title?: string }): string =>
  a.title || a.name;

// ─── 类型 ────────────────────────────────────────────────────────────────

export interface GraphNode {
  id: string;
  name: string;
  title: string;
  category: number;
  symbolSize: number;
  itemStyle?: { color?: string };
  description?: string;
  attributes?: { name: string; type: string; title?: string }[];
}

export interface GraphEdge {
  source: string;
  target: string;
  label?: { show: boolean; formatter: string; color?: string; fontSize?: number; fontWeight?: string };
  lineStyle?: { color?: string; width?: number; curveness?: number; type?: 'solid' | 'dashed' | 'dotted' };
}

export interface GraphCategory {
  name: string;
  itemStyle: { color: string };
}

export interface GraphModel {
  nodes: GraphNode[];
  edges: GraphEdge[];
  categories: GraphCategory[];
}

// ─── 常量 ────────────────────────────────────────────────────────────────

export const CATEGORIES: GraphCategory[] = [
  { name: '概念', itemStyle: { color: '#3b82f6' } },
  { name: '行为', itemStyle: { color: '#10b981' } },
  { name: '规则', itemStyle: { color: '#f59e0b' } },
  { name: '函数', itemStyle: { color: '#a855f7' } },
  { name: '关系', itemStyle: { color: '#8b5cf6' } },
];

export const CATEGORY_LABELS = CATEGORIES.map(c => c.name);

/** 概念节点 category 值（仅概念允许悬停提示与点击详情） */
export const CONCEPT_CATEGORY = 0;

/** 节点悬停提示 HTML：仅概念节点返回内容，行为/规则/函数一律返回空串。 */
export function formatNodeTooltip(node: GraphNode): string {
  if (node.category !== CONCEPT_CATEGORY) return '';
  let html = `<div style="font-size:13px;color:#e2e8f0">`;
  html += `<strong style="font-size:14px">${escapeHtml(node.title)}</strong>`;
  if (node.title !== node.name) {
    html += `<br/><span style="color:#64748b;font-size:11px">${escapeHtml(node.name)}</span>`;
  }
  html += `<br/><span style="color:#94a3b8">${escapeHtml(CATEGORY_LABELS[node.category] || '')}</span>`;
  if (node.description) {
    html += `<br/><span style="color:#94a3b8">${escapeHtml(node.description)}</span>`;
  }
  if (node.attributes && node.attributes.length > 0) {
    html += `<br/><br/><span style="color:#64748b">属性：</span>`;
    node.attributes.forEach(a => {
      html += `<br/><span style="color:#94a3b8">  ${escapeHtml(attrLabel(a))} (${escapeHtml(a.type)})</span>`;
    });
  }
  html += '</div>';
  return html;
}

// ─── 纯函数 ──────────────────────────────────────────────────────────────

const getTitle = (item: { name: string; title?: string }): string =>
  item.title || item.name;

/**
 * 按可见类别过滤图：只保留分类命中的节点，两端都存活的边才保留。
 * categories 保持完整（category 索引需与数组下标一致），图例数据由视图层另算。
 */
export function filterGraphByCategories(graph: GraphModel, visible: number[]): GraphModel {
  const keep = new Set(visible);
  const nodes = graph.nodes.filter(n => keep.has(n.category));
  const ids = new Set(nodes.map(n => n.id));
  const edges = graph.edges.filter(e => ids.has(e.source) && ids.has(e.target));
  return { nodes, edges, categories: graph.categories };
}

/** 按关键字匹配节点（中文名或英文名，忽略大小写与首尾空白），返回命中的节点 id */
export function findMatchingNodeIds(graph: GraphModel, keyword: string): string[] {
  const q = keyword.trim().toLowerCase();
  if (!q) return [];
  return graph.nodes
    .filter(n => n.title.toLowerCase().includes(q) || n.name.toLowerCase().includes(q))
    .map(n => n.id);
}

export function buildOntologyGraph(data: OntologyData | null, concepts: Concept[]): GraphModel {
  if (!data) return { nodes: [], edges: [], categories: CATEGORIES };

  const nodes: GraphNode[] = [];
  const nodeIds = new Set<string>();
  const edges: GraphEdge[] = [];

  // Concept nodes（属性取有效属性：自有 ∪ 继承，spec 005）
  const conceptMap = new Map(concepts.map(c => [c.name, c]));
  data.concepts.forEach(c => {
    nodes.push({
      id: `concept:${c.name}`,
      name: c.name,
      title: getTitle(c),
      category: 0,
      symbolSize: 55,
      description: c.description,
      attributes: effectiveAttributes(conceptMap.get(c.name) || c),
    });
    nodeIds.add(`concept:${c.name}`);
  });

  // Behavior nodes
  data.behaviors.forEach(b => {
    nodes.push({
      id: `behavior:${b.name}`,
      name: b.name,
      title: getTitle(b),
      category: 1,
      symbolSize: 40,
      description: b.description,
    });
    nodeIds.add(`behavior:${b.name}`);

    // 行为关联概念唯一（标量）
    if (b.related_concept) {
      const targetId = `concept:${b.related_concept}`;
      if (nodeIds.has(targetId)) {
        edges.push({
          source: `behavior:${b.name}`,
          target: targetId,
          lineStyle: { color: '#10b981', width: 1.5, type: 'dashed' as const },
        });
      }
    }
  });

  // Rule nodes
  data.rules.forEach(r => {
    nodes.push({
      id: `rule:${r.name}`,
      name: r.name,
      title: getTitle(r),
      category: 2,
      symbolSize: 35,
      description: r.description,
    });
    nodeIds.add(`rule:${r.name}`);

    // 规则绑定行为唯一（标量）
    if (r.behavior) {
      const targetId = `behavior:${r.behavior}`;
      if (nodeIds.has(targetId)) {
        edges.push({
          source: `rule:${r.name}`,
          target: targetId,
          lineStyle: { color: '#f59e0b', width: 1.5, type: 'dotted' as const },
        });
      }
    }
  });

  // Function nodes（与关联概念连线；重复项去重，概念须在图内）
  data.functions?.forEach(f => {
    nodes.push({
      id: `function:${f.name}`,
      name: f.name,
      title: getTitle(f),
      category: 3,
      symbolSize: 40,
      description: f.description,
    });
    nodeIds.add(`function:${f.name}`);

    const linked = new Set<string>();
    (f.related_concepts || []).forEach(conceptName => {
      const targetId = `concept:${conceptName}`;
      if (linked.has(conceptName) || !nodeIds.has(targetId)) return;
      linked.add(conceptName);
      edges.push({
        source: `function:${f.name}`,
        target: targetId,
        lineStyle: { color: '#a855f7', width: 1.5, type: 'dashed' as const },
      });
    });
  });

  // Object relation edges (between concepts) — with title
  data.object_relations.forEach(r => {
    const sourceId = `concept:${r.source}`;
    const targetId = `concept:${r.target}`;
    if (nodeIds.has(sourceId) && nodeIds.has(targetId)) {
      edges.push({
        source: sourceId,
        target: targetId,
        label: {
          show: true,
          formatter: getTitle(r),
          color: '#c084fc',
          fontSize: 12,
          fontWeight: 'bold',
        },
        lineStyle: {
          color: '#8b5cf6',
          width: 2.5,
          curveness: 0.2,
          type: isManyToManyCardinality(r.cardinality) ? 'solid' as const : 'dashed' as const,
        },
      });
    }
  });

  return { nodes, edges, categories: CATEGORIES };
}
