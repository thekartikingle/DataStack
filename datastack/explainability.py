"""SHAP TreeExplainer local and global explainability for verified tree models (M8)."""

from __future__ import annotations

import math
import time
from typing import Mapping, Sequence

import numpy as np
import pandas as pd

from datastack.contracts import validate_sha256
from datastack.ml_data import FORBIDDEN_FEATURE_COLUMNS, MODEL_FEATURE_COLUMNS, validate_inference_features

EXPLANATION_METHOD = "shap.TreeExplainer"
FEATURE_PERTURBATION = "tree_path_dependent"
MODEL_OUTPUT = "raw"
OUTPUT_SPACE = "predict_proba_class_1_uncalibrated"
SCORE_TYPE = "uncalibrated_random_forest_predict_proba"
EXPLAINED_CLASS = 1
DEFAULT_ADDITIVITY_TOLERANCE = 1e-6
DEFAULT_GLOBAL_SAMPLE_SIZE = 500
MAX_GLOBAL_SAMPLE_SIZE = 500
DEFAULT_GLOBAL_SEED = 42


class ExplainabilityError(ValueError):
    """Raised when SHAP explanation generation, shape validation, or additivity fails."""


def _import_shap():
    import shap  # local import so unit tests or non-SHAP CLIs stay lightweight

    return shap


def find_fraud_class_index(model: object, *, fraud_class: int = EXPLAINED_CLASS) -> int:
    """Confirm model.classes_ is binary {0, 1} and return the exact index of Class=1."""
    classes_attr = getattr(model, "classes_", None)
    if classes_attr is None:
        raise ExplainabilityError("Model does not expose classes_ attribute.")
    classes_raw = np.asarray(classes_attr)
    if classes_raw.ndim != 1 or len(classes_raw) != 2:
        raise ExplainabilityError(f"Expected binary classes_ of length 2; got shape {classes_raw.shape}.")
    if classes_raw.dtype == np.bool_ or not np.issubdtype(classes_raw.dtype, np.integer):
        raise ExplainabilityError(f"Expected integer classes_ dtype; got {classes_raw.dtype}.")
    classes_list = [int(v) for v in classes_raw.tolist()]
    if set(classes_list) != {0, 1}:
        raise ExplainabilityError(f"Expected binary classes {{0, 1}}; got {classes_list}.")
    return classes_list.index(int(fraud_class))


def _validate_feature_frame(X: pd.DataFrame) -> pd.DataFrame:
    if not isinstance(X, pd.DataFrame):
        raise ExplainabilityError("Explanation input must be a pandas DataFrame.")
    if len(X) == 0:
        raise ExplainabilityError("Explanation input DataFrame must not be empty.")
    forbidden = sorted(FORBIDDEN_FEATURE_COLUMNS.intersection(X.columns))
    if forbidden:
        raise ExplainabilityError(f"Forbidden label/metadata columns in explanation input: {forbidden}.")
    actual_cols = tuple(X.columns)
    if actual_cols != MODEL_FEATURE_COLUMNS:
        raise ExplainabilityError(
            f"Feature order mismatch for explanation: expected {list(MODEL_FEATURE_COLUMNS)}, got {list(actual_cols)}."
        )
    for col in MODEL_FEATURE_COLUMNS:
        dtype = X[col].dtype
        if pd.api.types.is_bool_dtype(dtype) or pd.api.types.is_complex_dtype(dtype) or not pd.api.types.is_numeric_dtype(dtype):
            raise ExplainabilityError(f"Feature '{col}' must be real numeric (bool/complex rejected).")
    arr = X.to_numpy(dtype=np.float64, copy=False)
    if not np.all(np.isfinite(arr)):
        raise ExplainabilityError("Explanation input contains missing or non-finite feature values.")
    return X.loc[:, list(MODEL_FEATURE_COLUMNS)].copy()


