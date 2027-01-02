/** SSE 事件流解析与订阅（按 Last-Event-ID 断线续传，按 seq 去重）。 */
import { ApiError, extractErrorMessage } from '@/api/http-error';
import { consumeSseResponse, parseSseBlock, parseSseChunk } from '@/lib/sse';
import type { RunEvent } from './types';

export { parseSseBlock, parseSseChunk };

export function mergeEvent(events: RunEvent[], event: RunEvent): RunEvent[] {
  if (events.some(item => item.seq === event.seq)) {
    return events.map(item => (item.seq === event.seq ? event : item));
  }
  return [...events, event].sort((a, b) => a.seq - b.seq);
}

function handleData(data: string, onEvent: (event: RunEvent) => void): void {
  try {
    const raw = JSON.parse(data) as RunEvent;
    if (raw && typeof raw === 'object' && typeof raw.seq === 'number') onEvent(raw);
  } catch {
    // 忽略无法解析的事件块
  }
}

export interface SubscribeOptions {
  lastEventId?: number;
  signal: AbortSignal;
  onEvent: (event: RunEvent) => void;
  onOpen?: () => void;
}

export async function subscribeRunEvents(url: string, options: SubscribeOptions): Promise<void> {
  const headers: Record<string, string> = { Accept: 'text/event-stream' };
  if (options.lastEventId && options.lastEventId > 0) {
    headers['Last-Event-ID'] = String(options.lastEventId);
  }
  const res = await fetch(url, { headers, signal: options.signal, cache: 'no-store' });
  if (!res.ok) {
    const body = await res.json().catch(() => null);
    throw new ApiError(extractErrorMessage(body, res.status), res.status, body);
  }
  options.onOpen?.();
  await consumeSseResponse(res, (data) => handleData(data, options.onEvent));
}
