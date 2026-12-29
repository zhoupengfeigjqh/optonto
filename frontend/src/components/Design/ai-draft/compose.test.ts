import { describe, expect, it } from 'vitest';
import { DEFAULT_OPTIONS } from './constants';
import { initialModeOptions, submitOptions } from './compose';

describe('compose 生成模式纯辅助', () => {
  it('仅自定义模式合并种子开关，其余模式返回全开默认值', () => {
    expect(initialModeOptions()).toEqual(DEFAULT_OPTIONS);
    expect(initialModeOptions('standard', { tests: false })).toEqual(DEFAULT_OPTIONS);
    expect(initialModeOptions('fast', { tests: false })).toEqual(DEFAULT_OPTIONS);
    const custom = initialModeOptions('custom', { atomic: false, tests: false, unknown: true });
    expect(custom).toEqual({ ...DEFAULT_OPTIONS, atomic: false, tests: false });
  });

  it('仅自定义模式提交 options，其他模式不下发', () => {
    expect(submitOptions('standard', DEFAULT_OPTIONS)).toBeUndefined();
    expect(submitOptions('fast', DEFAULT_OPTIONS)).toBeUndefined();
    const options = submitOptions('custom', { ...DEFAULT_OPTIONS, tests: false });
    expect(options).toEqual({ ...DEFAULT_OPTIONS, tests: false });
    expect(options).not.toBe(DEFAULT_OPTIONS);
  });
});
