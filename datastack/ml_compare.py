"""M7 comparative ML training, anomaly detection evaluation, and artifact CLI."""

from __future__ import annotations

import argparse
import importlib.metadata as importlib_metadata
import json
import shutil
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Mapping, Sequence

import joblib
import numpy as np
from sklearn.metrics import precision_recall_curve, roc_curve

from datastack.contracts import validate_sha256
from datastack.manifest import (
    DEFAULT_DATASET_PATH,
    VERIFIED_ULB_SHA256,
    UnsafeOutputPathError,
    _safe_write_stream,
    compute_sha256,
)
from datastack.ml_baseline import (
    DEFAULT_ARTIFACTS_DIR as DEFAULT_M6_ARTIFACTS_DIR,
    DEFAULT_METADATA_FILENAME as DEFAULT_M6_METADATA_FILENAME,
    DEFAULT_MODEL_FILENAME as DEFAULT_M6_MODEL_FILENAME,
    DEFAULT_PROJECT_ROOT,
    DEFAULT_THRESHOLD,
    ArtifactIntegrityError,
    _downsample_curve,
    _is_symlink_or_reparse_point,
    _majority_class_baseline,
    _publish_staged_bundle,
    load_verified_artifact,
    validate_artifacts_dir,
)
from datastack.ml_data import (
    MODEL_FEATURE_COLUMNS,
    ChronologicalSplitResult,
    extract_features_and_target,
    load_and_validate_dataset,
    split_chronological_70_15_15,
)
from datastack.ml_models import (
    IF_NATIVE_ANOMALY_THRESHOLD,
    ISOLATION_FOREST_CANDIDATES,
    RANDOM_FOREST_CANDIDATES,
    XGBOOST_CANDIDATES,
    IsolationForestConfig,
    RandomForestConfig,
    XGBoostConfig,
    build_isolation_forest,
    build_random_forest,
    build_xgboost,
    compute_isolation_forest_scores,
    compute_scale_pos_weight,
    evaluate_score_metrics,
    select_score_threshold,
    validate_candidate_budgets,
)

DEFAULT_M7_ARTIFACTS_DIR = Path("artifacts/m7")
M6_EXPECTED_MODEL_SHA256 = "7cf7db2bb2ae45eb96666ce1cb0d77d1fbf04ee111aaec7d6123d11da06070b4"

RF_MODEL_FILENAME = "random_forest.joblib"
XGB_MODEL_FILENAME = "xgboost.joblib"
IF_MODEL_FILENAME = "isolation_forest.joblib"
RESULTS_FILENAME = "comparison_results.json"
CURVES_FILENAME = "comparison_curves.json"

EXPECTED_MODEL_FILENAMES: dict[str, str] = {
    "random_forest": RF_MODEL_FILENAME,
    "xgboost": XGB_MODEL_FILENAME,
    "isolation_forest": IF_MODEL_FILENAME,
}

# Expected exact M6 chronological split invariants for the genuine ULB dataset.
EXPECTED_M6_SPLIT_INVARIANTS: dict[str, dict[str, int]] = {
    "train": {
        "row_count": 199364,
        "fraud_count": 384,
        "legitimate_count": 198980,
        "start_source_row_id": 1,
        "end_source_row_id": 199364,
    },
    "validation": {
        "row_count": 42722,
        "fraud_count": 56,
        "legitimate_count": 42666,
        "start_source_row_id": 199365,
        "end_source_row_id": 242086,
    },
    "test": {
        "row_count": 42721,
        "fraud_count": 52,
        "legitimate_count": 42669,
        "start_source_row_id": 242087,
        "end_source_row_id": 284807,
    },
}

# Deterministic priority order if two distinct model families tie exactly on validation AP & ROC-AUC.
FAMILY_TIE_PRIORITY: dict[str, int] = {
    "logistic_regression": 0,
    "random_forest": 1,
    "xgboost": 2,
    "isolation_forest": 3,
}

RELOAD_RTOL = 1e-12
RELOAD_ATOL = 1e-12


def verify_expected_m6_split(splits: ChronologicalSplitResult) -> None:
    """Fail if the genuine dataset split deviates from the frozen M6 chronological split."""
    actual_map = {
        "train": splits.train_stats,
        "validation": splits.validation_stats,
        "test": splits.test_stats,
    }
    for name, expected in EXPECTED_M6_SPLIT_INVARIANTS.items():
        stats = actual_map[name]
        for field_name, exp_val in expected.items():
            act_val = getattr(stats, field_name)
            if act_val != exp_val:
                raise ValueError(
                    f"Split '{name}' invariant mismatch for '{field_name}': "
                    f"expected {exp_val}, got {act_val}."
                )
    total = (
        splits.train_stats.row_count
        + splits.validation_stats.row_count
        + splits.test_stats.row_count
    )
    if total != 284807:
        raise ValueError(f"Total split reconciliation failed: expected 284807, got {total}.")


def _m7_dependency_versions() -> dict[str, str]:
    versions: dict[str, str] = {}
    for pkg in ("scikit-learn", "xgboost", "pandas", "numpy", "scipy", "joblib"):
        try:
            versions[pkg] = importlib_metadata.version(pkg)
        except importlib_metadata.PackageNotFoundError:
            versions[pkg] = "unavailable"
    return versions


