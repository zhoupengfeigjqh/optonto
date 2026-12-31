/** AI 初稿前后端契约类型（与 core-backend/services/ai_draft_views.py 及引擎快照字段一一对应）。 */

export type TaskStatus = 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled';
export type DeliveryStatus =
  | 'needs_clarification'
  | 'not_compliant'
  | 'pending_review'
  | 'partial_checks'
  | 'passed_auto';
export type StageState = 'wait' | 'process' | 'finish' | 'skip' | 'error';
export type CheckKind = 'pass' | 'fail' | 'error' | 'skipped';
export type CheckPhase = 'loop' | 'verify' | 'final';

export interface TermRef {
  local_name: string;
  label: string;
  aliases?: string[];
  sources?: string[];
}

export interface PropertyRef {
  local_name: string;
  label: string;
  aliases?: string[];
  domain?: string | null;
  range?: string | null;
}

export interface QuestionTerms {
  classes?: TermRef[];
  object_properties?: PropertyRef[];
  data_properties?: PropertyRef[];
}

export interface Atom {
  id: string;
  text: string;
  claRO?: string;
  claRO_lang?: string;
  claRO_text?: string;
  claRO_reason?: string;
  question_type?: string;
}

export interface RuleProposal {
  kind?: string;
  subject?: string;
  subject_label?: string;
  predicate?: string;
  predicate_label?: string;
  object?: string;
  object_label?: string;
  property_kind?: string;
  operator?: string;
  value?: number | null;
}

export interface Rule {
  priority?: 'required'|'recommended'|'optional';
  answer_type?: 'upper'|'minimum'|'relation'|'restriction'|'semantic'|'open';
  target?:RuleProposal;
  related_ids?:string[];
  binding_error?:string;
  rule_id: string;
  kind: string;
  question_id: string;
  question_fingerprint?: string;
  question_text?: string;
  question?: string;
  choices?: string[];
  status?: 'pending' | 'decided' | string;
  decision?: string | null;
  default?: string | null;
  supplement?: string | null;
  subject_label?: string;
  predicate?: string;
  predicate_label?: string;
  object_label?: string;
  proposal?: RuleProposal | null;
  sources?: string[];
  rationale?: string;
  choice_labels?: Record<string, string>;
}

export interface AxiomWritten {
  axiom_id?: string;
  kind?: string;
  text: string;
  cardinality?: string;
  origin?: string;
  origin_label?: string;
  rationale?: string;
}

export interface Coverage {
  state?: string;
  atoms?: unknown[];
  terms_checked?: string[];
  missing_terms?: unknown[];
  missing_relations?: unknown[];
  summary?: string;
}

export interface TestResult {
  test_id?: string;
  expression?: string;
  verdict?: string | null;
  outcome?: string;
  reason?: string;
  executed?: boolean;
}

export interface EffectiveTests {
  count?: number;
  passed?: number;
  failed?: number;
  state?: string;
  summary?: string;
  tests?: TestResult[];
}

export interface QuestionStatuses {
  extracted?: boolean;
  pending_confirmation?: boolean;
  confirmed?: boolean;
  written?: boolean;
  verified?: boolean;
}

export interface ConflictCandidate {
  signature: string;
  axiom_id?: string | null;
  kind?: string;
  text?: string;
  sources?: string[];
  locked?: boolean;
  origin?: string;
  source_run_id?: string | null;
}

export interface ConflictGroup {
  group_id?: string;
  axioms?: ConflictCandidate[];
}

export interface Conflict {
  code?: string;
  complete?: boolean;
  detail?: string;
  candidates?: ConflictCandidate[];
  groups?: ConflictGroup[];
}

export interface Exclusion {
  signature: string;
  axiom_id?: string | null;
  kind?: string;
  text?: string;
  sources?: string[];
  locked?: boolean;
  origin?: string;
  reason?: string;
  note?: string;
  source_run_id?: string | null;
  applied?: boolean;
}

