"""Configurable, versioned three-tier risk policy and validation-only selection (M8)."""

from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from fractions import Fraction
from typing import Mapping

import numpy as np

from datastack.contracts import validate_sha256
from datastack.explainability import EXPLAINED_CLASS, SCORE_TYPE
from datastack.ml_baseline import validate_threshold
from datastack.ml_data import MODEL_FEATURE_COLUMNS

POLICY_SCHEMA_VERSION = "1.0"
POLICY_VERSION = "m8-v1.0"
SUPPORTED_POLICY_VERSIONS: frozenset[str] = frozenset({POLICY_VERSION})
SUPPORTED_MODEL_FAMILIES: frozenset[str] = frozenset({"random_forest"})

DEFAULT_MIN_HIGH_PRECISION = 0.80
DEFAULT_MAX_COMBINED_ALERT_RATE = 0.005

SUPPORTED_SCORE_TYPES: frozenset[str] = frozenset(
    {
        SCORE_TYPE,
        "uncalibrated_supervised_probability",
    }
)

RISK_TIER_RECOMMENDATIONS: dict[str, str] = {
    "LOW": "ALLOW_RECOMMENDATION",
    "MEDIUM": "MANUAL_REVIEW",
    "HIGH": "PRIORITY_ESCALATION",
}

BOUNDARY_OPERATORS: dict[str, str] = {
    "LOW": "score < lower_threshold",
    "MEDIUM": "lower_threshold <= score < upper_threshold",
    "HIGH": "score >= upper_threshold",
}

REQUIRED_POLICY_FIELDS: frozenset[str] = frozenset(
    {
        "policy_schema_version",
        "policy_version",
        "created_at_utc",
        "model_family",
        "model_id",
        "model_sha256",
        "dataset_sha256",
        "feature_columns",
        "score_type",
        "explained_class",
        "lower_threshold",
        "upper_threshold",
        "boundary_operators",
        "risk_tiers",
        "operational_targets",
        "selection_objective",
        "validation_metrics",
        "constraint_status",
        "limitations",
    }
)


class RiskPolicyError(ValueError):
    """Raised when risk policy configuration, validation, or loading fails closed."""


def _reject_duplicate_json_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise RiskPolicyError(f"Duplicate JSON key detected in policy: {key!r}.")
        result[key] = value
    return result


def parse_strict_policy_json(raw_text: str) -> dict[str, object]:
    """Parse JSON rejecting duplicate keys and non-standard NaN/Infinity literals."""
    def _reject_constant(token: str) -> None:
        raise RiskPolicyError(f"Invalid non-finite JSON numeric constant: {token!r}.")

    try:
        parsed = json.loads(
            raw_text,
            object_pairs_hook=_reject_duplicate_json_keys,
            parse_constant=_reject_constant,
        )
    except json.JSONDecodeError as exc:
        raise RiskPolicyError(f"Malformed policy JSON: {exc}") from exc
    if not isinstance(parsed, dict):
        raise RiskPolicyError("Policy JSON root must be an object.")
    return parsed


def validate_threshold_pair(lower_threshold: object, upper_threshold: object) -> tuple[float, float]:
    """Enforce finite, non-boolean thresholds with strict ordering 0 <= L < H <= 1."""
    try:
        lower = validate_threshold(lower_threshold)
        upper = validate_threshold(upper_threshold)
    except ValueError as exc:
        raise RiskPolicyError(f"Invalid risk policy threshold: {exc}") from exc
    if not (lower < upper):
        raise RiskPolicyError(
            f"Thresholds must satisfy 0.0 <= lower < upper <= 1.0; got lower={lower!r}, upper={upper!r}."
        )
    return lower, upper


