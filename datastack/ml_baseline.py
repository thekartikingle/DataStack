"""Baseline LogisticRegression training, evaluation, threshold selection, and artifact CLI (M6)."""

from __future__ import annotations

import argparse
import importlib.metadata as importlib_metadata
import json
import math
import os
import shutil
import stat
import sys
import tempfile
import warnings
from datetime import datetime, timezone
from pathlib import Path
from typing import Mapping, Sequence

import joblib
import numpy as np
from sklearn.exceptions import ConvergenceWarning
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    accuracy_score,
    auc,
    average_precision_score,
    balanced_accuracy_score,
    confusion_matrix,
    f1_score,
    precision_recall_curve,
    precision_score,
    recall_score,
    roc_auc_score,
    roc_curve,
)
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from datastack.contracts import validate_sha256
from datastack.manifest import (
    DEFAULT_DATASET_PATH,
    VERIFIED_ULB_SHA256,
    ManifestError,
    UnsafeOutputPathError,
    _safe_write_stream,
    compute_sha256,
)
from datastack.ml_data import (
    MODEL_FEATURE_COLUMNS,
    extract_features_and_target,
    load_and_validate_dataset,
    split_chronological_70_15_15,
    validate_inference_features,
)

DEFAULT_PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ARTIFACTS_DIR = Path("artifacts/m6")
DEFAULT_MODEL_FILENAME = "baseline_logreg.joblib"
DEFAULT_METADATA_FILENAME = "baseline_metadata.json"
DEFAULT_CURVES_FILENAME = "baseline_curves.json"

DEFAULT_SOLVER = "lbfgs"
DEFAULT_C = 1.0
DEFAULT_MAX_ITER = 1000
DEFAULT_RANDOM_STATE = 42
DEFAULT_THRESHOLD = 0.5


class ArtifactIntegrityError(ManifestError):
    """Raised when a model artifact checksum or reload check fails."""


def validate_threshold(threshold: object) -> float:
    """Validate classification threshold strictly as finite float in [0.0, 1.0] (non-bool)."""
    if isinstance(threshold, bool) or not isinstance(threshold, (int, float)):
        raise ValueError("threshold must be a finite number in [0.0, 1.0] (bool rejected).")
    try:
        thr = float(threshold)
    except OverflowError as exc:
        raise ValueError("threshold overflows float range.") from exc
    if not math.isfinite(thr) or not (0.0 <= thr <= 1.0):
        raise ValueError("threshold must be finite and within [0.0, 1.0].")
    return thr


def _is_symlink_or_reparse_point(path: Path) -> bool:
    """Return True if path is a symlink or Windows reparse point (e.g., junction)."""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return False
    if stat.S_ISLNK(st.st_mode):
        return True
    file_attrs = getattr(st, "st_file_attributes", 0)
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    return bool(reparse_flag and (file_attrs & reparse_flag))


def validate_artifacts_dir(
    artifacts_dir: Path,
    *,
    project_root: Path | None = None,
) -> Path:
    """Restrict artifact outputs strictly inside the non-redirected project ``artifacts/`` directory.

    Rejects symlinked or Windows junction-redirected ``artifacts/`` roots and subdirectories,
    path traversal, source files, raw data paths, and file targets.
    """
    resolved_root = (project_root if project_root is not None else DEFAULT_PROJECT_ROOT).resolve(strict=False)
    raw_base = resolved_root / "artifacts"
    if _is_symlink_or_reparse_point(raw_base):
        raise UnsafeOutputPathError(
            f"Artifacts root '{raw_base.as_posix()}' must not be a symlink or reparse point."
        )

    candidate = artifacts_dir if artifacts_dir.is_absolute() else (resolved_root / artifacts_dir)
    # Reject any existing symlink or Windows junction along the target path relative to artifacts/.
    check_path = candidate
    while True:
        if _is_symlink_or_reparse_point(check_path):
            raise UnsafeOutputPathError(
                f"Artifact path component '{check_path.as_posix()}' must not be a symlink or reparse point."
            )
        if check_path == raw_base or check_path == resolved_root or check_path == check_path.parent:
            break
        check_path = check_path.parent

    allowed_base = raw_base.resolve(strict=False)
    resolved_target = candidate.resolve(strict=False)
    if resolved_target == allowed_base or not resolved_target.is_relative_to(allowed_base):
        raise UnsafeOutputPathError(
            f"Artifact directory '{artifacts_dir.as_posix()}' must reside inside "
            f"gitignored artifacts directory '{allowed_base.as_posix()}'."
        )
    if resolved_target.exists() and not resolved_target.is_dir():
        raise UnsafeOutputPathError(
            f"Artifact directory path '{artifacts_dir.as_posix()}' points to a file."
        )
    return resolved_target


