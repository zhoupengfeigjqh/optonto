'use client';
/**
 * SQL 编辑区（零依赖着色）：透明 textarea 叠在彩色 `pre` 上，光标/选区由 textarea 提供。
 *
 * 为什么自己写而不是引库：项目章程禁止为「看得清」引入 CodeMirror/Monaco/Prism 这类重依赖；
 * 这里的 tokenizer 只做词法切分（关键字/函数/字符串/参数/数字/注释），不做语法分析，
 * 切错也只是颜色不对，不会影响保存或校验（真正的判定仍在后端 `services/sql_guard`）。
 *
 * 对齐要点（改样式时三者必须一致，否则光标会偏）：
 * 字体族、字号、行高、内边距——`pre` 与 `textarea` 共用同一组 class；`pre` 绝对定位铺满、
 * 且 `pointer-events-none` 不抢输入焦点。
 */
import { useMemo, useRef } from 'react';
import { Input } from 'antd';

const { TextArea } = Input;

export type SqlTokenKind = 'kw' | 'fn' | 'str' | 'num' | 'param' | 'cmt' | 'plain';

export interface SqlToken {
  text: string;
  kind: SqlTokenKind;
}

/** 只包含 MySQL 常见子句关键字；函数名不在此列（由「后面紧跟左括号」判定） */
const KEYWORDS = new Set([
  'select', 'from', 'where', 'group', 'by', 'order', 'having', 'limit', 'offset',
  'join', 'left', 'right', 'inner', 'outer', 'cross', 'on', 'as', 'and', 'or',
  'not', 'null', 'in', 'is', 'like', 'between', 'case', 'when', 'then', 'else',
  'end', 'with', 'union', 'all', 'distinct', 'asc', 'desc', 'exists', 'cast',
  'interval', 'true', 'false', 'using', 'natural',
]);

/**
 * 词法切分（顺序即优先级）：块注释/行注释 → 字符串 → `:参数` → 数字 → 标识符 → 空白 → 任意字符。
 * 最后一个分支保证任何输入都被切走，不会死循环、不会丢字符。
 */
const TOKEN_RE = /(--[^\n]*|\/\*[\s\S]*?\*\/)|('(?:[^']|'')*')|(:[A-Za-z_][A-Za-z0-9_]*)|\b(\d+(?:\.\d+)?)\b|([A-Za-z_][A-Za-z0-9_]*)|(\s+)|([\s\S])/g;

export function tokenizeSql(sql: string): SqlToken[] {
  const tokens: SqlToken[] = [];
  TOKEN_RE.lastIndex = 0;
  let match: RegExpExecArray | null;
  while ((match = TOKEN_RE.exec(sql)) !== null) {
    const [text, comment, literal, param, num, word] = match;
    if (comment) tokens.push({ text, kind: 'cmt' });
    else if (literal) tokens.push({ text, kind: 'str' });
    else if (param) tokens.push({ text, kind: 'param' });
    else if (num) tokens.push({ text, kind: 'num' });
    else if (word) {
      // 紧跟 `(` 视作函数调用（SUM/COUNT/DATE_FORMAT…），与子句关键字分色
      const next = sql[TOKEN_RE.lastIndex] ?? '';
      const lower = word.toLowerCase();
      tokens.push({ text, kind: next === '(' ? 'fn' : (KEYWORDS.has(lower) ? 'kw' : 'plain') });
    } else {
      tokens.push({ text, kind: 'plain' });
    }
  }
  return tokens;
}

/**
 * 只换颜色、**不改字重/字号**：`pre` 与 `textarea` 必须逐字同宽，
 * 否则光标按 textarea 的度量走、彩色字按 pre 的度量排，长语句会越来越错位（看着像重影）。
 * 斜体只用于注释（不影响宽度判断，且注释区不会成为光标定位点）。
 */
const KIND_CLASS: Record<SqlTokenKind, string> = {
  kw: 'text-accent-blue',
  fn: 'text-cyan-300',
  str: 'text-accent-green',
  num: 'text-amber-300',
  param: 'text-accent-purple',
  // 注释用次级色而不是 muted：深色底上 muted(#64748b) 太暗，看着接近黑字
  cmt: 'text-text-secondary italic',
  // 普通标识符必须显式指定：不写 class 会继承外层，词法层一旦被设成透明就整段看不见
  plain: 'text-text-primary',
};

/**
 * `pre` 与 `textarea` 的排版口径收口在 globals.css 的 `.sql-code-block` 规则里
 * （字体/字号/行高/内边距全部 !important，压过 antd 运行时注入的样式）；
 * 这里只留工具类兜底，**不要**在这加字号/字重/间距，否则光标会与彩色层错位。
 */
const SHARED_LAYOUT = 'font-mono';

interface Props {
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
  ariaLabel?: string;
  minRows?: number;
  maxRows?: number;
}

export default function SqlCodeArea({
  value, onChange, placeholder, ariaLabel, minRows = 8, maxRows = 20,
}: Props) {
  const tokens = useMemo(() => tokenizeSql(value), [value]);
  const preRef = useRef<HTMLPreElement>(null);

  return (
    <div className="relative sql-code-block">
      <pre
        ref={preRef}
        aria-hidden
        className={`absolute inset-0 m-0 overflow-hidden whitespace-pre-wrap break-words pointer-events-none text-text-primary ${SHARED_LAYOUT}`}
      >
        {tokens.map((token, index) => (
          <span key={index} className={KIND_CLASS[token.kind]}>{token.text}</span>
        ))}
        {/* 末尾补一个换行，保证最后一行（含空行）的高度与 textarea 一致 */}
        {'\n'}
      </pre>
      <TextArea
        value={value}
        onChange={e => onChange(e.target.value)}
        onScroll={e => {
          const pre = preRef.current;
          if (!pre) return;
          pre.scrollTop = e.currentTarget.scrollTop;
          pre.scrollLeft = e.currentTarget.scrollLeft;
        }}
        autoSize={{ minRows, maxRows }}
        spellCheck={false}
        placeholder={placeholder}
        aria-label={ariaLabel}
        style={{ caretColor: 'var(--text-primary)' }}
        className={`sql-code-area relative !bg-transparent !border-0 !shadow-none !text-transparent ${SHARED_LAYOUT}`}
      />
    </div>
  );
}