export interface Revision {
  kind?: string;
  source_run_id?: string;
}

export interface Action {
  action_id?: string;
  kind: string;
  title?: string;
  detail?: string;
  rule_id?: string;
  signatures?: string[];
  question_ids?: string[];
}

export interface Question {
  id: string;
  original_id?: string;
  line?: number;
  text: string;
  fingerprint?: string;
  atoms?: Atom[];
  terms?: QuestionTerms;
  rules?: Rule[];
  pending_items?: string[];
  decision_text?: string;
  axioms_written?: AxiomWritten[];
  exclusions?: Exclusion[];
  coverage?: Coverage;
  effective_tests?: EffectiveTests;
  statuses?: QuestionStatuses;
  verification_scope?: string;
}

export interface Stage {
  key: string;
  status: StageState;
  started_at?: string | null;
  finished_at?: string | null;
  duration_ms?: number | null;
  detail?: string;
  warnings?: string[];
  retries?: number;
  reused_from?: string | null;
  outputs?: string[];
}

export interface TermCall {
  key: string;
  label: string;
  status: StageState;
  duration_ms?: number | null;
  detail?: string;
  reused_from?: string | null;
}

export interface Stats {
  cq_count?: number;
  atomic_cq_count?: number;
  class_count?: number;
  object_property_count?: number;
  datatype_property_count?: number;
  axiom_count?: number;
  test_count?: number;
  checks_passed?: number;
  checks_total?: number;
  llm_calls?: number;
  elapsed_ms?: number;
  corrections?: number;
}

export interface CheckFinding {
  rule?: number;
  importance?: string;
  title?: string;
  resources?: string[];
}

export interface Check {
  tool: string;
  kind: CheckKind;
  code?: string;
  summary?: string;
  detail?: string;
  data?: { findings?: CheckFinding[] } | null;
  round: number;
  phase: CheckPhase;
  attempt: number;
  started_at?: string;
  duration_ms?: number;
}

export interface Artifact {
  name: string;
  size?: number;
  kind?: string;
  deliverable?: boolean;
  available?: boolean;
}

export interface ArtifactFile {
  name: string;
  size?: number;
  kind?: string;
  url: string;
  downloadable?: boolean;
}

export interface ArtifactStatus {
  allowed?: string[];
  present?: string[];
  files?: ArtifactFile[];
}

export interface RunError {
  code?: string;
  message?: string;
  details?: { cq_id?: string; question?: string; atoms?: { id?: string; text?: string }[]; suggestion?: string }[];
}

export interface Snapshot {
  input_summary?: EditableInput;
  preview?: import('./model').GraphModel & {objectCount:number;dataCount:number};
  preview_error?: string;
  mandatory_tools?: string[];
  run_id: string;
  ontology_id?: string;
  legacy?: boolean;
  status: TaskStatus;
  stage?: string | null;
  created_at?: string;
  timestamp?: number;
  started_at?: string | null;
  finished_at?: string | null;
  updated_at?: string;
  topic?: string;
  name?: string;
  display_name?: string;
  provider?: string;
  model?: string;
  mode?: string;
  claro_lang?: string;
  options?: Record<string, boolean>;
  base_uri?: string;
  parent_run_id?: string | null;
  rerun_of?: string | null;
  input_fingerprint?: string;
  warnings?: string[];
  stages?: Stage[];
  term_calls?: TermCall[];
  stats?: Stats;
  checks?: Check[];
  questions?: Question[];
  artifacts?: Artifact[];
  delivery_status?: DeliveryStatus | null;
  flags?: string[];
  conclusion?: string;
  downloadable?: boolean;
  error?: RunError | null;
  inflight?: Record<string, unknown> | null;
  last_event_id?: number;
  summary?: string;
  queue_position?: number | null;
  artifact_status?: ArtifactStatus;
  cancel_requested?: boolean;
  legacy_report?: Record<string, string>;
  changes?: unknown[];
  conflict?: Conflict | null;
  exclusions?: Exclusion[];
  actions?: Action[];
  revision?: Revision | null;
}

