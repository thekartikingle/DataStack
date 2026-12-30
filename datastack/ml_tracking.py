"""Idempotent MLflow experiment tracking importer for verified M6-M8 runs (M9)."""

from __future__ import annotations

import json
import math
import subprocess
import tempfile
from pathlib import Path
from typing import Mapping
from urllib.parse import urlparse

from datastack.contracts import validate_sha256
from datastack.manifest import VERIFIED_ULB_SHA256, UnsafeOutputPathError, compute_sha256
from datastack.ml_baseline import (
    DEFAULT_ARTIFACTS_DIR as DEFAULT_M6_ARTIFACTS_DIR,
    DEFAULT_CURVES_FILENAME as DEFAULT_M6_CURVES_FILENAME,
    DEFAULT_PROJECT_ROOT,
    _is_symlink_or_reparse_point,
    validate_artifacts_dir,
)
from datastack.ml_compare import (
    CURVES_FILENAME as DEFAULT_M7_CURVES_FILENAME,
    DEFAULT_M7_ARTIFACTS_DIR,
    M6_EXPECTED_MODEL_SHA256,
    RESULTS_FILENAME as DEFAULT_M7_RESULTS_FILENAME,
    verify_m7_artifacts,
)
from datastack.ml_data import MODEL_FEATURE_COLUMNS

DEFAULT_EXPERIMENT_NAME = "datastack-fraud-intelligence-m9"
DEFAULT_M9_ARTIFACTS_DIR = Path("artifacts/m9")
DEFAULT_MLFLOW_DIR = Path("artifacts/m9/mlflow")

HISTORICAL_SOURCE_COMMITS: dict[str, str] = {
    "M6": "4d4c1d4",
    "M7": "ed1e7d1",
}


def sanitize_error_message(message: object, *, max_len: int = 400) -> str:
    """Strip control characters/newlines and bound length before logging/printing errors."""
    text = str(message).replace("\r", " ").replace("\n", " ").strip()
    cleaned = "".join(ch if ch.isprintable() else " " for ch in text)
    return cleaned[:max_len]


def validate_m9_artifacts_dir(artifacts_dir: Path, *, project_root: Path | None = None) -> Path:
    """Restrict M9 artifacts/state strictly inside the non-redirected ``artifacts/m9`` namespace."""
    resolved_root = (project_root if project_root is not None else DEFAULT_PROJECT_ROOT).resolve(strict=False)
    resolved_target = validate_artifacts_dir(artifacts_dir, project_root=resolved_root)
    m9_root = (resolved_root / DEFAULT_M9_ARTIFACTS_DIR).resolve(strict=False)
    if resolved_target != m9_root and not resolved_target.is_relative_to(m9_root):
        raise UnsafeOutputPathError(
            f"M9 artifact directory '{artifacts_dir.as_posix()}' must reside within '{m9_root.as_posix()}'."
        )
    return resolved_target


def validate_m9_local_path(path: Path, *, project_root: Path | None = None) -> Path:
    """Validate a file or directory path strictly inside ``artifacts/m9`` with reparse checks."""
    resolved_root = (project_root if project_root is not None else DEFAULT_PROJECT_ROOT).resolve(strict=False)
    m9_root = validate_m9_artifacts_dir(DEFAULT_M9_ARTIFACTS_DIR, project_root=resolved_root)
    candidate = path if path.is_absolute() else (resolved_root / path)
    check_path = candidate
    while True:
        if _is_symlink_or_reparse_point(check_path):
            raise UnsafeOutputPathError(
                f"M9 path component '{check_path.as_posix()}' must not be a symlink or reparse point."
            )
        if check_path == m9_root or check_path == resolved_root or check_path == check_path.parent:
            break
        check_path = check_path.parent
    resolved = candidate.resolve(strict=False)
    if resolved != m9_root and not resolved.is_relative_to(m9_root):
        raise UnsafeOutputPathError(
            f"M9 path '{path.as_posix()}' must reside inside '{m9_root.as_posix()}'."
        )
    return resolved


