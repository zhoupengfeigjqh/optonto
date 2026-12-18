import type { ThreadMessage } from '@/api/client';

/** 一轮对话：从可用 user 消息开始，到下一个可用 user 消息之前（与后端 round_spans 同口径）。 */
export interface MessageRound {
  /** 可见轮次序号（从 1 开始，用于无障碍标签） */
  ordinal: number;
  /** 原始 messages 数组起始下标（含） */
  start: number;
  /** 原始 messages 数组结束下标（不含；软删占位也计入区间） */
  end: number;
  startMessage: ThreadMessage;
}

export const isDeletedMessage = (msg: ThreadMessage) => !!msg.deleted_at;

export const isRoundStartMessage = (msg: ThreadMessage) =>
  !isDeletedMessage(msg) && msg.role === 'user' && !!msg.content.trim();

/** 按 user 消息切轮；保留原始数组下标，确保与后端软删/导出下标语义一致。 */
export function messageRounds(messages: ThreadMessage[]): MessageRound[] {
  const rounds: MessageRound[] = [];
  let start = -1;
  let startMessage: ThreadMessage | null = null;
  for (let idx = 0; idx < messages.length; idx++) {
    const msg = messages[idx];
    if (!isRoundStartMessage(msg)) continue;
    if (start >= 0 && startMessage) {
      rounds.push({ ordinal: rounds.length + 1, start, end: idx, startMessage });
    }
    start = idx;
    startMessage = msg;
  }
  if (start >= 0 && startMessage) {
    rounds.push({ ordinal: rounds.length + 1, start, end: messages.length, startMessage });
  }
  return rounds;
}

/** 起点落在 covered_until 之前的轮次已进入摘要，首版不允许删除。 */
export const isArchivedRound = (round: MessageRound, coveredUntil: number) =>
  coveredUntil > 0 && round.start < coveredUntil;
