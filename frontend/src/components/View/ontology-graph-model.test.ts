/**
 * 本体视图模型层单测（章程 III：属性传递 / 边界条件）。
 *
 * 重点覆盖 2026-12-08 的连线口径调整：函数与概念连线，规则不再与函数连线；
 * 同时回归既有连线（行为→概念、规则→行为、概念→概念）与节点属性派生。
 */
import { describe, it, expect } from 'vitest';
import type { Concept, OntologyData } from '@/api/client';
import {
  buildOntologyGraph,
  filterGraphByCategories,
  findMatchingNodeIds,
  CATEGORIES,
  CONCEPT_CATEGORY,
  formatNodeTooltip,
  attrLabel,
  type GraphEdge,
} from './ontology-graph-model';

// ─── 测试夹具 ────────────────────────────────────────────────────────────

const makeData = (over: Partial<OntologyData> = {}): OntologyData =>
  ({
    concepts: [],
    object_relations: [],
    behaviors: [],
    rules: [],
    securities: [],
    data_engines: [],
    functions: [],
    ...over,
  } as unknown as OntologyData);

const concept = (name: string, over: Partial<Concept> = {}): Concept =>
  ({ name, description: `${name} 描述`, ...over } as Concept);

const findEdge = (edges: GraphEdge[], source: string, target: string) =>
  edges.find(e => e.source === source && e.target === target);

const fromPrefix = (edges: GraphEdge[], prefix: string) =>
  edges.filter(e => e.source.startsWith(prefix));

// ─── 空态 ────────────────────────────────────────────────────────────────

describe('buildOntologyGraph — 空态', () => {
  it('边界：data 为 null 时返回空图且类别常量不变', () => {
    const graph = buildOntologyGraph(null, []);
    expect(graph.nodes).toEqual([]);
    expect(graph.edges).toEqual([]);
    expect(graph.categories).toBe(CATEGORIES);
  });

  it('边界：全空的 OntologyData 不产出节点与边', () => {
    const graph = buildOntologyGraph(makeData(), []);
    expect(graph.nodes).toHaveLength(0);
    expect(graph.edges).toHaveLength(0);
  });

  it('边界：related_functions 缺省（undefined）时不报错', () => {
    const data = makeData({
      rules: [{ name: 'r1', description: '', behavior: '', related_functions: undefined as any }],
    });
    expect(() => buildOntologyGraph(data, [])).not.toThrow();
  });
});

// ─── 新口径：函数 → 关联概念 ─────────────────────────────────────────────

describe('buildOntologyGraph — 函数 → 关联概念', () => {
  const data = makeData({
    concepts: [concept('C1'), concept('C2')],
    functions: [
      { name: 'f1', description: '', related_concepts: ['C1', 'C2', 'C1'] },
      { name: 'f2', description: '', related_concepts: ['C2', '缺失概念'] },
    ],
  });

  it('属性传递：函数关联的概念各产出一条 function→concept 边', () => {
    const { edges } = buildOntologyGraph(data, []);
    const edge = findEdge(edges, 'function:f1', 'concept:C1');
    expect(edge).toBeDefined();
    expect(edge?.lineStyle).toMatchObject({ color: '#a855f7', type: 'dashed' });
    expect(findEdge(edges, 'function:f1', 'concept:C2')).toBeDefined();
  });

  it('属性传递：每个函数只连自己关联的概念', () => {
    const { edges } = buildOntologyGraph(data, []);
    expect(findEdge(edges, 'function:f2', 'concept:C2')).toBeDefined();
    expect(findEdge(edges, 'function:f2', 'concept:C1')).toBeUndefined();
  });

  it('边界：同一概念重复声明只建一条边', () => {
    const { edges } = buildOntologyGraph(data, []);
    expect(fromPrefix(edges, 'function:f1').filter(e => e.target === 'concept:C1')).toHaveLength(1);
  });

  it('边界：关联概念不存在时不建边', () => {
    const { edges } = buildOntologyGraph(data, []);
    expect(edges.some(e => e.target === 'concept:缺失概念')).toBe(false);
    expect(fromPrefix(edges, 'function:f2')).toHaveLength(1);
  });

  it('边界：related_concepts 缺省（undefined）时不报错且无出边', () => {
    const noConcepts = makeData({
      concepts: [concept('C1')],
      functions: [{ name: 'f1', description: '', related_concepts: undefined as any }],
    });
    const { edges } = buildOntologyGraph(noConcepts, []);
    expect(fromPrefix(edges, 'function:')).toHaveLength(0);
  });

  it('属性传递：函数节点保留，类别为「函数」', () => {
    const { nodes } = buildOntologyGraph(data, []);
    const node = nodes.find(n => n.id === 'function:f1');
    expect(node).toBeDefined();
    expect(node?.category).toBe(3);
  });
});