def _publish_staged_bundle(staged_files: Mapping[str, Path], target_dir: Path) -> None:
    """Publish a staged artifact bundle with exception-based backup and rollback.

    Note: This provides exception-based rollback across the three bundle files,
    not power-loss/process-kill crash-safe multi-file atomicity.
    """
    backup_dir = Path(tempfile.mkdtemp(prefix=".m6_backup_", dir=target_dir.parent))
    backups: dict[str, Path] = {}
    replaced: list[str] = []
    try:
        for filename in staged_files:
            dest = target_dir / filename
            if dest.exists():
                backup_path = backup_dir / filename
                shutil.copy2(dest, backup_path)
                backups[filename] = backup_path

        for filename, staged_path in staged_files.items():
            os.replace(staged_path, target_dir / filename)
            replaced.append(filename)
    except Exception:
        for filename in reversed(replaced):
            dest = target_dir / filename
            backup_path = backups.get(filename)
            if backup_path is not None and backup_path.exists():
                os.replace(backup_path, dest)
            else:
                dest.unlink(missing_ok=True)
        raise
    finally:
        shutil.rmtree(backup_dir, ignore_errors=True)


def build_baseline_pipeline(
    *,
    c_value: float = DEFAULT_C,
    solver: str = DEFAULT_SOLVER,
    max_iter: int = DEFAULT_MAX_ITER,
    random_state: int = DEFAULT_RANDOM_STATE,
) -> Pipeline:
    """Create the approved baseline StandardScaler + balanced LogisticRegression pipeline."""
    return Pipeline(
        [
            ("scaler", StandardScaler()),
            (
                "classifier",
                LogisticRegression(
                    class_weight="balanced",
                    solver=solver,
                    C=c_value,
                    max_iter=max_iter,
                    random_state=random_state,
                ),
            ),
        ]
    )


def evaluate_predictions(
    y_true: np.ndarray,
    y_probs: np.ndarray,
    *,
    threshold: float,
) -> dict[str, object]:
    """Compute actual classification metrics and confusion matrix at a fixed threshold."""
    thr = validate_threshold(threshold)
    y_pred = (y_probs >= thr).astype(np.int64)
    tn, fp, fn, tp = (int(v) for v in confusion_matrix(y_true, y_pred, labels=[0, 1]).ravel())

    precision_curve, recall_curve, _ = precision_recall_curve(y_true, y_probs)
    ap = float(average_precision_score(y_true, y_probs))
    pr_auc_trap = float(auc(recall_curve, precision_curve))
    roc_auc = float(roc_auc_score(y_true, y_probs))

    fpr = (fp / (fp + tn)) if (fp + tn) > 0 else 0.0
    fnr = (fn / (fn + tp)) if (fn + tp) > 0 else 0.0

    return {
        "threshold": thr,
        "average_precision": ap,
        "pr_auc_trapezoidal": pr_auc_trap,
        "roc_auc": roc_auc,
        "precision": float(precision_score(y_true, y_pred, zero_division=0)),
        "recall": float(recall_score(y_true, y_pred, zero_division=0)),
        "f1": float(f1_score(y_true, y_pred, zero_division=0)),
        "accuracy": float(accuracy_score(y_true, y_pred)),
        "balanced_accuracy": float(balanced_accuracy_score(y_true, y_pred)),
        "confusion_matrix": {"tn": tn, "fp": fp, "fn": fn, "tp": tp},
        "false_positive_rate": float(fpr),
        "false_negative_rate": float(fnr),
        "predicted_fraud_count": int(fp + tp),
    }


