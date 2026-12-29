/** AI 初稿展示格式化与映射（纯函数，无副作用，便于单测）。 */
import {
  DELIVERY_META,
  MODE_LABELS,
  PROVIDER_LABELS,
  STAGE_LABELS,
  TOOL_KEYS,
  TOOL_LABELS,
  TOOLS,
  VALIDATION_ORDER,
  type Tone,
} from './constants';
import type { Atom, Check, DeliveryStatus, Question, RunError, Snapshot, TaskStatus } from './types';

function pad(value: number): string {
  return String(value).padStart(2, '0');
}

export function fmtDateTime(value?: string | null): string {
  if (!value) return '';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return String(value);
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

export function fmtClock(value?: string | null): string {
  if (!value) return '';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return String(value);
  return `${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`;
}

export function fmtDur(ms?: number | null): string {
  if (ms == null) return '';
  if (ms < 1000) return `${Math.round(ms)} ms`;
  return `${(ms / 1000).toFixed(1)} s`;
}

export function durShort(ms?: number | null): string {
  if (ms == null) return '';
  if (ms < 1000) return `${Math.round(ms)}ms`;
  return `${(ms / 1000).toFixed(1)}s`;
}

export function formatBytes(size?: number | null): string {
  if (size == null) return '';
  if (size < 1024) return `${size} B`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`;
  return `${(size / (1024 * 1024)).toFixed(1)} MB`;
}

export function modeLabel(mode?: string | null): string {
  if (!mode) return MODE_LABELS.standard;
  return MODE_LABELS[mode] || mode;
}

export function providerLabel(provider?: string | null): string {
  if (!provider) return '';
  return PROVIDER_LABELS[provider] || provider;
}

export function claroLabel(atom: Pick<Atom, 'claRO' | 'claRO_text' | 'claRO_reason'>): string {
  const value = String(atom.claRO || '').trim();
  if (/^\d+$/.test(value)) {
    const text = String(atom.claRO_text || '').trim();
    return text ? `#${value} · ${text}` : `#${value}`;
  }
  if (value === 'T0') {
    return atom.claRO_reason === 'atomic_disabled' ? '跳过原子化' : '未匹配';
  }
  return value || '—';
}

export function stageLabel(key?: string | null): string {
  if (!key) return '';
  return STAGE_LABELS[key] || key;
}

export function toolLabel(key?: string | null): string {
  if (!key) return '';
  return TOOL_LABELS[key] || key;
}

export function stageStateLabel(state?: string | null): string {
  return (
    (
      { wait: '等待中', process: '进行中', finish: '已完成', skip: '已跳过', error: '失败' } as Record<
        string,
        string
      >
    )[state || ''] ||
    state ||
    ''
  );
}

export function deliveryMeta(status?: string | null): { label: string; tone: Tone } {
  if (status && DELIVERY_META[status]) return DELIVERY_META[status];
  return { label: '', tone: 'gray' };
}

export interface StatusLike {
  status: TaskStatus;
  delivery_status?: DeliveryStatus | string | null;
  conclusion?: string;
  delivery_label?: string | null;
}

export function statusShortLabel(run: StatusLike): string {
  if (run.status === 'queued') return '排队中';
  if (run.status === 'running') return '运行中';
  if (run.status === 'failed') return '运行失败';
  if (run.status === 'cancelled') return '已取消';
  const meta = deliveryMeta(run.delivery_status);
  return meta.label || run.delivery_label || run.conclusion || '已完成';
}

export function statusDotClass(run: StatusLike): 'run' | 'bad' | 'cancel' | 'ok' | 'warn' {
  if (run.status === 'running' || run.status === 'queued') return 'run';
  if (run.status === 'failed') return 'bad';
  if (run.status === 'cancelled') return 'cancel';
  return run.delivery_status === 'passed_auto' ? 'ok' : 'warn';
}

export function modeTagClass(mode?: string | null): 'blue' | 'purple' | 'yellow' | 'gray' {
  if (mode === 'fast') return 'purple';
  if (mode === 'custom') return 'yellow';
  if (!mode || mode === 'standard') return 'blue';
  return 'gray';
}

