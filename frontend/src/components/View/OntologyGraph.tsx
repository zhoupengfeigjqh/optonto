'use client';

import { useEffect, useState, useRef, useMemo, memo } from 'react';
import ReactEChartsCore from 'echarts-for-react/lib/core';
import * as echarts from 'echarts/core';
import { TooltipComponent, TitleComponent } from 'echarts/components';
import { GraphChart } from 'echarts/charts';
import { CanvasRenderer } from 'echarts/renderers';
import { Spin, Empty, Modal, Tag, Button, Input, message } from 'antd';
import { ReloadOutlined } from '@ant-design/icons';
import { useOntologySnapshot } from './use-ontology-snapshot';
import {
  attrLabel,
  buildOntologyGraph,
  filterGraphByCategories,
  findMatchingNodeIds,
  CATEGORIES,
  CONCEPT_CATEGORY,
  formatNodeTooltip,
  type GraphNode,
  type GraphEdge,
} from './ontology-graph-model';
import {
  DARK_TOOLTIP_SHELL,
  NODE_LABEL_STYLE,
  GRAPH_SERIES_BASE,
} from './graph-chart-shared';

echarts.use([TooltipComponent, TitleComponent, GraphChart, CanvasRenderer]);

type GraphEvent = { dataType: 'node'; data: GraphNode } | { dataType: 'edge'; data: GraphEdge };

interface Props {
  ontologyId: string;
  active?: boolean;
}