def _extract_class_shap_values(
    raw_shap_values: object,
    raw_expected_value: object,
    *,
    n_rows: int,
    n_features: int,
    class_index: int,
    n_classes: int = 2,
) -> tuple[np.ndarray, float]:
    """Normalize SHAP output across SHAP versions and extract exact fraud-class values.

    Supports:
    - shap.Explanation objects (values shape (n, f, c) or (n, f))
    - numpy ndarray (n, f, c) or (n, f)
    - legacy list of per-class arrays [arr_c0, arr_c1]
    """
    # Unwrap shap.Explanation-like objects without importing shap directly.
    values = getattr(raw_shap_values, "values", raw_shap_values)
    base_values = getattr(raw_shap_values, "base_values", raw_expected_value)

    if isinstance(values, list):
        if len(values) != n_classes:
            raise ExplainabilityError(
                f"Expected SHAP list of length {n_classes}, got {len(values)}."
            )
        vals_arr = np.asarray(values[class_index], dtype=np.float64)
        if vals_arr.shape != (n_rows, n_features):
            raise ExplainabilityError(
                f"Unexpected SHAP class matrix shape {vals_arr.shape}; expected {(n_rows, n_features)}."
            )
    else:
        arr = np.asarray(values, dtype=np.float64)
        if arr.ndim == 3:
            if arr.shape != (n_rows, n_features, n_classes):
                raise ExplainabilityError(
                    f"Unexpected 3D SHAP array shape {arr.shape}; expected {(n_rows, n_features, n_classes)}."
                )
            vals_arr = arr[:, :, class_index]
        elif arr.ndim == 2:
            raise ExplainabilityError(
                f"Ambiguous 2D SHAP array shape {arr.shape} for binary RandomForest; "
                f"expected 3D {(n_rows, n_features, n_classes)} or per-class list."
            )
        else:
            raise ExplainabilityError(
                f"Unsupported SHAP output shape {arr.shape}; expected 3D {(n_rows, n_features, n_classes)} or list."
            )

    if not np.all(np.isfinite(vals_arr)):
        raise ExplainabilityError("SHAP contributions contain non-finite values.")

    # Resolve scalar base value for the explained class.
    base_arr = np.asarray(base_values, dtype=np.float64)
    if base_arr.ndim == 0:
        raise ExplainabilityError("Ambiguous scalar expected_value for binary RandomForest.")
    if base_arr.ndim == 1:
        if len(base_arr) != n_classes:
            raise ExplainabilityError(
                f"Unexpected 1D expected_value length {len(base_arr)}; expected {n_classes}."
            )
        base_val = float(base_arr[class_index])
    elif base_arr.ndim == 2:
        if base_arr.shape != (n_rows, n_classes):
            raise ExplainabilityError(
                f"Unexpected 2D base_values shape {base_arr.shape}; expected {(n_rows, n_classes)}."
            )
        col = base_arr[:, class_index]
        if not np.allclose(col, col[0], rtol=0.0, atol=1e-12):
            raise ExplainabilityError("Inconsistent per-row base_values returned by TreeExplainer.")
        base_val = float(col[0])
    else:
        raise ExplainabilityError(f"Unsupported base_values shape {base_arr.shape}.")

    if not math.isfinite(base_val):
        raise ExplainabilityError(f"SHAP base value is non-finite: {base_val!r}.")

    return vals_arr, base_val


def build_tree_explainer(model: object) -> object:
    """Create a SHAP TreeExplainer configured for tree-path-dependent raw output (predict_proba)."""
    shap = _import_shap()
    return shap.TreeExplainer(
        model,
        feature_perturbation=FEATURE_PERTURBATION,
        model_output=MODEL_OUTPUT,
    )