def validate_tracking_uri(tracking_uri: str, *, project_root: Path | None = None) -> str:
    """Allow either loopback HTTP tracking URI or validated local SQLite under ``artifacts/m9``."""
    if not isinstance(tracking_uri, str) or not tracking_uri.strip():
        raise ValueError("tracking_uri must be a non-empty string.")
    if tracking_uri.startswith("sqlite:///"):
        raw_path = tracking_uri[len("sqlite:///"):]
        validate_m9_local_path(Path(raw_path), project_root=project_root)
        return tracking_uri
    parsed = urlparse(tracking_uri)
    if parsed.scheme in ("http", "https") and parsed.hostname in ("127.0.0.1", "localhost"):
        return tracking_uri
    raise UnsafeOutputPathError(
        f"Unsupported tracking_uri '{sanitize_error_message(tracking_uri)}': "
        "only local sqlite:/// under artifacts/m9 or loopback HTTP (127.0.0.1/localhost) permitted."
    )


def get_default_tracking_uri(project_root: Path | None = None) -> str:
    root = (project_root if project_root is not None else DEFAULT_PROJECT_ROOT).resolve(strict=False)
    db_path = validate_m9_local_path(root / DEFAULT_MLFLOW_DIR / "mlflow.db", project_root=root)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    return f"sqlite:///{db_path.as_posix()}"


def get_default_artifact_location(project_root: Path | None = None) -> str:
    root = (project_root if project_root is not None else DEFAULT_PROJECT_ROOT).resolve(strict=False)
    art_dir = validate_m9_local_path(root / DEFAULT_MLFLOW_DIR / "mlruns", project_root=root)
    art_dir.mkdir(parents=True, exist_ok=True)
    return art_dir.as_uri()


def _detect_git_commit() -> str:
    try:
        out = subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], text=True, stderr=subprocess.DEVNULL)
        return out.strip() or "unknown"
    except Exception:
        return "unknown"


def _flatten_metrics(prefix: str, metrics: Mapping[str, object]) -> dict[str, float]:
    out: dict[str, float] = {}
    for key in (
        "average_precision",
        "pr_auc_trapezoidal",
        "roc_auc",
        "precision",
        "recall",
        "f1",
        "accuracy",
        "balanced_accuracy",
        "false_positive_rate",
        "false_negative_rate",
        "predicted_fraud_count",
        "threshold",
    ):
        val = metrics.get(key)
        if isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(float(val)):
            out[f"{prefix}_{key}"] = float(val)
    cm = metrics.get("confusion_matrix")
    if isinstance(cm, dict):
        for k in ("tn", "fp", "fn", "tp"):
            v = cm.get(k)
            if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v)):
                out[f"{prefix}_{k}"] = float(v)
    return out


