import { expect, it } from 'vitest';
import { layoutGraph } from './graphLayout';
import type { GraphModel } from './model';

function graph(pairs: string[][]): GraphModel {
  return {
    nodes: ['货品', '订单', '订单明细'].map(id => ({ id, label: id, sources: [], dataProperties: [] })),
    edges: pairs.map(([source, target, label]) => ({
      id: label, source, target, label, predicate: label, questionIds: [],
    })),
    unplaced: [], unboundData: [],
  };
}

const chain = [['订单明细', '货品', '包含货品'], ['订单', '订单明细', '包含订单明细']];

it('按业务关系排列订单链路，连线只跨相邻节点的空隙', async () => {
  const input = graph(chain);
  const { positions, paths, width } = await layoutGraph(input);
  expect(width).toBeLessThanOrEqual(510);
  expect(paths.size).toBe(2);
  for (const { source, target, label } of input.edges) {
    const left = positions.get(source)!;
    const right = positions.get(target)!;
    const path = paths.get(label)!;
    expect(left.x! + left.width!).toBeLessThan(path.labelX);
    expect(path.labelX).toBeLessThan(right.x!);
    expect(path.d).toBe(`M ${left.x! + left.width!} ${left.y! + 22} L ${right.x} ${right.y! + 22}`);
  }
});

it('平行关系、反向关系和自环分别布线，孤立节点保留', async () => {
  const input = graph([chain[1], ['订单', '订单明细', '关联'], ['订单明细', '订单', '属于'], ['订单', '订单', '引用']]);
  const { positions, paths } = await layoutGraph(input);
  expect(positions.has('货品')).toBe(true);
  const routes = [...paths.values()];
  expect(new Set(routes.map(p => p.d)).size).toBe(4);
  expect(new Set(routes.map(p => [p.labelX, p.labelY].join(','))).size).toBe(4);
});
