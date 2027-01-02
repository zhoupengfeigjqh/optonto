/**
 * 通用 SSE 解析与流消费（事件块以空行分隔）。
 *
 * 供人机定稿对话与 AI 初稿事件流共用：统一按块解析 `data` 字段、处理分块边界与末尾未闭合块，
 * 调用方只处理已解析的 data 文本；取消与错误响应由调用方在 fetch 层处理。
 */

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

function emitSseBlock(block: string, onData: (data: string) => void): void {
  const parsed = parseSseBlock(block);
  if (parsed?.data) onData(parsed.data);
}

/** 读取 Response 的 SSE 流并逐事件回调 data 文本；无 body 时直接结束。 */
export async function consumeSseResponse(
  response: Response,
  onData: (data: string) => void,
): Promise<void> {
  if (!response.body) return;
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const { blocks, rest } = parseSseChunk(buffer);
    buffer = rest;
    for (const block of blocks) emitSseBlock(block, onData);
  }
  buffer += decoder.decode();
  const tail = parseSseChunk(`${buffer}\n\n`).blocks;
  for (const block of tail) emitSseBlock(block, onData);
}
