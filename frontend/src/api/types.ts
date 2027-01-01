export const V_FEATURE_COLUMNS = [
  "V1", "V2", "V3", "V4", "V5", "V6", "V7", "V8", "V9", "V10",
  "V11", "V12", "V13", "V14", "V15", "V16", "V17", "V18", "V19", "V20",
  "V21", "V22", "V23", "V24", "V25", "V26", "V27", "V28",
] as const;

export type VFeatureKey = (typeof V_FEATURE_COLUMNS)[number];

export const MODEL_FEATURE_COLUMNS = ["Time", "Amount", ...V_FEATURE_COLUMNS] as const;

export type RiskTier = "LOW" | "MEDIUM" | "HIGH";

export interface HealthResponse {
  status: string;
}

export interface ReadyResponse {
  status: string;
  serving_ready: boolean;
  database_ready: boolean;
}

export interface ServingIdentity {
  registered_model: string;
  alias: string;
  registry_version: string;
  model_family: string;
  model_sha256: string;
  dataset_sha256: string;
  policy_version: string;
  policy_sha256: string;
  score_semantics: string;
  loaded_at_utc: string;
  snapshot_semantics: string;
}

export type TransactionFeaturesPayload = {
  Time: number;
  Amount: number;
} & Record<VFeatureKey, number>;

export interface PredictionResponse {
  model_score: number;
  score_type: string;
  calibrated: boolean;
  risk_tier: RiskTier;
  recommendation: string;
  advisory_only: boolean;
  lower_threshold: number;
  upper_threshold: number;
  serving_identity: ServingIdentity;
  disclaimer: string;
}

export interface FeatureContribution {
  feature: string;
  feature_value: number;
  shap_value: number;
  abs_shap_value: number;
  direction: string;
}

export interface ExplainResponse {
  model_score: number;
  score_type: string;
  calibrated: boolean;
  explained_class: number;
  shap_base_value: number;
  sum_shap_contributions: number;
  reconstructed_score: number;
  additivity_residual: number;
  additivity_tolerance: number;
  additivity_verified: boolean;
  explanation_method: string;
  feature_perturbation: string;
  model_output: string;
  shap_version: string;
  contributions: FeatureContribution[];
  top_features: FeatureContribution[];
  serving_identity: ServingIdentity;
  interpretation_note: string;
}

export type TransactionRecord = {
  event_id: string;
  dataset_sha256: string;
  source_row_id: number;
  schema_version: string;
  time_seconds: number;
  amount: number;
  first_seen_at_utc: string;
  persisted_predictions_available: boolean;
  record_origin: string;
} & Record<VFeatureKey, number>;

export interface TransactionListResponse {
  items: TransactionRecord[];
  page: number;
  page_size: number;
  total_count: number;
  has_more: boolean;
  persisted_predictions_available: boolean;
  record_origin: string;
}

export interface ChampionResponse {
  serving_identity: ServingIdentity;
  restart_required_for_updates: boolean;
  feature_count: number;
  feature_columns: string[];
}

export interface ConfusionMatrix {
  tn: number;
  fp: number;
  fn: number;
  tp: number;
}

export interface EvalMetrics {
  threshold: number;
  comparison_operator?: string;
  average_precision: number;
  pr_auc_trapezoidal?: number;
  roc_auc: number;
  precision: number;
  recall: number;
  f1: number;
  accuracy: number;
  balanced_accuracy: number;
  confusion_matrix: ConfusionMatrix;
  reconciled_total?: number;
  false_positive_rate: number;
  false_negative_rate: number;
  predicted_fraud_count: number;
}

export interface ModelEvaluationEntry {
  selected_config_id?: string;
  artifact_filename?: string;
  artifact_sha256: string;
  preprocessing: string;
  score_semantics: string;
  hyperparameters: Record<string, unknown>;
  train_duration_seconds?: number;
  validation_eval_duration_seconds?: number;
  test_eval_duration_seconds?: number;
  validation_threshold_selection: {
    selected_threshold: number;
    validation_metrics_reference: EvalMetrics;
    validation_metrics_selected: EvalMetrics;
  };
  test_metrics_reference: EvalMetrics;
  test_metrics_selected: EvalMetrics;
}

