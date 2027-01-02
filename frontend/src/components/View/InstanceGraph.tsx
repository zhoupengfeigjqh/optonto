'use client';

/**
 * 实例视图 —— LLM-free 实例关系图。
 *
 * 流程：选概念/行为查询 → 弹窗展示结果列表并多选 →【加入视图】→ 按本体关系 BFS 顺查
 * （查询范围可选 1/2/3 阶，默认 1 阶；连接键必须在邻居查询行为参数里，否则该方向停止）→ 收敛后一次性渲染。
 * 结果列表放弹窗，避免挤占画布空间，实例关系图始终占满视图区完整展示。
 * 实例去重合并纯靠 instanceKey 哈希（见 instance-hash.ts），visited 全程保留（累加式）。
 */

import { errorMessage, isRecord } from '@/lib/values';
import { useState, useRef, useCallback, useMemo, memo } from 'react';
import ReactEChartsCore from 'echarts-for-react/lib/core';
import * as echarts from 'echarts/core';
import { TooltipComponent } from 'echarts/components';
import { GraphChart } from 'echarts/charts';
import { CanvasRenderer } from 'echarts/renderers';
import { message, Spin, Empty, Select, Button, Table, Input, InputNumber, Tag, Modal } from 'antd';
import { SearchOutlined, PlusOutlined, ClearOutlined, DownOutlined, UpOutlined } from '@ant-design/icons';
import {
  callBehavior,
  OntologyData, Concept, Behavior, ObjectRelation,
} from '@/api/client';
import { useOntologySnapshot } from './use-ontology-snapshot';
import { restrictedBehaviors } from '@/lib/behavior-scope';
import { resolveOpType } from '@/components/Design/behavior-op-type';
import { instanceKey } from './instance-hash';
import {
  MAX_DEPTH, MAX_PER_CONCEPT, MAX_TOTAL, CONCEPT_COLORS,
  extractRows, nodeLabel, buildResultColumns, buildChartOption,
  type GNode, type GEdge, type Instance,
} from './instance-graph-model';

echarts.use([TooltipComponent, GraphChart, CanvasRenderer]);

const DEPTH_OPTIONS = Array.from({ length: MAX_DEPTH }, (_, i) => ({
  value: i + 1,
  label: `${i + 1}阶`,
}));

interface Props {
  ontologyId: string;
  active?: boolean;
}

// ─── 组件 ────────────────────────────────────────────────────────────────

export default memo(function InstanceGraph({ ontologyId, active = true }: Props) {
  const { snapshot, loading, reload } = useOntologySnapshot(ontologyId, active);
  if (!snapshot) return loading ? <Spin /> : <Button onClick={reload}>重新加载本体</Button>;
  return <div className="relative h-full">
    {loading && <div className="absolute inset-0 z-10 grid place-items-center bg-black/20"><Spin /></div>}
    <InstanceWorkspace key={snapshot.revision} ontologyId={ontologyId} data={snapshot.data} concepts={snapshot.concepts} />
  </div>;
});