def _expected_run_payload(
    *,
    family: str,
    entry: Mapping[str, object],
    results: Mapping[str, object],
    dataset_sha: str,
    resolved_m6: Path,
    resolved_m7: Path,
) -> tuple[dict[str, str], dict[str, str], dict[str, float], Path, str]:
    model_sha = validate_sha256(entry["artifact_sha256"])
    source_milestone = "M6" if family == "logistic_regression" else "M7"
    source_commit = HISTORICAL_SOURCE_COMMITS[source_milestone]

    splits = results.get("splits", {})
    assert isinstance(splits, dict)
    tr = splits.get("train", {})
    va = splits.get("validation", {})
    te = splits.get("test", {})

    if family == "logistic_regression":
        curve_path = resolved_m6 / DEFAULT_M6_CURVES_FILENAME
        if not curve_path.is_file():
            raise ValueError(f"Missing curve artifact: '{curve_path}'.")
        curves_sha = compute_sha256(curve_path)
    else:
        curve_path = resolved_m7 / DEFAULT_M7_CURVES_FILENAME
        if not curve_path.is_file():
            raise ValueError(f"Missing curve artifact: '{curve_path}'.")
        curves_sha = compute_sha256(curve_path)
        expected_curves_sha = validate_sha256(results["curves_sha256"])
        if curves_sha != expected_curves_sha:
            raise ValueError(f"Curve artifact checksum mismatch: expected {expected_curves_sha}, got {curves_sha}.")

    expected_tags: dict[str, str] = {
        "import_source": "historical_verified_artifact",
        "retrained": "false",
        "import_key": f"{family}:{model_sha}:{dataset_sha}",
        "model_family": family,
        "source_milestone": source_milestone,
        "source_git_commit": source_commit,
        "dataset_sha256": dataset_sha,
        "model_sha256": model_sha,
        "score_semantics": str(entry.get("score_semantics", "unknown")),
        "feature_schema": ",".join(MODEL_FEATURE_COLUMNS),
        "recommended_by_m7_val_ap": str(family == results.get("recommended_model_family")).lower(),
        "curves_artifact_filename": curve_path.name,
        "curves_artifact_sha256": curves_sha,
        "split_train_row_range": f"{tr.get('start_source_row_id')}-{tr.get('end_source_row_id')}",
        "split_val_row_range": f"{va.get('start_source_row_id')}-{va.get('end_source_row_id')}",
        "split_test_row_range": f"{te.get('start_source_row_id')}-{te.get('end_source_row_id')}",
    }

    expected_params: dict[str, str] = {}
    hp = entry.get("hyperparameters", {})
    if isinstance(hp, dict):
        expected_params.update({str(k): str(v) for k, v in hp.items()})
    expected_params["preprocessing"] = str(entry.get("preprocessing", "unknown"))
    expected_params["split_train_rows"] = str(tr.get("row_count"))
    expected_params["split_val_rows"] = str(va.get("row_count"))
    expected_params["split_test_rows"] = str(te.get("row_count"))
    expected_params["split_train_fraud"] = str(tr.get("fraud_count"))
    expected_params["split_val_fraud"] = str(va.get("fraud_count"))
    expected_params["split_test_fraud"] = str(te.get("fraud_count"))

    expected_metrics: dict[str, float] = {}
    val_sel = entry.get("validation_threshold_selection", {})
    if isinstance(val_sel, dict):
        if isinstance(val_sel.get("validation_metrics_selected"), dict):
            expected_metrics.update(_flatten_metrics("val_selected", val_sel["validation_metrics_selected"]))
        if isinstance(val_sel.get("validation_metrics_reference"), dict):
            expected_metrics.update(_flatten_metrics("val_ref", val_sel["validation_metrics_reference"]))
    if isinstance(entry.get("test_metrics_selected"), dict):
        expected_metrics.update(_flatten_metrics("test_selected", entry["test_metrics_selected"]))
    if isinstance(entry.get("test_metrics_reference"), dict):
        expected_metrics.update(_flatten_metrics("test_ref", entry["test_metrics_reference"]))
    for dur_key in ("train_duration_seconds", "validation_eval_duration_seconds", "test_eval_duration_seconds"):
        dval = entry.get(dur_key)
        if isinstance(dval, (int, float)) and not isinstance(dval, bool) and math.isfinite(float(dval)):
            expected_metrics[dur_key] = float(dval)

    return expected_tags, expected_params, expected_metrics, curve_path, curves_sha


def _verify_single_run(
    client: object,
    run: object,
    *,
    family: str,
    expected_tags: Mapping[str, str],
    expected_params: Mapping[str, str],
    expected_metrics: Mapping[str, float],
    expected_curve_name: str,
    expected_curve_sha: str,
) -> None:
    tags = dict(getattr(run.data, "tags", {}) or {})  # type: ignore[attr-defined]
    params = dict(getattr(run.data, "params", {}) or {})  # type: ignore[attr-defined]
    metrics = dict(getattr(run.data, "metrics", {}) or {})  # type: ignore[attr-defined]
    run_id = str(run.info.run_id)  # type: ignore[attr-defined]

    if tags.get("import_complete") != "true":
        raise ValueError(f"Imported run '{run_id}' for '{family}' is not marked import_complete=true.")
    for k, exp_v in expected_tags.items():
        act_v = tags.get(k)
        if act_v != exp_v:
            raise ValueError(f"Tag mismatch on '{family}' ({k}): expected {exp_v!r}, got {act_v!r}.")
    if "import_git_commit" not in tags or not tags["import_git_commit"].strip():
        raise ValueError(f"Missing import_git_commit tag on '{family}' ({run_id}).")

    for k, exp_v in expected_params.items():
        act_v = params.get(k)
        if act_v != exp_v:
            raise ValueError(f"Param mismatch on '{family}' ({k}): expected {exp_v!r}, got {act_v!r}.")

    for k, exp_v in expected_metrics.items():
        if k not in metrics:
            raise ValueError(f"Missing metric '{k}' on '{family}' ({run_id}).")
        act_v = float(metrics[k])
        if not math.isfinite(act_v) or not math.isclose(act_v, exp_v, rel_tol=1e-12, abs_tol=1e-12):
            raise ValueError(f"Metric mismatch on '{family}' ({k}): expected {exp_v!r}, got {act_v!r}.")

    with tempfile.TemporaryDirectory(prefix="mlflow_curve_verify_") as tmpdir:
        downloaded = client.download_artifacts(run_id, f"curves/{expected_curve_name}", tmpdir)  # type: ignore[attr-defined]
        actual_curve_sha = compute_sha256(Path(downloaded))
        if actual_curve_sha != expected_curve_sha:
            raise ValueError(
                f"Curve artifact checksum mismatch on '{family}' ({run_id}): "
                f"expected {expected_curve_sha}, got {actual_curve_sha}."
            )


