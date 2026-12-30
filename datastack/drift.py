"""Genuine historical drift monitoring (PSI, two-sample KS, score & tier drift) for M9."""

from __future__ import annotations

import math
import time
from datetime import datetime, timezone
from typing import Mapping, Sequence

import numpy as np
import pandas as pd
from scipy.stats import ks_2samp

from datastack.contracts import validate_sha256
from datastack.explainability import find_fraud_class_index
from datastack.ml_data import MODEL_FEATURE_COLUMNS

DRIFT_SCHEMA_VERSION = "1.1"
DEFAULT_PSI_BINS = 10
DEFAULT_PSI_EPS = 1e-6
DEFAULT_PSI_WARNING = 0.10
DEFAULT_PSI_SIGNIFICANT = 0.25
DEFAULT_KS_ALPHA = 0.05
DEFAULT_WINDOW_SIZE = 10000


class DriftError(ValueError):
    """Raised when drift computation inputs or configuration are invalid."""


def _validate_real_1d_array(values: object, name: str) -> np.ndarray:
    arr = np.asarray(values)
    if arr.ndim != 1 or len(arr) == 0:
        raise DriftError(f"{name} must be a non-empty 1D array.")
    if arr.dtype == np.bool_ or not np.issubdtype(arr.dtype, np.number) or np.issubdtype(arr.dtype, np.complexfloating):
        raise DriftError(f"{name} must have a real numeric dtype (bool/complex/object rejected); got {arr.dtype}.")
    out = arr.astype(np.float64, copy=False)
    if not np.all(np.isfinite(out)):
        raise DriftError(f"{name} contains non-finite values.")
    return out


def _validate_psi_thresholds(warning_threshold: object, significant_threshold: object) -> tuple[float, float]:
    if isinstance(warning_threshold, bool) or not isinstance(warning_threshold, (int, float)):
        raise DriftError("warning_threshold must be a finite positive number.")
    if isinstance(significant_threshold, bool) or not isinstance(significant_threshold, (int, float)):
        raise DriftError("significant_threshold must be a finite positive number.")
    w = float(warning_threshold)
    s = float(significant_threshold)
    if not (math.isfinite(w) and math.isfinite(s) and 0.0 < w < s):
        raise DriftError("PSI thresholds must be finite and satisfy 0 < warning_threshold < significant_threshold.")
    return w, s


def _validate_ref_bins(ref_bins: Mapping[str, object]) -> dict[str, object]:
    if not isinstance(ref_bins, Mapping):
        raise DriftError("ref_bins must be a mapping.")
    required = ("is_constant", "ref_min", "ref_max", "interior_edges", "n_bins_actual")
    for key in required:
        if key not in ref_bins:
            raise DriftError(f"ref_bins missing required key: {key!r}.")
    is_const = ref_bins["is_constant"]
    if not isinstance(is_const, bool):
        raise DriftError("ref_bins.is_constant must be a boolean.")
    rmin = ref_bins["ref_min"]
    rmax = ref_bins["ref_max"]
    if isinstance(rmin, bool) or isinstance(rmax, bool) or not isinstance(rmin, (int, float)) or not isinstance(rmax, (int, float)):
        raise DriftError("ref_bins min/max must be real numbers.")
    ref_min = float(rmin)
    ref_max = float(rmax)
    if not (math.isfinite(ref_min) and math.isfinite(ref_max)) or ref_min > ref_max:
        raise DriftError("ref_bins min/max must be finite with ref_min <= ref_max.")
    raw_edges = ref_bins["interior_edges"]
    if not isinstance(raw_edges, (list, tuple)):
        raise DriftError("ref_bins.interior_edges must be a list/tuple.")
    edges: list[float] = []
    for e in raw_edges:
        if isinstance(e, bool) or not isinstance(e, (int, float)) or not math.isfinite(float(e)):
            raise DriftError("ref_bins.interior_edges entries must be finite real numbers.")
        edges.append(float(e))
    if any(edges[i] >= edges[i + 1] for i in range(len(edges) - 1)):
        raise DriftError("ref_bins.interior_edges must be strictly increasing.")
    n_actual = ref_bins["n_bins_actual"]
    if isinstance(n_actual, bool) or not isinstance(n_actual, int) or n_actual != (1 if is_const else len(edges) + 1):
        raise DriftError("ref_bins.n_bins_actual is inconsistent with interior_edges.")
    if not is_const and ref_min == ref_max:
        raise DriftError("Non-constant ref_bins cannot have ref_min == ref_max.")
    if is_const and ref_min != ref_max:
        raise DriftError("Constant ref_bins must have ref_min == ref_max.")
    return {
        "is_constant": is_const,
        "constant_value": float(ref_bins.get("constant_value")) if is_const else None,
        "ref_min": ref_min,
        "ref_max": ref_max,
        "interior_edges": edges,
        "n_bins_requested": int(ref_bins.get("n_bins_requested", n_actual)),
        "n_bins_actual": n_actual,
        "bin_strategy": str(ref_bins.get("bin_strategy", "custom")),
    }


