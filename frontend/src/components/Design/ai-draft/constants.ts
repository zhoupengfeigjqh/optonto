/** AI 初稿常量（阶段、工具、业务参考资料分类、限额与文案，与 ai-draft/contract.py 同源同口径）。 */

export type StageKey = 'input' | 'atomize' | 'terms' | 'axioms' | 'tests' | 'generate' | 'validate' | 'package';
export type AuxKey = 'glossary' | 'reference' | 'doc' | 'constraints';
export type Tone = 'green' | 'yellow' | 'red' | 'gray' | 'blue' | 'purple';

export interface StageMeta {
  key: StageKey;
  label: string;
}

export interface ToolMeta {
  key: string;
  label: string;
  sub: string;
}

export interface AuxCategory {
  key: AuxKey;
  label: string;
  field: string;
  formats: string[];
}

export const STAGES: StageMeta[] = [
  { key: 'atomize', label: '问题拆解' },
  { key: 'terms', label: '术语精炼' },
  { key: 'axioms', label: '公理生成' },
  { key: 'tests', label: '测试生成' },
  { key: 'generate', label: '本体生成' },
  { key: 'validate', label: '本体校验' },
  { key: 'package', label: '文件打包' },
];

export const STAGE_LABELS: Record<string, string> = Object.fromEntries(
  [['input', '任务初始化'], ...STAGES.map(item => [item.key, item.label])],
);

export const TERM_SUBCALLS: { key: string; label: string }[] = [
  { key: 'TermExtraction', label: '术语抽取' },
  { key: 'TermIdentification', label: '术语识别' },
  { key: 'TermRefinement', label: '术语精炼' },
];

export const TOOLS: ToolMeta[] = [
  { key: 'syntax_check', label: '语法检查', sub: 'RDF/XML 可解析' },
  { key: 'tbox_guard', label: '本体结构检查', sub: '允许公理 / 零个体 / 图等价' },
  { key: 'cq_coverage', label: '业务问题覆盖', sub: '术语与关系来源' },
  { key: 'oops_scan', label: '建模缺陷检查', sub: '断网容器 29 条白名单' },
  { key: 'hermit_consistency', label: '逻辑一致性检查', sub: '本地 OWLAPI / HermiT' },
  { key: 'themis_test', label: '本体测试', sub: '本地服务端引擎' },
];

export const TOOL_KEYS = TOOLS.map(item => item.key);
export const TOOL_LABELS: Record<string, string> = Object.fromEntries(
  TOOLS.map(item => [item.key, item.label]),
);

export const VALIDATION_ORDER = TOOL_KEYS;

export const AUX_CATEGORIES: AuxCategory[] = [
  { key: 'glossary', label: '术语表', field: 'aux_glossary', formats: ['.csv', '.tsv', '.md', '.txt', '.json'] },
  { key: 'reference', label: '参考本体', field: 'aux_reference', formats: ['.owl', '.rdf', '.ttl', '.xml'] },
  { key: 'doc', label: '领域文档', field: 'aux_doc', formats: ['.md', '.txt', '.csv', '.json'] },
  { key: 'constraints', label: '建模约束', field: 'aux_constraints', formats: ['.yaml', '.yml', '.txt'] },
];

export const AUX_LABELS: Record<string, string> = Object.fromEntries(
  AUX_CATEGORIES.map(item => [item.key, item.label]),
);

export const QUESTION_FORMATS = ['.txt', '.md', '.csv', '.json'];

export const SAMPLE_CQS = [
  'CQ1：一个订单明细包含哪些货品？',
  'CQ2：订单的类型和编号如何表示？',
  'CQ3：一个订单包含哪些订单明细？',
  'CQ4：订单的优先级如何表示？',
  'CQ5：订单明细的交付数量是多少？',
  'CQ6：订单明细的起排日期和截止日期是什么？',
  'CQ7：订单可以产生哪些排产任务？',
  'CQ8：排产任务的状态有哪些？',
  'CQ9：排产结果包含哪些算法参数？',
  'CQ10：哪些订单明细属于同一货品？',
].join('\n');

export const CQ_TEMPLATE = [
  { id: 'CQ1', value: '一个订单明细包含哪些货品？' },
  { id: 'CQ2', value: '订单的编号如何表示？' },
];

