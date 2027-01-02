/**
 * markdown 渲染单测 —— 2026-10-06 补（宪法 III / VI）。
 *
 * ## 为什么优先级高
 *
 * `renderMarkdown` 的返回值被 MessageList 直接送进 `dangerouslySetInnerHTML`，
 * 而模型输出（规划叙事、子任务总结）本质是**不受信任文本**——
 * `escapeHtml` 是唯一的注入防线，它一旦失效就是 XSS。
 * 该文件此前零测试、且不在覆盖率门禁内，等于「安全关键路径无任何验证」。
 *
 * 本文件分组：① XSS 防线（最重要）② 块级结构 ③ 行内元素 ④ 边界与容错。
 */
import { describe, it, expect } from 'vitest';
import { renderMarkdown } from './markdown';

// ─── ① XSS 防线：escapeHtml 是唯一屏障 ─────────────────────────────────────

describe('renderMarkdown — XSS 防线（escapeHtml）', () => {
  it('裸 <script> 被转义，产出的 HTML 里不含可执行标签', () => {
    const html = renderMarkdown('<script>alert(1)</script>');
    expect(html).not.toContain('<script>');
    expect(html).toContain('&lt;script&gt;');
  });

  it('img onerror 事件属性注入同样被转义', () => {
    const html = renderMarkdown('<img src=x onerror=alert(1)>');
    expect(html).not.toMatch(/<img/);
    expect(html).toContain('&lt;img');
  });

  it('闭合标签逃逸尝试（</div><div onclick=...>）无法形成新标签', () => {
    const html = renderMarkdown('正常文本</div><div onclick="x()">');
    // 关键断言是「标签没被形成」——< 与 > 已转义，浏览器不会解析为元素
    expect(html).not.toContain('<div');
    expect(html).toContain('&lt;/div&gt;');
    // 注：escapeHtml 有意**不转义引号**。当前 markdown 内容只进元素文本节点，
    // 不进属性值，故引号裸露无害。若将来把渲染结果嵌进 title="..." 等属性，
    // 必须先给 escapeHtml 补上引号转义——这条断言就是那个变更的护栏。
  });

  it('**加粗** 内的 HTML 同样被转义（行内处理也走 escapeHtml，不存在"加粗里裸奔"）', () => {
    const html = renderMarkdown('**<script>bad()</script>**');
    expect(html).not.toContain('<script>');
    expect(html).toContain('<strong');
  });

  it('代码块内的 HTML 被转义（围栏内不做行内解析，但必须转义）', () => {
    const html = renderMarkdown('```\n<script>alert(1)</script>\n```');
    expect(html).not.toContain('<script>');
    expect(html).toContain('&lt;script&gt;');
    expect(html).toContain('<pre');
  });

  it('& < > 三类实体均被转义（& 必须最先处理，否则双重转义）', () => {
    const html = renderMarkdown('a & b < c > d');
    expect(html).toContain('&amp;');
    expect(html).toContain('&lt;');
    expect(html).toContain('&gt;');
    // 原始 & 不应残留（否则说明转义顺序错了）
    expect(html).not.toMatch(/a & b/);
  });
});

// ─── ② 块级结构 ──────────────────────────────────────────────────────────

describe('renderMarkdown — 块级结构', () => {
  it('标题：# / ## / ### 映射到 h1-h3 且带层级样式', () => {
    expect(renderMarkdown('# 一级')).toContain('<h1');
    expect(renderMarkdown('## 二级')).toContain('<h2');
    expect(renderMarkdown('### 三级')).toContain('<h3');
  });

  it('#### 四级及以上不当作标题（只支持 1-3 级，避免未定义层级样式）', () => {
    const html = renderMarkdown('#### 四级');
    expect(html).not.toContain('<h4');
  });

  it('无序列表：连续 - 项合并进同一个 <ul>', () => {
    const html = renderMarkdown('- 甲\n- 乙');
    expect(html).toContain('<ul');
    expect((html.match(/<li/g) || []).length).toBe(2);
    // 两项在同一 ul 内而非两个 ul
    expect((html.match(/<ul/g) || []).length).toBe(1);
  });

  it('有序列表：1. 2. 合并进同一个 <ol> 且 list-decimal', () => {
    const html = renderMarkdown('1. 第一\n2. 第二');
    expect(html).toContain('<ol');
    expect(html).toContain('list-decimal');
  });

  it('列表类型切换（ul → ol）会关闭前一个列表，不产生嵌套', () => {
    const html = renderMarkdown('- 甲\n1. 乙');
    expect((html.match(/<ul/g) || []).length).toBe(1);
    expect((html.match(/<ol/g) || []).length).toBe(1);
  });

  it('表格：| 行渲染为 table，分隔行（含 ---）被跳过', () => {
    const html = renderMarkdown('| 名称 | 数量 |\n| --- | --- |\n| 甲 | 1 |');
    expect(html).toContain('<table');
    expect(html).toContain('<td');
    // 分隔行不应产出 td
    expect((html.match(/<td/g) || []).length).toBe(4);
  });

  it('表格外层包横向滚动容器（宽表格不撑破聊天区）', () => {
    const html = renderMarkdown('| a | b |\n| --- | --- |\n| 1 | 2 |');
    expect(html).toMatch(/<div class="[^"]*overflow-x-auto[^"]*"><table/);
    expect(html.trimEnd().endsWith('</div>')).toBe(true);
  });

  it('分隔线 --- → <hr>', () => {
    expect(renderMarkdown('---')).toContain('<hr');
  });

  it('代码块 → <pre><code>，且保留换行', () => {
    const html = renderMarkdown('```js\nconst a = 1;\nconst b = 2;\n```');
    expect(html).toContain('<pre');
    expect(html).toContain('const a = 1;\nconst b = 2;');
  });

  it('段落 → <p>', () => {
    expect(renderMarkdown('普通文本')).toContain('<p');
  });
});

