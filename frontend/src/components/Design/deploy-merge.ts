/**
 * 部署合并结果的「体检」文案（纯函数，便于单测）。
 *
 * 后端 `/deploy/preview` 返回的 merged.metadata 里有两类信号，此前前端都没有出口：
 * - `merge_skipped`：按名称去重时被丢弃的条目数（同名先到先得）
 * - `validation_issues`：合并结果过跨字段校验时发现的问题
 *
 * 合并不确定性 + 静默丢弃是这条链路最难排查的一类问题，所以文案要明确说出
 * 「丢了什么、丢了多少、为什么」，而不是只给一个笼统的成功提示。
 */
import { KEY_LABELS } from '@/utils/yaml-segments';

export interface MergeSkipped {
  [section: string]: number;
}

export interface ValidationIssue {
  section: string;
  name: string;
  message: string;
}

const labelOf = (section: string) => KEY_LABELS[section] ?? section;

/** 丢弃统计 → 一句中文；无丢弃返回空串（调用方据此决定是否渲染）。 */
export function formatMergeSkipped(skipped?: MergeSkipped | null): string {
  if (!skipped) return '';
  const entries = Object.entries(skipped)
    .filter(([, count]) => typeof count === 'number' && count > 0);
  if (entries.length === 0) return '';
  const total = entries.reduce((sum, [, count]) => sum + count, 0);
  const parts = entries.map(([section, count]) => `${labelOf(section)} ${count}`);
  return `合并时丢弃了 ${total} 个同名条目（${parts.join('、')}）：同名先到先得，后到的被跳过，请检查分片是否重复定义。`;
}

/** 校验问题 → 一句中文；无问题返回空串。最多列出前 3 条，其余折叠为「等 N 处」。 */
export function formatValidationIssues(issues?: ValidationIssue[] | null): string {
  if (!issues || issues.length === 0) return '';
  const shown = issues
    .slice(0, 3)
    .map(i => `${labelOf(i.section)}「${i.name}」${i.message}`)
    .join('；');
  const rest = issues.length > 3 ? `；等 ${issues.length} 处` : '';
  return `合并结果存在 ${issues.length} 处校验问题：${shown}${rest}。`;
}