export const DEFAULT_LIMITS = {
  max_questions: 100,
  max_question_chars: 1000,
  max_aux_chars: 16000,
  max_upload_files: 8,
  max_file_bytes: 5 * 1024 * 1024,
  max_total_bytes: 40 * 1024 * 1024,
  aux_prompt_budget_chars: 6000,
};

export const MODE_LABELS: Record<string, string> = {
  standard: '标准',
  fast: '快速',
  custom: '自定义',
};

export const PROVIDERS = ['online', 'ollama'];
export const PROVIDER_LABELS: Record<string, string> = {
  online: '在线 API',
  ollama: 'Ollama',
};

export const DEFAULT_MODE = 'standard';

export const DEFAULT_CLARO_LANG = 'zh';
export const CLARO_LANG_CHOICES: { value: string; label: string }[] = [
  { value: 'zh', label: '中文（默认）' },
  { value: 'en', label: 'English' },
];

export interface ModeChoice {
  key: string;
  label: string;
  hint: string;
}

export const MODE_CHOICES: ModeChoice[] = [
  {
    key: 'standard', label: '标准（推荐）',
    hint: '执行全部生成与检查流程',
  },
  {
    key: 'fast', label: '快速',
    hint: '跳过测试生成与测试验证',
  },
  {
    key: 'custom', label: '自定义',
    hint: '选择生成环节',
  },
];

export interface OptionItem {
  key: string;
  label: string;
  hint: string;
}

export const OPTION_ITEMS: OptionItem[] = [
  { key: 'atomic', label: '问题拆解', hint: '将复杂问题拆为简单问题' },
  { key: 'identification', label: '术语识别', hint: '筛选业务术语' },
  { key: 'refinement', label: '术语精炼', hint: '合并同义术语' },
  { key: 'tests', label: '测试生成', hint: '生成并执行验证测试' },
];

export const DEFAULT_OPTIONS: Record<string, boolean> = Object.fromEntries(
  OPTION_ITEMS.map(item => [item.key, true]),
);

export const CHOICE_LABELS: Record<string, Record<string, string>> = {
  cardinality: { optional: '允许暂时没有', required: '每张至少一个', review: '暂不确定' },
  clarification: { confirm: '确认', deny: '否认', uncertain: '暂不确定' },
  restriction: { confirm: '采纳该限制', deny: '不采纳该限制', uncertain: '暂不确定' },
};

export const DELIVERY_META: Record<string, { label: string; tone: Tone }> = {
  needs_clarification: { label: '需要澄清', tone: 'yellow' },
  not_compliant: { label: '未生成合规文件', tone: 'red' },
  pending_review: { label: '待确认', tone: 'yellow' },
  partial_checks: { label: '部分检查未执行', tone: 'yellow' },
  passed_auto: { label: '自动检查已通过', tone: 'green' },
};

/** 草稿名长度上限（与 core-backend/services/draft_store.py DRAFT_NAME_MAX 同源） */
export const DRAFT_NAME_MAX = 60;

export const QUESTION_AXES: { key: string; label: string; off: string }[] = [
  { key: 'extracted', label: '已提取', off: '未提取' },
  { key: 'pending_confirmation', label: '待确认', off: '无待确认' },
  { key: 'confirmed', label: '已确认', off: '未确认' },
  { key: 'written', label: '已写入', off: '未写入' },
  { key: 'verified', label: '已验证', off: '未验证' },
];

/** 事后修改（人工排除）原因与限额（与 ai-draft/contract.py 同源同值）。 */
export type ExclusionReason = 'business_changed' | 'wrong_source' | 'modeling_error' | 'other';

export const EXCLUSION_REASONS: { key: ExclusionReason; label: string }[] = [
  { key: 'business_changed', label: '业务已变更' },
  { key: 'wrong_source', label: '依据有误' },
  { key: 'modeling_error', label: '建模错误' },
  { key: 'other', label: '其他' },
];
export const EXCLUSION_REASON_LABELS: Record<string, string> = Object.fromEntries(
  EXCLUSION_REASONS.map((item) => [item.key, item.label]),
);
export const MAX_EXCLUSIONS = 20;
export const MAX_EXCLUSION_NOTE = 500;
export const LOCKED_ORIGINS = ['user_question', 'user_confirmed'];
export const LOCKED_WARNING = '该约束来自用户确认/原文强制要求，排除后新稿不再写入';
