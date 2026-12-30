// ISOLATED TEST-ONLY FIXTURES — never imported by application code.
import {
  V_FEATURE_COLUMNS,
  type ChampionResponse,
  type DriftReportResponse,
  type ExplainResponse,
  type ModelMetricsResponse,
  type PredictionResponse,
  type RiskPolicyResponse,
  type ServingIdentity,
  type TransactionListResponse,
  type TransactionRecord,
} from "../api/types";

export const TEST_EVENT_ID = "a".repeat(64);
export const TEST_DATASET_SHA = "b".repeat(64);
export const TEST_MODEL_SHA = "c".repeat(64);
export const TEST_POLICY_SHA = "d".repeat(64);
export const TEST_REPORT_SHA = "e".repeat(64);

export const TEST_IDENTITY: ServingIdentity = {
  registered_model: "datastack-fraud-classifier",
  alias: "champion",
  registry_version: "7", // Intentionally non-2 to verify nothing hardcodes v2.
  model_family: "random_forest",
  model_sha256: TEST_MODEL_SHA,
  dataset_sha256: TEST_DATASET_SHA,
  policy_version: "m8-v1.0",
  policy_sha256: TEST_POLICY_SHA,
  score_semantics: "uncalibrated_supervised_probability",
  loaded_at_utc: "2026-12-31T00:00:00+00:00",
  snapshot_semantics: "startup_immutable_snapshot_restart_required_for_updates",
};

export function makeTestTransaction(overrides: Partial<TransactionRecord> = {}): TransactionRecord {
  const vFeatures = Object.fromEntries(V_FEATURE_COLUMNS.map((c, idx) => [c, (idx % 5) * 0.1 - 0.2])) as Record<
    (typeof V_FEATURE_COLUMNS)[number],
    number
  >;
  return {
    event_id: TEST_EVENT_ID,
    dataset_sha256: TEST_DATASET_SHA,
    source_row_id: 1,
    schema_version: "1.0",
    time_seconds: 120.5,
    amount: 45.25,
    first_seen_at_utc: "2026-12-30T00:00:00+00:00",
    persisted_predictions_available: false,
    record_origin: "persisted_historical_transaction",
    ...vFeatures,
    ...overrides,
  };
}

export const TEST_TX_LIST: TransactionListResponse = {
  items: [
    makeTestTransaction({ source_row_id: 1, event_id: "1".repeat(64), amount: 12.5 }),
    makeTestTransaction({ source_row_id: 2, event_id: "2".repeat(64), amount: 88.0 }),
  ],
  page: 1,
  page_size: 25,
  total_count: 100,
  has_more: true,
  persisted_predictions_available: false,
  record_origin: "persisted_historical_transaction",
};

export const TEST_PREDICTION: PredictionResponse = {
  model_score: 0.72,
  score_type: "uncalibrated_supervised_probability",
  calibrated: false,
  risk_tier: "HIGH",
  recommendation: "PRIORITY_ESCALATION",
  advisory_only: true,
  lower_threshold: 0.0597,
  upper_threshold: 0.1455,
  serving_identity: TEST_IDENTITY,
  disclaimer: "Uncalibrated advisory model score only; executes no financial actions.",
};

export const TEST_EXPLANATION: ExplainResponse = {
  model_score: 0.72,
  score_type: "uncalibrated_supervised_probability",
  calibrated: false,
  explained_class: 1,
  shap_base_value: 0.5,
  sum_shap_contributions: 0.22,
  reconstructed_score: 0.72,
  additivity_residual: 1.2e-13,
  additivity_tolerance: 1e-6,
  additivity_verified: true,
  explanation_method: "shap.TreeExplainer",
  feature_perturbation: "tree_path_dependent",
  model_output: "raw",
  shap_version: "0.51.0",
  contributions: [
    { feature: "Time", feature_value: 120.5, shap_value: -0.01, abs_shap_value: 0.01, direction: "decreases_score" },
    { feature: "Amount", feature_value: 45.25, shap_value: 0.03, abs_shap_value: 0.03, direction: "increases_score" },
    ...V_FEATURE_COLUMNS.map((col, idx) => ({
      feature: col,
      feature_value: (idx % 5) * 0.1,
      shap_value: col === "V14" ? 0.2 : 0,
      abs_shap_value: col === "V14" ? 0.2 : 0,
      direction: col === "V14" ? "increases_score" : "neutral",
    })),
  ],
  top_features: [
    { feature: "V14", feature_value: 0.3, shap_value: 0.2, abs_shap_value: 0.2, direction: "increases_score" },
  ],
  serving_identity: TEST_IDENTITY,
  interpretation_note: "SHAP attributes model behavior, not causal proof of fraud.",
};

