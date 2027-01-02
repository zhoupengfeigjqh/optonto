/** Simple markdown to HTML renderer — shared across chat and requirement viewer. */

function escapeHtml(text: string): string {
  return text.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}

/** 命中这些列名的单元格按 JSON 折叠展示（阶段3/4B/6 行为与函数总表的输入参数、返回结构）。 */
const JSON_COLLAPSE_HEADERS = new Set(['输入参数', '返回结构']);

/** 折叠块共用外观：摘要行「徽标 ▸▸」+ 美化 JSON 限高滚动区，内容一律 escapeHtml。 */
function renderCollapseBlock(badge: string, body: string): string {
  return (
    `<details class="my-1">`
    + `<summary class="cursor-pointer select-none rounded px-1 py-0.5 text-xs text-accent-blue hover:text-accent-blue/80 focus-visible:outline focus-visible:outline-1 focus-visible:outline-accent-blue">${escapeHtml(badge)} ▸▸</summary>`
    + `<pre class="mt-1 max-h-64 overflow-auto rounded border border-dark-border bg-dark-bg p-2 text-xs leading-5 text-text-secondary">${escapeHtml(body)}</pre>`
    + `</details>`
  );
}

/** JSON 对象 → 「徽标 · 顶层字段数」+ 美化 JSON；解析失败按原文展示，不抛错、不丢内容。 */
function renderJsonCollapseBlock(badge: string, raw: string): string {
  const trimmed = raw.trim();
  let body = trimmed;
  let label = badge;
  try {
    const parsed: unknown = JSON.parse(trimmed);
    const count = parsed !== null && typeof parsed === 'object'
      ? Object.keys(parsed as Record<string, unknown>).length
      : 0;
    body = JSON.stringify(parsed, null, 2);
    label = `${badge} · ${count} 项`;
  } catch { /* 非 JSON 原文折叠展示 */ }
  return renderCollapseBlock(label, body);
}

/**
 * 代码块渲染：json（或无语言标注）代码块若整体解析为 JSON 对象则折叠展示；
 * 摘要徽标优先取代码块前最近一行标题里的「输入参数/返回结构」，否则用「JSON」。
 * 其他语言代码块与非 JSON 内容保持原有 <pre> 展示。
 */
function renderCodeBlock(code: string, info: string, context: string): string {
  const plainPre = `<pre class="bg-dark-bg p-3 rounded-lg overflow-x-auto text-sm my-2"><code>${escapeHtml(code)}</code></pre>`;
  if (info !== '' && info !== 'json') return plainPre;
  try {
    const parsed: unknown = JSON.parse(code.trim());
    if (parsed === null || typeof parsed !== 'object' || Array.isArray(parsed)) return plainPre;
    const count = Object.keys(parsed as Record<string, unknown>).length;
    const badge = context.includes('输入参数')
      ? '输入参数'
      : context.includes('返回') ? '返回结构' : 'JSON';
    return renderCollapseBlock(`${badge} · ${count} 项`, JSON.stringify(parsed, null, 2));
  } catch { /* 非 JSON 代码块保持原样 */ }
  return plainPre;
}