def classify_risk_score(
    score: object,
    *,
    lower_threshold: float,
    upper_threshold: float,
) -> dict[str, object]:
    """Classify one uncalibrated score into an advisory risk tier (fail-closed on bad inputs)."""
    lower, upper = validate_threshold_pair(lower_threshold, upper_threshold)
    try:
        s_val = validate_threshold(score)
    except ValueError as exc:
        raise RiskPolicyError(f"Invalid model score for risk classification: {exc}") from exc

    if s_val < lower:
        tier = "LOW"
    elif s_val < upper:
        tier = "MEDIUM"
    else:
        tier = "HIGH"

    return {
        "model_score": s_val,
        "risk_tier": tier,
        "recommendation": RISK_TIER_RECOMMENDATIONS[tier],
        "advisory_only": True,
        "lower_threshold": lower,
        "upper_threshold": upper,
        "score_note": "uncalibrated_experimental_score_not_calibrated_probability",
    }


def _validate_policy_inputs(
    y_val: np.ndarray,
    val_scores: np.ndarray,
    min_high_precision: float,
    max_combined_alert_rate: float,
) -> tuple[np.ndarray, np.ndarray, Fraction, Fraction]:
    y_raw = np.asarray(y_val)
    if y_raw.ndim != 1 or len(y_raw) == 0:
        raise RiskPolicyError("y_val must be a non-empty 1D array.")
    if y_raw.dtype == np.bool_ or not np.issubdtype(y_raw.dtype, np.integer):
        raise RiskPolicyError(f"y_val must have integer binary dtype; got {y_raw.dtype}.")
    y_arr = y_raw.astype(np.int64, copy=False)
    if set(np.unique(y_arr).tolist()) != {0, 1}:
        raise RiskPolicyError("y_val must contain both binary classes {0, 1}.")

    s_raw = np.asarray(val_scores)
    if s_raw.ndim != 1 or s_raw.shape != y_arr.shape:
        raise RiskPolicyError("val_scores must be a 1D array matching y_val length.")
    if s_raw.dtype == np.bool_ or not np.issubdtype(s_raw.dtype, np.number) or np.issubdtype(s_raw.dtype, np.complexfloating):
        raise RiskPolicyError(f"val_scores must have real numeric dtype; got {s_raw.dtype}.")
    s_arr = s_raw.astype(np.float64, copy=False)
    if not np.all(np.isfinite(s_arr)) or np.any(s_arr < 0.0) or np.any(s_arr > 1.0):
        raise RiskPolicyError("val_scores must be finite and within [0.0, 1.0].")

    try:
        hp = validate_threshold(min_high_precision)
        ar = validate_threshold(max_combined_alert_rate)
    except ValueError as exc:
        raise RiskPolicyError(f"Invalid operational target: {exc}") from exc
    if hp <= 0.0 or ar <= 0.0:
        raise RiskPolicyError("Operational targets min_high_precision and max_combined_alert_rate must be > 0.")

    return y_arr, s_arr, Fraction(str(hp)), Fraction(str(ar))