def compute_reference_bins(reference_values: object, *, n_bins: int = DEFAULT_PSI_BINS) -> dict[str, object]:
    """Compute reference-derived quantile bin edges with duplicate-edge collapsing.

    If a non-constant reference collapses to only 2 unique quantile endpoints (e.g. a
    skewed binary distribution), uses a deterministic midpoint split between the smallest
    and largest unique values so discrimination is retained instead of collapsing to 1 bin.
    """
    if isinstance(n_bins, bool) or not isinstance(n_bins, int) or n_bins < 2:
        raise DriftError("n_bins must be an integer >= 2.")
    ref = _validate_real_1d_array(reference_values, "reference_values")
    ref_min = float(np.min(ref))
    ref_max = float(np.max(ref))
    if ref_min == ref_max:
        return {
            "is_constant": True,
            "constant_value": ref_min,
            "ref_min": ref_min,
            "ref_max": ref_max,
            "interior_edges": [],
            "n_bins_requested": int(n_bins),
            "n_bins_actual": 1,
            "bin_strategy": "constant_reference",
        }

    quantiles = np.linspace(0.0, 1.0, num=n_bins + 1)
    edges = np.unique(np.quantile(ref, quantiles))
    interior = [float(v) for v in edges[1:-1]]
    bin_strategy = "quantile"

    # Non-constant reference collapsed to 2 endpoints (no interior edges) -> deterministic fallback.
    if not interior:
        unique_vals = np.unique(ref)
        low_u = float(unique_vals[0])
        high_u = float(unique_vals[-1])
        mid = (low_u + high_u) / 2.0
        if not (low_u < mid < high_u):
            mid = math.nextafter(high_u, -math.inf)
        # If there are >= 3 distinct values and midpoint lands cleanly between them, use it;
        # for binary {low_u, high_u}, mid splits low_u and high_u strictly into 2 separate bins.
        interior = [float(mid)]
        bin_strategy = "quantile_collapsed_midpoint_fallback"

    return {
        "is_constant": False,
        "constant_value": None,
        "ref_min": ref_min,
        "ref_max": ref_max,
        "interior_edges": interior,
        "n_bins_requested": int(n_bins),
        "n_bins_actual": len(interior) + 1,
        "bin_strategy": bin_strategy,
    }


def classify_psi_status(
    psi_value: float | None,
    *,
    warning_threshold: float = DEFAULT_PSI_WARNING,
    significant_threshold: float = DEFAULT_PSI_SIGNIFICANT,
) -> str:
    w, s = _validate_psi_thresholds(warning_threshold, significant_threshold)
    if psi_value is None:
        return "constant_value_shift"
    if isinstance(psi_value, bool) or not math.isfinite(psi_value) or psi_value < 0.0:
        raise DriftError(f"Invalid PSI value: {psi_value!r}.")
    if psi_value < w:
        return "stable"
    if psi_value < s:
        return "warning"
    return "significant_drift"