export default memo(function OntologyGraph({ ontologyId, active = true }: Props) {
  const { snapshot, loading, reload } = useOntologySnapshot(ontologyId, active);
  const data = snapshot?.data ?? null;
  const concepts = snapshot?.concepts;
  const [selectedConcept, setSelectedConcept] = useState<GraphNode | null>(null);
  const chartRef = useRef<ReactEChartsCore>(null);

  // P0：类型过滤（默认仅概念）、搜索定位、点击聚焦一阶邻居
  const [visibleCategories, setVisibleCategories] = useState<number[]>([CONCEPT_CATEGORY]);
  const [keyword, setKeyword] = useState('');
  const [focusedNode, setFocusedNode] = useState<string | null>(null);

  useEffect(() => { setSelectedConcept(null); }, [snapshot, active]);

  useEffect(() => {
    if (!loading && data && chartRef.current) {
      const timer = setTimeout(() => {
        const instance = chartRef.current?.getEchartsInstance();
        instance?.dispatchAction({ type: 'restore' });
      }, 300);
      return () => clearTimeout(timer);
    }
  }, [loading, data]);

  const fullGraph = useMemo(
    // 图数据口径见 ontology-graph-model.ts（函数→关联概念连线，规则不再连函数）
    () => buildOntologyGraph(data, concepts ?? []),
    [data, concepts],
  );

  const { nodes, edges } = useMemo(
    () => filterGraphByCategories(fullGraph, visibleCategories),
    [fullGraph, visibleCategories],
  );

  const visibleLegend = useMemo(
    () => CATEGORIES.filter(c => visibleCategories.includes(CATEGORIES.indexOf(c))).map(c => c.name),
    [visibleCategories],
  );

  const getOption = () => ({
    tooltip: {
      trigger: 'item' as const,
      formatter: (params: GraphEvent) => {
        if (params.dataType === 'node') {
          return formatNodeTooltip(params.data);
        }
        if (params.dataType === 'edge') {
          return `<div style="font-size:13px;color:#c084fc;font-weight:bold">${params.data.label?.formatter || ''}</div>`;
        }
        return '';
      },
      ...DARK_TOOLTIP_SHELL,
    },
    legend: {
      data: visibleLegend,
      textStyle: { color: '#94a3b8' },
      top: 10,
    },
    // P0：重复标题由顶栏面包屑承担，图内不再渲染 title
    animationDuration: 800,
    animationEasingUpdate: 'quinticInOut' as const,
    series: [
      {
        ...GRAPH_SERIES_BASE,
        data: nodes.map(n => ({
          ...n,
          ...(n.category !== CONCEPT_CATEGORY ? { tooltip: { show: false } } : {}),
          label: { ...NODE_LABEL_STYLE, show: true, formatter: n.title },
        })),
        edges,
        categories: CATEGORIES,
      },
    ],
  });

  const getChart = () => chartRef.current?.getEchartsInstance() ?? null;

  // 搜索定位：高亮匹配节点并把第一个移动到视图中心；清空关键字则恢复
  useEffect(() => {
    const chart = getChart();
    if (!chart) return;
    if (!keyword.trim()) {
      chart.dispatchAction({ type: 'downplay', seriesIndex: 0 });
      return;
    }
    const ids = findMatchingNodeIds({ nodes, edges, categories: CATEGORIES }, keyword);
    if (ids.length === 0) {
      chart.dispatchAction({ type: 'downplay', seriesIndex: 0 });
      return;
    }
    chart.dispatchAction({ type: 'highlight', seriesIndex: 0, dataIndex: ids });
    const firstIndex = nodes.findIndex(n => n.id === ids[0]);
    if (firstIndex >= 0) {
      chart.dispatchAction({ type: 'focusNodeAdjacency', seriesIndex: 0, dataIndex: firstIndex });
    }
  }, [keyword, nodes, edges]);

  const onEvents = {
    click: (params: GraphEvent & { dataIndex?: number }) => {
      const chart = getChart();
      if (params.dataType !== 'node') {
        chart?.dispatchAction({ type: 'unfocusNodeAdjacency', seriesIndex: 0 });
        setFocusedNode(null);
        return;
      }
      const node = params.data;
      // P0：点击聚焦一阶邻居（emphasis.focus='adjacency' 由共享配置提供）
      if (typeof params.dataIndex === 'number') {
        chart?.dispatchAction({ type: 'focusNodeAdjacency', seriesIndex: 0, dataIndex: params.dataIndex });
      }
      setFocusedNode(node.id);
      if (node.category === CONCEPT_CATEGORY) {
        setSelectedConcept(node);
      } else {
        message.info(`${CATEGORIES[node.category]?.name || '节点'}：${node.title}`);
      }
    },
  };

  // P0：自定义勾选按钮（内联样式），彻底绕开 antd/主题对 Checkbox 选中色的覆盖
  // 统一用强调蓝作为选中色，保证在深色底上清晰可见
  const CHECKED_COLOR = '#3b82f6';
  const categoryOptions = CATEGORIES.slice(0, 4).map((c, idx) => ({
    label: c.name,
    value: idx,
  }));

  if (loading) {
    return (
      <div className="flex items-center justify-center h-96">
        <Spin size="large" />
      </div>
    );
  }

  if (!data) {
    return <Empty description="本体数据不可用"><Button onClick={reload}>重新加载本体</Button></Empty>;
  }

  return (
    <div className="flex flex-col h-full">
      {/* P0 工具栏：类型过滤 + 搜索定位 + 刷新；图例只显示可见类别 */}
      <div className="flex items-center gap-3 flex-wrap px-4 py-1 shrink-0">
        <div className="flex items-center gap-2" role="group" aria-label="节点类型过滤">
          {categoryOptions.map(opt => {
            const checked = visibleCategories.includes(opt.value);
            return (
              <button
                key={opt.value}
                type="button"
                aria-pressed={checked}
                aria-label={`${opt.label}${checked ? '（已显示）' : '（已隐藏）'}`}
                onClick={() => setVisibleCategories(prev =>
                  checked ? prev.filter(v => v !== opt.value) : [...prev, opt.value])}
                className="flex items-center gap-1.5 px-1.5 py-0.5 rounded text-sm transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent-blue"
                style={{ color: '#e2e8f0' }}
              >
                <span
                  aria-hidden="true"
                  className="inline-flex items-center justify-center rounded-sm"
                  style={{
                    width: 14,
                    height: 14,
                    boxSizing: 'border-box',
                    background: checked ? CHECKED_COLOR : 'transparent',
                    border: checked ? `2px solid ${CHECKED_COLOR}` : '2px solid #64748b',
                  }}
                >
                  {checked && (
                    <svg width="10" height="10" viewBox="0 0 10 10" aria-hidden="true">
                      <path d="M1.5 5 L4 7.5 L8.5 2" stroke="#ffffff" strokeWidth="1.8" fill="none" strokeLinecap="round" strokeLinejoin="round" />
                    </svg>
                  )}
                </span>
                {opt.label}
              </button>
            );
          })}
        </div>
        <Input.Search
          aria-label="搜索节点"
          allowClear
          placeholder="搜索节点名称"
          style={{ width: 200 }}
          value={keyword}
          onChange={e => setKeyword(e.target.value)}
        />
        {focusedNode && (
          <Button size="small" type="link" onClick={() => {
            getChart()?.dispatchAction({ type: 'unfocusNodeAdjacency', seriesIndex: 0 });
            setFocusedNode(null);
          }}>取消聚焦</Button>
        )}
        <div className="flex-1" />
        <Button size="small" icon={<ReloadOutlined />} onClick={reload} loading={loading}>刷新</Button>
      </div>
      <div className="flex-1 bg-dark-card border border-dark-border rounded-xl overflow-hidden" style={{ minHeight: 0 }}>
        <ReactEChartsCore
          ref={chartRef}
          echarts={echarts}
          option={getOption()}
          style={{ height: '100%', minHeight: 400 }}
          onEvents={onEvents}
          notMerge
          lazyUpdate
        />
      </div>

      <Modal
        title={`概念详情 - ${selectedConcept?.title || ''}`}
        open={!!selectedConcept}
        onCancel={() => setSelectedConcept(null)}
        footer={null}
        width={500}
      >
        {selectedConcept && (
          <div className="space-y-4">
            <div>
              <span className="text-text-muted text-sm">英文名：</span>
              <span className="text-text-primary text-sm ml-2">{selectedConcept.name}</span>
            </div>
            <div>
              <span className="text-text-muted text-sm">描述：</span>
              <p className="text-text-primary mt-1">{selectedConcept.description || '暂无描述'}</p>
            </div>
            <div>
              <span className="text-text-muted text-sm">属性列表：</span>
              {selectedConcept.attributes && selectedConcept.attributes.length > 0 ? (
                <div className="mt-2 space-y-1">
                  {selectedConcept.attributes.map((attr, idx) => (
                    <div key={idx} className="flex items-center gap-2">
                      <Tag color="blue">{attrLabel(attr)}</Tag>
                      <span className="text-text-secondary text-sm">{attr.type}</span>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="text-text-muted text-sm mt-1">暂无属性</p>
              )}
            </div>
            <div>
              <span className="text-text-muted text-sm">一阶关系：</span>
              {data ? (
                <div className="mt-2 space-y-1">
                  {data.object_relations
                    .filter(r => r.source === selectedConcept.name || r.target === selectedConcept.name)
                    .map((r, idx) => (
                      <div key={idx} className="flex items-center gap-2 text-sm">
                        <Tag color="purple">{r.title || r.name}</Tag>
                        <span className="text-text-secondary">
                          {r.source} → {r.target} ({r.cardinality})
                        </span>
                      </div>
                    ))}
                  {data.object_relations.filter(
                    r => r.source === selectedConcept.name || r.target === selectedConcept.name
                  ).length === 0 && (
                    <p className="text-text-muted text-sm">暂无直接关系</p>
                  )}
                </div>
              ) : null}
            </div>
          </div>
        )}
      </Modal>
    </div>
  );
});
