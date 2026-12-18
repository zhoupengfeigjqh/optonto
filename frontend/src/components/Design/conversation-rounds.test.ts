import { describe, expect, it } from 'vitest';
import { isArchivedRound, isDeletedMessage, isRoundStartMessage, messageRounds } from './conversation-rounds';

const msg = (role: 'user' | 'assistant', content: string, extra: Record<string, unknown> = {}) =>
  ({ role, content, timestamp: '', ...extra });

describe('conversation-rounds', () => {
  it('按 user 消息切分轮次并保留原始数组下标', () => {
    const messages = [
      msg('user', '第一问'),
      msg('assistant', '第一答'),
      msg('user', '第二问'),
      msg('assistant', '第二答'),
    ];
    const rounds = messageRounds(messages);
    expect(rounds.map(r => [r.ordinal, r.start, r.end])).toEqual([[1, 0, 2], [2, 2, 4]]);
    expect(rounds[0].startMessage.content).toBe('第一问');
  });

  it('跳过软删消息与空 user 消息；软删占位仍计入原始下标区间', () => {
    const messages = [
      msg('user', '第一问'),
      msg('assistant', '第一答', { deleted_at: 't' }),
      msg('user', '第二问'),
      msg('user', '   '),
      msg('user', '第三问', { deleted_at: 't' }),
      msg('assistant', '第三答', { deleted_at: 't' }),
      msg('user', '第四问'),
    ];
    expect(isDeletedMessage(messages[1])).toBe(true);
    expect(isDeletedMessage(messages[0])).toBe(false);
    expect(isRoundStartMessage(messages[3])).toBe(false);
    expect(isRoundStartMessage(messages[4])).toBe(false);
    const rounds = messageRounds(messages);
    expect(rounds.map(r => [r.ordinal, r.start, r.end])).toEqual([[1, 0, 2], [2, 2, 6], [3, 6, 7]]);
  });

  it('无 user 消息（孤立助手消息）不产生轮次', () => {
    expect(messageRounds([msg('assistant', '孤立回复')])).toEqual([]);
  });

  it('起点小于 covered_until 的轮次视为已归档', () => {
    const [round] = messageRounds([msg('user', '问题')]);
    expect(isArchivedRound(round, 0)).toBe(false);
    expect(isArchivedRound(round, 1)).toBe(true);
    expect(isArchivedRound(round, 2)).toBe(true);
  });
});
