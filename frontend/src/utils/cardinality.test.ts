import { describe, it, expect } from 'vitest';
import {
  DEFAULT_CARDINALITY,
  isValidCardinality,
  isManyToManyCardinality,
  parseCardinality,
} from './cardinality';

describe('cardinality 解析与校验', () => {
  it('默认值与典型基数解析正确', () => {
    expect(parseCardinality(DEFAULT_CARDINALITY)).toEqual([
      { min: 1, max: 1 }, { min: 1, max: null },
    ]);
    expect(parseCardinality('0..1 : 1..1')).toEqual([
      { min: 0, max: 1 }, { min: 1, max: 1 },
    ]);
    expect(parseCardinality('2..5 : 0..*')).toEqual([
      { min: 2, max: 5 }, { min: 0, max: null },
    ]);
    // 允许省略空格、允许前导空格，解析一致
    expect(parseCardinality(' 1..1:1..* ')).toEqual([
      { min: 1, max: 1 }, { min: 1, max: null },
    ]);
  });

  it('非法格式或数值被拒绝', () => {
    for (const bad of [
      '', '1:N', '1..1', '1..1 : 1..1 : 1..1',
      '1..0 : 1..1', '2..1 : 1..1', '1..1 : 0..0', '-1..1 : 1..1',
    ]) {
      expect(isValidCardinality(bad)).toBe(false);
    }
    expect(parseCardinality(undefined)).toBeNull();
  });

  it('多对多判定：两端上限为 * 或 >1 才为 true', () => {
    expect(isManyToManyCardinality('1..* : 1..*')).toBe(true);
    expect(isManyToManyCardinality('0..* : 0..*')).toBe(true);
    expect(isManyToManyCardinality('1..1 : 1..*')).toBe(false);
    expect(isManyToManyCardinality('1..* : 1..1')).toBe(false);
    expect(isManyToManyCardinality('1..2 : 1..2')).toBe(true);
    expect(isManyToManyCardinality('1..1 : 1..1')).toBe(false);
    expect(isManyToManyCardinality('bad')).toBe(false);
  });
});
