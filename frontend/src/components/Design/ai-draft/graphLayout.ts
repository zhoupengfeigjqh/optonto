import type { ElkNode } from 'elkjs/lib/elk.bundled';
import type { GraphModel } from './model';

const textWidth = (label: string) =>
  Array.from(label).reduce((width, c) => width + (c.charCodeAt(0) < 128 ? 9 : 13), 0);

// 只给交付文件中已有的关系布线，标签也占用布局空间。
export async function layoutGraph(graph: GraphModel) {
  const { default: ELK } = await import('elkjs/lib/elk.bundled');
  const input: ElkNode = {
    id: 'root',
    layoutOptions: {
      'elk.algorithm': 'layered',
      'elk.direction': 'RIGHT',
      'elk.edgeRouting': 'ORTHOGONAL',
      'elk.layered.mergeEdges': 'false',
      'elk.padding': '[top=24,left=12,bottom=24,right=12]',
      'elk.spacing.nodeNode': '36',
      'elk.spacing.edgeEdge': '18',
      'elk.spacing.edgeLabel': '5',
      'elk.layered.spacing.edgeEdgeBetweenLayers': '18',
      'elk.layered.spacing.nodeNodeBetweenLayers': '16',
    },
    children: graph.nodes.map(({ id, label }) => ({
      id, width: Math.min(240, Math.max(80, textWidth(label) + 28)), height: 44,
    })),
    edges: graph.edges.map(({ id, source, target, label }) => ({
      id, sources: [source], targets: [target],
      labels: [{ text: label, width: textWidth(label) + 8, height: 17 }],
    })),
  };
  const result = await new ELK().layout(input);
  const positions = new Map(result.children?.map(node => [node.id, node]));
  const paths = new Map(result.edges?.map(edge => {
    const section = edge.sections?.[0];
    const label = edge.labels?.[0];
    if (!section || label?.x == null || label.y == null) throw new Error('关系布局不完整');
    const points = [section.startPoint, ...(section.bendPoints ?? []), section.endPoint];
    return [edge.id, {
      d: 'M ' + points.map(p => p.x + ' ' + p.y).join(' L '),
      labelX: label.x + (label.width ?? 0) / 2,
      labelY: label.y + 12,
    }] as const;
  }));
  return { positions, paths, width: result.width, height: result.height };
}

export type GraphLayout = Awaited<ReturnType<typeof layoutGraph>>;