def evaluate_policy_thresholds(
    y_val: np.ndarray,
    val_scores: np.ndarray,
    *,
    lower_threshold: float,
    upper_threshold: float,
    min_high_precision: float = DEFAULT_MIN_HIGH_PRECISION,
    max_combined_alert_rate: float = DEFAULT_MAX_COMBINED_ALERT_RATE,
) -> dict[str, object]:
    """Compute exact integer per-tier validation counts and constraint satisfaction status."""
    lower, upper = validate_threshold_pair(lower_threshold, upper_threshold)
    y_arr, s_arr, min_hp_frac, max_ar_frac = _validate_policy_inputs(
        y_val,
        val_scores,
        min_high_precision,
        max_combined_alert_rate,
    )
    n_total = len(y_arr)
    total_fraud = int(np.sum(y_arr == 1))

    low_mask = s_arr < lower
    med_mask = (s_arr >= lower) & (s_arr < upper)
    high_mask = s_arr >= upper

    def _tier_stats(mask: np.ndarray) -> dict[str, object]:
        cnt = int(np.sum(mask))
        fraud = int(np.sum(y_arr[mask] == 1))
        legit = cnt - fraud
        return {
            "transaction_count": cnt,
            "fraud_count": fraud,
            "legitimate_count": legit,
            "fraud_prevalence": (fraud / cnt) if cnt > 0 else None,
        }

    low_stats = _tier_stats(low_mask)
    med_stats = _tier_stats(med_mask)
    high_stats = _tier_stats(high_mask)

    high_cnt = int(high_stats["transaction_count"])
    high_tp = int(high_stats["fraud_count"])
    med_cnt = int(med_stats["transaction_count"])
    med_tp = int(med_stats["fraud_count"])
    low_fn = int(low_stats["fraud_count"])

    if int(low_stats["transaction_count"]) + med_cnt + high_cnt != n_total:
        raise RiskPolicyError("Tier transaction count reconciliation failed.")
    if low_fn + med_tp + high_tp != total_fraud:
        raise RiskPolicyError("Tier fraud count reconciliation failed.")

    combined_alerts = med_cnt + high_cnt
    combined_tp = med_tp + high_tp
    max_alerts_allowed = int(Fraction(n_total, 1) * max_ar_frac)

    high_precision_met = (high_cnt > 0) and (Fraction(high_tp, high_cnt) >= min_hp_frac)
    alert_rate_met = Fraction(combined_alerts, n_total) <= max_ar_frac

    return {
        "validation_count": n_total,
        "validation_fraud_total": total_fraud,
        "max_combined_alerts_allowed": max_alerts_allowed,
        "tiers": {
            "LOW": low_stats,
            "MEDIUM": med_stats,
            "HIGH": high_stats,
        },
        "high_precision": (high_tp / high_cnt) if high_cnt > 0 else None,
        "high_recall": high_tp / total_fraud,
        "combined_alert_count": combined_alerts,
        "combined_alert_rate": combined_alerts / n_total,
        "combined_alerts_per_1000": (combined_alerts * 1000.0) / n_total,
        "combined_precision": (combined_tp / combined_alerts) if combined_alerts > 0 else None,
        "combined_recall": combined_tp / total_fraud,
        "missed_fraud_in_low": low_fn,
        "high_precision_target_met": bool(high_precision_met),
        "alert_rate_target_met": bool(alert_rate_met),
        "constraints_satisfied": bool(high_precision_met and alert_rate_met),
    }