def validate_m7_artifacts_dir(
    artifacts_dir: Path,
    *,
    project_root: Path | None = None,
) -> Path:
    """Restrict M7 artifact outputs strictly to the validated ``artifacts/m7`` namespace."""
    resolved_root = (project_root if project_root is not None else DEFAULT_PROJECT_ROOT).resolve(strict=False)
    resolved_target = validate_artifacts_dir(artifacts_dir, project_root=resolved_root)
    m7_root = (resolved_root / DEFAULT_M7_ARTIFACTS_DIR).resolve(strict=False)
    if resolved_target != m7_root and not resolved_target.is_relative_to(m7_root):
        raise UnsafeOutputPathError(
            f"M7 artifact directory '{artifacts_dir.as_posix()}' must reside within "
            f"'{m7_root.as_posix()}'."
        )
    return resolved_target


def _resolve_verified_bundle_file(
    bundle_dir: Path,
    filename: object,
    *,
    expected_filename: str,
    label: str,
) -> Path:
    """Require exact expected filename and reject traversal, absolute paths, and symlink redirects."""
    if not isinstance(filename, str) or filename != expected_filename:
        raise ArtifactIntegrityError(
            f"Invalid {label} filename {filename!r}: expected exact '{expected_filename}'."
        )
    raw_name = Path(filename)
    if raw_name.is_absolute() or raw_name.name != expected_filename or len(raw_name.parts) != 1:
        raise ArtifactIntegrityError(
            f"Invalid {label} path {filename!r}: must be a bare filename inside M7 artifacts directory."
        )
    candidate = bundle_dir / expected_filename
    if _is_symlink_or_reparse_point(candidate):
        raise ArtifactIntegrityError(
            f"M7 artifact file '{candidate.as_posix()}' must not be a symlink or reparse point."
        )
    resolved_dir = bundle_dir.resolve(strict=False)
    resolved_file = candidate.resolve(strict=False)
    if resolved_file.parent != resolved_dir:
        raise ArtifactIntegrityError(
            f"M7 artifact file '{candidate.as_posix()}' escapes M7 artifacts directory."
        )
    if not resolved_file.exists() or not resolved_file.is_file():
        raise ArtifactIntegrityError(f"Missing M7 {label} file: '{candidate.as_posix()}'.")
    return resolved_file


def _candidate_selection_key(rec: Mapping[str, object], index: int) -> tuple[float, float, int]:
    """Deterministic key: highest val AP, then highest val ROC-AUC, then lowest config index."""
    return (
        float(rec["validation_average_precision"]),
        float(rec["validation_roc_auc"]),
        -index,
    )


def _select_best_candidate(records: Sequence[dict[str, object]]) -> dict[str, object]:
    """Select best candidate using validation Average Precision only."""
    if not records:
        raise ValueError("Candidate result list must not be empty.")
    best: dict[str, object] | None = None
    best_key: tuple[float, float, int] | None = None
    for idx, rec in enumerate(records):
        key = _candidate_selection_key(rec, idx)
        if best_key is None or key > best_key:
            best_key = key
            best = rec
    assert best is not None
    return best


def _load_verified_m6_baseline(
    m6_artifacts_dir: Path,
    *,
    expected_model_sha256: str | None = M6_EXPECTED_MODEL_SHA256,
) -> tuple[object, dict[str, object], str]:
    model_path = m6_artifacts_dir / DEFAULT_M6_MODEL_FILENAME
    metadata_path = m6_artifacts_dir / DEFAULT_M6_METADATA_FILENAME
    if not metadata_path.exists():
        raise ArtifactIntegrityError(f"M6 metadata not found: '{metadata_path}'.")
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    actual_sha = validate_sha256(metadata.get("artifact_sha256"))
    if expected_model_sha256 is not None:
        exp_sha = validate_sha256(expected_model_sha256)
        if actual_sha != exp_sha:
            raise ArtifactIntegrityError(
                f"M6 metadata artifact_sha256 mismatch: expected {exp_sha}, got {actual_sha}."
            )
    pipeline = load_verified_artifact(model_path, metadata_path)
    return pipeline, metadata, actual_sha


def _curve_payload(y_true: np.ndarray, scores: np.ndarray) -> dict[str, object]:
    pr_prec, pr_rec, _ = precision_recall_curve(y_true, scores)
    roc_fpr, roc_tpr, _ = roc_curve(y_true, scores)
    return {
        "pr_curve_recall_precision": _downsample_curve(pr_rec, pr_prec),
        "roc_curve_fpr_tpr": _downsample_curve(roc_fpr, roc_tpr),
    }


def _verify_reload_scores(
    original_scores: np.ndarray,
    reloaded_scores: np.ndarray,
    *,
    model_name: str,
    rtol: float = RELOAD_RTOL,
    atol: float = RELOAD_ATOL,
) -> float:
    if original_scores.shape != reloaded_scores.shape:
        raise ArtifactIntegrityError(f"{model_name} reloaded score shape mismatch.")
    if not np.all(np.isfinite(reloaded_scores)):
        raise ArtifactIntegrityError(f"{model_name} reloaded scores contain non-finite values.")
    max_abs_diff = float(np.max(np.abs(original_scores - reloaded_scores))) if len(original_scores) else 0.0
    if not np.allclose(original_scores, reloaded_scores, rtol=rtol, atol=atol):
        raise ArtifactIntegrityError(
            f"{model_name} reloaded predictions exceed tolerance "
            f"(max_abs_diff={max_abs_diff}, rtol={rtol}, atol={atol})."
        )
    return max_abs_diff