// ─── ③ 行内元素 ──────────────────────────────────────────────────────────

describe('renderMarkdown — 行内元素', () => {
  it('**加粗** → <strong>', () => {
    expect(renderMarkdown('**粗**')).toContain('<strong');
  });

  it('*斜体* → <em>', () => {
    expect(renderMarkdown('*斜*')).toContain('<em');
  });

  it('`行内代码` → <code>（内容同样转义）', () => {
    const html = renderMarkdown('`<script>x</script>`');
    expect(html).toContain('<code');
    expect(html).not.toContain('<script>');
  });

  it('三者在同一行内混排互不干扰', () => {
    const html = renderMarkdown('**粗** 和 *斜* 和 `码`');
    expect(html).toContain('<strong');
    expect(html).toContain('<em');
    expect((html.match(/<code/g) || []).length).toBe(1);
  });
});

// ─── ④ 边界与容错 ────────────────────────────────────────────────────────

describe('renderMarkdown — 边界与容错', () => {
  it('空串 → 空输出（不产出空 <p>）', () => {
    expect(renderMarkdown('')).toBe('');
  });

  it('未闭合代码块：仍输出代码内容（末尾补 flush，不丢用户内容）', () => {
    const html = renderMarkdown('```\n未闭合的代码');
    expect(html).toContain('<pre');
    expect(html).toContain('未闭合的代码');
  });

  it('空行分隔不产出空段落，且正确断开列表', () => {
    const html = renderMarkdown('- 甲\n\n- 乙');
    //两个独立 ul（被空行断开）
    expect((html.match(/<ul/g) || []).length).toBe(2);
    expect(html).not.toContain('<p class="text-text-secondary my-1.5"></p>');
  });

  it('只有列表项、无尾随换行也能正确 flush（末尾 flushList 生效）', () => {
    const html = renderMarkdown('- 甲');
    expect(html).toContain('<li');
    expect(html.trimEnd().endsWith('</ul>')).toBe(true);
  });

  it('只有表格行、无尾随换行也能正确 flush（末尾 flushTable 生效）', () => {
    const html = renderMarkdown('| a | b |');
    expect(html).toContain('<table');
    expect(html.trimEnd().endsWith('</table></div>')).toBe(true);
  });

  it('空列表项 "-"（无内容）不被当作列表项', () => {
    // 正则要求 -\s+(.+)，故裸 "-" 走普通段落
    const html = renderMarkdown('-');
    expect(html).not.toContain('<li');
  });

  it('表格行未以 | 结尾时不进表格（避免误吞普通文本）', () => {
    const html = renderMarkdown('| a | b');
    expect(html).not.toContain('<table');
  });
});

// ─── ⑤ JSON 列折叠（阶段3/4B/6 行为与函数总表的 输入参数/返回结构） ─────────