def explain_single_transaction(
    model: object,
    record: Mapping[str, object] | pd.DataFrame,
    *,
    model_id: str,
    model_sha256: str,
    explainer: object | None = None,
    top_k: int = 10,
    additivity_tolerance: float = DEFAULT_ADDITIVITY_TOLERANCE,
    source_row_id: int | None = None,
) -> dict[str, object]:
    """Compute a verified local SHAP explanation for one transaction (no Class or metadata inputs)."""
    norm_model_sha = validate_sha256(model_sha256)
    if not isinstance(model_id, str) or not model_id.strip():
        raise ExplainabilityError("model_id must be a non-empty string.")
    if isinstance(top_k, bool) or not isinstance(top_k, int) or top_k < 1 or top_k > len(MODEL_FEATURE_COLUMNS):
        raise ExplainabilityError(f"top_k must be an integer in [1, {len(MODEL_FEATURE_COLUMNS)}].")
    if isinstance(additivity_tolerance, bool) or not math.isfinite(additivity_tolerance) or additivity_tolerance <= 0.0:
        raise ExplainabilityError("additivity_tolerance must be a finite positive float.")

    if isinstance(record, pd.DataFrame):
        X_row = _validate_feature_frame(record)
        if len(X_row) != 1:
            raise ExplainabilityError(f"explain_single_transaction expects exactly 1 row; got {len(X_row)}.")
    else:
        X_row = validate_inference_features(record)

    fraud_idx = find_fraud_class_index(model, fraud_class=EXPLAINED_CLASS)
    probs = np.asarray(model.predict_proba(X_row), dtype=np.float64)
    if probs.shape != (1, 2) or not np.all(np.isfinite(probs)):
        raise ExplainabilityError(f"Model predict_proba returned invalid output shape/values: {probs.shape}.")
    fraud_score = float(probs[0, fraud_idx])
    if not (0.0 <= fraud_score <= 1.0):
        raise ExplainabilityError(f"Model fraud-class score outside [0, 1]: {fraud_score!r}.")

    shap = _import_shap()
    active_explainer = explainer if explainer is not None else build_tree_explainer(model)
    raw_shap = active_explainer.shap_values(X_row)
    shap_matrix, base_value = _extract_class_shap_values(
        raw_shap,
        getattr(active_explainer, "expected_value", None),
        n_rows=1,
        n_features=len(MODEL_FEATURE_COLUMNS),
        class_index=fraud_idx,
        n_classes=2,
    )

    row_shap = shap_matrix[0]
    row_feats = X_row.iloc[0].to_numpy(dtype=np.float64)
    sum_contrib = float(np.sum(row_shap))
    reconstructed = base_value + sum_contrib
    residual = reconstructed - fraud_score
    additivity_ok = math.isfinite(residual) and (abs(residual) <= additivity_tolerance)
    if not additivity_ok:
        raise ExplainabilityError(
            f"SHAP additivity check failed: base({base_value:.12g}) + sum({sum_contrib:.12g}) = "
            f"{reconstructed:.12g}, model_score={fraud_score:.12g}, residual={residual:.12g} "
            f"(tolerance={additivity_tolerance})."
        )

    contributions: list[dict[str, object]] = []
    for idx, fname in enumerate(MODEL_FEATURE_COLUMNS):
        sv = float(row_shap[idx])
        if sv > 0.0:
            direction = "increases_score"
        elif sv < 0.0:
            direction = "decreases_score"
        else:
            direction = "neutral"
        contributions.append(
            {
                "feature": fname,
                "feature_value": float(row_feats[idx]),
                "shap_value": sv,
                "abs_shap_value": abs(sv),
                "direction": direction,
                "_order_index": idx,
            }
        )

    ranked = sorted(contributions, key=lambda c: (-float(c["abs_shap_value"]), int(c["_order_index"])))
    clean_contributions = [
        {k: v for k, v in item.items() if k != "_order_index"} for item in contributions
    ]
    top_features = [
        {k: v for k, v in item.items() if k != "_order_index"} for item in ranked[:top_k]
    ]

    result: dict[str, object] = {
        "model_id": model_id,
        "model_sha256": norm_model_sha,
        "explained_class": EXPLAINED_CLASS,
        "explained_class_index": fraud_idx,
        "score_type": SCORE_TYPE,
        "output_space": OUTPUT_SPACE,
        "fraud_class_model_score": fraud_score,
        "shap_base_value": base_value,
        "sum_shap_contributions": sum_contrib,
        "reconstructed_score": reconstructed,
        "additivity_residual": residual,
        "additivity_tolerance": float(additivity_tolerance),
        "additivity_verified": additivity_ok,
        "explanation_method": EXPLANATION_METHOD,
        "feature_perturbation": FEATURE_PERTURBATION,
        "model_output": MODEL_OUTPUT,
        "shap_version": str(getattr(shap, "__version__", "unknown")),
        "contributions": clean_contributions,
        "top_features": top_features,
        "interpretation_note": (
            "SHAP contributions describe model behavior on anonymized PCA features (V1-V28) "
            "and are NOT causal proof of fraud. Uncalibrated score is not a calibrated probability."
        ),
    }
    if source_row_id is not None:
        result["source_row_id_provenance_only"] = int(source_row_id)
    return result