// ─── 新口径：规则不再连函数 ──────────────────────────────────────────────

describe('buildOntologyGraph — 规则与函数不再连线', () => {
  const data = makeData({
    rules: [{ name: 'r1', description: '', behavior: '', related_functions: ['f1', 'pub_fn'] }],
    functions: [{ name: 'f1', description: '', related_concepts: [] }],
  });

  it('回归：related_functions 不再产出 rule→function 边', () => {
    const { edges } = buildOntologyGraph(data, []);
    expect(findEdge(edges, 'rule:r1', 'function:f1')).toBeUndefined();
    expect(edges.some(e => e.target.startsWith('function:'))).toBe(false);
  });

  it('边界：公共函数不在本体函数清单内 → 图内无该节点', () => {
    const { nodes } = buildOntologyGraph(data, []);
    expect(nodes.some(n => n.id === 'function:pub_fn')).toBe(false);
  });

  it('边界：函数清单缺省时规则不产生任何边', () => {
    const noFuncs = makeData({
      rules: [{ name: 'r1', description: '', behavior: '', related_functions: ['f1'] }],
    });
    const { edges } = buildOntologyGraph(noFuncs, []);
    expect(edges.some(e => e.source === 'rule:r1')).toBe(false);
  });
});

// ─── 既有连线回归 ────────────────────────────────────────────────────────

describe('buildOntologyGraph — 既有连线', () => {
  it('属性传递：行为→关联概念（标量 concept）', () => {
    const data = makeData({
      concepts: [concept('C1')],
      behaviors: [{ name: 'b1', description: '', related_concept: 'C1' } as any],
    });
    const { edges } = buildOntologyGraph(data, []);
    expect(findEdge(edges, 'behavior:b1', 'concept:C1')?.lineStyle).toMatchObject({ color: '#10b981' });
  });

  it('属性传递：规则→绑定行为（标量 behavior）', () => {
    const data = makeData({
      behaviors: [{ name: 'b1', description: '', related_concept: '' } as any],
      rules: [{ name: 'r1', description: '', behavior: 'b1', related_functions: [] }],
    });
    const { edges } = buildOntologyGraph(data, []);
    expect(findEdge(edges, 'rule:r1', 'behavior:b1')?.lineStyle).toMatchObject({ color: '#f59e0b' });
  });

  it('属性传递：概念关系边带关系名标签，多对多（两端可多）用实线、其余虚线', () => {
    for (const cardinality of ['1..* : 1..*', '0..* : 0..*']) {
      const data = makeData({
        concepts: [concept('C1'), concept('C2')],
        object_relations: [{ name: 'rel1', title: '包含', source: 'C1', target: 'C2', cardinality } as any],
      });
      const { edges } = buildOntologyGraph(data, []);
      const edge = findEdge(edges, 'concept:C1', 'concept:C2');
      expect(edge?.label?.formatter).toBe('包含');
      expect(edge?.lineStyle).toMatchObject({ type: 'solid' });
    }
    for (const cardinality of ['1..1 : 1..*', '1..* : 1..1', '1..1 : 1..1']) {
      const data = makeData({
        concepts: [concept('C1'), concept('C2')],
        object_relations: [{ name: 'rel1', title: '包含', source: 'C1', target: 'C2', cardinality } as any],
      });
      const { edges } = buildOntologyGraph(data, []);
      expect(findEdge(edges, 'concept:C1', 'concept:C2')?.lineStyle).toMatchObject({ type: 'dashed' });
    }
  });

  it('边界：关系端点概念不存在时不建边', () => {
    const data = makeData({
      concepts: [concept('C1')],
      object_relations: [{ name: 'rel1', source: 'C1', target: '缺失概念', cardinality: '1..1 : 1..*' } as any],
    });
    const { edges } = buildOntologyGraph(data, []);
    expect(edges).toHaveLength(0);
  });

  it('边界：行为/规则指向不存在的目标时不建边', () => {
    const data = makeData({
      behaviors: [{ name: 'b1', description: '', related_concept: '不存在' } as any],
      rules: [{ name: 'r1', description: '', behavior: '不存在', related_functions: [] }],
    });
    expect(buildOntologyGraph(data, []).edges).toHaveLength(0);
  });
});