describe('renderMarkdown — JSON 列折叠（输入参数/返回结构）', () => {
  const buildTable = (header: string, cell: string, extraHeader = '英文名', extraCell = 'QueryA') =>
    `| ${extraHeader} | ${header} |\n| --- | --- |\n| ${extraCell} | ${cell} |`;

  it('输入参数列的 JSON 单元格折叠为 details，摘要含列名与顶层字段数，展开为美化 JSON', () => {
    const html = renderMarkdown(buildTable('输入参数', '{"supplierId":{"type":"string"},"itemLines":{"type":"array"}}'));
    expect(html).toContain('<details');
    expect(html).toContain('<summary');
    expect(html).toContain('输入参数 · 2 项');
    expect(html).toContain('<pre');
    // 美化缩进（原单元格是单行 JSON）
    expect(html).toContain('\n  "supplierId"');
  });

  it('返回结构列同样折叠', () => {
    const html = renderMarkdown(buildTable('返回结构', '{"affected_rows":{"type":"integer"}}'));
    expect(html).toContain('<details');
    expect(html).toContain('返回结构 · 1 项');
  });

  it('非目标列的 JSON 不折叠；目标列的非 JSON 内容也不折叠', () => {
    const jsonElsewhere = renderMarkdown(buildTable('备注', '{"a":1}'));
    expect(jsonElsewhere).not.toContain('<details');
    const nonJsonTarget = renderMarkdown(buildTable('输入参数', '无'));
    expect(nonJsonTarget).not.toContain('<details');
    expect(nonJsonTarget).toContain('>无<');
  });

  it('JSON 单元格内容经转义，防线不因折叠旁路', () => {
    const html = renderMarkdown(buildTable('输入参数', '{"note":"<script>alert(1)</script>"}'));
    expect(html).toContain('<details');
    expect(html).not.toContain('<script>');
    expect(html).toContain('&lt;script&gt;');
  });

  it('非法 JSON 按原文折叠展示，不抛错、不丢内容', () => {
    const html = renderMarkdown(buildTable('输入参数', '{"a":1,,}'));
    expect(html).toContain('<details');
    expect(html).toContain('<pre');
    expect(html).toContain('{"a":1,,}');
  });

  it('同一表格多行：仅目标列逐格折叠，普通列仍走行内渲染', () => {
    const md = [
      '| 英文名 | 输入参数 |',
      '| --- | --- |',
      '| QueryA | {"supplierId":{"type":"string"}} |',
      '| QueryB | 无 |',
    ].join('\n');
    const html = renderMarkdown(md);
    expect((html.match(/<details/g) || []).length).toBe(1);
    expect(html).toContain('QueryB');
  });

  it('表格结束后表头记忆随之重置，不影响后续普通表格', () => {
    const md = [
      '| 英文名 | 输入参数 |',
      '| --- | --- |',
      '| QueryA | {"a":1} |',
      '',
      '| 名称 | 数量 |',
      '| --- | --- |',
      '| 甲 | {"b":2} |',
    ].join('\n');
    const html = renderMarkdown(md);
    expect((html.match(/<details/g) || []).length).toBe(1);
    expect(html).toContain('{"b":2}');
  });
});

// ─── ⑥ 非表格 JSON 折叠（独立代码块：输入参数/返回结构有时不走表格输出） ──────

describe('renderMarkdown — 非表格 JSON 折叠（代码块）', () => {
  const jsonBlock = '{\n  "supplierId": {\n    "type": "string"\n  }\n}';

  it('```json 代码块整体为 JSON 对象时折叠，徽标取前置标题的「输入参数」', () => {
    const html = renderMarkdown(`### 输入参数\n\n\`\`\`json\n${jsonBlock}\n\`\`\``);
    expect(html).toContain('<details');
    expect(html).toContain('输入参数 · 1 项');
    expect(html).toContain('<pre');
  });

  it('前置标题含「返回结构」时徽标为「返回结构」；无上下文时用「JSON」', () => {
    const withReturn = renderMarkdown(`#### 返回结构\n\n\`\`\`\n${jsonBlock}\n\`\`\``);
    expect(withReturn).toContain('返回结构 · 1 项');
    const withoutContext = renderMarkdown(`\`\`\`json\n${jsonBlock}\n\`\`\``);
    expect(withoutContext).toContain('JSON · 1 项');
    expect(withoutContext).not.toContain('输入参数');
  });

  it('前置标题与代码块之间隔空行仍能取到上下文；隔表格则重置', () => {
    const afterBlank = renderMarkdown(`### 输入参数\n\n\`\`\`json\n${jsonBlock}\n\`\`\``);
    expect(afterBlank).toContain('输入参数 · 1 项');
    const afterTable = renderMarkdown(
      `### 输入参数\n\n| 名称 | 数量 |\n| --- | --- |\n| 甲 | 1 |\n\n\`\`\`json\n${jsonBlock}\n\`\`\``,
    );
    expect(afterTable).toContain('JSON · 1 项');
  });

  it('非 JSON 代码块与其他语言代码块保持原有 <pre> 展示', () => {
    const sql = renderMarkdown('```sql\nSELECT 1\n```');
    expect(sql).not.toContain('<details');
    expect(sql).toContain('<code>SELECT 1</code>');
    const text = renderMarkdown('```\n这是普通文本\n```');
    expect(text).not.toContain('<details');
    const notObject = renderMarkdown('```json\n[1, 2, 3]\n```');
    expect(notObject).not.toContain('<details');
    expect(notObject).toContain('<code>[1, 2, 3]</code>');
  });

  it('JSON 代码块内容经转义，防线不因折叠旁路', () => {
    const html = renderMarkdown('```json\n{"note":"<script>alert(1)</script>"}\n```');
    expect(html).toContain('<details');
    expect(html).not.toContain('<script>');
    expect(html).toContain('&lt;script&gt;');
  });

  it('未闭合代码块按同一规则渲染（JSON 折叠、非 JSON 原样）', () => {
    const json = renderMarkdown('```json\n{"a":1}');
    expect(json).toContain('<details');
    expect(json).toContain('JSON · 1 项');
    const text = renderMarkdown('```\n未闭合的代码');
    expect(text).not.toContain('<details');
    expect(text).toContain('未闭合的代码');
  });
});