const EVENT_META: Record<string, [string, Tone]> = {
  'run.started': ['运行', 'blue'],
  'run.finished': ['完成', 'green'],
  'run.failed': ['失败', 'red'],
  'run.cancelled': ['取消', 'gray'],
  'stage.started': ['阶段', 'gray'],
  'stage.finished': ['阶段', 'gray'],
  'agent.call': ['Agent', 'purple'],
  'agent.retry': ['重试', 'yellow'],
  'agent.failed': ['失败', 'red'],
  'tool.finished': ['工具', 'blue'],
  'correction.applied': ['修正', 'yellow'],
  'loop.round': ['轮次', 'yellow'],
  'artifact.ready': ['产物', 'green'],
  'specification.blocked': ['阻断', 'red'],
  'axiom.discarded': ['丢弃', 'yellow'],
  'axiom.retry': ['公理重试', 'yellow'],
  'axiom.repaired': ['修复', 'green'],
  'axiom.repair.failed': ['修复失败', 'yellow'],
};

export function eventMeta(type?: string | null): [string, Tone] {
  return (type && EVENT_META[type]) || ['事件', 'gray'];
}

export function eventSeverity(status?: string | null): '' | 'fail' | 'warn' | 'ok' {
  if (status === 'failed' || status === 'fail') return 'fail';
  if (status === 'warn' || status === 'warning') return 'warn';
  if (status === 'passed' || status === 'ok') return 'ok';
  return '';
}

export function checkGlyph(kind?: string): string {
  return ({ pass: '✓', fail: '✕', error: '⊘', skipped: '—' } as Record<string, string>)[kind || ''] || '·';
}

export function checkKindLabel(kind?: string): string {
  return (
    (
      { pass: '通过', fail: '未通过', error: '工具异常/不可用', skipped: '未启用/跳过' } as Record<
        string,
        string
      >
    )[kind || ''] ||
    kind ||
    ''
  );
}

export function colKey(check: Pick<Check, 'phase' | 'round' | 'attempt'>): string {
  if (check.phase === 'verify') return `V${check.round}`;
  if (check.phase === 'final') return `F${check.round}`;
  return `R${check.round}·${check.attempt}`;
}

export function colLabel(key: string): string {
  if (key.startsWith('V')) return `Verify ${key.slice(1)}`;
  if (key.startsWith('F')) return `发布前复检 ${key.slice(1)}`;
  if (key.startsWith('R')) {
    const [round, attempt] = key.slice(1).split('·');
    return `轮次 ${round || '1'}·尝试 ${attempt || '1'}`;
  }
  return key;
}

export function latestChecks(checks?: Check[] | null): Record<string, Check> {
  const latest: Record<string, Check> = {};
  for (const check of checks || []) {
    if (check?.tool) latest[check.tool] = check;
  }
  return latest;
}

export function latestCheck(checks: Check[] | undefined | null, tool: string): Check | null {
  return latestChecks(checks)[tool] || null;
}

export function flagLabel(flag: string): string {
  if (flag === 'pending_confirmation') return '存在待确认项';
  if (flag === 'missing_coverage') return '部分问题覆盖不足';
  if (flag === 'test_failed') return '存在未通过的测试';
  if (flag === 'no_valid_tests') return '无有效测试';
  if (flag === 'needs_clarification') return '需要澄清';
  if (flag === 'not_compliant') return '未生成合规文件';
  const [prefix, tool] = flag.split(':');
  if (prefix === 'failed') return `${toolLabel(tool)}未通过`;
  if (prefix === 'missing') return `${toolLabel(tool)}缺失`;
  if (prefix === 'tool_unavailable') return `${toolLabel(tool)}不可用`;
  if (prefix === 'not_executed') return `${toolLabel(tool)}未执行/跳过`;
  return flag;
}

export interface RunBanner {
  tone: Tone;
  icon: string;
  title: string;
  body: string;
}