export const TEST_CHAMPION: ChampionResponse = {
  serving_identity: TEST_IDENTITY,
  restart_required_for_updates: true,
  feature_count: 30,
  feature_columns: ["Time", "Amount", ...V_FEATURE_COLUMNS],
};

const sampleMetrics = {
  threshold: 0.5,
  average_precision: 0.78,
  roc_auc: 0.96,
  precision: 0.83,
  recall: 0.75,
  f1: 0.79,
  accuracy: 0.999,
  balanced_accuracy: 0.875,
  confusion_matrix: { tn: 42661, fp: 8, fn: 13, tp: 39 },
  false_positive_rate: 0.0002,
  false_negative_rate: 0.25,
  predicted_fraud_count: 47,
};

export const TEST_MODEL_METRICS: ModelMetricsResponse = {
  evaluation_origin: "verified_historical_offline_evaluation_not_live_metrics",
  dataset_sha256: TEST_DATASET_SHA,
  recommended_model_family: "random_forest",
  recommended_model_basis: "validation_average_precision_only",
  splits: {
    dataset_sha256: TEST_DATASET_SHA,
    train: {
      name: "train",
      row_count: 199364,
      fraction: 0.7,
      start_source_row_id: 1,
      end_source_row_id: 199364,
      min_time: 0,
      max_time: 132928,
      legitimate_count: 198980,
      fraud_count: 384,
      fraud_prevalence: 0.0019,
    },
    validation: {
      name: "validation",
      row_count: 42722,
      fraction: 0.15,
      start_source_row_id: 199365,
      end_source_row_id: 242086,
      min_time: 132929,
      max_time: 151328,
      legitimate_count: 42666,
      fraud_count: 56,
      fraud_prevalence: 0.0013,
    },
    test: {
      name: "test",
      row_count: 42721,
      fraction: 0.15,
      start_source_row_id: 242087,
      end_source_row_id: 284807,
      min_time: 151328,
      max_time: 172792,
      legitimate_count: 42669,
      fraud_count: 52,
      fraud_prevalence: 0.0012,
    },
  },
  models: {
    logistic_regression: {
      artifact_sha256: TEST_MODEL_SHA,
      preprocessing: "StandardScaler(train_only)",
      score_semantics: "uncalibrated_supervised_probability",
      hyperparameters: {},
      validation_threshold_selection: {
        selected_threshold: 0.99,
        validation_metrics_reference: sampleMetrics,
        validation_metrics_selected: { ...sampleMetrics, average_precision: 0.84 },
      },
      test_metrics_reference: sampleMetrics,
      test_metrics_selected: { ...sampleMetrics, average_precision: 0.71 },
    },
    random_forest: {
      selected_config_id: "rf_06",
      artifact_sha256: TEST_MODEL_SHA,
      preprocessing: "none",
      score_semantics: "uncalibrated_supervised_probability",
      hyperparameters: {},
      train_duration_seconds: 12.3,
      validation_threshold_selection: {
        selected_threshold: 0.45,
        validation_metrics_reference: sampleMetrics,
        validation_metrics_selected: { ...sampleMetrics, average_precision: 0.8764 },
      },
      test_metrics_reference: sampleMetrics,
      test_metrics_selected: { ...sampleMetrics, average_precision: 0.7803 },
    },
    isolation_forest: {
      selected_config_id: "if_01",
      artifact_sha256: TEST_MODEL_SHA,
      preprocessing: "none",
      score_semantics: "unsupervised_anomaly_score_higher_more_anomalous",
      hyperparameters: {},
      train_duration_seconds: 2.1,
      validation_threshold_selection: {
        selected_threshold: 0.1,
        validation_metrics_reference: { ...sampleMetrics, average_precision: 0.05 },
        validation_metrics_selected: { ...sampleMetrics, average_precision: 0.05 },
      },
      test_metrics_reference: { ...sampleMetrics, average_precision: 0.05 },
      test_metrics_selected: { ...sampleMetrics, average_precision: 0.05 },
    },
  },
};

