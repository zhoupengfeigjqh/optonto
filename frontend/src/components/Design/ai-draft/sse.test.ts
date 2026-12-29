import { describe, expect, it, vi } from 'vitest';
import { ApiError } from '@/api/http-error';
import {
  mergeEvent, parseSseBlock, parseSseChunk, subscribeRunEvents,
} from './sse';
import type { RunEvent } from './types';

function fakeResponse(chunks: string[], options: { ok?: boolean; status?: number; bodyJson?: unknown; noBody?: boolean } = {}) {
  const encoder = new TextEncoder();
  let index = 0;
  const reader = {
    read: async () => {
      if (index >= chunks.length) return { done: true, value: undefined };
      const value = encoder.encode(chunks[index]);
      index += 1;
      return { done: false, value };
    },
  };
  return {
    ok: options.ok ?? true,
    status: options.status ?? 200,
    body: options.noBody ? null : { getReader: () => reader },
    json: async () => options.bodyJson,
  };
}

describe('sse 解析与去重', () => {
  it('解析数据块、id 与多行 data，忽略注释', () => {
    expect(parseSseBlock(': heartbeat')).toBeNull();
    expect(parseSseBlock('id: 3\ndata: {"seq":3}')).toEqual({ id: '3', data: '{"seq":3}' });
    expect(parseSseBlock('data: line1\ndata:line2\n')).toEqual({ id: undefined, data: 'line1\nline2' });
    expect(parseSseBlock('event: ping')).toBeNull();
    expect(parseSseChunk('a\n\nb\n\npartial')).toEqual({ blocks: ['a', 'b'], rest: 'partial' });
  });

  it('按 seq 去重合并并排序', () => {
    const a: RunEvent = { seq: 2, message: 'two' };
    const b: RunEvent = { seq: 1, message: 'one' };
    const updated: RunEvent = { seq: 2, message: 'two-updated' };
    expect(mergeEvent([], a)).toEqual([a]);
    const merged = mergeEvent([a], b);
    expect(merged.map(item => item.seq)).toEqual([1, 2]);
    const replaced = mergeEvent(merged, updated);
    expect(replaced).toHaveLength(2);
    expect(replaced[1].message).toBe('two-updated');
  });
});

describe('sse 订阅', () => {
  it('按块解析事件并调用 onOpen，不需要 Last-Event-ID 时不发送', async () => {
    const fetchMock = vi.fn().mockResolvedValue(fakeResponse([
      'id: 1\ndata: {"seq":1,"type":"run.started"}\n\nid: 2\nda',
      'ta: {"seq":2,"type":"stage.started"}\n\n: heartbeat\n\nid: 3\ndata: {"seq":"bad"}\n\ndata: not-json\n\n',
    ]));
    vi.stubGlobal('fetch', fetchMock);
    const events: RunEvent[] = [];
    const onOpen = vi.fn();
    await subscribeRunEvents('/events', {
      signal: new AbortController().signal,
      onEvent: event => events.push(event),
      onOpen,
    });
    expect(onOpen).toHaveBeenCalledTimes(1);
    expect(events.map(event => event.seq)).toEqual([1, 2]);
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe('/events');
    expect(init.headers).toEqual({ Accept: 'text/event-stream' });
    expect(init.cache).toBe('no-store');
  });

  it('带 Last-Event-ID 续传并补发末尾未闭合块', async () => {
    const fetchMock = vi.fn().mockResolvedValue(fakeResponse([
      'id: 5\ndata: {"seq":5,"type":"agent.call"}',
    ]));
    vi.stubGlobal('fetch', fetchMock);
    const events: RunEvent[] = [];
    await subscribeRunEvents('/events', {
      lastEventId: 4,
      signal: new AbortController().signal,
      onEvent: event => events.push(event),
    });
    expect(fetchMock.mock.calls[0][1].headers['Last-Event-ID']).toBe('4');
    expect(events).toHaveLength(1);
    expect(events[0].seq).toBe(5);
  });

  it('响应无 body 时直接结束，非 2xx 抛出 ApiError', async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(fakeResponse([], { noBody: true }))
      .mockResolvedValueOnce(fakeResponse([], { ok: false, status: 503, bodyJson: { message: '引擎不可用' } }))
      .mockResolvedValueOnce(fakeResponse([], { ok: false, status: 500, bodyJson: undefined }));
    vi.stubGlobal('fetch', fetchMock);
    const onEvent = vi.fn();
    await subscribeRunEvents('/events', { signal: new AbortController().signal, onEvent });
    expect(onEvent).not.toHaveBeenCalled();

    await expect(subscribeRunEvents('/events', { signal: new AbortController().signal, onEvent }))
      .rejects.toMatchObject({ status: 503, message: '引擎不可用' });
    try {
      await subscribeRunEvents('/events', { signal: new AbortController().signal, onEvent });
      expect.unreachable();
    } catch (error) {
      expect(error).toBeInstanceOf(ApiError);
      expect((error as ApiError).status).toBe(500);
    }
  });
});
