'use client';

/** 本体结构图与文字关系列表：节点和边来自后端交付文件解析结果。 */
import { layoutGraph, type GraphLayout } from './graphLayout';
import { useEffect, useId, useMemo, useState } from 'react';
import { type GraphEdge, type GraphModel, type GraphNode } from './model';
import { Btn } from './ui';
import type { Question } from './types';

interface ConceptMapProps {
  graph: GraphModel;
  questions: Question[];
  focusQuestionId: string | null;
  onSelectQuestion: (questionId: string) => void;
}

function RelationTable({
  edges,
  onPickNode,
  labels,
}: {
  labels: Map<string, string>;
  edges: GraphEdge[];
  onPickNode: (nodeId: string) => void;
}) {
  if (!edges.length) {
    return <p className="text-[11.5px] text-text-muted">暂无类间关系</p>;
  }
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-xs">
        <thead>
          <tr className="border-b border-dark-border text-left text-[11px] text-text-muted">
            <th className="px-2 py-1.5 font-medium">起点</th>
            <th className="px-2 py-1.5 font-medium">关系</th>
            <th className="px-2 py-1.5 font-medium">终点</th>
            <th className="px-2 py-1.5 font-medium">来源问题</th>
          </tr>
        </thead>
        <tbody>
          {edges.map((edge) => (
            <tr key={edge.id} className="border-b border-dark-border/60">
              <td className="px-2 py-1.5">
                <button
                  type="button"
                  className="font-mono text-[11.5px] text-blue-400 hover:underline"
                  title={edge.source}
                  onClick={() => onPickNode(edge.source)}
                >
                  {labels.get(edge.source) || edge.source}
                </button>
              </td>
              <td className="px-2 py-1.5 text-text-secondary">
                {edge.label} <span className="font-mono text-[11px] text-text-muted">({edge.predicate})</span>
              </td>
              <td className="px-2 py-1.5">
                <button
                  type="button"
                  className="font-mono text-[11.5px] text-blue-400 hover:underline"
                  title={edge.target}
                  onClick={() => onPickNode(edge.target)}
                >
                  {labels.get(edge.target) || edge.target}
                </button>
              </td>
              <td className="px-2 py-1.5 text-text-secondary">{edge.questionIds.join('、') || '—'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export default function ConceptMap({ graph, questions, focusQuestionId, onSelectQuestion }: ConceptMapProps) {
  const [list, setList] = useState(false);
  const labels = useMemo(() => new Map(graph.nodes.map((n) => [n.id, n.label])), [graph.nodes]);
  const marker = useId();
  const [result, setResult] = useState<{ graph: GraphModel; layout: GraphLayout | null }>();
  const layout = result?.graph === graph ? result.layout : undefined;
  useEffect(() => {
    if (!graph.nodes.length) return;
    let stale = false;
    layoutGraph(graph).then(
      (layout) => {
        if (!stale) setResult({ graph, layout });
      },
      () => {
        if (!stale) setResult({ graph, layout: null });
      },
    );
    return () => {
      stale = true;
    };
  }, [graph]);
  const [focusId, setFocusId] = useState<string | null>(null);
  const focusNode: GraphNode | undefined = graph.nodes.find((node) => node.id === focusId);
  const questionMap = useMemo(
    () => new Map(questions.map((question) => [question.id, question])),
    [questions],
  );
  const relatedEdges = focusNode
    ? graph.edges.filter((edge) => edge.source === focusNode.id || edge.target === focusNode.id)
    : [];
  const adjacent = new Set(relatedEdges.flatMap((edge) => [edge.source, edge.target]));
  const pickNode = (nodeId: string) => setFocusId((current) => (current === nodeId ? null : nodeId));

  return (
    <div>
      <div className="mb-2 flex gap-2">
        {['结构图', '关系列表'].map((t, i) => (
          <button
            key={t}
            className={
              'rounded px-3 py-1 text-xs ' +
              (list === Boolean(i) ? 'bg-blue-500/20 text-blue-300' : 'text-text-secondary')
            }
            onClick={() => setList(Boolean(i))}
          >
            {t}
          </button>
        ))}
      </div>
      <div hidden={list}>
        {graph.nodes.length === 0 ? (
          <p className="rounded-md border border-dark-border bg-[#0e1520] px-3 py-2.5 text-xs text-text-muted">
            暂无可预览的类和关系，请补充业务问题。
          </p>
        ) : (
          <>
            <div className="mb-2 flex flex-wrap items-center gap-2 text-[11.5px] text-text-muted">
              <span>
                {graph.nodes.length} 个概念 · {graph.edges.length} 条关系
              </span>
              {focusNode && (
                <Btn variant="link" size="sm" onClick={() => setFocusId(null)}>
                  查看全部
                </Btn>
              )}
            </div>
            {!layout ? (
              <p role="status" className="py-6 text-center text-xs text-text-muted">
                {layout === null ? '结构图暂时无法显示，请切换到关系列表。' : '正在排列概念…'}
              </p>
            ) : (
              <div className="max-h-[60vh] overflow-auto rounded-lg border border-dark-border bg-[#0b1017] p-2">
                <div
                  className="relative mx-auto"
                  style={{
                    width: layout.width,
                    height: layout.height,
                    backgroundImage: 'radial-gradient(#243449 1px, transparent 1px)',
                    backgroundSize: '18px 18px',
                  }}
                >
                  <svg
                    width={layout.width}
                    height={layout.height}
                    className="absolute inset-0"
                    aria-hidden="true"
                  >
                    <defs>
                      <marker id={marker} markerWidth="8" markerHeight="8" refX="6" refY="3" orient="auto">
                        <path d="M0 0L6 3L0 6Z" fill="#6198da" />
                      </marker>
                    </defs>
                    {graph.edges.map((edge) => {
                      const path = layout.paths.get(edge.id);
                      if (!path) return null;
                      const direct = edge.source === focusId || edge.target === focusId;
                      return (
                        <g key={edge.id} opacity={focusNode && !direct ? 0.18 : 1}>
                          <path
                            d={path.d}
                            fill="none"
                            stroke="#6198da"
                            strokeWidth={direct ? 2 : 1.6}
                            markerEnd={`url(#${marker})`}
                          />
                          <text
                            x={path.labelX}
                            y={path.labelY}
                            fill="#b6cff1"
                            textAnchor="middle"
                            fontSize="12"
                          >
                            {edge.label}
                          </text>
                        </g>
                      );
                    })}
                  </svg>
                  {graph.nodes.map((node) => {
                    const position = layout.positions.get(node.id);
                    if (!position) return null;
                    const active = focusId === node.id;
                    return (
                      <button
                        key={node.id}
                        type="button"
                        aria-pressed={active}
                        title={`${node.label}（${node.id}）`}
                        onClick={() => pickNode(node.id)}
                        style={{
                          left: position.x,
                          top: position.y,
                          width: position.width,
                          height: position.height,
                          opacity: focusNode && !active && !adjacent.has(node.id) ? 0.45 : 1,
                        }}
                        className={`absolute flex items-center justify-center overflow-hidden rounded-lg border px-1.5 text-xs transition-colors ${active ? 'border-blue-300 bg-blue-700 text-white' : 'border-[#456a95] bg-[#172c46] text-text-primary hover:border-blue-400'}`}
                      >
                        <span className="truncate">{node.label}</span>
                      </button>
                    );
                  })}
                </div>
              </div>
            )}
            {focusNode && (
              <div
                className="mt-2.5 rounded-lg border border-dark-border bg-[#0e1928] px-3.5 py-3 text-xs leading-relaxed text-text-secondary"
                aria-live="polite"
              >
                <div className="mb-1.5 text-sm text-text-primary">
                  <b>{focusNode.label}</b>
                  {focusNode.constraints?.map((c) => <p key={c}>{c}</p>)}
                  <span className="ml-2 font-mono text-[11px] text-text-muted" title={focusNode.id}>
                    {focusNode.id.split(/[#/]/).pop() || focusNode.id}
                  </span>
                </div>
                {focusNode.dataProperties.length > 0 && (
                  <p>
                    <span className="text-text-muted">数据属性：</span>
                    {focusNode.dataProperties
                      .map(
                        (prop) =>
                          `${prop.label}（${prop.local_name}${prop.range ? ` · ${prop.range}` : ''}）`,
                      )
                      .join('、')}
                  </p>
                )}
                {relatedEdges.length > 0 && (
                  <p>
                    <span className="text-text-muted">相关关系：</span>
                    {relatedEdges
                      .map(
                        (edge) =>
                          `${labels.get(edge.source) || edge.source} —${edge.label}→ ${labels.get(edge.target) || edge.target}`,
                      )
                      .join('；')}
                  </p>
                )}
                {focusNode.sources.length > 0 && <p className="mt-1 text-text-muted">来源问题</p>}
                <ul className="mt-0.5 flex flex-wrap gap-2">
                  {focusNode.sources.map((sourceId) => {
                    const question = questionMap.get(sourceId);
                    return (
                      <li key={sourceId}>
                        <button
                          type="button"
                          className={`text-left text-blue-400 hover:underline ${sourceId === focusQuestionId ? 'font-semibold' : ''}`}
                          title={question?.text}
                          aria-label={sourceId + '：' + (question?.text || '（原题缺失）')}
                          onClick={() => onSelectQuestion(sourceId)}
                        >
                          {sourceId}
                          {!question && '（原题缺失）'}
                        </button>
                      </li>
                    );
                  })}
                </ul>
              </div>
            )}
          </>
        )}
      </div>
      <div hidden={!list} className="mt-3">
        <RelationTable
          labels={labels}
          edges={graph.edges}
          onPickNode={(id) => {
            setFocusId(id);
            setList(false);
          }}
        />
        {graph.unplaced.length > 0 && (
          <div className="mt-2 rounded-md border border-dashed border-amber-500/40 bg-amber-500/5 px-2.5 py-2 text-[11.5px] text-amber-100">
            <p className="mb-1 font-semibold">以下关系缺少起点或终点，暂未绘制。</p>
            <ul className="ml-4 list-disc space-y-0.5">
              {graph.unplaced.map((edge) => (
                <li key={edge.id}>
                  {edge.label}（{edge.predicate}）· 来源 {edge.questionIds.join('、')}
                </li>
              ))}
            </ul>
          </div>
        )}
        {graph.unboundData.length > 0 && (
          <p className="mt-1.5 text-[11.5px] text-text-muted">
            未指定定义域的数据属性：
            {graph.unboundData.map((item) => `${item.label}（${item.local_name}）`).join('、')}
          </p>
        )}
      </div>
    </div>
  );
}