export const TEST_DRIFT: DriftReportResponse = {
  schema_version: "1.1",
  report_type: "historical_validation_replay_not_live_production_monitoring",
  dataset_sha256: TEST_DATASET_SHA,
  model_sha256: TEST_MODEL_SHA,
  policy_version: "m8-v1.0",
  policy_sha256: TEST_POLICY_SHA,
  report_sha256: TEST_REPORT_SHA,
  drift_configuration: {
    window_size: 10000,
    window_count: 1,
    psi_bins_requested: 10,
    psi_smoothing_eps: 1e-6,
    psi_warning_threshold: 0.1,
    psi_significant_threshold: 0.25,
    ks_multiple_testing_correction: "Benjamini-Hochberg FDR",
    ks_alpha: 0.05,
  },
  windows: [
    {
      window_id: "window_01",
      sample_count: 10000,
      source_row_start: 199365,
      source_row_end: 209364,
      time_start: 132929,
      time_end: 137529,
      summary_counts: {
        psi_stable_features: 17,
        psi_warning_features: 8,
        psi_significant_features: 5,
        ks_bh_fdr_significant_features: 30,
      },
      score_drift: {
        psi: {
          psi: 0.0418,
          status: "stable",
          is_constant_reference: false,
          bin_strategy: "quantile",
          n_bins_actual: 10,
          ref_count: 199364,
          mon_count: 10000,
          ref_bin_counts: [],
          mon_bin_counts: [],
          below_ref_min_count: 0,
          above_ref_max_count: 0,
          out_of_range_count: 0,
          out_of_range_fraction: 0,
          smoothing_eps: 1e-6,
        },
        ks: {
          ks_statistic: 0.09,
          p_value: 1e-5,
          ref_count: 199364,
          mon_count: 10000,
          method: "scipy.stats.ks_2samp",
        },
        ref_mean_score: 0.0037,
        win_mean_score: 0.0026,
      },
      risk_tier_distribution: {
        total_count: 10000,
        LOW_count: 9962,
        LOW_rate: 0.9962,
        MEDIUM_count: 26,
        MEDIUM_rate: 0.0026,
        HIGH_count: 12,
        HIGH_rate: 0.0012,
        combined_alert_count: 38,
        combined_alert_rate: 0.0038,
        combined_alerts_per_1000: 3.8,
      },
      alert_rate_delta_vs_ref: -0.0001,
      features: {
        Time: {
          psi: {
            psi: 12.43,
            status: "significant_drift",
            is_constant_reference: false,
            bin_strategy: "quantile",
            n_bins_actual: 10,
            ref_count: 199364,
            mon_count: 10000,
            ref_bin_counts: [],
            mon_bin_counts: [],
            below_ref_min_count: 0,
            above_ref_max_count: 10000,
            out_of_range_count: 10000,
            out_of_range_fraction: 1.0,
            smoothing_eps: 1e-6,
          },
          ks: {
            ks_statistic: 1.0,
            p_value: 0.0,
            ref_count: 199364,
            mon_count: 10000,
            method: "scipy.stats.ks_2samp",
            bh_fdr_q_value: 0.0,
            fdr_significant: true,
          },
        },
      },
    },
  ],
};

export const TEST_POLICY: RiskPolicyResponse = {
  policy_schema_version: "1.0",
  policy_version: "m8-v1.0",
  model_family: "random_forest",
  model_sha256: TEST_MODEL_SHA,
  dataset_sha256: TEST_DATASET_SHA,
  lower_threshold: 0.059701,
  upper_threshold: 0.145458,
  boundary_operators: {
    LOW: "score < lower_threshold",
    MEDIUM: "lower_threshold <= score < upper_threshold",
    HIGH: "score >= upper_threshold",
  },
  risk_tiers: {
    LOW: "ALLOW_RECOMMENDATION",
    MEDIUM: "MANUAL_REVIEW",
    HIGH: "PRIORITY_ESCALATION",
  },
  operational_targets: {
    min_high_precision: 0.8,
    max_combined_alert_rate: 0.005,
    max_combined_alerts_allowed: 213,
  },
  validation_metrics: {
    validation_count: 42722,
    validation_fraud_total: 56,
    max_combined_alerts_allowed: 213,
    tiers: {
      LOW: { transaction_count: 42557, fraud_count: 5, legitimate_count: 42552, fraud_prevalence: 0.0001 },
      MEDIUM: { transaction_count: 107, fraud_count: 4, legitimate_count: 103, fraud_prevalence: 0.037 },
      HIGH: { transaction_count: 58, fraud_count: 47, legitimate_count: 11, fraud_prevalence: 0.8103 },
    },
    high_precision: 0.8103,
    high_recall: 0.8393,
    combined_alert_count: 165,
    combined_alert_rate: 0.00386,
    combined_alerts_per_1000: 3.86,
    combined_precision: 0.3091,
    combined_recall: 0.9107,
    missed_fraud_in_low: 5,
    high_precision_target_met: true,
    alert_rate_target_met: true,
    constraints_satisfied: true,
  },
  constraint_status: {
    feasible: true,
    constraints_satisfied: true,
    high_precision_target_met: true,
    alert_rate_target_met: true,
  },
  policy_sha256: TEST_POLICY_SHA,
  serving_identity: TEST_IDENTITY,
  snapshot_semantics: "startup_immutable_snapshot_restart_required_for_updates",
};
