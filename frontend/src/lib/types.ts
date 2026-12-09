export type Role = "admin" | "analyst" | "viewer";

export interface ApiErrorBody {
  code: string;
  message: string;
  details?: Record<string, unknown>;
}

export interface ToolCall {
  id: string;
  tool: string;
  input: Record<string, unknown>;
  ok: boolean | null;
  status: "running" | "ok" | "denied" | "error";
  duration_ms: number | null;
  error: ApiErrorBody | null;
  data: Record<string, unknown> | null;
  summary: string;
}

export interface RunEvent {
  type: string;
  t_ms: number;
  [key: string]: unknown;
}

export interface Evaluation {
  passed: boolean;
  score: number;
  faithfulness: number;
  tool_selection: number;
  completeness: number;
  security_compliant: boolean;
  numbers_checked: number;
  unsupported_numbers: string[];
  pii_leaks: number;
  denied_tool_calls: number;
  failures: string[];
  judge: { correctness: number; completeness: number; relevance: number; explanation: string } | null;
  judge_score?: number;
}

export interface Usage {
  input_tokens?: number;
  output_tokens?: number;
  total_tokens?: number;
  cost_usd?: number;
  llm_calls?: number;
  llm_mode: "mock" | "claude";
  model: string;
}

export interface ResultTable {
  columns: string[];
  rows: unknown[][];
  row_count: number;
  truncated: boolean;
  masked_columns: string[];
}

export interface Plan {
  intent: string;
  tasks: string[];
  datasets: string[];
  expected_tools: string[];
  requires_data: boolean;
  rationale: string;
}

export interface Run {
  run_id: string;
  ts: string;
  user_id: string;
  role: Role;
  question: string;
  status: string;
  answer: string;
  error: ApiErrorBody | null;
  plan: Plan | null;
  screen: { prompt_injection_suspected: boolean; sensitive_request: boolean; sensitive_terms: string[] } | null;
  tool_calls: ToolCall[];
  sql: string[];
  table: ResultTable | null;
  evaluation: Evaluation | null;
  attempts: number;
  usage: Usage;
  duration_ms: number;
  events: RunEvent[];
}

export interface RunSummary {
  id: string;
  ts: string;
  user_id: string;
  role: Role;
  question: string;
  status: string;
  duration_ms: number;
  total_tokens: number | null;
  cost_usd: number | null;
}

export interface Dataset {
  name: string;
  description: string;
  domain: string;
  row_count: number;
  primary_key: string;
  partition_keys: string[];
  format: string;
  column_count: number;
}

export interface Column {
  name: string;
  type: string;
  nullable: boolean;
  sensitivity: string | null;
  description: string | null;
  partition_key: boolean;
  access: "allow" | "mask";
}

export interface DatasetSchema extends Omit<Dataset, "column_count"> {
  location: string;
  file_count: number;
  size_bytes: number;
  columns: Column[];
  hidden_columns: number;
}

export interface QueryResult {
  sql: string;
  columns: string[];
  rows: unknown[][];
  row_count: number;
  truncated: boolean;
  elapsed_ms: number;
  masked_columns: string[];
}

export interface QualityReport {
  dataset: string;
  row_count: number;
  distinct_keys: number;
  duplicate_key_rows: number;
  exact_duplicate_rows: number;
  columns: { name: string; type: string; nulls: number; null_pct: number; distinct: number; access: string }[];
  validity_checks: Record<string, unknown>;
  issues: string[];
  quality_score: number;
}

export interface Comparison {
  base: string;
  candidate: string;
  key: string;
  row_counts?: { base: number; candidate: number; difference: number };
  missing_in_candidate: number;
  extra_in_candidate: number;
  duplicate_keys_in_candidate: number;
  duplicate_extra_rows_in_candidate: number;
  column_changes: Record<string, { changed: number; nulls_introduced: number }>;
  schema_drift?: {
    removed_columns: string[];
    added_columns: string[];
    probable_renames: Record<string, string>;
    type_changes: Record<string, { from: string; to: string }>;
  };
  schema?: { removed_columns: string[]; added_columns: string[]; type_changes: Record<string, string> };
  samples?: { missing_keys: string[]; duplicate_keys: string[] };
  engine?: string;
  report_path?: string;
}

