export interface User {
  id: string;
  email: string;
  full_name: string;
  organization: string;
  role: "user" | "admin";
  is_active: boolean;
  created_at: string;
  last_login_at: string | null;
  dataset_count?: number;
  job_count?: number;
  storage_bytes?: number;
}

export interface JobMini {
  id: string;
  status: string;
  stage: string;
  progress: number;
  error: string | null;
}

export interface Dataset {
  id: string;
  name: string;
  original_filename: string;
  format: string;
  size_bytes: number;
  status: string;
  error: string | null;
  source: string;
  row_count: number;
  column_count: number;
  quality_score: number | null;
  quality_grade: string | null;
  created_at: string;
  updated_at: string;
  latest_job: JobMini | null;
}

export interface ColumnProfile {
  name: string;
  dtype: string;
  role: string;
  semantic: string;
  semantic_label: string;
  semantic_confidence?: number;
  ambiguous: boolean;
  confirmed: boolean;
  currency: string | null;
  unit?: string | null;
  missing: number;
  missing_pct: number;
  unique: number;
  unique_pct?: number;
  stats: Record<string, any>;
  top_values?: { value: any; count: number }[];
}

export interface QualityDimension {
  completeness?: number;
  validity?: number;
  uniqueness?: number;
  consistency?: number;
}

export interface QualityIssue {
  type: string;
  severity?: string;
  column?: string;
  message: string;
  count?: number;
}

export interface QualityReport {
  score?: number;
  grade?: string;
  dimensions?: QualityDimension;
  issues?: QualityIssue[];
  duplicate_records?: number;
  invalid_cells?: number;
  missing_cells?: number;
  weights?: Record<string, number>;
  notes?: string[];
  [key: string]: any;
}

export interface DatasetDetail extends Dataset {
  schema: ColumnProfile[];
  raw_columns: Record<string, string>;
  quality: QualityReport;
  preview: Record<string, any>[];
  extraction_meta: Record<string, any>;
  extraction_options: Record<string, any>;
  source_dataset_ids: string[];
  document_text_chars: number;
}

export interface ETLJob {
  id: string;
  dataset_id: string;
  dataset_name: string | null;
  user_email?: string | null;
  status: string;
  stage: string;
  progress: number;
  rows_extracted: number;
  rows_loaded: number;
  invalid_records: number;
  duplicate_records: number;
  duration_ms: number | null;
  error: string | null;
  logs: { step?: string; message?: string; level?: string; at?: string; [key: string]: any }[];
  started_at: string | null;
  finished_at: string | null;
  created_at: string;
}

export interface Paginated<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
  pages: number;
}

export interface InspectResult {
  filename: string;
  size_bytes: number;
  supported: boolean;
  format: string;
  format_label: string;
  reason: string;
  message: string | null;
  sha256: string;
  duplicate_dataset_id: string | null;
  duplicate_dataset_name?: string | null;
  warnings: string[];
  sheets: string[];
  tables: string[];
  table_count: number | null;
}

export interface Kpi {
  key: string;
  label: string;
  value: number;
  format: "currency" | "percent" | "number";
  currency: string | null;
  description?: string;
}

export interface ChartSpec {
  id: string;
  type: "line" | "area" | "bar" | "hbar" | "donut" | "histogram" | "box" | "scatter" | "heatmap" | "pivot" | "table" | string;
  title: string;
  subtitle?: string;
  x_key?: string;
  y_key?: string;
  series?: { key: string; label: string }[];
  data: any;
  format?: string;
  currency?: string | null;
  x_label?: string;
  y_label?: string;
  columns?: { key: string; label: string; format?: string }[];
  hide_zero?: boolean;
  [key: string]: any;
}

export interface VisualizationBundle {
  analysis: AnalyticsResult;
  kpis: Kpi[];
  charts: ChartSpec[];
  filters: { date_range?: { start: string; end: string } | null; dimensions: Record<string, string[]> };
  meta: Record<string, any>;
}