export interface SplitSummary {
  name: string;
  row_count: number;
  fraction: number;
  start_source_row_id: number;
  end_source_row_id: number;
  min_time: number;
  max_time: number;
  legitimate_count: number;
  fraud_count: number;
  fraud_prevalence: number;
}

export interface ModelMetricsResponse {
  evaluation_origin: string;
  snapshot_semantics?: string;
  verified_at_utc?: string;
  milestone?: string;
  generated_at_utc?: string;
  dataset_sha256: string;
  recommended_model_family: string;
  recommended_model_basis?: string;
  splits: {
    dataset_sha256: string;
    train?: SplitSummary;
    validation?: SplitSummary;
    test?: SplitSummary;
    cross_split_exact_feature_duplicates?: Record<string, number>;
  };
  selection_policy?: Record<string, unknown>;
  models: Record<string, ModelEvaluationEntry>;
  test_majority_baseline_all_zero?: EvalMetrics;
  curves_filename?: string;
  curves_sha256?: string;
}

export interface PsiSummary {
  psi: number;
  status: string;
  is_constant_reference: boolean;
  bin_strategy: string;
  n_bins_actual: number;
  ref_count: number;
  mon_count: number;
  ref_bin_counts: number[];
  mon_bin_counts: number[];
  below_ref_min_count: number;
  above_ref_max_count: number;
  out_of_range_count: number;
  out_of_range_fraction: number;
  smoothing_eps: number;
}

export interface KsSummary {
  ks_statistic: number;
  p_value: number;
  ref_count: number;
  mon_count: number;
  method: string;
  bh_fdr_q_value?: number;
  fdr_significant?: boolean;
  multiple_testing_note?: string;
}

export interface RiskTierDistribution {
  total_count: number;
  LOW_count: number;
  LOW_rate: number;
  MEDIUM_count: number;
  MEDIUM_rate: number;
  HIGH_count: number;
  HIGH_rate: number;
  combined_alert_count: number;
  combined_alert_rate: number;
  combined_alerts_per_1000: number;
}

export interface DriftWindow {
  window_id: string;
  sample_count: number;
  source_row_start: number;
  source_row_end: number;
  time_start: number;
  time_end: number;
  summary_counts: {
    psi_stable_features: number;
    psi_warning_features: number;
    psi_significant_features: number;
    ks_bh_fdr_significant_features: number;
  };
  score_drift: {
    psi: PsiSummary;
    ks: KsSummary;
    ref_mean_score: number;
    win_mean_score: number;
  };
  risk_tier_distribution: RiskTierDistribution;
  alert_rate_delta_vs_ref: number;
  features: Record<string, { psi: PsiSummary; ks: KsSummary }>;
}

export interface DriftReportResponse {
  schema_version: string;
  generated_at_utc?: string;
  report_type: string;
  dataset_sha256: string;
  model_id?: string;
  model_sha256: string;
  policy_version: string;
  policy_sha256: string;
  report_sha256?: string;
  test_data_used?: boolean;
  class_labels_used_in_model_inputs?: boolean;
  reference_definition?: {
    split: string;
    sample_count: number;
    source_row_start: number;
    source_row_end: number;
    time_start: number;
    time_end: number;
    risk_tier_distribution: RiskTierDistribution;
  };
  drift_configuration?: {
    window_size: number;
    window_count: number;
    psi_bins_requested: number;
    psi_smoothing_eps: number;
    psi_warning_threshold: number;
    psi_significant_threshold: number;
    ks_multiple_testing_correction: string;
    ks_alpha: number;
  };
  computation_duration_seconds?: number;
  windows: DriftWindow[];
  warnings_and_limitations?: string[];
  snapshot_semantics?: string;
  verified_at_utc?: string;
}