export interface HistoryEntry {
  run_id: string;
  topic?: string;
  name?: string;
  display_name?: string;
  provider?: string;
  model?: string;
  mode?: string;
  status: TaskStatus;
  delivery_status?: DeliveryStatus | null;
  conclusion?: string;
  created_at?: string;
  timestamp?: number;
  updated_at?: string;
  finished_at?: string | null;
  question_count?: number;
  parent_run_id?: string | null;
  rerun_of?: string | null;
  legacy?: boolean;
  queue_position?: number | null;
  delivery_label?: string | null;
}

export interface ProviderInfo {
  available: boolean;
  model: string;
  detail: string;
}

export interface ProvidersInfo {
  online: ProviderInfo;
  ollama: ProviderInfo;
  providers: string[];
  labels: Record<string, string>;
}

export interface Limits {
  max_questions?: number;
  max_question_chars?: number;
  max_aux_chars?: number;
  max_upload_files?: number;
  max_file_bytes?: number;
  max_total_bytes?: number;
  aux_prompt_budget_chars?: number;
}

export interface HistoryResponse {
  runs: HistoryEntry[];
  models: Record<string, string>;
  providers?: ProvidersInfo;
  queue?: Record<string, unknown>;
  default_base_uri?: string;
  modes?: { key: string; label: string }[];
  limits?: Limits;
}

export interface HealthTool {
  key: string;
  label: string;
  sub?: string;
  available: boolean;
  detail?: string;
}

export interface QueueInfo {
  ready?: boolean;
  max_active?: number;
  queued?: number;
  running?: number;
  pending_run_ids?: string[];
  current_run_id?: string | null;
}

export interface HealthResponse {
  ready: boolean;
  engine: { configured: boolean; ok: boolean; detail: string };
  model: ProvidersInfo;
  tools: HealthTool[];
  queue?: QueueInfo;
  offline_note?: string;
}

export interface PrecheckQuestion {
  id: string;
  original_id?: string;
  line?: number;
  text: string;
  fingerprint?: string;
}

export interface AuxInfo {
  label?: string;
  chars?: number;
  original_chars?: number;
  truncated?: boolean;
  files?: string[];
}

export interface PrecheckResponse {
  input_id?: string;
  expires_in?: number;
  questions: PrecheckQuestion[];
  warnings: string[];
  aux: Record<string, AuxInfo>;
  base_uri?: string;
  input_fingerprint: string;
  sendable?: {
    questions?: PrecheckQuestion[];
    aux?: Record<string, AuxInfo>;
    aux_preview?: string;
    aux_prompt_budget_chars?: number;
    note?: string;
  };
  limits?: Limits;
}

export interface Decision {
  rule_id: string;
  question_id: string;
  question_fingerprint: string;
  choice: string;
  supplement?: string;
}

export interface EditableInput {
  run_id: string;
  parent_run_id?: string | null;
  questions: PrecheckQuestion[];
  warnings?: string[];
  rules?: Rule[];
  attachments?: { category?: string; filename?: string; size?: number; reusable?: boolean }[];
  need_reupload?: { category?: string; filename?: string }[];
  aux?: Record<string, AuxInfo>;
  base_uri?: string;
  provider?: string;
  model?: string;
  mode?: string;
  claro_lang?: string;
  options?: Record<string, boolean>;
  decisions?: Decision[];
  input_fingerprint?: string;
}

export interface RunCreated {
  run_id: string;
  queue_position?: number;
  duplicate?: boolean;
}

export interface RunEvent {
  seq: number;
  ts?: string;
  stage?: string;
  type?: string;
  actor?: string;
  status?: string;
  message?: string;
  detail?: string;
  data?: Record<string, unknown>;
}