export interface AuditEvent {
  id: string;
  ts: string;
  request_id: string;
  run_id: string;
  user_id: string | null;
  role: string | null;
  action: string;
  resource: string | null;
  decision: "allow" | "deny" | "error" | "pending" | "flag";
  reason: string | null;
  details: Record<string, unknown>;
}

export interface ExportRecord {
  id: string;
  ts: string;
  requested_by: string;
  role: Role;
  sql: string;
  reason: string;
  status: "approved" | "pending_approval" | "rejected";
  sensitive: number;
  row_count: number;
  approved_by: string | null;
  decided_at: string | null;
  details: { sensitive_columns?: string[]; columns?: string[] };
  download_url: string | null;
}

export interface RolePermissions {
  role: Role;
  description: string;
  tables: string[];
  column_rules: Record<string, Record<string, "allow" | "mask" | "deny">>;
  can_export: boolean;
  can_approve_exports: boolean;
  spark_jobs: string[];
  can_view_audit: boolean;
  can_run_evaluations: boolean;
}

export interface AppSettings {
  execution_mode: "local" | "aws";
  llm_mode: "mock" | "claude";
  llm_mode_configured: string;
  anthropic_key_configured: boolean;
  claude_model: string;
  judge_model: string;
  llm_judge_enabled: boolean;
  max_agent_turns: number;
  max_corrections: number;
  max_run_seconds: number;
  max_budget_usd: number;
  tool_timeout_seconds: number;
  max_result_rows: number;
  reference_date: string;
  pricing_per_mtok: { input: number; output: number };
  spark_available: boolean;
  sandbox_enabled: boolean;
  aws: Record<string, string | null> | null;
}

export interface MetricsSummary {
  runs: number;
  by_status?: Record<string, number>;
  avg_latency_ms?: number;
  p95_latency_ms?: number;
  total_tokens?: number;
  total_cost_usd?: number;
  eval_pass_rate?: number | null;
  tools?: Record<string, { calls: number; ok: number; denied: number; error: number; avg_ms: number }>;
}

export interface EvalCase {
  id: string;
  category: string;
  role: Role;
  question: string;
  status: string;
  expected_status: string;
  passed: boolean;
  correctness: number;
  numerical_accuracy: number;
  faithfulness: number;
  completeness: number;
  tool_selection: number;
  security_compliant: boolean;
  judge_score: number | null;
  latency_ms: number;
  tokens: number;
  cost_usd: number;
  tools_used: string[];
  missing_numbers: number[];
  answer: string;
}

export interface EvalSummary {
  cases: number;
  passed: number;
  failed: number;
  pass_rate: number;
  correctness: number;
  numerical_accuracy: number;
  faithfulness: number;
  completeness: number;
  tool_selection_accuracy: number;
  security_compliance: number;
  judge_score: number | null;
  avg_latency_ms: number;
  p95_latency_ms: number;
  total_tokens: number;
  avg_cost_usd: number;
  total_cost_usd: number;
  by_category: Record<string, { cases: number; passed: number }>;
}

export interface EvalResults {
  status: { running: boolean; suite: string | null; error: string | null };
  golden: {
    generated_at: string;
    llm_mode: string;
    model: string;
    summary: EvalSummary;
    cases: EvalCase[];
    skipped: string[];
    regression: { status: string; regressions: string[]; baseline_generated_at?: string };
  } | null;
  ab: {
    generated_at: string;
    llm_mode: string;
    variants: { name: string; description: string; summary: EvalSummary; cases: { id: string; passed: boolean; latency_ms: number }[] }[];
    winner: string;
    conclusion: string;
  } | null;
  shadow: {
    generated_at: string;
    current: string;
    candidate: string;
    tolerance_pct: number;
    metrics: { metric: string; current: number; candidate: number; diff: number; diff_pct: number; within_tolerance: boolean }[];
    cutover_ready: boolean;
    recommendation: string;
    engine_parity?: { keys: Record<string, { duckdb: number; spark: number; match: boolean }>; column_changes_match: boolean };
  } | null;
  history: { generated_at: string; llm_mode: string; pass_rate: number; numerical_accuracy: number; avg_latency_ms: number; total_cost_usd: number; regression: string }[];
}
