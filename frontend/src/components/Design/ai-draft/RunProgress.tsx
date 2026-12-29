'use client';

/** 运行过程区：七阶段步骤条（含详情与 terms 子调用）、实时事件流、六项检查结果与检查详情弹窗。 */
import { useEffect, useRef, useState } from 'react';
import { Modal } from 'antd';
import { STAGE_LABELS, STAGES, TERM_SUBCALLS, TOOLS, type Tone } from './constants';
import {
  checksInMode,
  checkGlyph,
  checkKindLabel,
  colKey,
  colLabel,
  durShort,
  eventMeta,
  eventSeverity,
  fmtClock,
  fmtDur,
  latestChecks,
  stageLabel,
  stageStateLabel,
  toolLabel,
  toolRunsForMatrix,
} from './format';
import { Btn, PanelCard, SpinDot, ToneTag } from './ui';
import type { Check, RunEvent, Stage, TermCall } from './types';

export type SseState = 'idle' | 'connecting' | 'open' | 'error';

function normalizeStages(stages?: Stage[]): Stage[] {
  return STAGES.map(
    (meta) =>
      stages?.find((item) => item.key === meta.key) || {
        key: meta.key,
        status: 'wait',
        duration_ms: null,
        detail: '',
      },
  );
}

const STATE_TONE: Record<string, Tone> = {
  finish: 'green',
  process: 'blue',
  error: 'red',
  skip: 'gray',
  wait: 'gray',
};

function StepIcon({ status, index }: { status: Stage['status']; index: number }) {
  if (status === 'finish') return <>✓</>;
  if (status === 'error') return <>✕</>;
  if (status === 'skip') return <>–</>;
  if (status === 'process') return <SpinDot />;
  return <>{index}</>;
}

function stepDuration(stage: Stage): string {
  if (stage.status === 'process') return '进行中';
  if (stage.duration_ms != null) return durShort(stage.duration_ms);
  if (stage.status === 'skip') return stage.detail === '已取消' ? '已取消' : '跳过';
  if (stage.status === 'error') return '失败';
  return '';
}

function Stepper({
  stages,
  selected,
  onSelect,
}: {
  stages: Stage[];
  selected: string | null;
  onSelect: (key: string | null) => void;
}) {
  return (
    <ol className="flex overflow-x-auto pb-1 md:flex-col md:gap-1" aria-label="七阶段进度">
      {stages.map((stage, index) => {
        const meta = STAGES.find((item) => item.key === stage.key);
        const label = meta?.label || STAGE_LABELS[stage.key] || stage.key;
        const duration = stepDuration(stage);
        const circle =
          {
            finish: 'border-emerald-500/40 bg-emerald-500/10 text-emerald-400',
            process: 'border-blue-500 bg-blue-500/10 text-blue-400 ring-4 ring-blue-500/10',
            error: 'border-red-500/40 bg-red-500/10 text-red-400',
            skip: 'border-dashed border-dark-border bg-[#0e1520] text-text-muted opacity-60',
            wait: 'border-dark-border bg-[#0e1520] text-text-muted',
          }[stage.status] || 'border-dark-border bg-[#0e1520] text-text-muted';
        const isSelected = selected === stage.key;
        return (
          <li key={stage.key} className="relative min-w-[135px] md:w-full">
            <button
              type="button"
              aria-pressed={isSelected}
              aria-label={`${label}：${stageStateLabel(stage.status)}${duration ? ` ${duration}` : ''}`}
              title={stage.detail || label}
              onClick={() => onSelect(isSelected ? null : stage.key)}
              className="relative z-[1] flex w-full items-center gap-1.5 rounded-lg px-1 py-0.5 hover:bg-white/[0.02]"
            >
              <span
                className={`grid h-7 w-7 place-items-center rounded-full border-[1.5px] text-xs font-bold ${circle} ${isSelected ? 'outline outline-2 outline-offset-2 outline-blue-400' : ''}`}
              >
                <StepIcon status={stage.status} index={index + 1} />
              </span>
              <span
                className={`text-center text-[11.5px] leading-tight ${stage.status === 'process' ? 'font-semibold text-text-primary' : stage.status === 'error' ? 'text-red-400' : stage.status === 'finish' ? 'text-text-secondary' : 'text-text-muted'}`}
              >
                {label}
              </span>
              <span className="min-h-[15px] text-[10.5px] tabular-nums text-text-muted">{duration}</span>
            </button>
          </li>
        );
      })}
    </ol>
  );
}