def compute_psi(
    reference_values: object,
    monitoring_values: object,
    *,
    ref_bins: Mapping[str, object] | None = None,
    n_bins: int = DEFAULT_PSI_BINS,
    eps: float = DEFAULT_PSI_EPS,
    warning_threshold: float = DEFAULT_PSI_WARNING,
    significant_threshold: float = DEFAULT_PSI_SIGNIFICANT,
) -> dict[str, object]:
    """Compute Population Stability Index (PSI) reusing reference-derived quantile bins."""
    if isinstance(eps, bool) or not isinstance(eps, (int, float)) or not math.isfinite(float(eps)) or float(eps) <= 0.0:
        raise DriftError("eps smoothing constant must be a finite positive float.")
    w_thr, s_thr = _validate_psi_thresholds(warning_threshold, significant_threshold)
    eps_f = float(eps)

    ref = _validate_real_1d_array(reference_values, "reference_values")
    mon = _validate_real_1d_array(monitoring_values, "monitoring_values")
    bins = _validate_ref_bins(ref_bins) if ref_bins is not None else compute_reference_bins(ref, n_bins=n_bins)

    ref_min = float(bins["ref_min"])  # type: ignore[arg-type]
    ref_max = float(bins["ref_max"])  # type: ignore[arg-type]
    below_count = int(np.sum(mon < ref_min))
    above_count = int(np.sum(mon > ref_max))
    oor_count = below_count + above_count

    if bool(bins["is_constant"]):
        const_val = float(bins["constant_value"])  # type: ignore[arg-type]
        psi_val: float | None = 0.0 if np.all(mon == const_val) else None
        return {
            "psi": psi_val,
            "status": classify_psi_status(psi_val, warning_threshold=w_thr, significant_threshold=s_thr),
            "is_constant_reference": True,
            "bin_strategy": str(bins["bin_strategy"]),
            "n_bins_actual": 1,
            "ref_count": int(len(ref)),
            "mon_count": int(len(mon)),
            "ref_bin_counts": [int(len(ref))],
            "mon_bin_counts": [int(np.sum(mon == const_val))],
            "below_ref_min_count": below_count,
            "above_ref_max_count": above_count,
            "out_of_range_count": oor_count,
            "out_of_range_fraction": oor_count / len(mon),
            "smoothing_eps": eps_f,
        }

    interior = [float(v) for v in bins["interior_edges"]]  # type: ignore[union-attr]
    full_edges = np.array([-np.inf, *interior, np.inf], dtype=np.float64)
    ref_counts, _ = np.histogram(ref, bins=full_edges)
    mon_counts, _ = np.histogram(mon, bins=full_edges)
    k = len(ref_counts)

    ref_props = ref_counts.astype(np.float64) / len(ref)
    mon_props = mon_counts.astype(np.float64) / len(mon)
    ref_smooth = (ref_props + eps_f) / (1.0 + eps_f * k)
    mon_smooth = (mon_props + eps_f) / (1.0 + eps_f * k)

    psi = float(np.sum((mon_smooth - ref_smooth) * np.log(mon_smooth / ref_smooth)))
    if not math.isfinite(psi):
        raise DriftError(f"Computed non-finite PSI: {psi!r}.")
    psi = max(0.0, psi)

    return {
        "psi": psi,
        "status": classify_psi_status(psi, warning_threshold=w_thr, significant_threshold=s_thr),
        "is_constant_reference": False,
        "bin_strategy": str(bins["bin_strategy"]),
        "n_bins_actual": k,
        "ref_count": int(len(ref)),
        "mon_count": int(len(mon)),
        "ref_bin_counts": [int(c) for c in ref_counts.tolist()],
        "mon_bin_counts": [int(c) for c in mon_counts.tolist()],
        "below_ref_min_count": below_count,
        "above_ref_max_count": above_count,
        "out_of_range_count": oor_count,
        "out_of_range_fraction": oor_count / len(mon),
        "smoothing_eps": eps_f,
    }


def compute_ks_two_sample(reference_values: object, monitoring_values: object) -> dict[str, object]:
    """Compute two-sample Kolmogorov-Smirnov statistic and p-value."""
    ref = _validate_real_1d_array(reference_values, "reference_values")
    mon = _validate_real_1d_array(monitoring_values, "monitoring_values")
    res = ks_2samp(ref, mon, alternative="two-sided", method="auto")
    stat = float(res.statistic)
    pval = float(res.pvalue)
    if not (math.isfinite(stat) and math.isfinite(pval)):
        raise DriftError("KS test produced non-finite output.")
    return {
        "ks_statistic": stat,
        "p_value": pval,
        "ref_count": int(len(ref)),
        "mon_count": int(len(mon)),
        "method": "scipy.stats.ks_2samp(alternative='two-sided', method='auto')",
    }