// ─── 节点属性与标题 ──────────────────────────────────────────────────────

describe('buildOntologyGraph — 节点属性与标题', () => {
  it('属性传递：概念属性取 /concepts 派生视图（自有 ∪ 继承）', () => {
    const data = makeData({
      // /data 落盘原样：只含自有属性
      concepts: [concept('C1', { attributes: [{ name: 'id', type: 'string' }] } as any)],
    });
    const derived: Concept[] = [
      concept('C1', {
        attributes: [{ name: 'id', type: 'string' }] as any,
        inherited_attributes: [{ name: 'createdAt', type: 'string', title: '创建时间' }] as any,
      }),
    ];
    const { nodes } = buildOntologyGraph(data, derived);
    expect(nodes[0].attributes?.map(a => a.name)).toEqual(['id', 'createdAt']);
  });

  it('边界：/concepts 未返回该概念时回退 /data 的自有属性', () => {
    const data = makeData({
      concepts: [concept('C1', { attributes: [{ name: 'id', type: 'string' }] } as any)],
    });
    const { nodes } = buildOntologyGraph(data, []);
    expect(nodes[0].attributes?.map(a => a.name)).toEqual(['id']);
  });

  it('属性传递：有 title 时展示中文名，无 title 回退 name', () => {
    const data = makeData({
      concepts: [concept('C1', { title: '订单' })],
      functions: [{ name: 'f1', description: '', related_concepts: [] }],
    });
    const { nodes } = buildOntologyGraph(data, []);
    expect(nodes.find(n => n.id === 'concept:C1')?.title).toBe('订单');
    expect(nodes.find(n => n.id === 'function:f1')?.title).toBe('f1');
  });

  it('attrLabel：优先 title，缺失回退 name', () => {
    expect(attrLabel({ name: 'id', title: '编号' })).toBe('编号');
    expect(attrLabel({ name: 'id' })).toBe('id');
  });
});

// ─── 节点悬停提示（仅概念展示） ──────────────────────────────────────────

describe('formatNodeTooltip — 仅概念节点显示悬停信息', () => {
  const data = makeData({
    concepts: [concept('C1', { title: '订单', attributes: [{ name: 'orderId', type: 'string', title: '订单编号' }] } as any)],
    behaviors: [{ name: 'b1', title: '创建订单', description: '', related_concept: 'C1', params: {} }],
    rules: [{ name: 'r1', title: '数量校验', description: '', behavior: 'b1', related_functions: [] }],
    functions: [{ name: 'f1', title: '计算数量', description: '', related_concepts: ['C1'] }],
  });
  const nodes = buildOntologyGraph(data, []).nodes;
  const byId = (id: string) => nodes.find(n => n.id === id)!;

  it('概念节点：返回含标题、类别、描述与属性的 HTML', () => {
    const node = byId('concept:C1');
    expect(node.category).toBe(CONCEPT_CATEGORY);
    const html = formatNodeTooltip(node);
    expect(html).toContain('订单');
    expect(html).toContain('概念');
    expect(html).toContain('C1 描述');
    expect(html).toContain('订单编号 (string)');
  });

  it('行为/规则/函数节点：一律返回空字符串', () => {
    expect(formatNodeTooltip(byId('behavior:b1'))).toBe('');
    expect(formatNodeTooltip(byId('rule:r1'))).toBe('');
    expect(formatNodeTooltip(byId('function:f1'))).toBe('');
  });

  it('防御：节点标题/描述/属性中的 HTML 字符被转义', () => {
    const html = formatNodeTooltip({
      id: 'concept:X',
      name: 'X',
      title: '<img src=x onerror="alert(1)">',
      category: CONCEPT_CATEGORY,
      symbolSize: 55,
      description: '<script>alert(2)</script>',
      attributes: [{ name: 'a', type: '<b>', title: '名&称' }],
    });
    expect(html).not.toContain('<img');
    expect(html).not.toContain('<script');
    expect(html).toContain('&lt;img src=x onerror=&quot;alert(1)&quot;&gt;');
    expect(html).toContain('&lt;script&gt;alert(2)&lt;/script&gt;');
    expect(html).toContain('名&amp;称');
    expect(html).toContain('&lt;b&gt;');
  });
});