function TermCallList({ calls }: { calls: TermCall[] }) {
  return (
    <ul className="mt-2 space-y-1.5">
      {TERM_SUBCALLS.map((meta) => {
        const call = calls.find((item) => item.key === meta.key) || {
          key: meta.key,
          label: meta.label,
          status: 'wait' as const,
        };
        return (
          <li
            key={meta.key}
            className="flex flex-wrap items-center gap-2 rounded-md border border-dark-border bg-[#0b1017] px-2.5 py-1.5"
          >
            <span className="text-xs font-medium text-text-primary">{call.label || meta.label}</span>
            <span className="font-mono text-[10.5px] text-text-muted">{meta.key}</span>
            <ToneTag tone={STATE_TONE[call.status] || 'gray'}>{stageStateLabel(call.status)}</ToneTag>
            <span className="text-[11px] text-text-muted">
              {call.duration_ms != null ? fmtDur(call.duration_ms) : ''}
            </span>
            {call.reused_from && <span className="text-[11px] text-amber-300">复用：{call.reused_from}</span>}
            {call.detail && <span className="w-full text-[11.5px] text-text-secondary">{call.detail}</span>}
          </li>
        );
      })}
    </ul>
  );
}

function StageDetail({
  stage,
  termCalls,
  onClose,
}: {
  stage: Stage;
  termCalls: TermCall[];
  onClose: () => void;
}) {
  const meta = STAGES.find((item) => item.key === stage.key);
  return (
    <div className="mb-4 rounded-lg border border-dark-border bg-[#0e1520] p-3 text-xs">
      <div className="mb-2 flex flex-wrap items-center gap-2">
        <b className="text-text-primary">{meta?.label || STAGE_LABELS[stage.key] || stage.key}</b>
        <ToneTag tone={STATE_TONE[stage.status] || 'gray'}>{stageStateLabel(stage.status)}</ToneTag>
        <span className="text-[11.5px] text-text-muted">耗时：{fmtDur(stage.duration_ms) || '—'}</span>
        <Btn variant="link" size="sm" className="ml-auto" onClick={onClose}>
          收起详情
        </Btn>
      </div>
      <dl className="grid gap-x-4 gap-y-1 text-[11.5px] sm:grid-cols-2">
        <div>
          <dt className="inline text-text-muted">开始：</dt>
          <dd className="inline text-text-secondary">{fmtClock(stage.started_at) || '—'}</dd>
        </div>
        <div>
          <dt className="inline text-text-muted">结束：</dt>
          <dd className="inline text-text-secondary">{fmtClock(stage.finished_at) || '—'}</dd>
        </div>
        {!!stage.retries && (
          <div>
            <dt className="inline text-text-muted">重试次数：</dt>
            <dd className="inline text-text-secondary">{stage.retries ?? 0}</dd>
          </div>
        )}
        {stage.reused_from && (
          <div>
            <dt className="inline text-text-muted">复用来源：</dt>
            <dd className="inline text-text-secondary">
              {stage.reused_from ? `${stage.reused_from}（复用已完成阶段产物，未重新执行）` : '无'}
            </dd>
          </div>
        )}
        {stage.detail && (
          <div className="sm:col-span-2">
            <dt className="inline text-text-muted">详情：</dt>
            <dd className="inline whitespace-pre-wrap break-words text-text-secondary">
              {stage.detail || '—'}
            </dd>
          </div>
        )}
        {stage.outputs?.length ? (
          <div className="sm:col-span-2">
            <dt className="inline text-text-muted">输出引用：</dt>
            <dd className="inline font-mono text-[11px] text-text-secondary">{stage.outputs.join('、')}</dd>
          </div>
        ) : null}
        {stage.warnings?.length ? (
          <div className="sm:col-span-2">
            <dt className="inline text-amber-300">告警：</dt>
            <dd className="inline text-amber-200">{stage.warnings.join('；')}</dd>
          </div>
        ) : null}
      </dl>
      {stage.key === 'terms' && (
        <div className="mt-2">
          <TermCallList calls={termCalls} />
        </div>
      )}
    </div>
  );
}