export function runBanner(snapshot: Snapshot): RunBanner | null {
  const status = snapshot.status;
  const delivery = snapshot.delivery_status || '';
  if (status === 'queued') {
    const position = snapshot.queue_position ? `（队列第 ${snapshot.queue_position} 位）` : '';
    return {
      tone: 'blue',
      icon: '…',
      title: `排队中${position}`,
      body: '',
    };
  }
  if (status === 'running') {
    return {
      tone: 'blue',
      icon: '…',
      title: '生成中',
      body: '可离开页面，稍后查看。',
    };
  }
  if (status === 'failed') {
    const error = snapshot.error as RunError | null | undefined;
    const stageError = (snapshot.stages || []).find((item) => item.status === 'error');
    const detail = error?.message || stageError?.detail || '流程异常中断';
    return {
      tone: 'red',
      icon: '✕',
      title: `运行失败：${detail}`,
      body: '修复后可重新生成。',
    };
  }
  if (status === 'cancelled') {
    return {
      tone: 'gray',
      icon: '–',
      title: '已取消',
      body: '',
    };
  }
  if (delivery === 'passed_auto') {
    return {
      tone: 'green',
      icon: '✓',
      title: '自动检查已通过',
      body: '',
    };
  }
  if (delivery === 'pending_review') {
    return {
      tone: 'yellow',
      icon: '!',
      title: '初稿有待处理事项',
      body: '',
    };
  }
  if (delivery === 'partial_checks') {
    return {
      tone: 'yellow',
      icon: '!',
      title: '已生成，部分检查未执行',
      body: '未执行的检查不代表通过。',
    };
  }
  if (delivery === 'needs_clarification') {
    return {
      tone: 'yellow',
      icon: '!',
      title: '需要澄清',
      body: '请补充业务信息后重新生成。',
    };
  }
  if (delivery === 'not_compliant') {
    return {
      tone: 'red',
      icon: '✕',
      title: '未生成合规文件',
      body: '必要检查未通过或不可用，暂不可下载。',
    };
  }
  return null;
}

export function scopeSummary(checks?: Check[] | null): string {
  const latest = latestChecks(checks);
  const passed: string[] = [];
  const failed: string[] = [];
  const skipped: string[] = [];
  for (const tool of VALIDATION_ORDER) {
    const check = latest[tool];
    const label = TOOL_LABELS[tool] || tool;
    if (!check) {
      skipped.push(`${label}（未执行）`);
    } else if (check.kind === 'pass') {
      passed.push(label);
    } else if (check.kind === 'fail') {
      failed.push(label);
    } else {
      skipped.push(`${label}（${check.summary || check.code || '未执行'}）`);
    }
  }
  const parts = [`技术检查通过：${passed.length ? passed.join('、') : '无'}`];
  if (failed.length) parts.push(`未通过：${failed.join('、')}`);
  if (skipped.length) parts.push(`未执行/未验证：${skipped.join('、')}`);
  return parts.join('；');
}

function questionSummaryLine(question: Question, index: number): string[] {
  const lines = [`${question.id || `CQ${index + 1}`}：${question.text || ''}`];
  lines.push(`  - 业务确认：${question.decision_text || '无用户确认的变更'}`);
  if (question.pending_items?.length) lines.push(`  - 待确认：${question.pending_items.join('；')}`);
  lines.push(`  - 覆盖：${question.coverage?.summary || '未评估'}`);
  lines.push(`  - 测试：${question.effective_tests?.summary || '未执行'}`);
  return lines;
}

export function buildSummaryText(snapshot: Snapshot): string {
  if (snapshot.summary && snapshot.summary.trim()) return snapshot.summary;
  const meta = deliveryMeta(snapshot.delivery_status);
  const lines = [
    '# AI 初稿摘要（仅供人机定稿参考，未部署）',
    `任务：${snapshot.run_id} · 状态：${snapshot.status} · 结论：${meta.label || snapshot.conclusion || ''}`,
    `模型：${snapshot.model || ''}（${providerLabel(snapshot.provider)}）`,
    `验证范围：${scopeSummary(snapshot.checks)}`,
    '## 逐题结论',
  ];
  (snapshot.questions || []).forEach((question, index) => {
    lines.push(...questionSummaryLine(question, index));
  });
  return lines.join('\n');
}

export function isActiveStatus(status?: string | null): boolean {
  return status === 'queued' || status === 'running';
}

export function toolRunsForMatrix(checks?: Check[] | null): { keys: string[]; tools: typeof TOOLS } {
  const keys: string[] = [];
  for (const check of checks || []) {
    const key = colKey(check);
    if (!keys.includes(key)) keys.push(key);
  }
  return { keys, tools: TOOLS.filter((tool) => TOOL_KEYS.includes(tool.key)) };
}

/** 快速模式不执行 Themis 测试。报告与检查矩阵共用统计范围。 */
export function checksInMode(mode?: string) {
  return TOOLS.filter((t) => mode !== 'fast' || t.key !== 'themis_test');
}