def select_validation_threshold(
    y_val: np.ndarray,
    val_probs: np.ndarray,
) -> dict[str, object]:
    """Select an experimental threshold maximizing F1 on validation data only.

    Deterministic tie-breaking: highest F1, then highest recall, then highest threshold.
    """
    precision_curve, recall_curve, thresholds = precision_recall_curve(y_val, val_probs)
    best_key: tuple[float, float, float] = (-1.0, -1.0, -1.0)
    best_threshold = DEFAULT_THRESHOLD
    for idx, thr in enumerate(thresholds):
        p = float(precision_curve[idx])
        r = float(recall_curve[idx])
        f1 = (2.0 * p * r / (p + r)) if (p + r) > 0.0 else 0.0
        key = (f1, r, float(thr))
        if key > best_key:
            best_key = key
            best_threshold = float(thr)

    return {
        "objective": "max_f1_validation_only",
        "tie_breaking": "highest_f1_then_highest_recall_then_highest_threshold",
        "selected_threshold": best_threshold,
        "validation_metrics_default_0_5": evaluate_predictions(y_val, val_probs, threshold=DEFAULT_THRESHOLD),
        "validation_metrics_selected": evaluate_predictions(y_val, val_probs, threshold=best_threshold),
    }


def _majority_class_baseline(y_true: np.ndarray) -> dict[str, object]:
    zero_probs = np.zeros_like(y_true, dtype=np.float64)
    return evaluate_predictions(y_true, zero_probs, threshold=DEFAULT_THRESHOLD)


def _dependency_versions() -> dict[str, str]:
    versions: dict[str, str] = {}
    for pkg in ("scikit-learn", "pandas", "numpy", "scipy", "joblib"):
        try:
            versions[pkg] = importlib_metadata.version(pkg)
        except importlib_metadata.PackageNotFoundError:
            versions[pkg] = "unavailable"
    return versions


def _downsample_curve(x: np.ndarray, y: np.ndarray, max_points: int = 500) -> list[list[float]]:
    n = len(x)
    indices = np.arange(n) if n <= max_points else np.linspace(0, n - 1, num=max_points, dtype=int)
    return [[float(x[i]), float(y[i])] for i in indices]