// ─── P0：类型过滤 / 搜索定位 ───────────────────────────────────────────────

describe('filterGraphByCategories — 类型过滤', () => {
  const data = makeData({
    concepts: [concept('C1'), concept('C2')],
    object_relations: [{ name: 'rel1', source: 'C1', target: 'C2', cardinality: '1..1 : 1..*' } as any],
    behaviors: [{ name: 'b1', description: '', related_concept: 'C1' } as any],
    rules: [{ name: 'r1', description: '', behavior: 'b1', related_functions: [] }],
    functions: [{ name: 'f1', description: '', related_concepts: ['C2'] }],
  });
  const graph = buildOntologyGraph(data, []);

  it('默认仅概念：只保留概念节点与概念→概念边', () => {
    const filtered = filterGraphByCategories(graph, [CONCEPT_CATEGORY]);
    expect(filtered.nodes.map(n => n.id)).toEqual(['concept:C1', 'concept:C2']);
    expect(filtered.edges).toHaveLength(1);
    expect(filtered.edges[0].source).toBe('concept:C1');
  });

  it('属性传递：勾选行为后保留行为节点及行为→概念边', () => {
    const filtered = filterGraphByCategories(graph, [0, 1]);
    expect(filtered.nodes.some(n => n.id === 'behavior:b1')).toBe(true);
    expect(filtered.edges.some(e => e.source === 'behavior:b1')).toBe(true);
  });

  it('边界：边的两端不全可见时不保留（规则缺行为、函数缺概念）', () => {
    const onlyRule = filterGraphByCategories(graph, [2]);
    expect(onlyRule.nodes.map(n => n.id)).toEqual(['rule:r1']);
    expect(onlyRule.edges).toHaveLength(0);
  });

  it('边界：可见类别为空时返回空节点/边，但 categories 保持完整', () => {
    const filtered = filterGraphByCategories(graph, []);
    expect(filtered.nodes).toHaveLength(0);
    expect(filtered.edges).toHaveLength(0);
    expect(filtered.categories).toBe(CATEGORIES);
  });
});

describe('findMatchingNodeIds — 搜索定位', () => {
  const data = makeData({
    concepts: [concept('Order', { title: '订单' }), concept('Customer')],
    functions: [{ name: 'calcAmount', description: '', related_concepts: [] }],
  });
  const graph = buildOntologyGraph(data, []);

  it('属性传递：中文名命中', () => {
    expect(findMatchingNodeIds(graph, '订单')).toEqual(['concept:Order']);
  });

  it('属性传递：英文名忽略大小写命中', () => {
    expect(findMatchingNodeIds(graph, 'CUSTOMER')).toEqual(['concept:Customer']);
  });

  it('边界：首尾空白被忽略；无命中返回空数组', () => {
    expect(findMatchingNodeIds(graph, '  Order  ')).toEqual(['concept:Order']);
    expect(findMatchingNodeIds(graph, '订单客户')).toEqual([]);
  });

  it('边界：空关键字返回空数组', () => {
    expect(findMatchingNodeIds(graph, '')).toEqual([]);
    expect(findMatchingNodeIds(graph, '   ')).toEqual([]);
  });

  it('属性传递：多命中时按节点顺序返回全部 id', () => {
    expect(findMatchingNodeIds(graph, 'o')).toContain('concept:Order');
    expect(findMatchingNodeIds(graph, 'calc')).toEqual(['function:calcAmount']);
  });
});