def select_validation_risk_thresholds(
    y_val: np.ndarray,
    val_scores: np.ndarray,
    *,
    min_high_precision: float = DEFAULT_MIN_HIGH_PRECISION,
    max_combined_alert_rate: float = DEFAULT_MAX_COMBINED_ALERT_RATE,
) -> dict[str, object]:
    """Select optimal (L, H) thresholds from validation scores in O(N log N) without splitting ties.

    Supports both non-empty MEDIUM tiers and empty MEDIUM tiers (by placing L at the largest
    representable float strictly below H that lies strictly above the next lower observed score).

    Selection priority:
    1. Satisfy both constraints (exact Fraction arithmetic; non-empty HIGH required).
    2. Maximize combined fraud recall (MEDIUM + HIGH).
    3. Maximize HIGH-tier fraud recall.
    4. Minimize total alerts (MEDIUM + HIGH).
    5. Deterministic tie-break: highest H, then highest L.
    """
    y_arr, s_arr, min_hp_frac, max_ar_frac = _validate_policy_inputs(
        y_val,
        val_scores,
        min_high_precision,
        max_combined_alert_rate,
    )
    n_total = len(y_arr)
    max_alerts_allowed = int(Fraction(n_total, 1) * max_ar_frac)

    # Sort descending and aggregate tied unique scores so equal-score rows are never split.
    order = np.argsort(-s_arr, kind="mergesort")
    s_desc = s_arr[order]
    y_desc = y_arr[order]

    unique_desc: list[float] = []
    cum_total: list[int] = []
    cum_fraud: list[int] = []
    running_total = 0
    running_fraud = 0
    i = 0
    while i < n_total:
        score_val = float(s_desc[i])
        j = i
        group_fraud = 0
        while j < n_total and float(s_desc[j]) == score_val:
            group_fraud += int(y_desc[j] == 1)
            j += 1
        running_total += j - i
        running_fraud += group_fraud
        unique_desc.append(score_val)
        cum_total.append(running_total)
        cum_fraud.append(running_fraud)
        i = j

    # Determine largest unique-score index l_max within the exact combined alert budget.
    l_max = -1
    for idx, cnt in enumerate(cum_total):
        if Fraction(cnt, n_total) <= max_ar_frac:
            l_max = idx
        else:
            break

    # Precompute the smallest index l_opt achieving maximum feasible combined fraud recall.
    best_combined_fraud_possible = cum_fraud[l_max] if l_max >= 0 else 0
    l_opt = 0
    if l_max >= 0:
        for idx in range(l_max + 1):
            if cum_fraud[idx] == best_combined_fraud_possible:
                l_opt = idx
                break

    # O(U) scan over valid upper-boundary indices h <= l_max (overall O(N log N) including sort).
    # Evaluates both empty-MEDIUM (L strictly below H, above next lower score) and non-empty-MEDIUM.
    best_key: tuple[int, int, int, float, float] | None = None
    best_pair: tuple[float, float] | None = None

    for h in range(l_max + 1):
        high_cnt = cum_total[h]
        high_tp = cum_fraud[h]
        if high_cnt <= 0:
            continue
        if Fraction(high_tp, high_cnt) < min_hp_frac:
            continue

        upper_cand = unique_desc[h]

        # Candidate A: empty MEDIUM tier (strictly L < H, no observed score in [L, H)).
        if upper_cand > 0.0:
            empty_lower = math.nextafter(upper_cand, -math.inf)
            has_next_lower = (h + 1) < len(unique_desc)
            if (not has_next_lower and empty_lower >= 0.0) or (
                has_next_lower and empty_lower > unique_desc[h + 1] and empty_lower >= 0.0
            ):
                key_empty = (cum_fraud[h], high_tp, -cum_total[h], upper_cand, empty_lower)
                if best_key is None or key_empty > best_key:
                    best_key = key_empty
                    best_pair = (empty_lower, upper_cand)

        # Candidate B: non-empty MEDIUM tier (requires h < l_max).
        if h < l_max:
            l_idx = l_opt if l_opt > h else (h + 1)
            lower_cand = unique_desc[l_idx]
            if 0.0 <= lower_cand < upper_cand <= 1.0:
                key_med = (cum_fraud[l_idx], high_tp, -cum_total[l_idx], upper_cand, lower_cand)
                if best_key is None or key_med > best_key:
                    best_key = key_med
                    best_pair = (lower_cand, upper_cand)

    if best_pair is None:
        # Compute diagnostic best achievable precision / alert info without relaxing targets.
        best_hp_observed = 0.0
        best_hp_threshold: float | None = None
        for h in range(len(unique_desc)):
            if cum_total[h] > 0:
                prec = cum_fraud[h] / cum_total[h]
                if prec > best_hp_observed:
                    best_hp_observed = prec
                    best_hp_threshold = unique_desc[h]
        return {
            "feasible": False,
            "constraints_satisfied": False,
            "reason": "No observed (L, H) threshold pair satisfies both operational targets simultaneously.",
            "operational_targets": {
                "min_high_precision": float(min_high_precision),
                "max_combined_alert_rate": float(max_combined_alert_rate),
                "max_combined_alerts_allowed": max_alerts_allowed,
            },
            "diagnostics": {
                "unique_validation_scores": len(unique_desc),
                "max_feasible_alert_index": l_max,
                "max_combined_fraud_within_budget": best_combined_fraud_possible if l_max >= 0 else 0,
                "highest_observed_high_precision": best_hp_observed,
                "highest_precision_upper_threshold": best_hp_threshold,
            },
        }

    lower_sel, upper_sel = best_pair
    metrics = evaluate_policy_thresholds(
        y_arr,
        s_arr,
        lower_threshold=lower_sel,
        upper_threshold=upper_sel,
        min_high_precision=min_high_precision,
        max_combined_alert_rate=max_combined_alert_rate,
    )
    return {
        "feasible": True,
        "constraints_satisfied": bool(metrics["constraints_satisfied"]),
        "lower_threshold": lower_sel,
        "upper_threshold": upper_sel,
        "unique_validation_scores": len(unique_desc),
        "operational_targets": {
            "min_high_precision": float(min_high_precision),
            "max_combined_alert_rate": float(max_combined_alert_rate),
            "max_combined_alerts_allowed": max_alerts_allowed,
        },
        "validation_metrics": metrics,
    }


