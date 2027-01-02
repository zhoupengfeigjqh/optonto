import { describe, expect, it } from 'vitest';
import { restrictedBehaviors } from './behavior-scope';

describe('restrictedBehaviors', () => {
  it('仅 everyone 视为不受限，其余范围都加入受限集合', () => {
    const out = restrictedBehaviors([
      { action_name: 'a', scope: ['everyone'] },
      { action_name: 'b', scope: 'everyone' },
      { action_name: 'c', scope: ['disable'] },
      { action_name: 'd', scope: ['alice'] },
      { action_name: 'e', scope: [] },
      { action_name: 'f' },
    ]);
    expect([...out].sort()).toEqual(['c', 'd', 'e']);
  });

  it('忽略缺失 action_name 的异常条目，不抛错', () => {
    const out = restrictedBehaviors([
      null as never,
      { action_name: '', scope: ['disable'] },
      { action_name: 'ok', scope: ['everyone'] },
    ]);
    expect([...out]).toEqual([]);
  });
});