export function renderMarkdown(md: string): string {
  const lines = md.split('\n');
  const htmlLines: string[] = [];
  let inCodeBlock = false;
  let codeBuffer: string[] = [];
  let codeInfo = '';
  let codeContext = '';
  let prevTextLine = '';
  let inTable = false;
  let tableBuffer: string[] = [];
  let tableHeaderCells: string[] = [];
  let inList = false;
  let listBuffer: string[] = [];
  let listType = '';

  const flushList = () => {
    if (listBuffer.length === 0) return;
    const tag = listType === 'ol' ? 'ol' : 'ul';
    htmlLines.push(`<${tag} class="my-2">${listBuffer.join('')}</${tag}>`);
    listBuffer = [];
    inList = false;
  };

  const flushTable = () => {
    if (tableBuffer.length === 0) return;
    htmlLines.push(`<div class="my-2 w-full max-w-full overflow-x-auto"><table class="w-full border-collapse">${tableBuffer.join('')}</table></div>`);
    tableBuffer = [];
    tableHeaderCells = [];
    inTable = false;
  };

  const processInline = (text: string): string => {
    let t = escapeHtml(text);
    t = t.replace(/\*\*(.+?)\*\*/g, '<strong class="font-semibold">$1</strong>');
    t = t.replace(/\*(.+?)\*/g, '<em>$1</em>');
    t = t.replace(/`(.+?)`/g, '<code class="bg-dark-bg px-1 rounded text-accent-blue text-xs">$1</code>');
    return t;
  };

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];

    // Code block
    if (line.trimStart().startsWith('```')) {
      if (!inCodeBlock) {
        flushList(); flushTable();
        inCodeBlock = true;
        codeBuffer = [];
        codeInfo = line.trim().slice(3).trim().toLowerCase();
        codeContext = prevTextLine;
      } else {
        inCodeBlock = false;
        htmlLines.push(renderCodeBlock(codeBuffer.join('\n'), codeInfo, codeContext));
      }
      continue;
    }
    if (inCodeBlock) { codeBuffer.push(line); continue; }

    // Empty line
    if (line.trim() === '') {
      flushList(); flushTable();
      continue;
    }

    // Table row
    if (line.trimStart().startsWith('|') && line.trimEnd().endsWith('|')) {
      if (line.includes('---')) continue;
      flushList();
      prevTextLine = '';
      const cells = line.split('|').filter(c => c.trim()).map(c => c.trim());
      if (!inTable) {
        inTable = true;
        tableHeaderCells = cells;
      }
      const rowCells = cells.map((cell, idx) => {
        const header = tableHeaderCells[idx] ?? '';
        const isJsonCell = JSON_COLLAPSE_HEADERS.has(header) && cell.startsWith('{');
        const content = isJsonCell
          ? renderJsonCollapseBlock(header, cell)
          : processInline(cell);
        return `<td class="border border-dark-border px-3 py-1 text-text-secondary text-sm break-words">${content}</td>`;
      }).join('');
      tableBuffer.push(`<tr>${rowCells}</tr>`);
      continue;
    } else if (inTable) { flushTable(); }

    // 非 blank/表格/代码内容行：作为后续代码块的上下文候选（如「### 输入参数」标题）
    prevTextLine = line;

    // HR
    if (/^---+$/.test(line.trim())) { flushList(); htmlLines.push('<hr class="border-dark-border my-3" />'); continue; }

    // Headings
    const hMatch = line.match(/^(#{1,3})\s+(.+)$/);
    if (hMatch) {
      flushList(); flushTable();
      const level = hMatch[1].length;
      const sizes = ['text-xl font-bold', 'text-lg font-semibold', 'text-base font-semibold'];
      const margins = ['mt-4 mb-2', 'mt-4 mb-1', 'mt-3 mb-1'];
      htmlLines.push(`<h${level} class="${sizes[level - 1]} text-text-primary ${margins[level - 1]}">${processInline(hMatch[2])}</h${level}>`);
      continue;
    }

    // Unordered list
    const ulMatch = line.match(/^-\s+(.+)$/);
    if (ulMatch) {
      if (!inList || listType !== 'ul') { flushList(); inList = true; listType = 'ul'; }
      listBuffer.push(`<li class="text-text-secondary ml-4 list-disc">${processInline(ulMatch[1])}</li>`);
      continue;
    }

    // Ordered list
    const olMatch = line.match(/^\d+\.\s+(.+)$/);
    if (olMatch) {
      if (!inList || listType !== 'ol') { flushList(); inList = true; listType = 'ol'; }
      listBuffer.push(`<li class="text-text-secondary ml-4 list-decimal">${processInline(olMatch[1])}</li>`);
      continue;
    }
    flushList();

    // Regular paragraph
    htmlLines.push(`<p class="text-text-secondary my-1.5">${processInline(line)}</p>`);
  }

  flushList(); flushTable();
  if (inCodeBlock) {
    htmlLines.push(renderCodeBlock(codeBuffer.join('\n'), codeInfo, codeContext));
  }

  return htmlLines.join('\n');
}