def benjamini_hochberg_adjust(p_values: Sequence[float]) -> list[float]:
    """Apply Benjamini-Hochberg FDR multiple-testing correction to a sequence of p-values."""
    m = len(p_values)
    if m == 0:
        return []
    arr = np.asarray(p_values, dtype=np.float64)
    if not np.all(np.isfinite(arr)) or np.any(arr < 0.0) or np.any(arr > 1.0):
        raise DriftError("p_values must be finite and within [0.0, 1.0].")
    order = np.argsort(arr)
    ranked_p = arr[order]
    adj_sorted = np.empty(m, dtype=np.float64)
    prev = 1.0
    for i in range(m - 1, -1, -1):
        val = min(prev, ranked_p[i] * m / (i + 1))
        adj_sorted[i] = val
        prev = val
    adj = np.empty(m, dtype=np.float64)
    adj[order] = np.clip(adj_sorted, 0.0, 1.0)
    return [float(v) for v in adj]


def build_chronological_windows(
    frame: pd.DataFrame,
    *,
    window_size: int = DEFAULT_WINDOW_SIZE,
) -> list[tuple[str, pd.DataFrame]]:
    """Split a chronologically ordered DataFrame into consecutive non-overlapping windows."""
    if isinstance(window_size, bool) or not isinstance(window_size, int) or window_size < 1:
        raise DriftError("window_size must be a positive integer.")
    if len(frame) == 0:
        raise DriftError("Monitoring frame must not be empty.")
    if "Time" in frame.columns:
        times = _validate_real_1d_array(frame["Time"].to_numpy(), "Time")
        if np.any(np.diff(times) < 0.0):
            raise DriftError("Monitoring frame violates non-decreasing chronological Time order.")
    windows: list[tuple[str, pd.DataFrame]] = []
    n = len(frame)
    for idx, start in enumerate(range(0, n, window_size), start=1):
        end = min(start + window_size, n)
        windows.append((f"window_{idx:02d}", frame.iloc[start:end].copy()))
    return windows


def _validate_scores_01(scores: np.ndarray, name: str) -> np.ndarray:
    arr = _validate_real_1d_array(scores, name)
    if np.any(arr < 0.0) or np.any(arr > 1.0):
        raise DriftError(f"{name} must lie within [0.0, 1.0].")
    return arr


def _tier_distribution(scores: np.ndarray, *, lower: float, upper: float) -> dict[str, object]:
    n = len(scores)
    low_cnt = int(np.sum(scores < lower))
    med_cnt = int(np.sum((scores >= lower) & (scores < upper)))
    high_cnt = int(np.sum(scores >= upper))
    combined = med_cnt + high_cnt
    return {
        "total_count": n,
        "LOW_count": low_cnt,
        "LOW_rate": low_cnt / n,
        "MEDIUM_count": med_cnt,
        "MEDIUM_rate": med_cnt / n,
        "HIGH_count": high_cnt,
        "HIGH_rate": high_cnt / n,
        "combined_alert_count": combined,
        "combined_alert_rate": combined / n,
        "combined_alerts_per_1000": (combined * 1000.0) / n,
    }


def _validate_feature_frame(frame: pd.DataFrame, name: str) -> pd.DataFrame:
    if len(frame) == 0:
        raise DriftError(f"{name} must not be empty.")
    missing = [col for col in MODEL_FEATURE_COLUMNS if col not in frame.columns]
    if missing:
        raise DriftError(f"{name} missing required feature columns: {missing}.")
    if "source_row_id" not in frame.columns:
        raise DriftError(f"{name} missing required source_row_id provenance column.")
    X = frame.loc[:, list(MODEL_FEATURE_COLUMNS)].copy()
    for col in MODEL_FEATURE_COLUMNS:
        _validate_real_1d_array(X[col].to_numpy(), f"{name}.{col}")
    times = X["Time"].to_numpy(dtype=np.float64)
    if np.any(np.diff(times) < 0.0):
        raise DriftError(f"{name} violates non-decreasing chronological Time order.")
    return X


