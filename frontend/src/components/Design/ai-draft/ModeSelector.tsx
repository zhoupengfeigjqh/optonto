'use client';

/** 生成模式与自定义环节开关（与 ai-draft/contract.py 的 MODES / OPTION_KEYS 同口径）。 */
import { MODE_CHOICES, OPTION_ITEMS } from './constants';

interface ModeSelectorProps {
  mode: string;
  options: Record<string, boolean>;
  disabled: boolean;
  onModeChange: (mode: string) => void;
  onOptionChange: (key: string, value: boolean) => void;
}

export default function ModeSelector({
  mode,
  options,
  disabled,
  onModeChange,
  onOptionChange,
}: ModeSelectorProps) {
  const active = MODE_CHOICES.find((item) => item.key === mode) || MODE_CHOICES[0];
  return (
    <div className="space-y-2">
      <label className="block text-[11.5px] text-text-muted" htmlFor="ai-draft-mode">
        生成模式
      </label>
      <select
        id="ai-draft-mode"
        aria-label="生成模式"
        value={mode}
        disabled={disabled}
        onChange={(event) => onModeChange(event.target.value)}
        className="w-full rounded-md border border-dark-border bg-[#0e1520] px-2.5 py-1.5 text-xs text-text-primary outline-none focus:border-blue-500 disabled:opacity-50"
      >
        {MODE_CHOICES.map((item) => (
          <option key={item.key} value={item.key}>
            {item.label}
          </option>
        ))}
      </select>
      {mode === 'fast' && <p className="text-xs text-text-muted">{active.hint}</p>}
      {mode === 'custom' && (
        <div
          role="group"
          aria-label="自定义执行环节"
          className="space-y-1.5 rounded-md border border-dark-border bg-[#0b1017] p-2.5"
        >
          {OPTION_ITEMS.map((item) => (
            <label key={item.key} className="flex cursor-pointer items-start gap-2 text-[11.5px]">
              <input
                type="checkbox"
                aria-label={item.label}
                className="mt-0.5 accent-blue-500"
                checked={options[item.key] ?? true}
                disabled={disabled}
                onChange={(event) => onOptionChange(item.key, event.target.checked)}
              />
              <span>
                <span className="font-medium text-text-secondary">{item.label}</span>
                <span className="ml-1 text-text-muted">{item.hint}</span>
              </span>
            </label>
          ))}
          {options.tests === false && (
            <p className="text-[11px] text-amber-400" role="status">
              已关闭测试验证。
            </p>
          )}
        </div>
      )}
    </div>
  );
}