def ensure_experiment(client: object, experiment_name: str, artifact_location: str) -> str:
    exp = client.get_experiment_by_name(experiment_name)  # type: ignore[attr-defined]
    if exp is not None:
        return str(exp.experiment_id)
    return str(client.create_experiment(experiment_name, artifact_location=artifact_location))  # type: ignore[attr-defined]


def _find_matching_runs(client: object, experiment_id: str, import_key: str) -> tuple[list[object], list[object]]:
    """Return (finished_complete_runs, incomplete_runs) matching an import_key."""
    runs = client.search_runs(  # type: ignore[attr-defined]
        experiment_ids=[experiment_id],
        filter_string=f"tags.import_key = '{import_key}'",
        max_results=50,
    )
    finished: list[object] = []
    incomplete: list[object] = []
    for run in runs:
        tags = getattr(run.data, "tags", {}) or {}
        if run.info.status == "FINISHED" and tags.get("import_complete") == "true":
            finished.append(run)
        else:
            incomplete.append(run)
    return finished, incomplete


def import_historical_runs(
    *,
    tracking_uri: str | None = None,
    artifact_location: str | None = None,
    experiment_name: str = DEFAULT_EXPERIMENT_NAME,
    m6_artifacts_dir: Path = DEFAULT_M6_ARTIFACTS_DIR,
    m7_artifacts_dir: Path = DEFAULT_M7_ARTIFACTS_DIR,
    expected_m6_model_sha256: str | None = M6_EXPECTED_MODEL_SHA256,
    project_root: Path | None = None,
    import_git_commit: str | None = None,
) -> dict[str, object]:
    """Idempotently import verified M6/M7 model results into local MLflow tracking."""
    import mlflow
    from mlflow.tracking import MlflowClient

    resolved_root = (project_root if project_root is not None else DEFAULT_PROJECT_ROOT).resolve(strict=False)
    resolved_m6 = m6_artifacts_dir if m6_artifacts_dir.is_absolute() else (resolved_root / m6_artifacts_dir)
    resolved_m7 = m7_artifacts_dir if m7_artifacts_dir.is_absolute() else (resolved_root / m7_artifacts_dir)

    m7_status = verify_m7_artifacts(
        resolved_m7,
        m6_artifacts_dir=resolved_m6,
        expected_m6_model_sha256=expected_m6_model_sha256,
        project_root=resolved_root,
    )
    results = json.loads((resolved_m7 / DEFAULT_M7_RESULTS_FILENAME).read_text(encoding="utf-8"))
    dataset_sha = validate_sha256(results.get("dataset_sha256", VERIFIED_ULB_SHA256))
    imp_commit = import_git_commit or _detect_git_commit()

    uri = validate_tracking_uri(tracking_uri or get_default_tracking_uri(resolved_root), project_root=resolved_root)
    art_loc = artifact_location or get_default_artifact_location(resolved_root)

    mlflow.set_tracking_uri(uri)
    client = MlflowClient(tracking_uri=uri)
    exp_id = ensure_experiment(client, experiment_name, art_loc)

    models_section = results["models"]
    assert isinstance(models_section, dict)
    summary: dict[str, dict[str, str]] = {}

    for family in ("logistic_regression", "random_forest", "xgboost", "isolation_forest"):
        entry = models_section[family]
        exp_tags, exp_params, exp_metrics, curve_path, curve_sha = _expected_run_payload(
            family=family,
            entry=entry,
            results=results,
            dataset_sha=dataset_sha,
            resolved_m6=resolved_m6,
            resolved_m7=resolved_m7,
        )
        import_key = exp_tags["import_key"]
        finished, incomplete = _find_matching_runs(client, exp_id, import_key)
        if len(finished) > 1:
            raise ValueError(
                f"Duplicate completed MLflow import runs detected for '{family}' ({import_key}): "
                f"{[r.info.run_id for r in finished]}."
            )
        if len(finished) == 1:
            _verify_single_run(
                client,
                finished[0],
                family=family,
                expected_tags=exp_tags,
                expected_params=exp_params,
                expected_metrics=exp_metrics,
                expected_curve_name=curve_path.name,
                expected_curve_sha=curve_sha,
            )
            summary[family] = {
                "status": "skipped_existing",
                "run_id": str(finished[0].info.run_id),
                "model_sha256": exp_tags["model_sha256"],
            }
            continue

        # Safely clean up incomplete/failed prior attempts before retrying.
        for inc_run in incomplete:
            client.delete_run(str(inc_run.info.run_id))

        with mlflow.start_run(experiment_id=exp_id, run_name=f"historical_{family}") as run:
            run_id = str(run.info.run_id)
            run_tags = {**exp_tags, "import_git_commit": imp_commit, "import_complete": "false"}
            mlflow.set_tags(run_tags)
            mlflow.log_params(exp_params)
            mlflow.log_metrics(exp_metrics)
            mlflow.log_artifact(str(curve_path), artifact_path="curves")
            mlflow.set_tag("import_complete", "true")
            summary[family] = {
                "status": "imported",
                "run_id": run_id,
                "model_sha256": exp_tags["model_sha256"],
            }

    return {
        "tracking_uri": uri,
        "experiment_name": experiment_name,
        "experiment_id": exp_id,
        "verified_m7_status": m7_status["status"],
        "runs": summary,
    }