def build_policy_document(
    *,
    selection_result: Mapping[str, object],
    model_family: str,
    model_id: str,
    model_sha256: str,
    dataset_sha256: str,
    policy_version: str = POLICY_VERSION,
    score_type: str = SCORE_TYPE,
) -> dict[str, object]:
    """Build a versioned, validated risk policy document from a feasible selection result."""
    if not selection_result.get("feasible") or not selection_result.get("constraints_satisfied"):
        raise RiskPolicyError(
            "Cannot build an active compliant risk policy when operational constraints are unattainable."
        )
    lower, upper = validate_threshold_pair(
        selection_result["lower_threshold"],
        selection_result["upper_threshold"],
    )
    val_metrics = selection_result["validation_metrics"]
    if not isinstance(val_metrics, dict):
        raise RiskPolicyError("selection_result missing validation_metrics dict.")

    policy: dict[str, object] = {
        "policy_schema_version": POLICY_SCHEMA_VERSION,
        "policy_version": policy_version,
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "model_family": model_family,
        "model_id": model_id,
        "model_sha256": validate_sha256(model_sha256),
        "dataset_sha256": validate_sha256(dataset_sha256),
        "feature_columns": list(MODEL_FEATURE_COLUMNS),
        "score_type": score_type,
        "explained_class": EXPLAINED_CLASS,
        "lower_threshold": lower,
        "upper_threshold": upper,
        "boundary_operators": dict(BOUNDARY_OPERATORS),
        "risk_tiers": dict(RISK_TIER_RECOMMENDATIONS),
        "operational_targets": selection_result["operational_targets"],
        "selection_objective": {
            "split": "validation_only",
            "algorithm": "O(N_log_N)_unique_score_cumulative_scan_no_tie_splitting",
            "priority": [
                "satisfy_min_high_precision_and_max_combined_alert_rate_exact_fraction",
                "maximize_combined_fraud_recall_medium_plus_high",
                "maximize_high_tier_fraud_recall",
                "minimize_total_alerts_medium_plus_high",
                "highest_upper_threshold_then_highest_lower_threshold",
            ],
            "test_data_used": False,
        },
        "validation_metrics": val_metrics,
        "constraint_status": {
            "feasible": True,
            "constraints_satisfied": True,
            "high_precision_target_met": bool(val_metrics["high_precision_target_met"]),
            "alert_rate_target_met": bool(val_metrics["alert_rate_target_met"]),
        },
        "limitations": [
            "Advisory analyst review policy only; executes no financial actions.",
            "Thresholds derived from validation split of a two-day historical PCA dataset; not certified banking policy.",
            "Uncalibrated Random Forest predict_proba scores are not calibrated probabilities of real-world fraud.",
            "Separate from the M7 binary classification threshold.",
        ],
    }
    validate_policy_document(policy, expected_model_sha256=model_sha256)
    return policy


