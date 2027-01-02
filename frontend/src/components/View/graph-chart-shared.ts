/**
 * 力导向图共享配置（本体视图 / 实例视图）。
 *
 * 动机：两图此前各写一套 tooltip 背景、force 参数、字号与边样式，观感不一致。
 * 统一在此收口，视图层只负责数据、标题/图例位置与 tooltip formatter。
 *
 * 注意：不要加 series.labelLayout.hideOverlap —— ECharts 会把边标签从「贴边」
 * 改成独立定位，导致重叠边标签被隐藏、平移/缩放后标签脱离边。节点标签的
 * 疏密改由「类型过滤默认仅概念」控制，不再依赖 labelLayout。
 */

/** 深色 tooltip 外壳（两个视图共用） */
export const DARK_TOOLTIP_SHELL = {
  backgroundColor: 'rgba(17, 17, 24, 0.95)',
  borderColor: '#1e1e2a',
  textStyle: { color: '#e2e8f0' },
};

/** tooltip HTML 文本转义：节点/实例值来自可编辑本体与业务数据，禁止直接拼入 innerHTML。 */
export function escapeHtml(value: unknown): string {
  return String(value ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

/** 统一力布局参数（取两图折中值） */
export const FORCE_LAYOUT: {
  repulsion: number;
  edgeLength: [number, number];
  gravity: number;
  friction: number;
} = {
  repulsion: 450,
  edgeLength: [150, 280],
  gravity: 0.1,
  friction: 0.1,
};

/** 统一节点标签样式 */
export const NODE_LABEL_STYLE = {
  color: '#e2e8f0',
  fontSize: 11,
  fontWeight: 'bold',
};

/** 悬停/高亮时聚焦一阶邻居 */
export const GRAPH_EMPHASIS = {
  focus: 'adjacency',
  lineStyle: { width: 3 },
};

/** 两图共用的 series 基础配置：数据与 categories 由视图层补齐 */
export const GRAPH_SERIES_BASE = {
  type: 'graph',
  layout: 'force',
  force: FORCE_LAYOUT,
  roam: true,
  draggable: true,
  emphasis: GRAPH_EMPHASIS,
  edgeSymbol: ['none', 'arrow'],
  edgeSymbolSize: [0, 10],
  itemStyle: { borderColor: '#1e1e2a', borderWidth: 2 },
};
