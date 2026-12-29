'use client';

/** AI 初稿展示用轻量原子组件（与 ai-draft-demo.html 的视觉语言一致的深色样式）。 */
import type { ButtonHTMLAttributes, ReactNode } from 'react';
import type { Tone } from './constants';

const TONE_TAG: Record<Tone, string> = {
  blue: 'border-blue-500/40 bg-blue-500/10 text-blue-400',
  green: 'border-emerald-500/40 bg-emerald-500/10 text-emerald-400',
  yellow: 'border-amber-500/40 bg-amber-500/10 text-amber-400',
  red: 'border-red-500/40 bg-red-500/10 text-red-400',
  purple: 'border-violet-500/40 bg-violet-500/10 text-violet-400',
  gray: 'border-dark-border bg-slate-500/10 text-slate-400',
};

export function ToneTag({
  tone = 'gray', big = false, children,
}: { tone?: Tone; big?: boolean; children: ReactNode }) {
  return (
    <span
      className={`inline-flex items-center whitespace-nowrap rounded border leading-tight ${big ? 'px-2 py-0.5 text-xs' : 'px-1.5 py-0.5 text-[11px]'} ${TONE_TAG[tone] || TONE_TAG.gray}`}
    >
      {children}
    </span>
  );
}

const TONE_ALERT: Record<Tone, string> = {
  blue: 'border-blue-500/40 bg-blue-500/10 text-blue-100',
  green: 'border-emerald-500/40 bg-emerald-500/10 text-emerald-100',
  yellow: 'border-amber-500/40 bg-amber-500/10 text-amber-100',
  red: 'border-red-500/40 bg-red-500/10 text-red-100',
  purple: 'border-violet-500/40 bg-violet-500/10 text-violet-100',
  gray: 'border-dark-border bg-slate-500/10 text-slate-300',
};

export function AlertBox({
  tone = 'gray', icon, title, children, actions,
}: {
  tone?: Tone;
  icon?: ReactNode;
  title?: ReactNode;
  children?: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <div
      role={tone === 'red' ? 'alert' : undefined}
      className={`mb-3.5 flex items-start gap-2.5 rounded-lg border px-3 py-2.5 text-xs leading-relaxed ${TONE_ALERT[tone] || TONE_ALERT.gray}`}
    >
      {icon != null && <span className="shrink-0 text-[13px] leading-5" aria-hidden="true">{icon}</span>}
      <div className="min-w-0 flex-1">
        {title != null && <b className="font-semibold">{title}</b>}
        {title != null && children != null ? ' ' : null}
        {children}
      </div>
      {actions != null && <div className="flex shrink-0 items-center gap-2">{actions}</div>}
    </div>
  );
}

export function PanelCard({
  title, sub, right, children, className = '',
}: {
  title?: ReactNode;
  sub?: ReactNode;
  right?: ReactNode;
  children?: ReactNode;
  className?: string;
}) {
  return (
    <section className={`mb-3.5 rounded-xl border border-dark-border bg-dark-card p-4 ${className}`}>
      {(title != null || right != null) && (
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-baseline gap-2">
            {title != null && <h3 className="text-[13.5px] font-semibold text-text-primary">{title}</h3>}
            {sub != null && <span className="text-[11.5px] text-text-muted">{sub}</span>}
          </div>
          {right}
        </div>
      )}
      {children}
    </section>
  );
}

const VARIANT: Record<string, string> = {
  primary: 'border-blue-500 bg-blue-500 font-semibold text-[#04101f] hover:bg-blue-400',
  default: 'border-dark-border bg-[#16202e] text-text-primary hover:border-slate-500 hover:bg-[#1b2738]',
  danger: 'border-red-500/40 bg-red-500/10 text-red-400 hover:bg-red-500/20',
  ghost: 'border-dark-border bg-transparent text-text-primary hover:bg-[#16202e]',
  link: 'border-transparent bg-transparent px-0 text-blue-400 hover:underline',
};

const SIZE: Record<string, string> = {
  sm: 'rounded-md px-2.5 py-1 text-[11.5px]',
  md: 'rounded-md px-3 py-1.5 text-xs',
  lg: 'rounded-md px-5 py-2.5 text-[13.5px]',
};

export interface BtnProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: 'primary' | 'default' | 'danger' | 'ghost' | 'link';
  size?: 'sm' | 'md' | 'lg';
}

export function Btn({ variant = 'default', size = 'md', className = '', type = 'button', ...rest }: BtnProps) {
  return (
    <button
      type={type}
      className={`inline-flex items-center justify-center gap-1.5 whitespace-nowrap border transition-colors disabled:cursor-not-allowed disabled:opacity-40 ${VARIANT[variant] || VARIANT.default} ${SIZE[size] || SIZE.md} ${className}`}
      {...rest}
    />
  );
}

export function SpinDot() {
  return <span className="inline-block h-3 w-3 animate-spin rounded-full border-2 border-blue-500/30 border-t-blue-400" aria-hidden="true" />;
}
