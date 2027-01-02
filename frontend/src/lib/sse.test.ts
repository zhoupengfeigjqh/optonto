import { describe, expect, it, vi } from 'vitest';
import { consumeSseResponse, parseSseBlock, parseSseChunk } from './sse';

function fakeResponse(chunks: string[], noBody = false): Response {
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
    ok: true,
    status: 200,
    body: noBody ? null : { getReader: () => reader },
  } as unknown as Response;
}

describe('通用 SSE 解析', () => {
  it('解析 data / id / 多行 data 与注释', () => {
    expect(parseSseBlock(': heartbeat')).toBeNull();
    expect(parseSseBlock('event: ping')).toBeNull();
    expect(parseSseBlock('id: 3\ndata: {"a":1}')).toEqual({ id: '3', data: '{"a":1}' });
    expect(parseSseBlock('data: line1\ndata:line2\n')).toEqual({ id: undefined, data: 'line1\nline2' });
    expect(parseSseChunk('a\n\nb\n\npartial')).toEqual({ blocks: ['a', 'b'], rest: 'partial' });
  });

  it('跨块消费 data 文本并补发末尾未闭合块', async () => {
    const onData = vi.fn();
    await consumeSseResponse(fakeResponse([
      'id: 1\ndata: {"seq":1}\n\ndata: {"seq":2}\n\nda',
      'ta: {"seq":3}',
    ]), onData);
    expect(onData.mock.calls.map(([data]) => data)).toEqual([
      '{"seq":1}', '{"seq":2}', '{"seq":3}',
    ]);
  });

  it('忽略无 data 块，响应无 body 时直接结束', async () => {
    const onData = vi.fn();
    await consumeSseResponse(fakeResponse([': heartbeat\n\n\n\ndata: ok\n\n']), onData);
    expect(onData).toHaveBeenCalledTimes(1);
    expect(onData).toHaveBeenCalledWith('ok');

    const empty = vi.fn();
    await consumeSseResponse(fakeResponse([], true), empty);
    expect(empty).not.toHaveBeenCalled();
  });
});
