import type {Question,PropertyRef} from './types';
import type {GraphModel,GraphNode,GraphEdge,GraphUnplaced,DataPropertyRow} from './model';
function addSource(list: string[], value: string): void {
  if (value && !list.includes(value)) list.push(value);
}

export function buildGraph(questions: Question[]): GraphModel {
  const nodeMap = new Map<string, GraphNode>();
  const edgeMap = new Map<string, GraphEdge>();
  const unplacedMap = new Map<string, GraphUnplaced>();
  const unboundData: DataPropertyRow[] = [];

  const ensureNode = (id: string, label: string, questionId: string): GraphNode => {
    let node = nodeMap.get(id);
    if (!node) {
      node = { id, label: label || id, sources: [], dataProperties: [] };
      nodeMap.set(id, node);
    }
    addSource(node.sources, questionId);
    return node;
  };
  const addDataProperty = (node: GraphNode, prop: PropertyRef): void => {
    if (!prop?.local_name) return;
    if (node.dataProperties.some(item => item.local_name === prop.local_name)) return;
    node.dataProperties.push({
      local_name: prop.local_name,
      label: prop.label || prop.local_name,
      range: prop.range ?? null,
    });
  };

  for (const question of questions || []) {
    const terms = question.terms || {};
    for (const cls of terms.classes || []) {
      if (!cls.local_name) continue;
      ensureNode(cls.local_name, cls.label, question.id);
    }
    for (const prop of terms.data_properties || []) {
      if (!prop?.local_name) continue;
      if (!prop.domain) {
        if (!unboundData.some(item => item.local_name === prop.local_name)) {
          unboundData.push({
            local_name: prop.local_name,
            label: prop.label || prop.local_name,
            range: prop.range ?? null,
          });
        }
        continue;
      }
      addDataProperty(ensureNode(prop.domain, prop.domain, question.id), prop);
    }
    for (const prop of terms.object_properties || []) {
      if (!prop?.local_name) continue;
      if (!prop.domain || !prop.range) {
        const key = `${prop.local_name}|${prop.domain || ''}|${prop.range || ''}`;
        const current = unplacedMap.get(key) || {
          id: key,
          predicate: prop.local_name,
          label: prop.label || prop.local_name,
          domain: prop.domain ?? null,
          range: prop.range ?? null,
          questionIds: [],
        };
        addSource(current.questionIds, question.id);
        unplacedMap.set(key, current);
        continue;
      }
      ensureNode(prop.domain, prop.domain, question.id);
      ensureNode(prop.range, prop.range, question.id);
      const key = `${prop.local_name}|${prop.domain}|${prop.range}`;
      const current = edgeMap.get(key) || {
        id: key,
        source: prop.domain,
        target: prop.range,
        predicate: prop.local_name,
        label: prop.label || prop.local_name,
        questionIds: [],
      };
      addSource(current.questionIds, question.id);
      edgeMap.set(key, current);
    }
  }
  return {
    nodes: Array.from(nodeMap.values()),
    edges: Array.from(edgeMap.values()),
    unplaced: Array.from(unplacedMap.values()),
    unboundData,
  };
}