export interface RiskPolicyResponse {
  policy_schema_version: string;
  policy_version: string;
  created_at_utc?: string;
  model_family: string;
  model_id?: string;
  model_sha256: string;
  dataset_sha256: string;
  feature_columns?: string[];
  score_type?: string;
  explained_class?: number;
  lower_threshold: number;
  upper_threshold: number;
  boundary_operators?: Record<RiskTier, string>;
  risk_tiers?: Record<RiskTier, string>;
  operational_targets?: {
    min_high_precision: number;
    max_combined_alert_rate: number;
    max_combined_alerts_allowed: number;
  };
  selection_objective?: {
    split: string;
    algorithm: string;
    priority: string[];
    test_data_used: boolean;
  };
  validation_metrics?: {
    validation_count: number;
    validation_fraud_total: number;
    max_combined_alerts_allowed: number;
    tiers: Record<
      RiskTier,
      {
        transaction_count: number;
        fraud_count: number;
        legitimate_count: number;
        fraud_prevalence: number;
      }
    >;
    high_precision: number;
    high_recall: number;
    combined_alert_count: number;
    combined_alert_rate: number;
    combined_alerts_per_1000: number;
    combined_precision: number;
    combined_recall: number;
    missed_fraud_in_low: number;
    high_precision_target_met: boolean;
    alert_rate_target_met: boolean;
    constraints_satisfied: boolean;
  };
  constraint_status?: {
    feasible: boolean;
    constraints_satisfied: boolean;
    high_precision_target_met: boolean;
    alert_rate_target_met: boolean;
  };
  limitations?: string[];
  policy_sha256: string;
  serving_identity: ServingIdentity;
  snapshot_semantics: string;
}

export type ReplayState =
  | "idle"
  | "starting"
  | "running"
  | "paused"
  | "stopping"
  | "completed"
  | "stopped"
  | "error";

export type ReplayMode = "quick" | "full";

export interface ReplayStartRequest {
  mode: ReplayMode;
  window_size?: number;
  seed?: number;
  pace_ms?: number;
}

export type EvaluationOutcome = "TP" | "FP" | "FN" | "TN";

export type ReplayEventItem = TransactionRecord & {
  model_score: number;
  risk_tier: RiskTier;
  recommendation: string;
  binary_prediction: 0 | 1;
  actual_label: 0 | 1;
  outcome: EvaluationOutcome;
  latency_ms: number;
};

export interface ActiveModelSummary {
  model_family: string;
  registry_version: string;
  policy_version: string;
}

export interface EvaluationMetricsSummary {
  accuracy: number | null;
  recall: number | null;
  precision: number | null;
  f1: number | null;
}

export interface ReplayStatusResponse {
  state: ReplayState;
  mode: ReplayMode;
  replay_run_id: string | null;
  seed: number | null;
  source_dataset: string;
  dataset_sha256_verified: boolean;
  window_start_row: number;
  window_end_row: number;
  target_events: number;
  processed_count: number;
  duplicate_skipped_count: number;
  progress_ratio: number;
  current_rate_eps: number;
  elapsed_seconds: number;
  avg_latency_ms: number | null;
  latest_batch_ms: number | null;
  avg_batch_ms: number | null;
  binary_threshold: number | null;
  actual_fraud_count: number;
  actual_legit_count: number;
  confusion_matrix: ConfusionMatrix;
  evaluation_metrics: EvaluationMetricsSummary;
  risk_counts: Record<RiskTier, number>;
  suspicious_count: number;
  high_risk_count: number;
  reconciled: boolean;
  error_message: string | null;
  started_at_utc: string | null;
  updated_at_utc: string | null;
  active_model: ActiveModelSummary | null;
  recent_events: ReplayEventItem[];
  notable_events: ReplayEventItem[];
}

export interface ServiceAvailability {
  api_ready: boolean;
  serving_ready: boolean;
  database_ready: boolean;
  kafka_ready: boolean;
  services_ready: number;
  services_total: number;
}

export interface SystemStatusResponse extends ServiceAvailability {
  transactions_stored: number | null;
  replay_state: ReplayState;
  active_model: ActiveModelSummary | null;
  checked_at_utc: string;
}

export interface OperationsSummaryResponse {
  transactions_analyzed: number;
  suspicious_flagged: number;
  high_risk_count: number;
  risk_distribution: Record<RiskTier, number>;
  stored_transactions: number | null;
  investigation_activity: {
    predictions_run: number;
    explanations_run: number;
  };
  avg_latency_ms: number | null;
  latest_latency_ms: number | null;
  replay: {
    state: ReplayState;
    mode?: ReplayMode;
    processed_count: number;
    target_events: number;
    progress_ratio: number;
    current_rate_eps: number;
    suspicious_count: number;
    high_risk_count: number;
  };
  service_availability: ServiceAvailability;
  active_model: ActiveModelSummary | null;
  updated_at_utc: string;
}
