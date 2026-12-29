/** SSE 事件流解析与订阅（按 Last-Event-ID 断线续传，按 seq 去重）。 */
import { ApiError, extractErrorMessage } from '@/api/http-error';
import type { RunEvent } from './types';

export interface ParsedSse {
  id?: string;
  data?: string;
}

export function parseSseBlock(block: string): ParsedSse | null {
  let id: string | undefined;
  const data: string[] = [];
  for (const raw of block.split(/\r?\n/)) {
    if (!raw || raw.startsWith(':')) continue;
    const index = raw.indexOf(':');
    const field = index === -1 ? raw : raw.slice(0, index);
    let value = index === -1 ? '' : raw.slice(index + 1);
    if (value.startsWith(' ')) value = value.slice(1);
    if (field === 'id') id = value;
    else if (field === 'data') data.push(value);
  }
  if (!data.length) return null;
  return { id, data: data.join('\n') };
}

export function parseSseChunk(buffer: string): { blocks: string[]; rest: string } {
  const parts = buffer.split(/\r?\n\r?\n/);
  const rest = parts.pop() ?? '';
  return { blocks: parts, rest };
}

export function mergeEvent(events: RunEvent[], event: RunEvent): RunEvent[] {
  if (events.some(item => item.seq === event.seq)) {
    return events.map(item => (item.seq === event.seq ? event : item));
  }
  return [...events, event].sort((a, b) => a.seq - b.seq);
}

function emitBlock(block: string, onEvent: (event: RunEvent) => void): void {
  const parsed = parseSseBlock(block);
  if (!parsed?.data) return;
  try {
    const raw = JSON.parse(parsed.data) as RunEvent;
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
  if (!res.body) return;
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const { blocks, rest } = parseSseChunk(buffer);
    buffer = rest;
    for (const block of blocks) emitBlock(block, options.onEvent);
  }
  buffer += decoder.decode();
  const tail = parseSseChunk(`${buffer}\n\n`).blocks;
  for (const block of tail) emitBlock(block, options.onEvent);
}