def _require_nonneg_int(value: object, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise RiskPolicyError(f"Policy field '{name}' must be a nonnegative integer; got {value!r}.")
    return value


def _require_strict_bool_true(value: object, name: str) -> bool:
    if not isinstance(value, bool) or value is not True:
        raise RiskPolicyError(f"Policy field '{name}' must be strict boolean True; got {value!r}.")
    return True


def _require_close_float(actual: object, expected: float, name: str) -> None:
    if isinstance(actual, bool) or not isinstance(actual, (int, float)):
        raise RiskPolicyError(f"Policy metric '{name}' must be numeric; got {actual!r}.")
    val = float(actual)
    if not math.isfinite(val) or not math.isclose(val, expected, rel_tol=1e-12, abs_tol=1e-12):
        raise RiskPolicyError(f"Policy metric '{name}' inconsistent: recorded={val!r}, expected={expected!r}.")


def validate_policy_document(
    policy: Mapping[str, object],
    *,
    expected_model_sha256: str | None = None,
    expected_dataset_sha256: str | None = None,
) -> dict[str, object]:
    """Strictly validate a loaded risk policy dict (fail closed on any mismatch)."""
    if not isinstance(policy, Mapping):
        raise RiskPolicyError("Policy document must be a mapping.")
    missing = sorted(REQUIRED_POLICY_FIELDS - set(policy.keys()))
    if missing:
        raise RiskPolicyError(f"Policy missing required fields: {missing}.")

    if policy["policy_schema_version"] != POLICY_SCHEMA_VERSION:
        raise RiskPolicyError(
            f"Unsupported policy_schema_version: {policy['policy_schema_version']!r}."
        )
    if not isinstance(policy["policy_version"], str) or policy["policy_version"] not in SUPPORTED_POLICY_VERSIONS:
        raise RiskPolicyError(f"Unsupported policy_version: {policy['policy_version']!r}.")

    created_raw = policy["created_at_utc"]
    if not isinstance(created_raw, str) or not created_raw.strip():
        raise RiskPolicyError("created_at_utc must be a non-empty ISO-8601 UTC string.")
    try:
        parsed_dt = datetime.fromisoformat(created_raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise RiskPolicyError(f"Invalid created_at_utc timestamp: {created_raw!r}.") from exc
    if parsed_dt.tzinfo is None or parsed_dt.utcoffset() != timezone.utc.utcoffset(parsed_dt):
        raise RiskPolicyError(f"created_at_utc must be UTC-aware: {created_raw!r}.")

    if policy["model_family"] not in SUPPORTED_MODEL_FAMILIES:
        raise RiskPolicyError(f"Unsupported model_family: {policy['model_family']!r}.")
    if not isinstance(policy["model_id"], str) or not policy["model_id"].strip():
        raise RiskPolicyError("model_id must be a non-empty string.")

    try:
        model_sha = validate_sha256(policy["model_sha256"])
        dataset_sha = validate_sha256(policy["dataset_sha256"])
    except ValueError as exc:
        raise RiskPolicyError(f"Invalid SHA-256 checksum in policy: {exc}") from exc

    if expected_model_sha256 is not None:
        exp_sha = validate_sha256(expected_model_sha256)
        if model_sha != exp_sha:
            raise RiskPolicyError(
                f"Policy model_sha256 mismatch: expected {exp_sha}, got {model_sha}."
            )
    if expected_dataset_sha256 is not None:
        exp_ds_sha = validate_sha256(expected_dataset_sha256)
        if dataset_sha != exp_ds_sha:
            raise RiskPolicyError(
                f"Policy dataset_sha256 mismatch: expected {exp_ds_sha}, got {dataset_sha}."
            )

    feat_cols = policy["feature_columns"]
    if not isinstance(feat_cols, list) or not all(isinstance(c, str) for c in feat_cols) or tuple(feat_cols) != MODEL_FEATURE_COLUMNS:
        raise RiskPolicyError("Policy feature_columns do not match approved MODEL_FEATURE_COLUMNS order.")
    if policy["score_type"] not in SUPPORTED_SCORE_TYPES:
        raise RiskPolicyError(f"Unsupported policy score_type: {policy['score_type']!r}.")
    if isinstance(policy["explained_class"], bool) or not isinstance(policy["explained_class"], int) or policy["explained_class"] != EXPLAINED_CLASS:
        raise RiskPolicyError(f"Policy explained_class must be strict integer {EXPLAINED_CLASS}.")

    validate_threshold_pair(policy["lower_threshold"], policy["upper_threshold"])

    if policy["risk_tiers"] != RISK_TIER_RECOMMENDATIONS:
        raise RiskPolicyError(f"Unexpected risk_tiers mapping: {policy['risk_tiers']!r}.")
    if policy["boundary_operators"] != BOUNDARY_OPERATORS:
        raise RiskPolicyError(f"Unexpected boundary_operators mapping: {policy['boundary_operators']!r}.")

    limitations = policy["limitations"]
    if not isinstance(limitations, list) or not limitations or not all(isinstance(item, str) and item.strip() for item in limitations):
        raise RiskPolicyError("Policy limitations must be a non-empty list of non-empty strings.")

    sel_obj = policy["selection_objective"]
    if not isinstance(sel_obj, dict):
        raise RiskPolicyError("selection_objective must be a dict.")
    if sel_obj.get("split") != "validation_only":
        raise RiskPolicyError("selection_objective.split must be 'validation_only'.")
    if not isinstance(sel_obj.get("test_data_used"), bool) or sel_obj.get("test_data_used") is not False:
        raise RiskPolicyError("selection_objective.test_data_used must be strict boolean False.")

    targets = policy["operational_targets"]
    if not isinstance(targets, dict):
        raise RiskPolicyError("operational_targets must be a dict.")
    try:
        min_hp = validate_threshold(targets.get("min_high_precision"))
        max_ar = validate_threshold(targets.get("max_combined_alert_rate"))
    except ValueError as exc:
        raise RiskPolicyError(f"Invalid operational target range: {exc}") from exc
    if min_hp <= 0.0 or max_ar <= 0.0:
        raise RiskPolicyError("Operational targets must be strictly positive.")
    max_alerts_target = _require_nonneg_int(targets.get("max_combined_alerts_allowed"), "operational_targets.max_combined_alerts_allowed")

    vm = policy["validation_metrics"]
    if not isinstance(vm, dict):
        raise RiskPolicyError("validation_metrics must be a dict.")
    val_count = _require_nonneg_int(vm.get("validation_count"), "validation_metrics.validation_count")
    val_fraud_total = _require_nonneg_int(vm.get("validation_fraud_total"), "validation_metrics.validation_fraud_total")
    if val_count <= 0 or val_fraud_total <= 0 or val_fraud_total >= val_count:
        raise RiskPolicyError("validation_metrics must contain positive counts for both classes.")
    vm_max_alerts = _require_nonneg_int(vm.get("max_combined_alerts_allowed"), "validation_metrics.max_combined_alerts_allowed")

    min_hp_frac = Fraction(str(min_hp))
    max_ar_frac = Fraction(str(max_ar))
    expected_max_alerts = int(Fraction(val_count, 1) * max_ar_frac)
    if max_alerts_target != expected_max_alerts or vm_max_alerts != expected_max_alerts:
        raise RiskPolicyError("max_combined_alerts_allowed inconsistent with validation_count and max_combined_alert_rate.")

    tiers = vm.get("tiers")
    if not isinstance(tiers, dict) or set(tiers.keys()) != {"LOW", "MEDIUM", "HIGH"}:
        raise RiskPolicyError("validation_metrics.tiers must contain exactly LOW, MEDIUM, and HIGH.")

    parsed_tiers: dict[str, tuple[int, int]] = {}
    for tier_name in ("LOW", "MEDIUM", "HIGH"):
        t_obj = tiers[tier_name]
        if not isinstance(t_obj, dict):
            raise RiskPolicyError(f"Tier '{tier_name}' must be a dict.")
        t_cnt = _require_nonneg_int(t_obj.get("transaction_count"), f"tiers.{tier_name}.transaction_count")
        t_fraud = _require_nonneg_int(t_obj.get("fraud_count"), f"tiers.{tier_name}.fraud_count")
        t_legit = _require_nonneg_int(t_obj.get("legitimate_count"), f"tiers.{tier_name}.legitimate_count")
        if t_fraud + t_legit != t_cnt:
            raise RiskPolicyError(f"Tier '{tier_name}' counts do not reconcile (fraud + legit != transaction_count).")
        prev = t_obj.get("fraud_prevalence")
        if t_cnt == 0:
            if prev is not None:
                raise RiskPolicyError(f"Empty tier '{tier_name}' must have fraud_prevalence=None.")
        else:
            _require_close_float(prev, t_fraud / t_cnt, f"tiers.{tier_name}.fraud_prevalence")
        parsed_tiers[tier_name] = (t_cnt, t_fraud)

    low_cnt, low_fraud = parsed_tiers["LOW"]
    med_cnt, med_fraud = parsed_tiers["MEDIUM"]
    high_cnt, high_fraud = parsed_tiers["HIGH"]
    if low_cnt + med_cnt + high_cnt != val_count:
        raise RiskPolicyError("Tier transaction counts do not reconcile to validation_count.")
    if low_fraud + med_fraud + high_fraud != val_fraud_total:
        raise RiskPolicyError("Tier fraud counts do not reconcile to validation_fraud_total.")
    if high_cnt == 0:
        raise RiskPolicyError("HIGH tier must be non-empty for a compliant risk policy.")

    combined_alerts = med_cnt + high_cnt
    combined_fraud = med_fraud + high_fraud
    if _require_nonneg_int(vm.get("combined_alert_count"), "validation_metrics.combined_alert_count") != combined_alerts:
        raise RiskPolicyError("combined_alert_count inconsistent with MEDIUM + HIGH transaction counts.")
    if _require_nonneg_int(vm.get("missed_fraud_in_low"), "validation_metrics.missed_fraud_in_low") != low_fraud:
        raise RiskPolicyError("missed_fraud_in_low inconsistent with LOW fraud count.")

    _require_close_float(vm.get("high_precision"), high_fraud / high_cnt, "high_precision")
    _require_close_float(vm.get("high_recall"), high_fraud / val_fraud_total, "high_recall")
    _require_close_float(vm.get("combined_alert_rate"), combined_alerts / val_count, "combined_alert_rate")
    _require_close_float(vm.get("combined_alerts_per_1000"), (combined_alerts * 1000.0) / val_count, "combined_alerts_per_1000")
    _require_close_float(vm.get("combined_precision"), (combined_fraud / combined_alerts) if combined_alerts > 0 else 0.0, "combined_precision")
    _require_close_float(vm.get("combined_recall"), combined_fraud / val_fraud_total, "combined_recall")

    if Fraction(high_fraud, high_cnt) < min_hp_frac:
        raise RiskPolicyError("Recorded HIGH tier counts do not genuinely meet min_high_precision.")
    if Fraction(combined_alerts, val_count) > max_ar_frac:
        raise RiskPolicyError("Recorded alert counts exceed max_combined_alert_rate.")

    for flag in ("high_precision_target_met", "alert_rate_target_met", "constraints_satisfied"):
        _require_strict_bool_true(vm.get(flag), f"validation_metrics.{flag}")

    constraint_status = policy["constraint_status"]
    if not isinstance(constraint_status, dict):
        raise RiskPolicyError("constraint_status must be a dict.")
    for flag in ("feasible", "constraints_satisfied", "high_precision_target_met", "alert_rate_target_met"):
        _require_strict_bool_true(constraint_status.get(flag), f"constraint_status.{flag}")

    return dict(policy)