def train_and_evaluate(
    dataset_path: Path | str = DEFAULT_DATASET_PATH,
    *,
    expected_sha256: str = VERIFIED_ULB_SHA256,
    artifacts_dir: Path = DEFAULT_ARTIFACTS_DIR,
    project_root: Path | None = None,
    c_value: float = DEFAULT_C,
    solver: str = DEFAULT_SOLVER,
    max_iter: int = DEFAULT_MAX_ITER,
    random_state: int = DEFAULT_RANDOM_STATE,
) -> dict[str, object]:
    """Train M6 baseline strictly on chronological train split and publish staged bundle."""
    resolved_dir = validate_artifacts_dir(artifacts_dir, project_root=project_root)
    frame, dataset_sha256 = load_and_validate_dataset(dataset_path, expected_sha256=expected_sha256)
    splits = split_chronological_70_15_15(frame, dataset_sha256=dataset_sha256)

    X_train, y_train = extract_features_and_target(splits.train)
    X_val, y_val = extract_features_and_target(splits.validation)
    X_test, y_test = extract_features_and_target(splits.test)

    pipeline = build_baseline_pipeline(
        c_value=c_value,
        solver=solver,
        max_iter=max_iter,
        random_state=random_state,
    )
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", ConvergenceWarning)
        pipeline.fit(X_train, y_train)
    conv_warnings = [w for w in caught if issubclass(w.category, ConvergenceWarning)]

    clf = pipeline.named_steps["classifier"]
    n_iter_actual = int(np.max(clf.n_iter_))
    converged = (n_iter_actual < max_iter) and (len(conv_warnings) == 0)
    if not converged:
        raise RuntimeError(
            f"Baseline LogisticRegression did not converge "
            f"(n_iter={n_iter_actual}, max_iter={max_iter}, convergence_warnings={len(conv_warnings)})."
        )

    # Validation-only threshold selection (pipeline frozen before touching test split).
    val_probs = pipeline.predict_proba(X_val)[:, 1]
    threshold_info = select_validation_threshold(y_val.to_numpy(), val_probs)
    selected_threshold = float(threshold_info["selected_threshold"])

    # Held-out test evaluation (no tuning or refitting).
    test_probs = pipeline.predict_proba(X_test)[:, 1]
    test_default = evaluate_predictions(y_test.to_numpy(), test_probs, threshold=DEFAULT_THRESHOLD)
    test_selected = evaluate_predictions(y_test.to_numpy(), test_probs, threshold=selected_threshold)
    test_majority = _majority_class_baseline(y_test.to_numpy())

    pr_prec, pr_rec, _ = precision_recall_curve(y_test.to_numpy(), test_probs)
    roc_fpr, roc_tpr, _ = roc_curve(y_test.to_numpy(), test_probs)
    curves = {
        "dataset_sha256": dataset_sha256,
        "split": "test",
        "pr_curve_recall_precision": _downsample_curve(pr_rec, pr_prec),
        "roc_curve_fpr_tpr": _downsample_curve(roc_fpr, roc_tpr),
    }

    # Stage complete artifact bundle in a sibling temp directory before publishing.
    resolved_dir.mkdir(parents=True, exist_ok=True)
    stage_dir = Path(tempfile.mkdtemp(prefix=".m6_stage_", dir=resolved_dir.parent))
    try:
        staged_model = stage_dir / DEFAULT_MODEL_FILENAME
        staged_meta = stage_dir / DEFAULT_METADATA_FILENAME
        staged_curves = stage_dir / DEFAULT_CURVES_FILENAME

        joblib.dump(pipeline, staged_model)
        artifact_sha256 = compute_sha256(staged_model)

        metadata: dict[str, object] = {
            "milestone": "M6",
            "model_type": "Pipeline(StandardScaler, LogisticRegression)",
            "trained_at_utc": datetime.now(timezone.utc).isoformat(),
            "dataset_sha256": dataset_sha256,
            "feature_columns": list(MODEL_FEATURE_COLUMNS),
            "target_column": "Class",
            "hyperparameters": {
                "class_weight": "balanced",
                "solver": solver,
                "C": float(c_value),
                "max_iter": int(max_iter),
                "random_state": int(random_state),
            },
            "convergence": {
                "n_iter": n_iter_actual,
                "max_iter": int(max_iter),
                "convergence_warnings": len(conv_warnings),
                "converged": converged,
            },
            "splits": splits.metadata_dict(),
            "validation_threshold_selection": threshold_info,
            "test_metrics_default_0_5": test_default,
            "test_metrics_selected_threshold": test_selected,
            "test_majority_baseline_all_zero": test_majority,
            "probability_calibration_claim": "uncalibrated_experimental_scores",
            "artifact_filename": DEFAULT_MODEL_FILENAME,
            "artifact_sha256": artifact_sha256,
            "reload_consistency_verified": False,
            "dependency_versions": _dependency_versions(),
        }

        staged_meta.write_text(json.dumps(metadata, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")
        reloaded = load_verified_artifact(staged_model, staged_meta)
        sample_X = X_test.iloc[:5]
        orig_probs = pipeline.predict_proba(sample_X)[:, 1]
        reload_probs = reloaded.predict_proba(sample_X)[:, 1]
        if not np.allclose(orig_probs, reload_probs, rtol=0.0, atol=0.0):
            raise ArtifactIntegrityError("Reloaded model predictions do not match trained pipeline.")

        metadata["reload_consistency_verified"] = True
        staged_meta.write_text(json.dumps(metadata, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")
        staged_curves.write_text(json.dumps(curves, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")

        # Exception-based backup and rollback across the 3-file bundle after staged verification.
        _publish_staged_bundle(
            {
                DEFAULT_MODEL_FILENAME: staged_model,
                DEFAULT_METADATA_FILENAME: staged_meta,
                DEFAULT_CURVES_FILENAME: staged_curves,
            },
            resolved_dir,
        )
        return metadata
    finally:
        shutil.rmtree(stage_dir, ignore_errors=True)


def load_verified_artifact(
    model_path: Path | str,
    metadata_path: Path | str,
) -> Pipeline:
    """Verify artifact SHA-256 format and value before loading trusted joblib file.

    Note: Checksums verify file integrity against metadata, not cryptographic
    authenticity when metadata itself is untrusted. Never load untrusted joblib files.
    """
    m_path = Path(model_path)
    meta_path = Path(metadata_path)
    if not m_path.exists() or not m_path.is_file():
        raise ArtifactIntegrityError(f"Model artifact not found: '{m_path}'.")
    if not meta_path.exists() or not meta_path.is_file():
        raise ArtifactIntegrityError(f"Artifact metadata not found: '{meta_path}'.")

    metadata = json.loads(meta_path.read_text(encoding="utf-8"))
    raw_expected_sha = metadata.get("artifact_sha256")
    try:
        expected_sha = validate_sha256(raw_expected_sha)
    except ValueError as exc:
        raise ArtifactIntegrityError(f"Metadata contains invalid artifact_sha256: {exc}") from exc

    actual_sha = compute_sha256(m_path)
    if actual_sha != expected_sha:
        raise ArtifactIntegrityError(
            f"Model artifact checksum mismatch: expected {expected_sha}, got {actual_sha}."
        )
    return joblib.load(m_path)


def predict_single_record(
    pipeline: Pipeline,
    record: Mapping[str, object],
    *,
    threshold: float,
) -> dict[str, object]:
    """Run inference on one validated feature dict (Class and metadata forbidden)."""
    thr = validate_threshold(threshold)
    X_row = validate_inference_features(record)
    prob = float(pipeline.predict_proba(X_row)[0, 1])
    if not math.isfinite(prob) or not (0.0 <= prob <= 1.0):
        raise ValueError(f"Model returned invalid probability score: {prob!r}.")
    pred = int(prob >= thr)
    return {
        "model_score": prob,
        "threshold": thr,
        "predicted_class": pred,
        "score_note": "uncalibrated_experimental_score_not_proof_of_fraud",
    }


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="datastack.ml_baseline",
        description="M6 baseline fraud classification training, evaluation, and artifact verification.",
    )
    parser.add_argument("command", choices=("train", "verify-artifact"))
    parser.add_argument("--path", type=Path, default=DEFAULT_DATASET_PATH)
    parser.add_argument("--expected-sha256", default=VERIFIED_ULB_SHA256)
    parser.add_argument("--artifacts-dir", type=Path, default=DEFAULT_ARTIFACTS_DIR)
    parser.add_argument("--format", choices=("human", "json"), default="human")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        safe_dir = validate_artifacts_dir(args.artifacts_dir, project_root=DEFAULT_PROJECT_ROOT)
        if args.command == "train":
            meta = train_and_evaluate(
                args.path,
                expected_sha256=args.expected_sha256,
                artifacts_dir=safe_dir,
                project_root=DEFAULT_PROJECT_ROOT,
            )
            if args.format == "json":
                _safe_write_stream(json.dumps(meta, indent=2, ensure_ascii=True), sys.stdout)
            else:
                sel = meta["validation_threshold_selection"]
                t_def = meta["test_metrics_default_0_5"]
                t_sel = meta["test_metrics_selected_threshold"]
                conv = meta["convergence"]
                assert isinstance(sel, dict) and isinstance(t_def, dict) and isinstance(t_sel, dict) and isinstance(conv, dict)
                lines = [
                    "DataStack M6 Baseline LogisticRegression Results",
                    f"  Dataset SHA-256:       {meta['dataset_sha256']}",
                    f"  Artifact SHA-256:      {meta['artifact_sha256']}",
                    f"  Converged:             {conv['converged']} (n_iter={conv['n_iter']}/{conv['max_iter']})",
                    f"  Selected Threshold:    {sel['selected_threshold']:.6f} (validation max-F1)",
                    f"  Test AP / PR-AUC / ROC:{t_def['average_precision']:.6f} / {t_def['pr_auc_trapezoidal']:.6f} / {t_def['roc_auc']:.6f}",
                    f"  Test @0.50 P/R/F1:     {t_def['precision']:.4f} / {t_def['recall']:.4f} / {t_def['f1']:.4f} CM={t_def['confusion_matrix']}",
                    f"  Test @Sel  P/R/F1:     {t_sel['precision']:.4f} / {t_sel['recall']:.4f} / {t_sel['f1']:.4f} CM={t_sel['confusion_matrix']}",
                    f"  Reload Verified:       {meta['reload_consistency_verified']}",
                ]
                _safe_write_stream("\n".join(lines), sys.stdout)
            return 0

        model_path = safe_dir / DEFAULT_MODEL_FILENAME
        metadata_path = safe_dir / DEFAULT_METADATA_FILENAME
        load_verified_artifact(model_path, metadata_path)
        meta = json.loads(metadata_path.read_text(encoding="utf-8"))
        out = {"status": "verified", "artifact_sha256": meta["artifact_sha256"], "model_path": model_path.as_posix()}
        if args.format == "json":
            _safe_write_stream(json.dumps(out, indent=2, ensure_ascii=True), sys.stdout)
        else:
            _safe_write_stream(f"Verified artifact: {model_path.as_posix()} ({meta['artifact_sha256']})", sys.stdout)
        return 0
    except Exception as exc:
        _safe_write_stream(f"Error ({type(exc).__name__}): {exc}", sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
