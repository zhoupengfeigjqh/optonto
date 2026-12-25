/**
 * 对象关系基数（源端多重性 : 目标端多重性）的解析与校验。
 *
 * 格式：`{min}..{max} : {min}..{max}`
 * - min 为非负整数；max 为正整数或 `*`；要求 min <= max（max 不能为 0）
 * - 每端表示「另一个端的单个实例对应本端实例数的下界..上界」
 */

export const DEFAULT_CARDINALITY = '1..1 : 1..*';

/** 常用预设（可选）——不限制用户输入任意合法数字。 */
export const CARDINALITY_PRESETS = [
  '1..1 : 1..1',
  '0..1 : 1..1',
  '1..1 : 0..1',
  '1..1 : 1..*',
  '0..1 : 1..*',
  '1..1 : 0..*',
  '1..* : 1..1',
  '1..* : 0..1',
  '1..* : 1..*',
  '0..* : 0..*',
];

const CARDINALITY_RE = /^\s*(\d+)\s*\.\.\s*(\*|\d+)\s*:\s*(\d+)\s*\.\.\s*(\*|\d+)\s*$/;

export interface CardinalityEnd {
  min: number;
  /** null 表示 `*`（无上限） */
  max: number | null;
}

export type ParsedCardinality = [CardinalityEnd, CardinalityEnd];

function toEnd(minText: string, maxText: string): CardinalityEnd | null {
  const min = Number(minText);
  const max = maxText === '*' ? null : Number(maxText);
  if (max !== null && (max < 1 || max < min)) return null;
  return { min, max };
}

export function parseCardinality(value: string | undefined | null): ParsedCardinality | null {
  const match = CARDINALITY_RE.exec(value ?? '');
  if (!match) return null;
  const source = toEnd(match[1], match[2]);
  const target = toEnd(match[3], match[4]);
  return source && target ? [source, target] : null;
}

export function isValidCardinality(value: string | undefined | null): boolean {
  return parseCardinality(value) !== null;
}

/** 两端都可能为多（max 为 `*` 或 >1）：本体图中画实线。 */
export function isManyToManyCardinality(value: string | undefined | null): boolean {
  const parsed = parseCardinality(value);
  if (!parsed) return false;
  const isMany = (end: CardinalityEnd) => end.max === null || end.max > 1;
  return isMany(parsed[0]) && isMany(parsed[1]);
}