def run_m7_comparison(
    dataset_path: Path | str = DEFAULT_DATASET_PATH,
    *,
    expected_sha256: str = VERIFIED_ULB_SHA256,
    m6_artifacts_dir: Path | None = None,
    expected_m6_model_sha256: str | None = M6_EXPECTED_MODEL_SHA256,
    artifacts_dir: Path = DEFAULT_M7_ARTIFACTS_DIR,
    project_root: Path | None = None,
    rf_candidates: Sequence[RandomForestConfig] = RANDOM_FOREST_CANDIDATES,
    xgb_candidates: Sequence[XGBoostConfig] = XGBOOST_CANDIDATES,
    if_candidates: Sequence[IsolationForestConfig] = ISOLATION_FOREST_CANDIDATES,
    enforce_m6_split_invariants: bool = True,
) -> dict[str, object]:
    """Run bounded M7 candidate selection (validation-only) and held-out test comparison."""
    validate_candidate_budgets(rf_candidates, xgb_candidates, if_candidates)
    resolved_root = (project_root if project_root is not None else DEFAULT_PROJECT_ROOT).resolve(strict=False)
    resolved_m7_dir = validate_m7_artifacts_dir(artifacts_dir, project_root=resolved_root)
    resolved_m6_dir = (
        m6_artifacts_dir
        if m6_artifacts_dir is not None
        else (resolved_root / DEFAULT_M6_ARTIFACTS_DIR)
    )
    if resolved_m7_dir == resolved_m6_dir.resolve(strict=False):
        raise ValueError("M7 artifacts directory must not overwrite M6 artifacts directory.")

    frame, dataset_sha256 = load_and_validate_dataset(dataset_path, expected_sha256=expected_sha256)
    splits = split_chronological_70_15_15(frame, dataset_sha256=dataset_sha256)
    if enforce_m6_split_invariants:
        verify_expected_m6_split(splits)

    X_train, y_train_s = extract_features_and_target(splits.train)
    X_val, y_val_s = extract_features_and_target(splits.validation)
    X_test, y_test_s = extract_features_and_target(splits.test)
    y_train = y_train_s.to_numpy(dtype=np.int64)
    y_val = y_val_s.to_numpy(dtype=np.int64)
    y_test = y_test_s.to_numpy(dtype=np.int64)

    # 1. Reuse verified M6 LogisticRegression baseline (do NOT retrain or overwrite artifacts/m6/).
    m6_pipeline, m6_metadata, m6_model_sha = _load_verified_m6_baseline(
        resolved_m6_dir,
        expected_model_sha256=expected_m6_model_sha256,
    )
    m6_sel_info = m6_metadata["validation_threshold_selection"]
    assert isinstance(m6_sel_info, dict)
    m6_threshold = float(m6_sel_info["selected_threshold"])
    m6_conv = m6_metadata.get("convergence", {})
    t0 = time.perf_counter()
    m6_val_probs = np.asarray(m6_pipeline.predict_proba(X_val)[:, 1], dtype=np.float64)
    m6_val_eval_sec = time.perf_counter() - t0
    m6_val_ref = evaluate_score_metrics(y_val, m6_val_probs, threshold=DEFAULT_THRESHOLD, score_is_probability=True)
    m6_val_sel = evaluate_score_metrics(y_val, m6_val_probs, threshold=m6_threshold, score_is_probability=True)

    # 2. Random Forest bounded sequential validation-only search (retain best model only).
    rf_results: list[dict[str, object]] = []
    best_rf_rec: dict[str, object] | None = None
    best_rf_key: tuple[float, float, int] | None = None
    best_rf_model: object | None = None
    best_rf_val_probs: np.ndarray | None = None
    for idx, cfg in enumerate(rf_candidates):
        model = build_random_forest(cfg)
        t_fit_start = time.perf_counter()
        model.fit(X_train, y_train)
        fit_sec = time.perf_counter() - t_fit_start

        t_val_start = time.perf_counter()
        val_probs = np.asarray(model.predict_proba(X_val)[:, 1], dtype=np.float64)
        val_eval_sec = time.perf_counter() - t_val_start

        val_metrics = evaluate_score_metrics(y_val, val_probs, threshold=DEFAULT_THRESHOLD, score_is_probability=True)
        rec: dict[str, object] = {
            "config_id": cfg.config_id,
            "hyperparameters": cfg.to_dict(),
            "preprocessing": "none_tree_based_features",
            "train_duration_seconds": fit_sec,
            "validation_eval_duration_seconds": val_eval_sec,
            "validation_average_precision": val_metrics["average_precision"],
            "validation_pr_auc_trapezoidal": val_metrics["pr_auc_trapezoidal"],
            "validation_roc_auc": val_metrics["roc_auc"],
            "validation_metrics_default_0_5": val_metrics,
        }
        rf_results.append(rec)
        key = _candidate_selection_key(rec, idx)
        if best_rf_key is None or key > best_rf_key:
            best_rf_key = key
            best_rf_rec = rec
            best_rf_model = model
            best_rf_val_probs = val_probs
        else:
            del model, val_probs

    assert best_rf_rec is not None and best_rf_model is not None and best_rf_val_probs is not None
    best_rf_id = str(best_rf_rec["config_id"])
    rf_threshold_info = select_score_threshold(
        y_val,
        best_rf_val_probs,
        score_is_probability=True,
        reference_threshold=DEFAULT_THRESHOLD,
    )
    rf_selected_threshold = float(rf_threshold_info["selected_threshold"])

    # 3. XGBoost bounded sequential validation-only search (retain best model only).
    xgb_scale_pos_weight = compute_scale_pos_weight(y_train)
    xgb_results: list[dict[str, object]] = []
    best_xgb_rec: dict[str, object] | None = None
    best_xgb_key: tuple[float, float, int] | None = None
    best_xgb_model: object | None = None
    best_xgb_val_probs: np.ndarray | None = None
    for idx, cfg in enumerate(xgb_candidates):
        model = build_xgboost(cfg, scale_pos_weight=xgb_scale_pos_weight)
        t_fit_start = time.perf_counter()
        if cfg.early_stopping_rounds is not None:
            model.fit(X_train, y_train, eval_set=[(X_val, y_val)], verbose=False)
        else:
            model.fit(X_train, y_train, verbose=False)
        fit_sec = time.perf_counter() - t_fit_start

        best_iteration: int | None = None
        if cfg.early_stopping_rounds is not None and hasattr(model, "best_iteration"):
            best_iteration = int(model.best_iteration)

        t_val_start = time.perf_counter()
        val_probs = np.asarray(model.predict_proba(X_val)[:, 1], dtype=np.float64)
        val_eval_sec = time.perf_counter() - t_val_start

        val_metrics = evaluate_score_metrics(y_val, val_probs, threshold=DEFAULT_THRESHOLD, score_is_probability=True)
        rec = {
            "config_id": cfg.config_id,
            "hyperparameters": {**cfg.to_dict(), "scale_pos_weight_train_only": xgb_scale_pos_weight},
            "preprocessing": "none_tree_based_features",
            "early_stopping_split": "validation_only" if cfg.early_stopping_rounds is not None else "disabled",
            "best_iteration": best_iteration,
            "train_duration_seconds": fit_sec,
            "validation_eval_duration_seconds": val_eval_sec,
            "validation_average_precision": val_metrics["average_precision"],
            "validation_pr_auc_trapezoidal": val_metrics["pr_auc_trapezoidal"],
            "validation_roc_auc": val_metrics["roc_auc"],
            "validation_metrics_default_0_5": val_metrics,
        }
        xgb_results.append(rec)
        key = _candidate_selection_key(rec, idx)
        if best_xgb_key is None or key > best_xgb_key:
            best_xgb_key = key
            best_xgb_rec = rec
            best_xgb_model = model
            best_xgb_val_probs = val_probs
        else:
            del model, val_probs

    assert best_xgb_rec is not None and best_xgb_model is not None and best_xgb_val_probs is not None
    best_xgb_id = str(best_xgb_rec["config_id"])
    xgb_threshold_info = select_score_threshold(
        y_val,
        best_xgb_val_probs,
        score_is_probability=True,
        reference_threshold=DEFAULT_THRESHOLD,
    )
    xgb_selected_threshold = float(xgb_threshold_info["selected_threshold"])

    # 4. Isolation Forest unsupervised anomaly detection (fit strictly on X_train; retain best only).
    if_results: list[dict[str, object]] = []
    best_if_rec: dict[str, object] | None = None
    best_if_key: tuple[float, float, int] | None = None
    best_if_model: object | None = None
    best_if_val_scores: np.ndarray | None = None
    for idx, cfg in enumerate(if_candidates):
        model = build_isolation_forest(cfg)
        t_fit_start = time.perf_counter()
        model.fit(X_train)  # Intentionally unsupervised: no y_train or sample_weight passed.
        fit_sec = time.perf_counter() - t_fit_start

        t_val_start = time.perf_counter()
        val_scores = compute_isolation_forest_scores(model, X_val)
        val_eval_sec = time.perf_counter() - t_val_start

        val_metrics = evaluate_score_metrics(
            y_val,
            val_scores,
            threshold=IF_NATIVE_ANOMALY_THRESHOLD,
            score_is_probability=False,
            strict_greater=True,
        )
        rec = {
            "config_id": cfg.config_id,
            "hyperparameters": cfg.to_dict(),
            "preprocessing": "none_unsupervised_raw_features",
            "fit_labels_used": False,
            "score_transform": "negated_decision_function_higher_means_more_anomalous",
            "train_duration_seconds": fit_sec,
            "validation_eval_duration_seconds": val_eval_sec,
            "validation_average_precision": val_metrics["average_precision"],
            "validation_pr_auc_trapezoidal": val_metrics["pr_auc_trapezoidal"],
            "validation_roc_auc": val_metrics["roc_auc"],
            "validation_metrics_native_decision": val_metrics,
        }
        if_results.append(rec)
        key = _candidate_selection_key(rec, idx)
        if best_if_key is None or key > best_if_key:
            best_if_key = key
            best_if_rec = rec
            best_if_model = model
            best_if_val_scores = val_scores
        else:
            del model, val_scores

    assert best_if_rec is not None and best_if_model is not None and best_if_val_scores is not None
    best_if_id = str(best_if_rec["config_id"])
    if_threshold_info = select_score_threshold(
        y_val,
        best_if_val_scores,
        score_is_probability=False,
        reference_threshold=IF_NATIVE_ANOMALY_THRESHOLD,
        reference_strict_greater=True,
    )
    if_selected_threshold = float(if_threshold_info["selected_threshold"])

    # 5. Select overall recommended model strictly by VALIDATION Average Precision (before test eval).
    family_validation_summary: dict[str, dict[str, float]] = {
        "logistic_regression": {
            "validation_average_precision": float(m6_val_ref["average_precision"]),
            "validation_roc_auc": float(m6_val_ref["roc_auc"]),
        },
        "random_forest": {
            "validation_average_precision": float(best_rf_rec["validation_average_precision"]),
            "validation_roc_auc": float(best_rf_rec["validation_roc_auc"]),
        },
        "xgboost": {
            "validation_average_precision": float(best_xgb_rec["validation_average_precision"]),
            "validation_roc_auc": float(best_xgb_rec["validation_roc_auc"]),
        },
        "isolation_forest": {
            "validation_average_precision": float(best_if_rec["validation_average_precision"]),
            "validation_roc_auc": float(best_if_rec["validation_roc_auc"]),
        },
    }
    recommended_family = max(
        family_validation_summary.keys(),
        key=lambda fam: (
            family_validation_summary[fam]["validation_average_precision"],
            family_validation_summary[fam]["validation_roc_auc"],
            -FAMILY_TIE_PRIORITY[fam],
        ),
    )

    # 6. Held-out TEST evaluation of ONLY the four frozen selected models + majority reference.
    t_s = time.perf_counter()
    m6_test_probs = np.asarray(m6_pipeline.predict_proba(X_test)[:, 1], dtype=np.float64)
    m6_test_eval_sec = time.perf_counter() - t_s

    t_s = time.perf_counter()
    rf_test_probs = np.asarray(best_rf_model.predict_proba(X_test)[:, 1], dtype=np.float64)
    rf_test_eval_sec = time.perf_counter() - t_s

    t_s = time.perf_counter()
    xgb_test_probs = np.asarray(best_xgb_model.predict_proba(X_test)[:, 1], dtype=np.float64)
    xgb_test_eval_sec = time.perf_counter() - t_s

    t_s = time.perf_counter()
    if_test_scores = compute_isolation_forest_scores(best_if_model, X_test)
    if_test_eval_sec = time.perf_counter() - t_s

    majority_test = _majority_class_baseline(y_test)
    majority_test["reconciled_total"] = int(
        sum(majority_test["confusion_matrix"].values())  # type: ignore[union-attr]
    )

    curves: dict[str, object] = {
        "dataset_sha256": dataset_sha256,
        "split": "test",
        "models": {
            "logistic_regression": _curve_payload(y_test, m6_test_probs),
            "random_forest": _curve_payload(y_test, rf_test_probs),
            "xgboost": _curve_payload(y_test, xgb_test_probs),
            "isolation_forest": _curve_payload(y_test, if_test_scores),
        },
    }

    # 7. Stage M7 artifact bundle, verify SHA-256 + reload consistency, and publish with rollback.
    resolved_m7_dir.mkdir(parents=True, exist_ok=True)
    stage_dir = Path(tempfile.mkdtemp(prefix=".m7_stage_", dir=resolved_m7_dir.parent))
    try:
        staged_rf = stage_dir / RF_MODEL_FILENAME
        staged_xgb = stage_dir / XGB_MODEL_FILENAME
        staged_if = stage_dir / IF_MODEL_FILENAME
        staged_results = stage_dir / RESULTS_FILENAME
        staged_curves = stage_dir / CURVES_FILENAME

        joblib.dump(best_rf_model, staged_rf)
        joblib.dump(best_xgb_model, staged_xgb)
        joblib.dump(best_if_model, staged_if)

        rf_sha = compute_sha256(staged_rf)
        xgb_sha = compute_sha256(staged_xgb)
        if_sha = compute_sha256(staged_if)

        sample_X = X_test.iloc[: min(32, len(X_test))]
        rf_reloaded = joblib.load(staged_rf)
        xgb_reloaded = joblib.load(staged_xgb)
        if_reloaded = joblib.load(staged_if)

        rf_max_diff = _verify_reload_scores(
            np.asarray(best_rf_model.predict_proba(sample_X)[:, 1], dtype=np.float64),
            np.asarray(rf_reloaded.predict_proba(sample_X)[:, 1], dtype=np.float64),
            model_name="random_forest",
        )
        xgb_max_diff = _verify_reload_scores(
            np.asarray(best_xgb_model.predict_proba(sample_X)[:, 1], dtype=np.float64),
            np.asarray(xgb_reloaded.predict_proba(sample_X)[:, 1], dtype=np.float64),
            model_name="xgboost",
        )
        if_max_diff = _verify_reload_scores(
            compute_isolation_forest_scores(best_if_model, sample_X),
            compute_isolation_forest_scores(if_reloaded, sample_X),
            model_name="isolation_forest",
        )

        # Ensure checksums verify before metadata publication.
        for label, path, expected in (
            ("random_forest", staged_rf, rf_sha),
            ("xgboost", staged_xgb, xgb_sha),
            ("isolation_forest", staged_if, if_sha),
        ):
            if compute_sha256(path) != expected:
                raise ArtifactIntegrityError(f"Staged {label} checksum mismatch.")

        results: dict[str, object] = {
            "milestone": "M7",
            "generated_at_utc": datetime.now(timezone.utc).isoformat(),
            "dataset_sha256": dataset_sha256,
            "feature_columns": list(MODEL_FEATURE_COLUMNS),
            "target_column": "Class",
            "splits": splits.metadata_dict(),
            "m6_split_invariants_enforced": enforce_m6_split_invariants,
            "selection_policy": {
                "primary_metric": "validation_average_precision",
                "tie_breaking": "highest_val_ap_then_highest_val_roc_auc_then_lowest_config_index",
                "family_tie_breaking": "highest_val_ap_then_highest_val_roc_auc_then_family_priority",
                "threshold_objective": "max_f1_validation_only",
                "test_set_blindness_note": (
                    "M6 held-out test metrics were already known prior to M7 design; "
                    "the test split is NOT a completely untouched blind dataset."
                ),
            },
            "recommended_model_family": recommended_family,
            "recommended_model_basis": "validation_average_precision_only",
            "family_validation_summary": family_validation_summary,
            "candidate_search": {
                "random_forest": rf_results,
                "xgboost": xgb_results,
                "isolation_forest": if_results,
            },
            "models": {
                "logistic_regression": {
                    "source": "reused_m6_artifact_not_retrained",
                    "artifact_path": (resolved_m6_dir / DEFAULT_M6_MODEL_FILENAME).as_posix(),
                    "artifact_sha256": m6_model_sha,
                    "preprocessing": "StandardScaler(train_only)",
                    "score_semantics": "uncalibrated_supervised_probability",
                    "hyperparameters": m6_metadata.get("hyperparameters", {}),
                    "convergence": m6_conv,
                    "validation_threshold_selection": {
                        "selected_threshold": m6_threshold,
                        "validation_metrics_reference": m6_val_ref,
                        "validation_metrics_selected": m6_val_sel,
                    },
                    "validation_eval_duration_seconds": m6_val_eval_sec,
                    "test_eval_duration_seconds": m6_test_eval_sec,
                    "test_metrics_reference": evaluate_score_metrics(
                        y_test, m6_test_probs, threshold=DEFAULT_THRESHOLD, score_is_probability=True
                    ),
                    "test_metrics_selected": evaluate_score_metrics(
                        y_test, m6_test_probs, threshold=m6_threshold, score_is_probability=True
                    ),
                },
                "random_forest": {
                    "selected_config_id": best_rf_id,
                    "artifact_filename": RF_MODEL_FILENAME,
                    "artifact_sha256": rf_sha,
                    "preprocessing": "none_tree_based_features",
                    "score_semantics": "uncalibrated_supervised_probability",
                    "hyperparameters": best_rf_rec["hyperparameters"],
                    "train_duration_seconds": best_rf_rec["train_duration_seconds"],
                    "validation_eval_duration_seconds": best_rf_rec["validation_eval_duration_seconds"],
                    "test_eval_duration_seconds": rf_test_eval_sec,
                    "validation_threshold_selection": rf_threshold_info,
                    "test_metrics_reference": evaluate_score_metrics(
                        y_test, rf_test_probs, threshold=DEFAULT_THRESHOLD, score_is_probability=True
                    ),
                    "test_metrics_selected": evaluate_score_metrics(
                        y_test, rf_test_probs, threshold=rf_selected_threshold, score_is_probability=True
                    ),
                    "reload_verification": {
                        "verified": True,
                        "sample_count": len(sample_X),
                        "max_abs_diff": rf_max_diff,
                        "rtol": RELOAD_RTOL,
                        "atol": RELOAD_ATOL,
                    },
                },
                "xgboost": {
                    "selected_config_id": best_xgb_id,
                    "artifact_filename": XGB_MODEL_FILENAME,
                    "artifact_sha256": xgb_sha,
                    "preprocessing": "none_tree_based_features",
                    "score_semantics": "uncalibrated_supervised_probability",
                    "hyperparameters": best_xgb_rec["hyperparameters"],
                    "scale_pos_weight_train_only": xgb_scale_pos_weight,
                    "best_iteration": best_xgb_rec["best_iteration"],
                    "early_stopping_split": best_xgb_rec["early_stopping_split"],
                    "train_duration_seconds": best_xgb_rec["train_duration_seconds"],
                    "validation_eval_duration_seconds": best_xgb_rec["validation_eval_duration_seconds"],
                    "test_eval_duration_seconds": xgb_test_eval_sec,
                    "validation_threshold_selection": xgb_threshold_info,
                    "test_metrics_reference": evaluate_score_metrics(
                        y_test, xgb_test_probs, threshold=DEFAULT_THRESHOLD, score_is_probability=True
                    ),
                    "test_metrics_selected": evaluate_score_metrics(
                        y_test, xgb_test_probs, threshold=xgb_selected_threshold, score_is_probability=True
                    ),
                    "reload_verification": {
                        "verified": True,
                        "sample_count": len(sample_X),
                        "max_abs_diff": xgb_max_diff,
                        "rtol": RELOAD_RTOL,
                        "atol": RELOAD_ATOL,
                    },
                },
                "isolation_forest": {
                    "selected_config_id": best_if_id,
                    "artifact_filename": IF_MODEL_FILENAME,
                    "artifact_sha256": if_sha,
                    "preprocessing": "none_unsupervised_raw_features",
                    "fit_labels_used": False,
                    "score_semantics": "unsupervised_anomaly_score_not_probability",
                    "score_transform": "negated_decision_function_higher_means_more_anomalous",
                    "native_decision_note": "anomaly_score > 0.0 matches IsolationForest.predict(X) == -1",
                    "hyperparameters": best_if_rec["hyperparameters"],
                    "train_duration_seconds": best_if_rec["train_duration_seconds"],
                    "validation_eval_duration_seconds": best_if_rec["validation_eval_duration_seconds"],
                    "test_eval_duration_seconds": if_test_eval_sec,
                    "validation_threshold_selection": if_threshold_info,
                    "test_metrics_reference": evaluate_score_metrics(
                        y_test,
                        if_test_scores,
                        threshold=IF_NATIVE_ANOMALY_THRESHOLD,
                        score_is_probability=False,
                        strict_greater=True,
                    ),
                    "test_metrics_selected": evaluate_score_metrics(
                        y_test,
                        if_test_scores,
                        threshold=if_selected_threshold,
                        score_is_probability=False,
                        strict_greater=False,
                    ),
                    "reload_verification": {
                        "verified": True,
                        "sample_count": len(sample_X),
                        "max_abs_diff": if_max_diff,
                        "rtol": RELOAD_RTOL,
                        "atol": RELOAD_ATOL,
                    },
                },
            },
            "test_majority_baseline_all_zero": majority_test,
            "artifact_security_note": (
                "Checksums verify file integrity against local metadata, not cryptographic authenticity "
                "when metadata is untrusted. Bundle publication uses exception-based backup/rollback, "
                "not crash-safe multi-file atomicity. Never load untrusted joblib files."
            ),
            "dependency_versions": _m7_dependency_versions(),
        }

        staged_curves.write_text(json.dumps(curves, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")
        curves_sha = compute_sha256(staged_curves)
        results["curves_filename"] = CURVES_FILENAME
        results["curves_sha256"] = curves_sha
        staged_results.write_text(json.dumps(results, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")

        _publish_staged_bundle(
            {
                RF_MODEL_FILENAME: staged_rf,
                XGB_MODEL_FILENAME: staged_xgb,
                IF_MODEL_FILENAME: staged_if,
                RESULTS_FILENAME: staged_results,
                CURVES_FILENAME: staged_curves,
            },
            resolved_m7_dir,
        )
        return results
    finally:
        shutil.rmtree(stage_dir, ignore_errors=True)


def load_saved_comparison_results(artifacts_dir: Path = DEFAULT_M7_ARTIFACTS_DIR, *, project_root: Path | None = None) -> dict[str, object]:
    resolved_dir = validate_m7_artifacts_dir(artifacts_dir, project_root=project_root)
    results_path = _resolve_verified_bundle_file(
        resolved_dir,
        RESULTS_FILENAME,
        expected_filename=RESULTS_FILENAME,
        label="comparison results",
    )
    return json.loads(results_path.read_text(encoding="utf-8"))


def verify_m7_artifacts(
    artifacts_dir: Path = DEFAULT_M7_ARTIFACTS_DIR,
    *,
    m6_artifacts_dir: Path | None = None,
    project_root: Path | None = None,
    expected_m6_model_sha256: str | None = M6_EXPECTED_MODEL_SHA256,
) -> dict[str, object]:
    """Verify SHA-256 checksums for all M7 model artifacts, curves, and referenced M6 artifact.

    Note: Checksums verify file integrity against local metadata, not cryptographic authenticity
    when metadata itself is untrusted.
    """
    resolved_root = (project_root if project_root is not None else DEFAULT_PROJECT_ROOT).resolve(strict=False)
    resolved_m7_dir = validate_m7_artifacts_dir(artifacts_dir, project_root=resolved_root)
    results = load_saved_comparison_results(resolved_m7_dir, project_root=resolved_root)

    models_section = results.get("models")
    if not isinstance(models_section, dict):
        raise ArtifactIntegrityError("comparison_results.json missing 'models' section.")

    verified: dict[str, str] = {}
    for family, expected_filename in EXPECTED_MODEL_FILENAMES.items():
        entry = models_section.get(family)
        if not isinstance(entry, dict):
            raise ArtifactIntegrityError(f"Missing model entry for '{family}'.")
        model_path = _resolve_verified_bundle_file(
            resolved_m7_dir,
            entry.get("artifact_filename"),
            expected_filename=expected_filename,
            label=f"model ({family})",
        )
        try:
            expected_sha = validate_sha256(entry.get("artifact_sha256"))
        except ValueError as exc:
            raise ArtifactIntegrityError(f"Invalid artifact_sha256 for '{family}': {exc}") from exc
        actual_sha = compute_sha256(model_path)
        if actual_sha != expected_sha:
            raise ArtifactIntegrityError(
                f"M7 artifact checksum mismatch for '{family}': expected {expected_sha}, got {actual_sha}."
            )
        verified[family] = actual_sha

    curves_path = _resolve_verified_bundle_file(
        resolved_m7_dir,
        results.get("curves_filename"),
        expected_filename=CURVES_FILENAME,
        label="curves",
    )
    try:
        expected_curves_sha = validate_sha256(results.get("curves_sha256"))
    except ValueError as exc:
        raise ArtifactIntegrityError(f"Invalid curves_sha256 in comparison_results.json: {exc}") from exc
    actual_curves_sha = compute_sha256(curves_path)
    if actual_curves_sha != expected_curves_sha:
        raise ArtifactIntegrityError(
            f"M7 curves checksum mismatch: expected {expected_curves_sha}, got {actual_curves_sha}."
        )
    verified["comparison_curves"] = actual_curves_sha

    resolved_m6_dir = (
        m6_artifacts_dir if m6_artifacts_dir is not None else (resolved_root / DEFAULT_M6_ARTIFACTS_DIR)
    )
    _, _, m6_sha = _load_verified_m6_baseline(resolved_m6_dir, expected_model_sha256=expected_m6_model_sha256)
    verified["logistic_regression_m6"] = m6_sha

    return {
        "status": "verified",
        "artifacts_dir": resolved_m7_dir.as_posix(),
        "verified_model_sha256": verified,
        "recommended_model_family": results.get("recommended_model_family"),
    }


def _format_human_summary(results: Mapping[str, object]) -> str:
    models = results["models"]
    assert isinstance(models, dict)
    lines = [
        "DataStack M7 Comparative ML & Anomaly Detection Results",
        f"  Dataset SHA-256:            {results['dataset_sha256']}",
        f"  Recommended (Val AP Only):  {results['recommended_model_family']}",
        "  Model Comparison (Held-Out Test @ Validation-Selected Threshold):",
    ]
    for family in ("logistic_regression", "random_forest", "xgboost", "isolation_forest"):
        entry = models[family]
        val_info = entry["validation_threshold_selection"]
        val_ap = val_info["validation_metrics_reference"]["average_precision"]
        sel_thr = val_info["selected_threshold"]
        t_sel = entry["test_metrics_selected"]
        lines.append(
            f"    - {family:20s} | Val AP={val_ap:.6f} | Test AP={t_sel['average_precision']:.6f} "
            f"| PR-AUC(trap)={t_sel['pr_auc_trapezoidal']:.6f} | ROC-AUC={t_sel['roc_auc']:.6f} "
            f"| Thr={sel_thr:.6f} | P={t_sel['precision']:.4f} R={t_sel['recall']:.4f} F1={t_sel['f1']:.4f} "
            f"| CM={t_sel['confusion_matrix']}"
        )
    return "\n".join(lines)


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="datastack.ml_compare",
        description="M7 comparative fraud classification & anomaly detection CLI.",
    )
    parser.add_argument("command", choices=("train-compare", "show-results", "verify-artifacts"))
    parser.add_argument("--path", type=Path, default=DEFAULT_DATASET_PATH)
    parser.add_argument("--expected-sha256", default=VERIFIED_ULB_SHA256)
    parser.add_argument("--artifacts-dir", type=Path, default=DEFAULT_M7_ARTIFACTS_DIR)
    parser.add_argument("--m6-artifacts-dir", type=Path, default=DEFAULT_M6_ARTIFACTS_DIR)
    parser.add_argument("--format", choices=("human", "json"), default="human")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        safe_m7_dir = validate_m7_artifacts_dir(args.artifacts_dir, project_root=DEFAULT_PROJECT_ROOT)
        m6_dir = (
            args.m6_artifacts_dir
            if args.m6_artifacts_dir.is_absolute()
            else (DEFAULT_PROJECT_ROOT / args.m6_artifacts_dir)
        )
        if args.command == "train-compare":
            results = run_m7_comparison(
                args.path,
                expected_sha256=args.expected_sha256,
                m6_artifacts_dir=m6_dir,
                artifacts_dir=safe_m7_dir,
                project_root=DEFAULT_PROJECT_ROOT,
            )
            output = json.dumps(results, indent=2, ensure_ascii=True) if args.format == "json" else _format_human_summary(results)
            _safe_write_stream(output, sys.stdout)
            return 0

        if args.command == "show-results":
            results = load_saved_comparison_results(safe_m7_dir, project_root=DEFAULT_PROJECT_ROOT)
            output = json.dumps(results, indent=2, ensure_ascii=True) if args.format == "json" else _format_human_summary(results)
            _safe_write_stream(output, sys.stdout)
            return 0

        status = verify_m7_artifacts(safe_m7_dir, m6_artifacts_dir=m6_dir, project_root=DEFAULT_PROJECT_ROOT)
        if args.format == "json":
            _safe_write_stream(json.dumps(status, indent=2, ensure_ascii=True), sys.stdout)
        else:
            _safe_write_stream(
                f"Verified M7 artifacts in {status['artifacts_dir']} "
                f"(recommended={status['recommended_model_family']}).",
                sys.stdout,
            )
        return 0
    except Exception as exc:
        _safe_write_stream(f"Error ({type(exc).__name__}): {exc}", sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