def compute_global_shap_importance(
    model: object,
    X_validation: pd.DataFrame,
    *,
    model_id: str,
    model_sha256: str,
    dataset_sha256: str,
    split_name: str = "validation",
    sample_size: int = DEFAULT_GLOBAL_SAMPLE_SIZE,
    random_seed: int = DEFAULT_GLOBAL_SEED,
    explainer: object | None = None,
    additivity_tolerance: float = DEFAULT_ADDITIVITY_TOLERANCE,
) -> dict[str, object]:
    """Compute global mean(|SHAP|) importance on a deterministic validation-only sample."""
    if split_name != "validation":
        raise ExplainabilityError(
            f"Global SHAP importance must use the 'validation' split only; got {split_name!r}."
        )
    norm_model_sha = validate_sha256(model_sha256)
    norm_dataset_sha = validate_sha256(dataset_sha256)
    if isinstance(sample_size, bool) or not isinstance(sample_size, int) or sample_size < 1:
        raise ExplainabilityError("sample_size must be a positive integer.")
    if sample_size > MAX_GLOBAL_SAMPLE_SIZE:
        raise ExplainabilityError(
            f"sample_size={sample_size} exceeds approved maximum {MAX_GLOBAL_SAMPLE_SIZE}."
        )
    if isinstance(random_seed, bool) or not isinstance(random_seed, int):
        raise ExplainabilityError("random_seed must be an integer.")
    if isinstance(additivity_tolerance, bool) or not math.isfinite(additivity_tolerance) or additivity_tolerance <= 0.0:
        raise ExplainabilityError("additivity_tolerance must be a finite positive float.")

    X_clean = _validate_feature_frame(X_validation)
    val_count = len(X_clean)
    actual_n = min(sample_size, val_count)
    rng = np.random.default_rng(random_seed)
    chosen_positions = np.sort(rng.choice(val_count, size=actual_n, replace=False))
    X_sample = X_clean.iloc[chosen_positions].copy()

    fraud_idx = find_fraud_class_index(model, fraud_class=EXPLAINED_CLASS)
    probs = np.asarray(model.predict_proba(X_sample), dtype=np.float64)
    if probs.shape != (actual_n, 2) or not np.all(np.isfinite(probs)):
        raise ExplainabilityError("Model predict_proba returned invalid outputs for global sample.")
    fraud_scores = probs[:, fraud_idx]
    if np.any(fraud_scores < 0.0) or np.any(fraud_scores > 1.0):
        raise ExplainabilityError("Model fraud-class scores lie outside [0.0, 1.0].")

    shap = _import_shap()
    t_start = time.perf_counter()
    active_explainer = explainer if explainer is not None else build_tree_explainer(model)
    raw_shap = active_explainer.shap_values(X_sample)
    shap_matrix, base_value = _extract_class_shap_values(
        raw_shap,
        getattr(active_explainer, "expected_value", None),
        n_rows=actual_n,
        n_features=len(MODEL_FEATURE_COLUMNS),
        class_index=fraud_idx,
        n_classes=2,
    )
    duration_sec = time.perf_counter() - t_start

    reconstructed = base_value + np.sum(shap_matrix, axis=1)
    residuals = reconstructed - fraud_scores
    max_abs_residual = float(np.max(np.abs(residuals)))
    if not math.isfinite(max_abs_residual) or max_abs_residual > additivity_tolerance:
        raise ExplainabilityError(
            f"Global SHAP additivity failed: max_abs_residual={max_abs_residual:.12g} "
            f"(tolerance={additivity_tolerance})."
        )

    mean_abs = np.mean(np.abs(shap_matrix), axis=0)
    if not np.all(np.isfinite(mean_abs)):
        raise ExplainabilityError("Computed mean absolute SHAP values contain non-finite entries.")

    entries: list[dict[str, object]] = [
        {
            "feature": fname,
            "mean_abs_shap": float(mean_abs[idx]),
            "_order_index": idx,
        }
        for idx, fname in enumerate(MODEL_FEATURE_COLUMNS)
    ]
    ranked = sorted(entries, key=lambda e: (-float(e["mean_abs_shap"]), int(e["_order_index"])))
    ranking = [
        {
            "rank": rank_idx + 1,
            "feature": item["feature"],
            "mean_abs_shap": item["mean_abs_shap"],
        }
        for rank_idx, item in enumerate(ranked)
    ]
    mean_abs_map = {item["feature"]: item["mean_abs_shap"] for item in entries}

    return {
        "model_id": model_id,
        "model_sha256": norm_model_sha,
        "dataset_sha256": norm_dataset_sha,
        "split_name": split_name,
        "explained_class": EXPLAINED_CLASS,
        "explained_class_index": fraud_idx,
        "score_type": SCORE_TYPE,
        "output_space": OUTPUT_SPACE,
        "explanation_method": EXPLANATION_METHOD,
        "feature_perturbation": FEATURE_PERTURBATION,
        "model_output": MODEL_OUTPUT,
        "shap_version": str(getattr(shap, "__version__", "unknown")),
        "sampling_method": "random_without_replacement_validation_only",
        "random_seed": int(random_seed),
        "requested_sample_size": int(sample_size),
        "actual_sample_count": int(actual_n),
        "validation_population_count": int(val_count),
        "labels_used_in_sampling_or_shap": False,
        "test_data_used": False,
        "shap_base_value": base_value,
        "max_abs_additivity_residual": max_abs_residual,
        "additivity_tolerance": float(additivity_tolerance),
        "additivity_verified": True,
        "computation_duration_seconds": float(duration_sec),
        "tie_breaking": "highest_mean_abs_shap_then_feature_order_index",
        "mean_abs_shap_by_feature": mean_abs_map,
        "ranking": ranking,
        "importance_note": (
            "TreeSHAP mean(|SHAP|) measures average magnitude of feature attribution in "
            "predict_proba space and is distinct from Random Forest impurity-based (Gini) "
            "feature importance. V1-V28 are anonymized PCA components; contributions reflect "
            "model behavior, not causal proof of fraud."
        ),
    }


def extract_top_feature_names(explanation: Mapping[str, object], n: int = 5) -> Sequence[str]:
    top = explanation.get("top_features", [])
    if not isinstance(top, list):
        return ()
    return tuple(str(item["feature"]) for item in top[:n] if isinstance(item, dict) and "feature" in item)