def generate_historical_drift_report(
    *,
    train_df: pd.DataFrame,
    validation_df: pd.DataFrame,
    model: object,
    model_id: str,
    model_sha256: str,
    policy: Mapping[str, object],
    policy_sha256: str,
    dataset_sha256: str,
    window_size: int = DEFAULT_WINDOW_SIZE,
    n_bins: int = DEFAULT_PSI_BINS,
    eps: float = DEFAULT_PSI_EPS,
    warning_threshold: float = DEFAULT_PSI_WARNING,
    significant_threshold: float = DEFAULT_PSI_SIGNIFICANT,
    ks_alpha: float = DEFAULT_KS_ALPHA,
) -> dict[str, object]:
    """Compute genuine historical drift report (train reference vs chronological validation windows)."""
    t_start = time.perf_counter()
    if isinstance(ks_alpha, bool) or not isinstance(ks_alpha, (int, float)) or not (math.isfinite(float(ks_alpha)) and 0.0 < float(ks_alpha) < 1.0):
        raise DriftError("ks_alpha must be finite and strictly within (0.0, 1.0).")
    ks_alpha_f = float(ks_alpha)
    w_thr, s_thr = _validate_psi_thresholds(warning_threshold, significant_threshold)

    norm_model_sha = validate_sha256(model_sha256)
    norm_policy_sha = validate_sha256(policy_sha256)
    norm_dataset_sha = validate_sha256(dataset_sha256)

    lower = float(policy["lower_threshold"])  # type: ignore[arg-type]
    upper = float(policy["upper_threshold"])  # type: ignore[arg-type]
    fraud_idx = find_fraud_class_index(model, fraud_class=1)

    X_ref = _validate_feature_frame(train_df, "train_df")
    _validate_feature_frame(validation_df, "validation_df")
    if float(X_ref["Time"].iloc[-1]) > float(validation_df["Time"].iloc[0]):
        raise DriftError("Chronological separation violated: train max Time exceeds validation min Time.")

    ref_feature_bins: dict[str, dict[str, object]] = {
        col: compute_reference_bins(X_ref[col].to_numpy(dtype=np.float64), n_bins=n_bins)
        for col in MODEL_FEATURE_COLUMNS
    }

    ref_scores = _validate_scores_01(
        np.asarray(model.predict_proba(X_ref)[:, fraud_idx], dtype=np.float64),
        "reference_scores",
    )
    ref_score_bins = compute_reference_bins(ref_scores, n_bins=n_bins)
    ref_tiers = _tier_distribution(ref_scores, lower=lower, upper=upper)

    windows = build_chronological_windows(validation_df, window_size=window_size)
    window_reports: list[dict[str, object]] = []

    for win_id, win_df in windows:
        X_win = win_df.loc[:, list(MODEL_FEATURE_COLUMNS)].copy()
        feature_results: dict[str, dict[str, object]] = {}
        raw_pvals: list[float] = []
        feat_names = list(MODEL_FEATURE_COLUMNS)

        for col in feat_names:
            ref_vals = X_ref[col].to_numpy(dtype=np.float64)
            mon_vals = X_win[col].to_numpy(dtype=np.float64)
            psi_res = compute_psi(
                ref_vals,
                mon_vals,
                ref_bins=ref_feature_bins[col],
                eps=eps,
                warning_threshold=w_thr,
                significant_threshold=s_thr,
            )
            ks_res = compute_ks_two_sample(ref_vals, mon_vals)
            raw_pvals.append(float(ks_res["p_value"]))
            feature_results[col] = {
                "psi": psi_res,
                "ks": ks_res,
            }

        adj_pvals = benjamini_hochberg_adjust(raw_pvals)
        sig_count = 0
        warn_count = 0
        fdr_sig_count = 0
        for col, q_val in zip(feat_names, adj_pvals):
            ks_obj = feature_results[col]["ks"]
            ks_obj["bh_fdr_q_value"] = q_val
            ks_obj["fdr_significant"] = bool(q_val < ks_alpha_f)
            if q_val < ks_alpha_f:
                fdr_sig_count += 1
            st = feature_results[col]["psi"]["status"]
            if st in ("significant_drift", "constant_value_shift"):
                sig_count += 1
            elif st == "warning":
                warn_count += 1

        win_scores = _validate_scores_01(
            np.asarray(model.predict_proba(X_win)[:, fraud_idx], dtype=np.float64),
            f"{win_id}_scores",
        )
        score_psi = compute_psi(
            ref_scores,
            win_scores,
            ref_bins=ref_score_bins,
            eps=eps,
            warning_threshold=w_thr,
            significant_threshold=s_thr,
        )
        score_ks = compute_ks_two_sample(ref_scores, win_scores)
        score_ks["multiple_testing_note"] = (
            "Descriptive only; not included in the per-window 30-feature Benjamini-Hochberg FDR family."
        )
        win_tiers = _tier_distribution(win_scores, lower=lower, upper=upper)

        window_reports.append(
            {
                "window_id": win_id,
                "sample_count": int(len(win_df)),
                "source_row_start": int(win_df["source_row_id"].iloc[0]),
                "source_row_end": int(win_df["source_row_id"].iloc[-1]),
                "time_start": float(win_df["Time"].iloc[0]),
                "time_end": float(win_df["Time"].iloc[-1]),
                "summary_counts": {
                    "psi_stable_features": int(len(feat_names) - warn_count - sig_count),
                    "psi_warning_features": int(warn_count),
                    "psi_significant_features": int(sig_count),
                    "ks_bh_fdr_significant_features": int(fdr_sig_count),
                },
                "score_drift": {
                    "psi": score_psi,
                    "ks": score_ks,
                    "ref_mean_score": float(np.mean(ref_scores)),
                    "win_mean_score": float(np.mean(win_scores)),
                },
                "risk_tier_distribution": win_tiers,
                "alert_rate_delta_vs_ref": float(
                    float(win_tiers["combined_alert_rate"]) - float(ref_tiers["combined_alert_rate"])
                ),
                "features": feature_results,
            }
        )

    duration_sec = time.perf_counter() - t_start
    return {
        "schema_version": DRIFT_SCHEMA_VERSION,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "report_type": "historical_validation_replay_not_live_production_monitoring",
        "dataset_sha256": norm_dataset_sha,
        "model_id": model_id,
        "model_sha256": norm_model_sha,
        "policy_version": str(policy["policy_version"]),
        "policy_sha256": norm_policy_sha,
        "test_data_used": False,
        "class_labels_used_in_model_inputs": False,
        "reference_definition": {
            "split": "train",
            "sample_count": int(len(train_df)),
            "source_row_start": int(train_df["source_row_id"].iloc[0]),
            "source_row_end": int(train_df["source_row_id"].iloc[-1]),
            "time_start": float(train_df["Time"].iloc[0]),
            "time_end": float(train_df["Time"].iloc[-1]),
            "risk_tier_distribution": ref_tiers,
            "feature_bins": ref_feature_bins,
            "score_bins": ref_score_bins,
        },
        "drift_configuration": {
            "window_size": int(window_size),
            "window_count": len(window_reports),
            "psi_bins_requested": int(n_bins),
            "psi_smoothing_eps": float(eps),
            "psi_warning_threshold": w_thr,
            "psi_significant_threshold": s_thr,
            "ks_multiple_testing_correction": "Benjamini-Hochberg FDR (per-window across 30 feature tests only)",
            "ks_alpha": ks_alpha_f,
        },
        "computation_duration_seconds": float(duration_sec),
        "windows": window_reports,
        "warnings_and_limitations": [
            "Historical validation replay only; NOT live production monitoring.",
            "Elapsed Time has expected chronology-driven distribution shift between train and later validation windows; Time is retained unaltered in monitoring and model inputs.",
            "PSI thresholds (0.10 / 0.25) are heuristic starting points, not universally validated cutoffs.",
            "With large sample sizes (n=10000), tiny shifts yield very small KS p-values; interpret ks_statistic effect size separately from p-value.",
            "Benjamini-Hochberg FDR correction applies per window across the 30 feature tests; score KS is descriptive only.",
            "Feature or score drift does NOT prove concept drift or model performance degradation.",
            "Derived from ULB/Worldline dataset; local-only project policy applies (not cleared for redistribution).",
        ],
    }