function InstanceWorkspace({ ontologyId, data, concepts }: Props & { data: OntologyData; concepts: Concept[] }) {
  // 查询区
  const [conceptName, setConceptName] = useState<string | null>(null);
  const [behaviorName, setBehaviorName] = useState<string | null>(null);
  const [paramValues, setParamValues] = useState<Record<string, string | number | null>>({});
  const [querying, setQuerying] = useState(false);
  const [resultRows, setResultRows] = useState<Record<string, unknown>[] | null>(null);
  const [selectedKeys, setSelectedKeys] = useState<string[]>([]);
  const [resultOpen, setResultOpen] = useState(false);
  const [maxDepth, setMaxDepth] = useState(1); // 查询范围：默认 1 阶
  const [paramsExpanded, setParamsExpanded] = useState(false); // P0：参数折叠
  const [reasonsExpanded, setReasonsExpanded] = useState(false); // P0：未展开原因折叠

  // 图（累加式，refs 是 BFS 期间的权威数据，state 触发渲染）
  const nodesRef = useRef<Map<string, GNode>>(new Map());
  const edgesRef = useRef<Map<string, GEdge>>(new Map());
  const queriedRef = useRef(new Set<string>()); // 仅缓存成功的查询
  const [graphTick, setGraphTick] = useState(0);     // 图数据版本号
  const [expanding, setExpanding] = useState(false);
  const [skipReasons, setSkipReasons] = useState<string[]>([]);

  const chartRef = useRef<ReactEChartsCore>(null);

  // ─── 派生结构 ────────────────────────────────────────────────────────

  const conceptMap = useMemo(
    () => new Map((concepts.length ? concepts : (data?.concepts ?? [])).map(c => [c.name, c])),
    [data, concepts],
  );

  const restricted = useMemo(() => restrictedBehaviors(data.securities), [data]);

  /** 概念 → 查询行为（与后端 resolve_op_type 同口径：op_type 空值按 query 推导）。permittedOnly 区分"无行为"与"无权限"。 */
  const queryBehaviorsOf = useCallback((cName: string, permittedOnly: boolean): Behavior[] => {
    return (data?.behaviors ?? []).filter(b => {
      if (resolveOpType(b).type !== 'query' || b.related_concept !== cName) return false;
      return permittedOnly ? !restricted.has(b.name) : true;
    });
  }, [data, restricted]);

  /** 可作为起点的概念：有 ≥1 个可用（有权限）查询行为 */
  const startConcepts = useMemo(
    () => (data?.concepts ?? []).filter(c => queryBehaviorsOf(c.name, true).length > 0),
    [data, queryBehaviorsOf],
  );

  const currentBehavior = useMemo(
    () => (data?.behaviors ?? []).find(b => b.name === behaviorName) ?? null,
    [data, behaviorName],
  );

  // ─── 起始查询 ────────────────────────────────────────────────────────

  const runQuery = async () => {
    if (!behaviorName || !conceptName) return;
    setQuerying(true);
    setResultOpen(true);
    setResultRows(null);
    setSelectedKeys([]);
    try {
      const params: Record<string, unknown> = {};
      for (const [k, v] of Object.entries(paramValues)) {
        if (v !== undefined && v !== null && v !== '') params[k] = v;
      }
      const resp = await callBehavior(ontologyId, behaviorName, params);
      // 统一信封：业务失败走 success=false（不是异常），行取 data 内的结构
      if (resp.success === false) {
        message.error('查询失败: ' + (resp.error?.message || '业务系统拒绝'));
        setResultRows([]);
        return;
      }
      setResultRows(extractRows(resp.data ?? resp));
    } catch (e) {
      message.error('查询失败: ' + errorMessage(e));
      setResultRows([]);
    } finally {
      setQuerying(false);
    }
  };

  // ─── BFS 顺查 ────────────────────────────────────────────────────────

  const addReason = (reasons: string[], r: string) => {
    if (!reasons.includes(r)) reasons.push(r);
  };

  const expandFrom = async (seeds: Instance[]) => {
    setExpanding(true);
    const reasons: string[] = [];
    const nodes = nodesRef.current;
    const edges = edgesRef.current;
    const objectRelations = data?.object_relations ?? [];

    const visited = new Set(seeds.map(s => s.key));
    const scheduled = new Set(queriedRef.current);
    let frontier = seeds;
    try {
      for (let depth = 1; depth <= maxDepth && frontier.length > 0; depth++) {
        if (nodes.size >= MAX_TOTAL) {
          addReason(reasons, `全图节点超过 ${MAX_TOTAL}，停止扩展`);
          break;
        }

        // 收集本层查询任务
        interface Task {
          dedupeKey: string;
          behavior: Behavior; params: Record<string, unknown>;
          from: Instance; relation: ObjectRelation; neighborConcept: string;
          joinAttr: string; joinValue: unknown; fromIsSource: boolean;
        }
        /** 去重命中的任务：查询别人已发过，但本实例的边仍需补（结果合并后本地匹配） */
        interface DeferredEdge {
          from: Instance; relation: ObjectRelation; neighborConcept: string;
          joinAttr: string; joinValue: unknown; fromIsSource: boolean;
        }
        const tasks: Task[] = [];
        const deferred: DeferredEdge[] = [];
        for (const inst of frontier) {
          for (const rel of objectRelations) {
            // 定方向：实例概念在 source 端 → 查 target；在 target 端 → 查 source
            let value: unknown, neighborConcept: string, joinAttr: string, fromIsSource: boolean;
            if (rel.source === inst.concept) {
              value = inst.row[rel.source_attr ?? ''];
              neighborConcept = rel.target;
              joinAttr = rel.target_attr ?? '';
              fromIsSource = true;
            } else if (rel.target === inst.concept) {
              value = inst.row[rel.target_attr ?? ''];
              neighborConcept = rel.source;
              joinAttr = rel.source_attr ?? '';
              fromIsSource = false;
            } else {
              continue;
            }
            if (value === undefined || value === null || value === '') continue;

            const relLabel = rel.title || rel.name;
            const all = queryBehaviorsOf(neighborConcept, false);
            const usable = queryBehaviorsOf(neighborConcept, true);
            if (all.length === 0) {
              addReason(reasons, `概念「${conceptMap.get(neighborConcept)?.title || neighborConcept}」无可用查询行为，未展开`);
              continue;
            }
            if (usable.length === 0) {
              addReason(reasons, `概念「${conceptMap.get(neighborConcept)?.title || neighborConcept}」的查询行为无权限，未展开`);
              continue;
            }
            const behavior = usable.find(b => joinAttr in (b.params ?? {}));
            if (!behavior) {
              addReason(reasons, `关系「${relLabel}」：目标查询行为缺少参数 ${joinAttr}，未展开`);
              continue;
            }
            const params = { [joinAttr]: value };
            const dedupeKey = `${behavior.name}|${JSON.stringify(params)}`;
            if (scheduled.has(dedupeKey)) {
              // 查询已发过（或同层双胞胎已登记）→ 不重复发，但边要补
              deferred.push({ from: inst, relation: rel, neighborConcept, joinAttr, joinValue: value, fromIsSource });
              continue;
            }
            scheduled.add(dedupeKey);
            tasks.push({ dedupeKey, behavior, params, from: inst, relation: rel, neighborConcept, joinAttr, joinValue: value, fromIsSource });
          }
        }

        /** 建边：一律按关系声明的 source→target 定向，与遍历方向无关 */
        const addEdge = (fromKey: string, fetchedKey: string, rel: ObjectRelation, fromIsSource: boolean) => {
          const [s, t] = fromIsSource ? [fromKey, fetchedKey] : [fetchedKey, fromKey];
          const edgeKey = `${s}|${rel.name}|${t}`;
          if (!edges.has(edgeKey)) {
            edges.set(edgeKey, {
              source: s, target: t, relation: rel.name,
              label: { show: true, formatter: rel.title || rel.name, color: '#c084fc', fontSize: 11 },
              lineStyle: { color: '#8b5cf6', width: 2, curveness: 0.2 },
            });
          }
        };

        // 同层并行
        const results = await Promise.allSettled(
          tasks.map(t => callBehavior(ontologyId, t.behavior.name, t.params)),
        );

        const nextFrontier: Instance[] = [];
        results.forEach((res, i) => {
          const t = tasks[i];
          const relLabel = t.relation.title || t.relation.name;
          if (res.status === 'rejected') {
            addReason(reasons, `关系「${relLabel}」查询失败：${res.reason?.message ?? '未知错误'}`);
            return;
          }
          if (res.value?.success === false) {
            addReason(reasons, `关系「${relLabel}」查询失败：${res.value.error?.message ?? '业务系统拒绝'}`);
            return;
          }
          queriedRef.current.add(t.dedupeKey);
          for (const row of extractRows(res.value?.data ?? res.value)) {
            const key = instanceKey(t.neighborConcept, row);
            if (!key) continue; // 空行丢弃
            const conceptCount = [...nodes.values()].filter(n => n.concept === t.neighborConcept).length;
            if (!nodes.has(key) && conceptCount >= MAX_PER_CONCEPT) {
              addReason(reasons, `概念「${conceptMap.get(t.neighborConcept)?.title || t.neighborConcept}」节点超过 ${MAX_PER_CONCEPT}，截断`);
              continue;
            }
            if (!nodes.has(key)) {
              nodes.set(key, {
                id: key, concept: t.neighborConcept, row,
                name: nodeLabel(conceptMap.get(t.neighborConcept), row, key),
                category: 0, symbolSize: 42,
              });
            }
            if (!visited.has(key)) {
              visited.add(key);
              nextFrontier.push({ key, concept: t.neighborConcept, row });
            }
            addEdge(t.from.key, key, t.relation, t.fromIsSource);
          }
        });

        // 延迟补边：去重跳过的任务，在已入图节点（含本轮新增）里按连接键值本地匹配
        for (const d of deferred) {
          for (const n of nodes.values()) {
            if (n.concept !== d.neighborConcept) continue;
            if (String(n.row[d.joinAttr] ?? '') !== String(d.joinValue)) continue;
            addEdge(d.from.key, n.id, d.relation, d.fromIsSource);
            // 重试时沿成功的旧边继续，才能到达曾经失败的深层查询。
            if (!visited.has(n.id)) {
              visited.add(n.id);
              nextFrontier.push({ key: n.id, concept: n.concept, row: n.row });
            }
          }
        }

        frontier = nextFrontier;
        if (depth === maxDepth && frontier.length > 0) {
          addReason(reasons, `已到达 ${maxDepth} 阶边界，未继续展开`);
        }
      }
    } finally {
      setExpanding(false);
      setSkipReasons(reasons);
      setGraphTick(t => t + 1);
    }
  };

  /** 加入视图：选中行 → 种子实例（已入图的跳过）→ BFS */
  const addToGraph = async () => {
    if (!conceptName || !resultRows) return;
    const seeds: Instance[] = [];
    for (const row of resultRows) {
      const key = instanceKey(conceptName, row);
      if (!key || !selectedKeys.includes(key)) continue;
      if (!nodesRef.current.has(key)) {
        const inst: GNode = {
          id: key, concept: conceptName, row,
          name: nodeLabel(conceptMap.get(conceptName), row, key),
          category: 0, symbolSize: 42,
        };
        nodesRef.current.set(key, inst);
      }
      seeds.push({ key, concept: conceptName, row });
    }
    if (seeds.length === 0) return;
    setSelectedKeys([]);
    setResultOpen(false);
    await expandFrom(seeds);
  };

  const clearGraph = () => {
    nodesRef.current.clear();
    edgesRef.current.clear();
    queriedRef.current.clear();
    setSkipReasons([]);
    setGraphTick(t => t + 1);
  };

  // ─── 渲染数据 ────────────────────────────────────────────────────────

  const buildGraph = useCallback(() => {
    const conceptList = [...new Set([...nodesRef.current.values()].map(n => n.concept))];
    const catIndex = new Map(conceptList.map((c, i) => [c, i]));
    const categories = conceptList.map((c, i) => ({
      name: conceptMap.get(c)?.title || c,
      itemStyle: { color: CONCEPT_COLORS[i % CONCEPT_COLORS.length] },
    }));
    const nodes = [...nodesRef.current.values()].map(n => ({
      ...n,
      category: catIndex.get(n.concept) ?? 0,
      label: { show: true, formatter: n.name, color: '#e2e8f0', fontSize: 11 },
    }));
    return { nodes, edges: [...edgesRef.current.values()], categories };
    // graphTick 驱动重建
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [graphTick, conceptMap]);

  // option 引用必须稳定：参数输入/行勾选等无关重渲染若生成新 option 对象，
  // ReactEChartsCore 会重新 setOption（notMerge）→ force 布局重启 → 节点跳动。
  // 只有 graphTick（图数据真的变了）才重建。
  const chartOption = useMemo(
    () => buildChartOption(buildGraph(), conceptMap),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [buildGraph],
  );

  // ─── 结果表格列 ──────────────────────────────────────────────────────

  const resultColumns = useMemo(
    () => buildResultColumns(resultRows, conceptName, conceptMap),
    [resultRows, conceptName, conceptMap],
  );

  // ─── 渲染 ────────────────────────────────────────────────────────────

  const nodeCount = nodesRef.current.size;
  const usableBehaviors = conceptName ? queryBehaviorsOf(conceptName, true) : [];
  const paramCount = currentBehavior ? Object.keys(currentBehavior.params ?? {}).length : 0;

  return (
    <div className="flex flex-col h-full gap-3 p-4">
      {/* ── 查询区 ── */}
      <div className="flex items-center gap-2 flex-wrap shrink-0">
        <Select
          style={{ width: 180 }}
          placeholder="选择概念"
          value={conceptName}
          onChange={v => { setConceptName(v); setBehaviorName(null); setParamValues({}); setResultRows(null); setSelectedKeys([]); setResultOpen(false); setParamsExpanded(false); }}
          options={startConcepts.map(c => ({ value: c.name, label: c.title || c.name }))}
        />
        <Select
          style={{ width: 200 }}
          placeholder="查询行为"
          value={behaviorName}
          disabled={!conceptName}
          onChange={v => { setBehaviorName(v); setParamValues({}); setParamsExpanded(false); }}
          options={usableBehaviors.map(b => ({ value: b.name, label: b.title || b.name }))}
        />
        {/* P0：参数折叠。折叠时仍留在 DOM（仅 CSS 隐藏），保留既有交互与测试口径 */}
        {paramCount > 0 && (
          <Button
            size="small"
            type="text"
            icon={paramsExpanded ? <UpOutlined /> : <DownOutlined />}
            onClick={() => setParamsExpanded(v => !v)}
            aria-label="查询参数展开"
            aria-expanded={paramsExpanded}
          >
            参数（{paramCount}）
          </Button>
        )}
        <Button
          type="primary"
          icon={<SearchOutlined />}
          onClick={runQuery}
          loading={querying}
          disabled={!behaviorName}
        >
          查询
        </Button>
        <span className="text-xs text-text-muted shrink-0">查询范围</span>
        <Select
          aria-label="查询范围"
          style={{ width: 92 }}
          value={maxDepth}
          onChange={setMaxDepth}
          options={DEPTH_OPTIONS}
        />
        <div className="flex-1" />
        <Button size="small" icon={<ClearOutlined />} onClick={clearGraph} disabled={nodeCount === 0 || expanding}>
          清空视图
        </Button>
      </div>

      {/* 参数行（折叠时 CSS 隐藏，保持 DOM 以复用既有查询/测试逻辑） */}
      {currentBehavior && paramCount > 0 && (
        <div className={`flex items-center gap-2 flex-wrap shrink-0 ${paramsExpanded ? '' : 'hidden'}`}>
          {Object.entries(currentBehavior.params ?? {}).map(([pName, spec]) => {
            const title = isRecord(spec) && typeof spec.title === 'string' ? spec.title : '';
            return isRecord(spec) && spec.type === 'number' ? (
              <InputNumber
                key={pName}
                placeholder={title || pName}
                value={paramValues[pName]}
                onChange={v => setParamValues(prev => ({ ...prev, [pName]: v }))}
                style={{ width: 150 }}
              />
            ) : (
              <Input
                key={pName}
                placeholder={title || pName}
                value={paramValues[pName] ?? ''}
                onChange={e => setParamValues(prev => ({ ...prev, [pName]: e.target.value }))}
                style={{ width: 150 }}
                allowClear
              />
            );
          })}
        </div>
      )}

      {/* ── 实例图（占满视图区；Spin 包裹会截断高度链，改用绝对定位遮罩） ── */}
      <div className="flex-1 bg-dark-card border border-dark-border rounded-xl overflow-hidden relative" style={{ minHeight: 0 }}>
        {nodeCount === 0 ? (
          <div className="flex items-center justify-center h-full">
            <Empty description={<span className="text-text-muted">查询并选择实例，加入视图后展示实例关系图</span>} />
          </div>
        ) : (
          <ReactEChartsCore
            ref={chartRef}
            echarts={echarts}
            option={chartOption}
            style={{ height: '100%', width: '100%' }}
            notMerge
            lazyUpdate
          />
        )}
        {expanding && (
          <div
            className="absolute inset-0 z-10 flex flex-col items-center justify-center gap-2"
            style={{ background: 'rgba(17, 17, 24, 0.55)' }}
          >
            <Spin size="large" />
            <span className="text-text-muted text-sm">正在加载关联实例…</span>
          </div>
        )}
      </div>

      {/* ── 未展开原因（P0：折叠，默认收起，点开才平铺） ── */}
      {skipReasons.length > 0 && (
        <div className="shrink-0">
          <Button
            size="small"
            type="text"
            icon={reasonsExpanded ? <UpOutlined /> : <DownOutlined />}
            onClick={() => setReasonsExpanded(v => !v)}
            aria-label="未展开原因"
            aria-expanded={reasonsExpanded}
            className="text-text-muted"
          >
            未展开 {skipReasons.length} 项原因
          </Button>
          <div className={`mt-1 flex items-center gap-1 flex-wrap ${reasonsExpanded ? '' : 'hidden'}`}>
            {skipReasons.map((r, i) => <Tag key={i} color="orange" className="text-xs">{r}</Tag>)}
          </div>
        </div>
      )}

      {/* ── 查询结果弹窗：列表多选 → 加入视图 ── */}
      <Modal
        title={`查询结果${conceptName ? ` - ${conceptMap.get(conceptName)?.title || conceptName}` : ''}${currentBehavior ? ` / ${currentBehavior.title || currentBehavior.name}` : ''}`}
        open={resultOpen}
        onCancel={() => setResultOpen(false)}
        closable
        width={960}
        footer={
          <div className="flex justify-end gap-2">
            <Button onClick={() => setResultOpen(false)}>关闭</Button>
            <Button
              type="primary"
              icon={<PlusOutlined />}
              onClick={addToGraph}
              loading={expanding}
              disabled={selectedKeys.length === 0 || expanding || querying}
            >
              加入视图（已选 {selectedKeys.length}）
            </Button>
          </div>
        }
      >
        <div className="flex flex-col gap-2">
          {!querying && resultRows && (
            <span className="text-text-muted text-xs">共 {resultRows.length} 条，勾选一个或多个实例后加入视图</span>
          )}
          <Table
            size="small"
            loading={querying}
            rowKey={(r: Record<string, unknown>) => instanceKey(conceptName!, r) ?? JSON.stringify(r)}
            columns={resultColumns}
            dataSource={resultRows ?? []}
            pagination={false}
            locale={{ emptyText: querying ? '查询中…' : '查询结果为空' }}
            rowSelection={{
              selectedRowKeys: selectedKeys,
              onChange: keys => setSelectedKeys(keys as string[]),
            }}
            scroll={{ x: 'max-content', y: 320 }}
          />
        </div>
      </Modal>
    </div>
  );
}