export interface AnalyticsResult {
  meta: { dataset_id?: string; dataset_name?: string; row_count: number; column_count: number; sampled?: boolean; rows_analysed?: number; sample_limit?: number };
  descriptive: {
    row_count: number;
    column_count: number;
    numeric: any[];
    categorical: any[];
  };
  business: {
    available_metrics: string[];
    notes: string[];
    row_count: number;
    date_column: string | null;
    date_range: { start: string; end: string } | null;
    primary_metric: { key: string; label: string; column: string | null; currency: string | null };
    kpis: Kpi[];
    revenue: any;
    expenses: any;
    profit: any;
    profit_margin: number | null;
    quantity: any;
    price: any;
    growth: any;
    time_series: any[];
    anomalies: any[];
    monthly_comparison: any[];
    yearly_comparison: any[];
    categories: any;
    products: any;
    customers: any;
    regions: any;
    expense_distribution: any;
    customer_segmentation: any;
    inventory: any;
    dimensions: Record<string, string | null>;
  };
  outliers: any;
  correlations: any;
}

export interface Insight {
  id: string;
  category: "summary" | "positive" | "negative" | "anomaly" | "opportunity" | "recommendation" | string;
  title: string;
  body: string;
  evidence: any[];
  confidence?: number;
}

export interface InsightsResult {
  insights: Insight[];
  counts: Record<string, number>;
  ai: { requested: boolean; used: boolean; provider?: string | null; model?: string | null; note?: string | null };
  meta: Record<string, any>;
  generated_at: string;
}

export interface ForecastResult {
  available: boolean;
  reason?: string;
  measure?: { column: string; label: string; currency: string | null; format: string };
  measure_options?: { column: string; label: string; currency?: string | null; format?: string }[];
  horizon?: number;
  history?: { period: string; value: number }[];
  forecast?: { period: string; value: number; lower: number; upper: number }[];
  series?: any[];
  metrics?: { mae: number; rmse: number; mape: number | null; r2: number | null; holdout_points: number };
  models_evaluated?: any[];
  selected_model?: { key: string; label: string; reason?: string };
  notes?: string[];
  limitations?: string[];
}

export interface ReportItem {
  id: string;
  dataset_id: string;
  dataset_name: string;
  title: string;
  format: string;
  size_bytes: number;
  created_at: string;
  download_url: string;
}

export interface AnalysisSummary {
  id: string;
  dataset_id: string;
  dataset_name: string;
  kind: string;
  title: string;
  params: Record<string, any>;
  created_at: string;
  result?: any;
}

export interface IntegrationSuggestion {
  left_dataset_id: string;
  left_dataset_name?: string;
  right_dataset_id: string;
  right_dataset_name?: string;
  how: string;
  left_key?: string | null;
  right_key?: string | null;
  reason?: string;
  confidence?: number;
  [key: string]: any;
}

export interface AdminOverview {
  generated_at: string;
  users: { total: number; active: number; admins: number; new_last_7_days: number; logged_in_last_30_days: number };
  datasets: { total: number; ready: number; failed: number; by_status: Record<string, number>; rows_processed: number; upload_storage_bytes: number };
  jobs: { total: number; by_status: Record<string, number>; completed: number; failed: number; running: number; queued: number; cancelled: number; avg_duration_ms: number | null; rows_loaded: number; failed_last_24h: number };
  storage: { dataset_bytes: number; report_bytes: number; object_storage_bytes: number; disk: { total_bytes: number | null; used_bytes: number | null; free_bytes: number | null }; backend: string };
  api: { requests_total: number; requests_last_24h: number; errors_last_24h: number; avg_duration_ms_last_24h: number | null; rate_limit_per_minute: number };
  reports_total: number;
  errors: { total: number; last_24h: number };
  system: { status: string; database: string; uptime_seconds: number; active_workers: number; worker_threads: number; environment: string; python_version: string };
  config: Record<string, any>;
}