def verify_tracking_imports(
    *,
    tracking_uri: str | None = None,
    experiment_name: str = DEFAULT_EXPERIMENT_NAME,
    m6_artifacts_dir: Path = DEFAULT_M6_ARTIFACTS_DIR,
    m7_artifacts_dir: Path = DEFAULT_M7_ARTIFACTS_DIR,
    expected_m6_model_sha256: str | None = M6_EXPECTED_MODEL_SHA256,
    project_root: Path | None = None,
) -> dict[str, object]:
    """Verify all 4 imported runs match original tags, params, metrics, and curve checksums."""
    from mlflow.tracking import MlflowClient

    resolved_root = (project_root if project_root is not None else DEFAULT_PROJECT_ROOT).resolve(strict=False)
    resolved_m6 = m6_artifacts_dir if m6_artifacts_dir.is_absolute() else (resolved_root / m6_artifacts_dir)
    resolved_m7 = m7_artifacts_dir if m7_artifacts_dir.is_absolute() else (resolved_root / m7_artifacts_dir)

    verify_m7_artifacts(
        resolved_m7,
        m6_artifacts_dir=resolved_m6,
        expected_m6_model_sha256=expected_m6_model_sha256,
        project_root=resolved_root,
    )
    results = json.loads((resolved_m7 / DEFAULT_M7_RESULTS_FILENAME).read_text(encoding="utf-8"))
    dataset_sha = validate_sha256(results["dataset_sha256"])

    uri = validate_tracking_uri(tracking_uri or get_default_tracking_uri(resolved_root), project_root=resolved_root)
    client = MlflowClient(tracking_uri=uri)
    exp = client.get_experiment_by_name(experiment_name)
    if exp is None:
        raise ValueError(f"MLflow experiment '{experiment_name}' not found at {uri}.")

    verified: dict[str, dict[str, object]] = {}
    for family in ("logistic_regression", "random_forest", "xgboost", "isolation_forest"):
        entry = results["models"][family]
        exp_tags, exp_params, exp_metrics, curve_path, curve_sha = _expected_run_payload(
            family=family,
            entry=entry,
            results=results,
            dataset_sha=dataset_sha,
            resolved_m6=resolved_m6,
            resolved_m7=resolved_m7,
        )
        finished, _ = _find_matching_runs(client, str(exp.experiment_id), exp_tags["import_key"])
        if len(finished) != 1:
            raise ValueError(
                f"Expected exactly 1 completed imported run for '{family}' ({exp_tags['import_key']}); "
                f"found {len(finished)}."
            )
        run = finished[0]
        _verify_single_run(
            client,
            run,
            family=family,
            expected_tags=exp_tags,
            expected_params=exp_params,
            expected_metrics=exp_metrics,
            expected_curve_name=curve_path.name,
            expected_curve_sha=curve_sha,
        )
        verified[family] = {
            "run_id": str(run.info.run_id),
            "model_sha256": exp_tags["model_sha256"],
            "source_git_commit": exp_tags["source_git_commit"],
            "curves_artifact_sha256": curve_sha,
            "verified_metric_count": len(exp_metrics),
            "verified_param_count": len(exp_params),
        }

    return {
        "status": "verified",
        "tracking_uri": uri,
        "experiment_name": experiment_name,
        "verified_runs": verified,
    }
