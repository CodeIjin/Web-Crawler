export type EngineMode = "both" | "axe" | "ibm";

export interface ScanOptions {
  max_pages: number;
  delay: number;
  run_wcag: boolean;
  engine: EngineMode;
  exact_domain: boolean;
  ignore_robots: boolean;
  concurrency?: number;
}

export interface CsvEntry {
  row?: number;
  url: string;
  raw_url?: string;
  label?: string;
  max_pages?: number;
  delay?: number;
  exact_domain?: boolean;
  ignore_robots?: boolean;
}

export interface ParsedCsvResponse {
  filename: string;
  entries: CsvEntry[];
  invalid: Array<{ row: number; raw: string; reason: string }>;
  headers: string[];
}

export interface BatchRecord {
  batch_id: string;
  mode: "single" | "multi";
  name: string;
  created_at: string;
  finished_at: string | null;
  total_sites: number;
  completed_sites: number;
  failed_sites: number;
  status: "running" | "completed" | "partial" | "failed";
}

export interface LiveRunState {
  run_id: string;
  batch_id: string;
  url: string;
  report_dir: string;
  stage: "queued" | "crawling" | "scanning" | "completed" | "failed" | "cancelled";
  pages_crawled: number;
  queued: number;
  pages_scanned: number;
  total_to_scan: number;
  violations_so_far: number;
  current_url: string;
  started_at: string;
  finished_at: string | null;
  logs: string[];
}

export interface RunRecord {
  run_id: string;
  start_url: string;
  base_domain: string;
  started_at: string;
  finished_at: string | null;
  total_pages_crawled: number;
  total_violations_found: number;
  compliance_grade: string;
  batch_id: string | null;
  status: string;
  report_dir: string | null;
  error_message: string | null;
}

export interface CombinedLogEntry {
  ts: string;
  run_id: string;
  batch_id: string | null;
  url: string;
  domain: string;
  stage: string;
  message: string;
}

export interface OverviewResponse {
  batches: BatchRecord[];
  runs: RunRecord[];
  live: Record<string, LiveRunState>;
  logs: CombinedLogEntry[];
}

export interface CrawledPageRecord {
  page_id: number;
  url: string;
  final_url: string;
  depth: number;
  http_status: string;
  title: string;
  response_time_ms: number | null;
  internal_link_count: number;
  external_link_count: number;
  scanned_for_wcag: number;
  wcag_a_status: string;
  wcag_aa_status: string;
  wcag_aaa_status: string;
  overall_wcag_status: string;
  total_violations: number;
  ibm_wcag_a_status?: string;
  ibm_wcag_aa_status?: string;
  ibm_wcag_aaa_status?: string;
  ibm_overall_wcag_status?: string;
  ibm_total_violations?: number;
  comparison_agreement?: string;
}

export interface WcagViolationRecord {
  violation_id: number;
  page_url: string;
  page_title: string;
  depth: number;
  wcag_level: string;
  wcag_criteria: string;
  impact: string;
  rule_id: string;
  instances_count: number;
  description: string;
  failing_selector_sample: string;
  failing_html_sample: string;
  help_url: string;
  engine: string;
}

export interface FailingElementRecord {
  node_id: number;
  violation_id: number;
  page_url: string;
  wcag_level: string;
  wcag_criteria: string;
  impact: string;
  rule_id: string;
  engine: string;
  target_selector: string;
  html_snippet: string;
  failure_summary: string;
}

export interface ComparisonRecord {
  page_url: string;
  axe_total_violations: number;
  ibm_total_violations: number;
  violations_diff: number;
  axe_overall_status: string;
  ibm_overall_status: string;
  overall_agreement: string;
  axe_a_status: string;
  ibm_a_status: string;
  axe_aa_status: string;
  ibm_aa_status: string;
  axe_aaa_status: string;
  ibm_aaa_status: string;
  common_criteria: string;
  axe_only_criteria: string;
  ibm_only_criteria: string;
}

export interface RunReportResponse {
  run: RunRecord;
  pages: CrawledPageRecord[];
  violations: WcagViolationRecord[];
  element_nodes: FailingElementRecord[];
  comparisons: ComparisonRecord[];
  level_breakdown: Record<string, { rules: number; instances: number }>;
  severity_breakdown: Record<string, { rules: number; instances: number }>;
  stats: {
    total_pages: number;
    scanned_pages: number;
    total_violations: number;
    total_element_instances: number;
    avg_response_time_ms: number;
  };
  live?: LiveRunState;
}

export interface AnalyticsSummaryResponse {
  batch_id: string | null;
  grade_distribution: Record<string, number>;
  status_distribution: Record<string, number>;
  level_totals: Record<string, { rules: number; instances: number }>;
  severity_totals: Record<string, { rules: number; instances: number }>;
  per_run_metrics: Array<{
    run_id: string;
    start_url: string;
    base_domain: string;
    status: string;
    total_pages_crawled: number;
    total_violations_found: number;
    compliance_grade: string;
    avg_latency_ms: number;
    wcag_a_rules: number;
    wcag_aa_rules: number;
    wcag_aaa_rules: number;
    critical_rules: number;
    serious_rules: number;
    moderate_rules: number;
    minor_rules: number;
  }>;
  top_rules: Array<{
    rule_id: string;
    wcag_level: string;
    impact: string;
    description: string;
    affected_pages: number;
    total_instances: number;
  }>;
}

