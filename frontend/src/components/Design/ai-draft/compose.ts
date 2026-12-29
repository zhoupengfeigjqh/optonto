/** 新建表单的纯计算辅助：限额合并、模型提供方选项、生成模式。 */
import { useMemo } from 'react';
import { DEFAULT_LIMITS, DEFAULT_OPTIONS, OPTION_ITEMS, PROVIDER_LABELS } from './constants';
import type { HealthResponse, HistoryResponse, Limits, ProviderInfo } from './types';

export interface ProviderOption {
  key: string;
  label: string;
  model: string;
  available: boolean;
  detail: string;
}

export const BASE_URI_RE = /^https?:\/\/[^\s<>"'#]+\/?(?:#)?$/;

export function useLimits(history: HistoryResponse | null): Required<Limits> {
  return useMemo(() => {
    const raw = history?.limits || {};
    return {
      max_questions: raw.max_questions ?? DEFAULT_LIMITS.max_questions,
      max_question_chars: raw.max_question_chars ?? DEFAULT_LIMITS.max_question_chars,
      max_aux_chars: raw.max_aux_chars ?? DEFAULT_LIMITS.max_aux_chars,
      max_upload_files: raw.max_upload_files ?? DEFAULT_LIMITS.max_upload_files,
      max_file_bytes: raw.max_file_bytes ?? DEFAULT_LIMITS.max_file_bytes,
      max_total_bytes: raw.max_total_bytes ?? DEFAULT_LIMITS.max_total_bytes,
      aux_prompt_budget_chars: raw.aux_prompt_budget_chars ?? DEFAULT_LIMITS.aux_prompt_budget_chars,
    };
  }, [history]);
}

export function providerOptions(health: HealthResponse | null, history: HistoryResponse | null): ProviderOption[] {
  const info = health?.model || history?.providers;
  if (info?.providers?.length) {
    return info.providers.map(key => {
      const item: ProviderInfo | undefined = info[key as 'online' | 'ollama'];
      return {
        key,
        label: info.labels?.[key] || PROVIDER_LABELS[key] || key,
        model: item?.model || history?.models?.[key] || '',
        available: Boolean(item?.available),
        detail: item?.detail || '',
      };
    });
  }
  return Object.entries(history?.models || {}).map(([key, model]) => ({
    key, label: PROVIDER_LABELS[key] || key, model, available: true, detail: '',
  }));
}

export function initialModeOptions(mode?: string, options?: Record<string, boolean>): Record<string, boolean> {
  const merged = { ...DEFAULT_OPTIONS };
  if (mode !== 'custom' || !options) return merged;
  for (const item of OPTION_ITEMS) {
    if (typeof options[item.key] === 'boolean') merged[item.key] = options[item.key];
  }
  return merged;
}

export function submitOptions(
  mode: string, options: Record<string, boolean>,
): Record<string, boolean> | undefined {
  return mode === 'custom' ? { ...options } : undefined;
}
