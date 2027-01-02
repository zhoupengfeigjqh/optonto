/** 关系页（对象关系 / 概念关系）共用的选项与展示文案纯函数。 */
import { effectiveAttributes, type Concept, type ConceptRelation, type ObjectRelation } from '@/api/design';

export type LinkRelation = Pick<
  ObjectRelation | ConceptRelation,
  'source' | 'target' | 'source_attr' | 'target_attr'
>;

export function conceptOptionList(concepts: Concept[]) {
  return concepts.map(c => ({ label: c.title || c.name, value: c.name }));
}

export function attrOptionList(concepts: Concept[], conceptName?: string) {
  return effectiveAttributes(concepts.find(c => c.name === conceptName))
    .map(a => ({ label: `${a.title || a.name}（${a.type}）`, value: a.name }));
}

export function attrTypeOf(concepts: Concept[], conceptName?: string, attrName?: string) {
  return effectiveAttributes(concepts.find(c => c.name === conceptName))
    .find(a => a.name === attrName)?.type;
}

export function linkAttrTextOf(concepts: Concept[], relation: LinkRelation) {
  if (!relation.source_attr || !relation.target_attr) return '-';
  const conceptName = (n: string) => concepts.find(c => c.name === n)?.title || n;
  const attrName = (cn: string, an: string) => {
    const a = effectiveAttributes(concepts.find(c => c.name === cn)).find(x => x.name === an);
    return a?.title || an;
  };
  return `${conceptName(relation.source)}.${attrName(relation.source, relation.source_attr)} = ${conceptName(relation.target)}.${attrName(relation.target, relation.target_attr)}`;
}