const SSE_TEXT: Partial<Record<SseState, string>> = {
  connecting: '正在连接…',
  error: '实时日志中断，正在重连',
};

function EventsPanel({
  events,
  stageFilter,
  sseState,
  onClearFilter,
}: {
  events: RunEvent[];
  stageFilter: string | null;
  sseState: SseState;
  onClearFilter: () => void;
}) {
  const [expanded, setExpanded] = useState<Record<number, boolean>>({});
  const [level, setLevel] = useState('');
  const log = useRef<HTMLDivElement>(null);
  const follow = useRef(true);
  useEffect(() => {
    follow.current = true;
  }, [level, stageFilter]);
  useEffect(() => {
    if (log.current && follow.current) log.current.scrollTop = log.current.scrollHeight;
  }, [events, stageFilter, level]);
  const list = events.filter(
    (e) => (!stageFilter || e.stage === stageFilter) && (!level || eventSeverity(e.status) === level),
  );
  const toggle = (seq: number) => setExpanded((prev) => ({ ...prev, [seq]: !prev[seq] }));
  return (
    <div>
      <div className="mb-2 flex flex-wrap items-center gap-2 text-[11px] text-text-muted">
        <select
          aria-label="日志级别"
          className="rounded bg-dark-card p-1 text-text-primary"
          value={level}
          onChange={(e) => setLevel(e.target.value)}
        >
          <option value="">全部事件</option>
          <option value="warn">告警</option>
          <option value="fail">错误</option>
        </select>
        <button
          className="text-blue-400"
          onClick={() => {
            const a = document.createElement('a');
            a.href = URL.createObjectURL(
              new Blob([JSON.stringify(events, null, 2)], { type: 'application/json' }),
            );
            a.download = 'events.json';
            a.click();
            setTimeout(() => URL.revokeObjectURL(a.href), 1000);
          }}
        >
          下载已加载日志
        </button>
        <span>{list.length} 条 </span>
        {SSE_TEXT[sseState] && <span className="ml-auto">{SSE_TEXT[sseState]}</span>}
      </div>
      {stageFilter && (
        <div className="mb-2 flex items-center gap-2 rounded-md border border-blue-500/40 bg-blue-500/10 px-2.5 py-1 text-[11.5px] text-blue-100">
          <span>
            仅显示阶段：<b>{stageLabel(stageFilter)}</b>
          </span>
          <Btn variant="link" size="sm" onClick={onClearFilter}>
            显示全部 ×
          </Btn>
        </div>
      )}
      {!list.length ? (
        <div className="px-2.5 py-6 text-center text-xs text-text-muted">
          {stageFilter ? '该阶段暂无事件' : '暂无事件'}
        </div>
      ) : (
        <div
          ref={log}
          onScroll={(e) => {
            const el = e.currentTarget;
            follow.current = el.scrollTop + el.clientHeight >= el.scrollHeight - 16;
          }}
          className="max-h-[420px] space-y-0 overflow-y-auto pr-1"
          role="region"
          aria-label="实时事件流"
        >
          {list.map((event) => {
            const [label, tone] = eventMeta(event.type);
            const sev = eventSeverity(event.status);
            const hasDetail = Boolean(event.detail);
            const open = Boolean(expanded[event.seq]);
            const msgColor =
              sev === 'fail'
                ? 'text-red-200'
                : sev === 'warn'
                  ? 'text-amber-200'
                  : sev === 'ok'
                    ? 'text-emerald-200'
                    : 'text-text-primary';
            return (
              <div
                key={event.seq}
                className="border-b border-dark-border/60 px-1 py-1.5 text-xs last:border-b-0"
              >
                <div className="flex items-start gap-2">
                  <span className="w-14 shrink-0 pt-0.5 font-mono text-[10.5px] text-text-muted">
                    {fmtClock(event.ts)}
                  </span>
                  <span className="shrink-0">
                    <ToneTag tone={tone}>{label}</ToneTag>
                  </span>
                  <div className="min-w-0 flex-1">
                    <div className={`break-words leading-relaxed ${msgColor}`}>
                      <span className="mr-1.5 font-semibold text-text-secondary">{event.actor}</span>
                      {event.message}
                    </div>
                    {hasDetail && open && (
                      <pre className="mt-1.5 whitespace-pre-wrap break-words rounded-md border border-dark-border bg-[#0e1520] px-2.5 py-1.5 font-mono text-[11px] leading-relaxed text-text-secondary">
                        {event.detail}
                      </pre>
                    )}
                  </div>
                  {hasDetail && (
                    <button
                      type="button"
                      aria-expanded={open}
                      aria-label={`${open ? '收起' : '展开'}事件详情：${event.message || ''}`}
                      onClick={() => toggle(event.seq)}
                      className="shrink-0 px-1 pt-0.5 text-[10px] text-text-muted hover:text-text-primary"
                    >
                      {open ? '▾' : '▸'}
                    </button>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

function CheckDetailModal({
  detail,
  onClose,
}: {
  detail: { check: Check; col: string } | null;
  onClose: () => void;
}) {
  const check = detail?.check;
  const findings = check?.data?.findings || [];
  return (
    <Modal
      open={Boolean(check)}
      onCancel={onClose}
      footer={null}
      width={680}
      title={
        check
          ? `${toolLabel(check.tool)} · ${colLabel(detail?.col || '')} · ${checkGlyph(check.kind)} ${checkKindLabel(check.kind)}`
          : ''
      }
    >
      {check && (
        <div className="space-y-2 text-xs text-text-secondary">
          <div className="text-text-primary">{check.summary || '（无摘要）'}</div>
          <div className="text-[11px] text-text-muted">
            工具：<code>{check.tool}</code> · 阶段：
            {check.phase === 'verify' ? 'Verify 复检' : check.phase === 'final' ? '发布前复检' : '校验闭环'} ·
            第 {check.round} 轮 · 尝试 {check.attempt}
            {check.code ? ` · 原因码：${check.code}` : ''}
            {check.duration_ms != null ? ` · 耗时：${fmtDur(check.duration_ms)}` : ''}
          </div>
          <pre className="max-h-72 overflow-auto whitespace-pre-wrap break-words rounded-md border border-dark-border bg-[#0e1520] p-2.5 font-mono text-[11px] leading-relaxed text-text-secondary">
            {check.detail || '（无详细报告）'}
          </pre>
          {findings.length > 0 && (
            <div>
              <p className="mb-1 font-semibold text-text-primary">发现项</p>
              <ul className="ml-4 list-disc space-y-0.5">
                {findings.map((item, index) => (
                  <li key={index}>
                    P{item.rule ?? '?'} [{item.importance || '—'}] {item.title || ''}
                    {item.resources?.length ? `：${item.resources.join('、')}` : ''}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
    </Modal>
  );
}

function Matrix({
  checks,
  onOpen,
}: {
  checks: Check[];
  onOpen: (detail: { check: Check; col: string }) => void;
}) {
  const { keys } = toolRunsForMatrix(checks);
  if (!checks.length) {
    return <div className="px-2.5 py-6 text-center text-xs text-text-muted">暂无检查记录</div>;
  }
  return (
    <div>
      <div className="overflow-x-auto">
        <table className="w-full border-separate border-spacing-0 text-xs">
          <thead>
            <tr>
              <th className="border-b border-dark-border px-2 py-1.5 text-left text-[11px] font-medium text-text-muted">
                工具
              </th>
              {keys.map((key) => (
                <th
                  key={key}
                  title={colLabel(key)}
                  className="whitespace-nowrap border-b border-dark-border px-2 py-1.5 text-center text-[11px] font-medium text-text-muted"
                >
                  {colLabel(key)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {TOOLS.map((tool) => (
              <tr key={tool.key}>
                <td className="border-b border-dark-border px-2 py-1.5">
                  <span title={tool.sub} className="block text-xs font-medium text-text-primary">
                    {tool.label}
                  </span>
                </td>
                {keys.map((key) => {
                  const matches = checks.filter((item) => item.tool === tool.key && colKey(item) === key);
                  const check = matches[matches.length - 1];
                  if (!check) {
                    return (
                      <td key={key} className="border-b border-dark-border px-2 py-1.5 text-center">
                        <span className="text-text-muted opacity-40">·</span>
                      </td>
                    );
                  }
                  const cellTone =
                    {
                      pass: 'border-emerald-500/40 bg-emerald-500/10 text-emerald-400 hover:bg-emerald-500/20',
                      fail: 'border-red-500/40 bg-red-500/10 text-red-400 hover:bg-red-500/20',
                      error: 'border-slate-500/40 bg-slate-500/10 text-slate-300 hover:bg-slate-500/20',
                      skipped: 'border-dark-border bg-transparent text-text-muted hover:bg-white/5',
                    }[check.kind] || 'border-dark-border text-text-muted';
                  return (
                    <td key={key} className="border-b border-dark-border px-2 py-1.5 text-center">
                      <button
                        type="button"
                        onClick={() => onOpen({ check, col: key })}
                        aria-label={`${tool.label} ${colLabel(key)} ${checkKindLabel(check.kind)}：${check.summary || check.code || ''}`}
                        title={check.summary || checkKindLabel(check.kind)}
                        className={`inline-grid h-[26px] w-[26px] place-items-center rounded-md border text-xs font-bold leading-none ${cellTone}`}
                      >
                        {checkGlyph(check.kind)}
                      </button>
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="mt-2.5 flex flex-wrap gap-3 text-[11px] text-text-muted">
        <span>
          <ToneTag tone="green">✓</ToneTag> 通过
        </span>
        <span>
          <ToneTag tone="red">✕</ToneTag> 未通过
        </span>
        <span>
          <ToneTag tone="gray">⊘</ToneTag> 工具异常或不可用
        </span>
        <span>
          <ToneTag tone="gray">—</ToneTag> 跳过
        </span>
        <span>
          <span className="opacity-50">·</span> 无记录
        </span>
      </div>
    </div>
  );
}

export interface RunProgressProps {
  page?: string;
  stages?: Stage[];
  termCalls?: TermCall[];
  checks?: Check[];
  events: RunEvent[];
  mode?: string;
  active: boolean;
  selectedStage: string | null;
  onSelectStage: (key: string | null) => void;
  sseState: SseState;
}

export default function RunProgress({
  page,
  stages,
  termCalls,
  checks = [],
  events,
  mode,
  active,
  selectedStage,
  onSelectStage,
  sseState,
}: RunProgressProps) {
  const [checkDetail, setCheckDetail] = useState<{ check: Check; col: string } | null>(null);
  const normalizedStages = normalizeStages(stages);
  const selected = selectedStage ? normalizedStages.find((stage) => stage.key === selectedStage) : null;
  const latest = latestChecks(checks);
  const considered = checksInMode(mode);
  const passedNow = considered.filter((tool) => latest[tool.key]?.kind === 'pass').length;
  const matrixSub = checks.length
    ? `${passedNow}/${considered.length} 通过`
    : active
      ? '尚未开始校验'
      : '未执行校验';
  return (
    <div>
      {page !== 'quality' && (
        <div className="grid gap-4 md:grid-cols-[190px_minmax(0,1fr)]">
          <Stepper stages={normalizedStages} selected={selectedStage} onSelect={onSelectStage} />
          <div className="min-w-0">
            {selected && (
              <StageDetail stage={selected} termCalls={termCalls || []} onClose={() => onSelectStage(null)} />
            )}
            <details
              key={selectedStage ?? 'all'}
              open={!!selectedStage || !page}
              className="rounded-lg border border-dark-border p-3"
            >
              <summary className="cursor-pointer text-sm text-text-secondary">生成日志</summary>
              <EventsPanel
                events={events}
                stageFilter={selectedStage}
                sseState={sseState}
                onClearFilter={() => onSelectStage(null)}
              />
            </details>
          </div>
        </div>
      )}
      {page !== 'process' && (
        <PanelCard title="检查结果" sub={matrixSub} className="mb-0">
          <Matrix checks={checks} onOpen={setCheckDetail} />
        </PanelCard>
      )}
      <CheckDetailModal detail={checkDetail} onClose={() => setCheckDetail(null)} />
    </div>
  );
}
