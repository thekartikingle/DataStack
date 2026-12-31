"""MLflow Model Registry (alias-based), bundle integrity ledger, lifecycle recovery, and audit trail (M9)."""

from __future__ import annotations

import json
import math
import os
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Mapping

import joblib
import numpy as np
import pandas as pd

from datastack.contracts import validate_sha256
from datastack.explainability import find_fraud_class_index
from datastack.manifest import compute_sha256
from datastack.ml_baseline import (
    DEFAULT_ARTIFACTS_DIR as DEFAULT_M6_ARTIFACTS_DIR,
    DEFAULT_MODEL_FILENAME as DEFAULT_M6_MODEL_FILENAME,
    DEFAULT_PROJECT_ROOT,
)
from datastack.ml_compare import (
    DEFAULT_M7_ARTIFACTS_DIR,
    IF_MODEL_FILENAME,
    M6_EXPECTED_MODEL_SHA256,
    RESULTS_FILENAME as DEFAULT_M7_RESULTS_FILENAME,
    RF_MODEL_FILENAME,
    XGB_MODEL_FILENAME,
    verify_m7_artifacts,
)
from datastack.ml_data import MODEL_FEATURE_COLUMNS
from datastack.ml_models import compute_isolation_forest_scores
from datastack.ml_risk import (
    DEFAULT_M8_ARTIFACTS_DIR,
    POLICY_FILENAME,
    load_verified_policy,
)
from datastack.risk_policy import validate_policy_document
from datastack.ml_tracking import (
    DEFAULT_EXPERIMENT_NAME,
    ensure_experiment,
    get_default_artifact_location,
    get_default_tracking_uri,
    sanitize_error_message,
    validate_m9_local_path,
    validate_tracking_uri,
)

SUPERVISED_MODEL_NAME = "datastack-fraud-classifier"
ANOMALY_MODEL_NAME = "datastack-anomaly-detector"
CHAMPION_ALIAS = "champion"
AUDIT_LOG_PATH = Path("artifacts/m9/lifecycle_audit.jsonl")
VERIFICATION_LEDGER_PATH = Path("artifacts/m9/registry_verifications.json")

SUPERVISED_FAMILIES: frozenset[str] = frozenset({"logistic_regression", "random_forest", "xgboost"})


class LifecycleError(ValueError):
    """Raised when model registration, integrity verification, promotion, rollback, or recovery fails."""


def _is_not_found_error(exc: Exception) -> bool:
    """Return True only for MLflow RESOURCE_DOES_NOT_EXIST; never swallow other errors."""
    return str(getattr(exc, "error_code", "")) == "RESOURCE_DOES_NOT_EXIST"


def _is_missing_alias_error(exc: Exception) -> bool:
    """Return True for MLflow missing-alias error (RESOURCE_DOES_NOT_EXIST or MLflow 3.19 alias not found)."""
    code = str(getattr(exc, "error_code", ""))
    if code == "RESOURCE_DOES_NOT_EXIST":
        return True
    msg = str(exc).lower()
    return code == "INVALID_PARAMETER_VALUE" and "alias" in msg and "not found" in msg


def _append_audit_record(audit_path: Path, record: Mapping[str, object]) -> None:
    audit_path.parent.mkdir(parents=True, exist_ok=True)
    with audit_path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=True) + "\n")
        handle.flush()
        os.fsync(handle.fileno())


def _resolve_audit_path(audit_path: Path | None, project_root: Path) -> Path:
    raw = audit_path if audit_path is not None else (project_root / AUDIT_LOG_PATH)
    return validate_m9_local_path(raw, project_root=project_root)


def _resolve_ledger_path(ledger_path: Path | None, project_root: Path) -> Path:
    raw = ledger_path if ledger_path is not None else (project_root / VERIFICATION_LEDGER_PATH)
    return validate_m9_local_path(raw, project_root=project_root)


def read_audit_history(audit_path: Path | None = None, *, project_root: Path | None = None) -> list[dict[str, object]]:
    resolved_root = (project_root if project_root is not None else DEFAULT_PROJECT_ROOT).resolve(strict=False)
    path = _resolve_audit_path(audit_path, resolved_root)
    if not path.exists():
        return []
    records: list[dict[str, object]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            records.append(json.loads(line))
    return records


def _load_verification_ledger(ledger_path: Path) -> dict[str, dict[str, dict[str, object]]]:
    if not ledger_path.exists():
        return {}
    data = json.loads(ledger_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise LifecycleError("Trusted registry verification ledger must be a JSON object.")
    return data


def _save_verification_ledger(ledger_path: Path, ledger: Mapping[str, object]) -> None:
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".m9_ledger_", dir=ledger_path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(ledger, indent=2, ensure_ascii=True) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, ledger_path)
    except Exception:
        Path(tmp_name).unlink(missing_ok=True)
        raise


def _hash_directory_files(bundle_dir: Path) -> dict[str, str]:
    file_hashes: dict[str, str] = {}
    for p in sorted(bundle_dir.rglob("*")):
        if p.is_file():
            rel = p.relative_to(bundle_dir).as_posix()
            file_hashes[rel] = compute_sha256(p)
    if not file_hashes:
        raise LifecycleError(f"Registered model bundle directory '{bundle_dir.as_posix()}' contains no files.")
    return file_hashes


def _download_and_hash_bundle(
    client: object,
    model_name: str,
    version: str,
    *,
    tracking_uri: str | None = None,
    project_root: Path | None = None,
) -> tuple[str, dict[str, str]]:
    """Download registered model version files into temp dir and hash every file.

    Supports cross-platform Windows-to-Linux serving when MLflow's SQLite DB retains
    a Windows ``file:///E:/.../artifacts/m9/mlflow/mlruns/models/<id>/artifacts`` URI
    by resolving the matching validated local bundle directory without modifying DB state.
    """
    import mlflow
    import mlflow.artifacts

    mv = client.get_model_version(model_name, str(version))  # type: ignore[attr-defined]
    source_uri = str(mv.source)
    tmpdir = tempfile.mkdtemp(prefix="mlflow_bundle_verify_")
    prev_uri = mlflow.get_tracking_uri()
    try:
        if tracking_uri is not None:
            mlflow.set_tracking_uri(tracking_uri)
        local_dir: Path | None = None
        download_exc: Exception | None = None
        try:
            candidate = Path(
                mlflow.artifacts.download_artifacts(
                    artifact_uri=source_uri,
                    dst_path=tmpdir,
                    tracking_uri=tracking_uri,
                )
            )
            if candidate.is_dir() and any(candidate.iterdir()):
                local_dir = candidate
        except Exception as exc:
            download_exc = exc

        if local_dir is None:
            if not source_uri.startswith("models:/m-"):
                if download_exc is not None:
                    raise download_exc
                raise LifecycleError(f"No artifacts downloaded for '{model_name}' v{version}.")
            model_id = source_uri[len("models:/"):].split("/")[0]
            if not model_id or not all(ch.isalnum() or ch in ("-", "_") for ch in model_id):
                if download_exc is not None:
                    raise download_exc
                raise LifecycleError(f"Invalid MLflow model id in source URI for '{model_name}' v{version}.")
            root = (project_root if project_root is not None else DEFAULT_PROJECT_ROOT).resolve(strict=False)
            candidate_dir = validate_m9_local_path(
                root / "artifacts" / "m9" / "mlflow" / "mlruns" / "models" / model_id / "artifacts",
                project_root=root,
            )
            if not candidate_dir.is_dir():
                if download_exc is not None:
                    raise download_exc
                raise LifecycleError(f"Local fallback bundle directory missing for '{model_name}' v{version}.")
            local_dir = Path(tmpdir) / "artifacts"
            if local_dir.exists():
                shutil.rmtree(local_dir)
            shutil.copytree(candidate_dir, local_dir)
    finally:
        if tracking_uri is not None:
            mlflow.set_tracking_uri(prev_uri)
    return tmpdir, _hash_directory_files(local_dir)


def _find_version_by_model_sha(client: object, model_name: str, model_sha256: str) -> object | None:
    versions = client.search_model_versions(f"name='{model_name}'")  # type: ignore[attr-defined]
    matches = [mv for mv in versions if (getattr(mv, "tags", {}) or {}).get("model_sha256") == model_sha256]
    if len(matches) > 1:
        raise LifecycleError(
            f"Duplicate registered versions found for '{model_name}' with model_sha256={model_sha256}: "
            f"{[str(m.version) for m in matches]}."
        )
    return matches[0] if matches else None


def verify_registered_version_integrity(
    *,
    model_name: str,
    version: str,
    tracking_uri: str | None = None,
    ledger_path: Path | None = None,
    project_root: Path | None = None,
    expected_source_sha256: str | None = None,
) -> dict[str, object]:
    """Verify actual registered bundle file checksums against trusted local ledger before loading."""
    from mlflow.tracking import MlflowClient

    resolved_root = (project_root if project_root is not None else DEFAULT_PROJECT_ROOT).resolve(strict=False)
    resolved_ledger = _resolve_ledger_path(ledger_path, resolved_root)
    uri = validate_tracking_uri(tracking_uri or get_default_tracking_uri(resolved_root), project_root=resolved_root)
    client = MlflowClient(tracking_uri=uri)

    ledger = _load_verification_ledger(resolved_ledger)
    entry = ledger.get(model_name, {}).get(str(version))
    if not isinstance(entry, dict):
        raise LifecycleError(
            f"Registered version '{model_name}' v{version} is missing from trusted local verification ledger."
        )

    ledger_sha = validate_sha256(entry.get("source_artifact_sha256"))
    if expected_source_sha256 is not None and ledger_sha != validate_sha256(expected_source_sha256):
        raise LifecycleError(
            f"Ledger source_artifact_sha256 mismatch for '{model_name}' v{version}."
        )

    mv = client.get_model_version(model_name, str(version))
    tags = dict(getattr(mv, "tags", {}) or {})
    if tags.get("model_sha256") != ledger_sha:
        raise LifecycleError(
            f"Registry tag model_sha256 tampered or mismatched on '{model_name}' v{version}."
        )
    for field_name in ("model_family", "dataset_sha256", "feature_schema", "score_semantics"):
        if tags.get(field_name) != entry.get(field_name):
            raise LifecycleError(
                f"Registry tag '{field_name}' mismatch on '{model_name}' v{version}."
            )

    expected_files = entry.get("registered_bundle_files")
    if not isinstance(expected_files, dict) or not expected_files:
        raise LifecycleError(f"Ledger entry for '{model_name}' v{version} has no bundle file checksums.")

    tmpdir, actual_files = _download_and_hash_bundle(
        client,
        model_name,
        str(version),
        tracking_uri=uri,
        project_root=resolved_root,
    )
    try:
        if set(actual_files.keys()) != set(expected_files.keys()):
            raise LifecycleError(
                f"Registered bundle file set mismatch on '{model_name}' v{version}: "
                f"expected={sorted(expected_files.keys())}, actual={sorted(actual_files.keys())}."
            )
        for rel_path, exp_hash in expected_files.items():
            if actual_files[rel_path] != exp_hash:
                raise LifecycleError(
                    f"Registered bundle checksum mismatch on '{model_name}' v{version} file '{rel_path}'."
                )
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)

    return entry


def register_verified_models(
    *,
    X_val_sample: pd.DataFrame,
    tracking_uri: str | None = None,
    artifact_location: str | None = None,
    experiment_name: str = DEFAULT_EXPERIMENT_NAME,
    m6_artifacts_dir: Path = DEFAULT_M6_ARTIFACTS_DIR,
    m7_artifacts_dir: Path = DEFAULT_M7_ARTIFACTS_DIR,
    m8_artifacts_dir: Path = DEFAULT_M8_ARTIFACTS_DIR,
    audit_path: Path | None = None,
    ledger_path: Path | None = None,
    expected_m6_model_sha256: str | None = M6_EXPECTED_MODEL_SHA256,
    project_root: Path | None = None,
    operator: str = "local_operator",
) -> dict[str, object]:
    """Register verified M6/M7 models with interface-accurate signatures and verify existing versions."""
    import mlflow
    import mlflow.sklearn
    import mlflow.xgboost
    from mlflow.models import infer_signature
    from mlflow.tracking import MlflowClient

    resolved_root = (project_root if project_root is not None else DEFAULT_PROJECT_ROOT).resolve(strict=False)
    resolved_m6 = m6_artifacts_dir if m6_artifacts_dir.is_absolute() else (resolved_root / m6_artifacts_dir)
    resolved_m7 = m7_artifacts_dir if m7_artifacts_dir.is_absolute() else (resolved_root / m7_artifacts_dir)
    resolved_m8 = m8_artifacts_dir if m8_artifacts_dir.is_absolute() else (resolved_root / m8_artifacts_dir)
    resolved_audit = _resolve_audit_path(audit_path, resolved_root)
    resolved_ledger = _resolve_ledger_path(ledger_path, resolved_root)

    m7_status = verify_m7_artifacts(
        resolved_m7,
        m6_artifacts_dir=resolved_m6,
        expected_m6_model_sha256=expected_m6_model_sha256,
        project_root=resolved_root,
    )
    rf_sha_verified = validate_sha256(m7_status["verified_model_sha256"]["random_forest"])  # type: ignore[index]
    policy = load_verified_policy(resolved_m8, expected_model_sha256=rf_sha_verified, project_root=resolved_root)
    policy_sha = compute_sha256(resolved_m8 / POLICY_FILENAME)
    policy_model_sha = validate_sha256(policy["model_sha256"])

    results = json.loads((resolved_m7 / DEFAULT_M7_RESULTS_FILENAME).read_text(encoding="utf-8"))
    dataset_sha = validate_sha256(results["dataset_sha256"])
    X_sample = X_val_sample.loc[:, list(MODEL_FEATURE_COLUMNS)].astype(np.float64).copy()

    uri = validate_tracking_uri(tracking_uri or get_default_tracking_uri(resolved_root), project_root=resolved_root)
    art_loc = artifact_location or get_default_artifact_location(resolved_root)
    mlflow.set_tracking_uri(uri)
    client = MlflowClient(tracking_uri=uri)
    exp_id = ensure_experiment(client, experiment_name, art_loc)
    ledger = _load_verification_ledger(resolved_ledger)

    file_map = {
        "logistic_regression": resolved_m6 / DEFAULT_M6_MODEL_FILENAME,
        "random_forest": resolved_m7 / RF_MODEL_FILENAME,
        "xgboost": resolved_m7 / XGB_MODEL_FILENAME,
        "isolation_forest": resolved_m7 / IF_MODEL_FILENAME,
    }

    registered: dict[str, dict[str, object]] = {}
    rf_version_str: str | None = None

    for family, model_path in file_map.items():
        entry = results["models"][family]
        model_sha = validate_sha256(entry["artifact_sha256"])
        if compute_sha256(model_path) != model_sha:
            raise LifecycleError(f"Model checksum mismatch prior to registration for '{family}'.")

        val_ap = float(entry["validation_threshold_selection"]["validation_metrics_reference"]["average_precision"])
        if not (math.isfinite(val_ap) and 0.0 <= val_ap <= 1.0):
            raise LifecycleError(f"Invalid val_average_precision for '{family}': {val_ap!r}.")

        reg_name = SUPERVISED_MODEL_NAME if family in SUPERVISED_FAMILIES else ANOMALY_MODEL_NAME
        model_obj = joblib.load(model_path)
        if family in SUPERVISED_FAMILIES:
            fraud_idx = find_fraud_class_index(model_obj, fraud_class=1)
            orig_out = np.asarray(model_obj.predict_proba(X_sample)[:, fraud_idx], dtype=np.float64)
        else:
            orig_out = compute_isolation_forest_scores(model_obj, X_sample)

        existing = _find_version_by_model_sha(client, reg_name, model_sha)
        if existing is not None:
            ver_str = str(existing.version)  # type: ignore[attr-defined]
            # Never skip solely on tags: verify actual registered bundle checksums & predictions.
            verify_registered_version_integrity(
                model_name=reg_name,
                version=ver_str,
                tracking_uri=uri,
                ledger_path=resolved_ledger,
                project_root=resolved_root,
                expected_source_sha256=model_sha,
            )
            reg_uri = f"models:/{reg_name}/{ver_str}"
            reloaded = mlflow.xgboost.load_model(reg_uri) if family == "xgboost" else mlflow.sklearn.load_model(reg_uri)
            if family in SUPERVISED_FAMILIES:
                r_idx = find_fraud_class_index(reloaded, fraud_class=1)
                rel_out = np.asarray(reloaded.predict_proba(X_sample)[:, r_idx], dtype=np.float64)
            else:
                rel_out = compute_isolation_forest_scores(reloaded, X_sample)
            max_diff = float(np.max(np.abs(orig_out - rel_out))) if len(orig_out) else 0.0
            if not np.allclose(orig_out, rel_out, rtol=1e-12, atol=1e-12):
                raise LifecycleError(f"Existing registered '{family}' v{ver_str} prediction mismatch (max_diff={max_diff}).")

            registered[family] = {
                "registered_model": reg_name,
                "version": ver_str,
                "status": "verified_existing",
                "model_sha256": model_sha,
                "max_abs_reload_diff": max_diff,
            }
            if family == "random_forest":
                rf_version_str = ver_str
            continue

        # Configure pyfunc_predict_fn and signature so signature matches the actual exposed interface.
        if family in ("logistic_regression", "random_forest"):
            sig = infer_signature(X_sample, model_obj.predict_proba(X_sample))
            signature_interface = "predict_proba"
        elif family == "isolation_forest":
            sig = infer_signature(X_sample, model_obj.decision_function(X_sample))
            signature_interface = "decision_function"
        else:
            # mlflow.xgboost pyfunc defaults to predict() class labels; document predict_proba separately.
            sig = infer_signature(X_sample, model_obj.predict(X_sample))
            signature_interface = "predict_class_label_native_xgboost_pyfunc"

        with mlflow.start_run(experiment_id=exp_id, run_name=f"registry_{family}") as run:
            artifact_subpath = "model"
            if family == "xgboost":
                mlflow.xgboost.log_model(model_obj, name=artifact_subpath, signature=sig)
            elif family == "random_forest":
                mlflow.sklearn.log_model(
                    model_obj,
                    name=artifact_subpath,
                    signature=sig,
                    pyfunc_predict_fn="predict_proba",
                    skops_trusted_types=["sklearn.tree._tree.Tree"],
                )
            elif family == "isolation_forest":
                mlflow.sklearn.log_model(
                    model_obj,
                    name=artifact_subpath,
                    signature=sig,
                    pyfunc_predict_fn="decision_function",
                    skops_trusted_types=["sklearn.tree._tree.Tree"],
                )
            else:
                mlflow.sklearn.log_model(
                    model_obj,
                    name=artifact_subpath,
                    signature=sig,
                    pyfunc_predict_fn="predict_proba",
                )

            model_uri = f"runs:/{run.info.run_id}/{artifact_subpath}"
            mv = mlflow.register_model(model_uri=model_uri, name=reg_name)
            ver_str = str(mv.version)

            policy_compatible = (family in SUPERVISED_FAMILIES) and (model_sha == policy_model_sha)
            tags = {
                "model_family": family,
                "model_sha256": model_sha,
                "dataset_sha256": dataset_sha,
                "feature_schema": ",".join(MODEL_FEATURE_COLUMNS),
                "score_semantics": str(entry.get("score_semantics", "unknown")),
                "signature_interface": signature_interface,
                "val_average_precision": repr(val_ap),
                "source_artifact_path": model_path.as_posix(),
                "policy_compatible": str(policy_compatible).lower(),
                "policy_version": str(policy["policy_version"]) if policy_compatible else "none",
                "policy_sha256": policy_sha if policy_compatible else "none",
                "policy_compatible_model_sha256": policy_model_sha if policy_compatible else "none",
            }
            for tk, tv in tags.items():
                client.set_model_version_tag(reg_name, ver_str, tk, tv)

            tmpdir, bundle_hashes = _download_and_hash_bundle(client, reg_name, ver_str, tracking_uri=uri)
            shutil.rmtree(tmpdir, ignore_errors=True)

            reg_uri = f"models:/{reg_name}/{ver_str}"
            reloaded = mlflow.xgboost.load_model(reg_uri) if family == "xgboost" else mlflow.sklearn.load_model(reg_uri)
            if family in SUPERVISED_FAMILIES:
                r_idx = find_fraud_class_index(reloaded, fraud_class=1)
                rel_out = np.asarray(reloaded.predict_proba(X_sample)[:, r_idx], dtype=np.float64)
            else:
                rel_out = compute_isolation_forest_scores(reloaded, X_sample)

            max_diff = float(np.max(np.abs(orig_out - rel_out))) if len(orig_out) else 0.0
            if not np.allclose(orig_out, rel_out, rtol=1e-12, atol=1e-12):
                raise LifecycleError(f"Registry-loaded '{family}' prediction mismatch (max_abs_diff={max_diff}).")

            ledger.setdefault(reg_name, {})[ver_str] = {
                "model_family": family,
                "source_artifact_path": model_path.as_posix(),
                "source_artifact_sha256": model_sha,
                "dataset_sha256": dataset_sha,
                "feature_schema": ",".join(MODEL_FEATURE_COLUMNS),
                "score_semantics": str(entry.get("score_semantics", "unknown")),
                "signature_interface": signature_interface,
                "val_average_precision": val_ap,
                "registered_bundle_files": bundle_hashes,
                "max_abs_reload_diff": max_diff,
                "verified_at_utc": datetime.now(timezone.utc).isoformat(),
            }
            _save_verification_ledger(resolved_ledger, ledger)

            registered[family] = {
                "registered_model": reg_name,
                "version": ver_str,
                "status": "registered",
                "model_sha256": model_sha,
                "signature_interface": signature_interface,
                "max_abs_reload_diff": max_diff,
                "policy_compatible": policy_compatible,
            }
            if family == "random_forest":
                rf_version_str = ver_str

    assert rf_version_str is not None
    current_champ = get_current_champion(tracking_uri=uri, model_name=SUPERVISED_MODEL_NAME, project_root=resolved_root)
    if current_champ is None:
        promote_model_version(
            model_name=SUPERVISED_MODEL_NAME,
            target_version=rf_version_str,
            tracking_uri=uri,
            policy=policy,
            policy_sha256=policy_sha,
            operator=operator,
            reason="Initial champion assignment: M7 validation Average Precision winner (rf_06).",
            approved=True,
            audit_path=resolved_audit,
            ledger_path=resolved_ledger,
            project_root=resolved_root,
        )

    return {
        "tracking_uri": uri,
        "registered": registered,
        "champion": get_current_champion(tracking_uri=uri, model_name=SUPERVISED_MODEL_NAME, project_root=resolved_root),
    }


def get_current_champion(
    *,
    tracking_uri: str | None = None,
    model_name: str = SUPERVISED_MODEL_NAME,
    project_root: Path | None = None,
) -> dict[str, object] | None:
    from mlflow.exceptions import MlflowException
    from mlflow.tracking import MlflowClient

    resolved_root = (project_root if project_root is not None else DEFAULT_PROJECT_ROOT).resolve(strict=False)
    uri = validate_tracking_uri(tracking_uri or get_default_tracking_uri(resolved_root), project_root=resolved_root)
    client = MlflowClient(tracking_uri=uri)
    try:
        mv = client.get_model_version_by_alias(model_name, CHAMPION_ALIAS)
    except MlflowException as exc:
        if _is_missing_alias_error(exc):
            return None
        raise
    tags = dict(getattr(mv, "tags", {}) or {})
    return {
        "registered_model": model_name,
        "alias": CHAMPION_ALIAS,
        "version": str(mv.version),
        "model_family": tags.get("model_family"),
        "model_sha256": tags.get("model_sha256"),
        "score_semantics": tags.get("score_semantics"),
        "signature_interface": tags.get("signature_interface"),
        "policy_compatible": tags.get("policy_compatible"),
        "policy_version": tags.get("policy_version"),
        "policy_sha256": tags.get("policy_sha256"),
    }


def check_promotion_eligibility(
    *,
    model_name: str,
    version_tags: Mapping[str, str],
    policy: Mapping[str, object],
    approved: bool,
    operator: str,
    reason: str,
    expected_dataset_sha256: str | None = None,
) -> dict[str, object]:
    """Enforce all M9 manual promotion eligibility rules before alias reassignment."""
    reasons: list[str] = []
    if not approved:
        reasons.append("explicit operator approval required (approved=True)")
    if not operator or not operator.strip():
        reasons.append("non-empty operator identifier required")
    if not reason or not reason.strip():
        reasons.append("non-empty reason required")
    if model_name != SUPERVISED_MODEL_NAME:
        reasons.append(f"model '{model_name}' is not eligible for supervised champion role")
    if version_tags.get("model_family") not in SUPERVISED_FAMILIES:
        reasons.append(f"model_family '{version_tags.get('model_family')}' is not a supervised classifier")
    if version_tags.get("score_semantics") != "uncalibrated_supervised_probability":
        reasons.append(f"incompatible score_semantics '{version_tags.get('score_semantics')}'")
    if version_tags.get("feature_schema") != ",".join(MODEL_FEATURE_COLUMNS):
        reasons.append("incompatible feature_schema")

    raw_ap = version_tags.get("val_average_precision")
    try:
        ap_val = float(raw_ap)  # type: ignore[arg-type]
        if not (math.isfinite(ap_val) and 0.0 <= ap_val <= 1.0):
            raise ValueError("out of range")
    except (TypeError, ValueError):
        reasons.append("missing or invalid finite val_average_precision metadata")

    try:
        mv_sha = validate_sha256(version_tags.get("model_sha256"))
    except ValueError:
        mv_sha = ""
        reasons.append("invalid or missing model_sha256 on model version")

    try:
        pol_sha = validate_sha256(policy.get("model_sha256"))
    except ValueError:
        pol_sha = ""
        reasons.append("invalid or missing model_sha256 on risk policy")

    if mv_sha and pol_sha and mv_sha != pol_sha:
        reasons.append("no compatible risk policy for this model_sha256")

    if expected_dataset_sha256 is not None:
        exp_ds = validate_sha256(expected_dataset_sha256)
        if version_tags.get("dataset_sha256") != exp_ds:
            reasons.append("dataset_sha256 mismatch on model version")
        if policy.get("dataset_sha256") != exp_ds:
            reasons.append("dataset_sha256 mismatch on risk policy")

    return {"eligible": len(reasons) == 0, "reasons": reasons}


def _previously_committed_champion_versions(audit_history: list[dict[str, object]], model_name: str) -> set[str]:
    return {
        str(r["new_version"])
        for r in audit_history
        if r.get("registered_model") == model_name
        and r.get("outcome") in ("COMMITTED", "RECOVERY_COMMITTED")
        and r.get("new_version") is not None
    }


def reconcile_lifecycle_state(
    *,
    tracking_uri: str | None = None,
    model_name: str = SUPERVISED_MODEL_NAME,
    audit_path: Path | None = None,
    project_root: Path | None = None,
) -> dict[str, object]:
    """Compare live MLflow champion alias against durable local audit trail."""
    resolved_root = (project_root if project_root is not None else DEFAULT_PROJECT_ROOT).resolve(strict=False)
    history = read_audit_history(audit_path=audit_path, project_root=resolved_root)
    champ = get_current_champion(tracking_uri=tracking_uri, model_name=model_name, project_root=resolved_root)

    committed = [
        r for r in history
        if r.get("outcome") in ("COMMITTED", "RECOVERY_COMMITTED") and r.get("registered_model") == model_name
    ]
    pending_ids = {r["operation_id"] for r in history if r.get("outcome") == "PENDING"}
    resolved_ids = {
        r["operation_id"]
        for r in history
        if r.get("outcome") in ("COMMITTED", "FAILED", "RECOVERY_COMMITTED", "RECOVERY_FAILED")
    }
    unresolved_pending = sorted(str(pid) for pid in (pending_ids - resolved_ids))

    expected_version = str(committed[-1]["new_version"]) if committed else None
    live_version = str(champ["version"]) if champ else None
    reconciled = (expected_version == live_version) and (len(unresolved_pending) == 0)

    return {
        "reconciled": reconciled,
        "live_champion_version": live_version,
        "expected_version_from_audit": expected_version,
        "unresolved_pending_operations": unresolved_pending,
        "total_audit_records": len(history),
    }


def _verify_trusted_m8_policy(
    m8_artifacts_dir: Path,
    *,
    expected_model_sha256: str,
    expected_dataset_sha256: str,
    caller_policy: Mapping[str, object] | None = None,
    caller_policy_sha256: str | None = None,
    project_root: Path,
) -> tuple[dict[str, object], str]:
    """Load and verify the actual trusted M8 policy artifact on disk before lifecycle commit."""
    resolved_m8 = m8_artifacts_dir if m8_artifacts_dir.is_absolute() else (project_root / m8_artifacts_dir)
    actual_policy = load_verified_policy(
        resolved_m8,
        expected_model_sha256=expected_model_sha256,
        project_root=project_root,
    )
    validate_policy_document(
        actual_policy,
        expected_model_sha256=expected_model_sha256,
        expected_dataset_sha256=expected_dataset_sha256,
    )
    actual_policy_sha = compute_sha256(resolved_m8 / POLICY_FILENAME)
    if caller_policy_sha256 is not None:
        caller_sha = validate_sha256(caller_policy_sha256)
        if caller_sha != actual_policy_sha:
            raise LifecycleError(
                f"Caller-supplied policy_sha256 does not match trusted M8 policy artifact: "
                f"expected {actual_policy_sha}, got {caller_sha}."
            )
    if caller_policy is not None:
        for field_name in ("policy_version", "model_sha256", "dataset_sha256", "lower_threshold", "upper_threshold"):
            if field_name in caller_policy and caller_policy[field_name] != actual_policy[field_name]:
                raise LifecycleError(
                    f"Caller-supplied policy field '{field_name}' does not match trusted M8 policy artifact."
                )
    return actual_policy, actual_policy_sha


def promote_model_version(
    *,
    model_name: str,
    target_version: str,
    tracking_uri: str | None = None,
    policy: Mapping[str, object],
    policy_sha256: str,
    operator: str,
    reason: str,
    approved: bool = False,
    m8_artifacts_dir: Path = DEFAULT_M8_ARTIFACTS_DIR,
    audit_path: Path | None = None,
    ledger_path: Path | None = None,
    project_root: Path | None = None,
    action: str = "PROMOTE",
) -> dict[str, object]:
    """Manually promote or roll back an eligible verified model version with strict guards."""
    from mlflow.tracking import MlflowClient

    if action not in ("PROMOTE", "ROLLBACK"):
        raise LifecycleError(f"Unsupported lifecycle action: {action!r}.")

    resolved_root = (project_root if project_root is not None else DEFAULT_PROJECT_ROOT).resolve(strict=False)
    resolved_audit = _resolve_audit_path(audit_path, resolved_root)
    resolved_ledger = _resolve_ledger_path(ledger_path, resolved_root)
    uri = validate_tracking_uri(tracking_uri or get_default_tracking_uri(resolved_root), project_root=resolved_root)

    # Block further transitions while unresolved lifecycle inconsistencies exist.
    rec_state = reconcile_lifecycle_state(
        tracking_uri=uri,
        model_name=model_name,
        audit_path=resolved_audit,
        project_root=resolved_root,
    )
    if not rec_state["reconciled"]:
        raise LifecycleError(
            f"{action} blocked: lifecycle state is not reconciled "
            f"(unresolved_pending={rec_state['unresolved_pending_operations']}, "
            f"live={rec_state['live_champion_version']}, audit_expected={rec_state['expected_version_from_audit']})."
        )

    # Rollback must target a previously committed champion version from audit history.
    history = read_audit_history(audit_path=resolved_audit, project_root=resolved_root)
    if action == "ROLLBACK":
        prior_champs = _previously_committed_champion_versions(history, model_name)
        if str(target_version) not in prior_champs:
            raise LifecycleError(
                f"ROLLBACK rejected: version '{target_version}' is not a previously committed champion version "
                f"(eligible={sorted(prior_champs)})."
            )

    # Verify actual registered artifact bundle integrity against trusted local ledger (not tags alone).
    ledger_entry = verify_registered_version_integrity(
        model_name=model_name,
        version=str(target_version),
        tracking_uri=uri,
        ledger_path=resolved_ledger,
        project_root=resolved_root,
    )

    # Verify actual trusted M8 policy artifact on disk (do not trust caller-supplied hashes alone).
    trusted_policy, trusted_policy_sha = _verify_trusted_m8_policy(
        m8_artifacts_dir,
        expected_model_sha256=str(ledger_entry["source_artifact_sha256"]),
        expected_dataset_sha256=str(ledger_entry["dataset_sha256"]),
        caller_policy=policy,
        caller_policy_sha256=policy_sha256,
        project_root=resolved_root,
    )

    client = MlflowClient(tracking_uri=uri)
    target_mv = client.get_model_version(model_name, str(target_version))
    tags = dict(getattr(target_mv, "tags", {}) or {})
    elig = check_promotion_eligibility(
        model_name=model_name,
        version_tags=tags,
        policy=trusted_policy,
        approved=approved,
        operator=operator,
        reason=reason,
        expected_dataset_sha256=str(ledger_entry["dataset_sha256"]),
    )
    if not elig["eligible"]:
        raise LifecycleError(f"{action} rejected: {'; '.join(elig['reasons'])}")  # type: ignore[arg-type]

    prev = get_current_champion(tracking_uri=uri, model_name=model_name, project_root=resolved_root)
    prev_version = prev["version"] if prev is not None else None
    prev_sha = prev["model_sha256"] if prev is not None else None

    ts = datetime.now(timezone.utc).isoformat()
    op_id = f"{action.lower()}-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S%f')}"
    base_record = {
        "operation_id": op_id,
        "timestamp_utc": ts,
        "action": action,
        "operator": operator,
        "registered_model": model_name,
        "previous_version": prev_version,
        "previous_model_sha256": prev_sha,
        "new_version": str(target_version),
        "new_model_sha256": ledger_entry["source_artifact_sha256"],
        "policy_version": str(trusted_policy["policy_version"]),
        "policy_sha256": trusted_policy_sha,
        "policy_compatible": True,
        "reason": sanitize_error_message(reason),
    }
    _append_audit_record(resolved_audit, {**base_record, "outcome": "PENDING"})
    try:
        client.set_registered_model_alias(model_name, CHAMPION_ALIAS, str(target_version))
    except Exception as exc:
        # Outcome of alias update is unknown on exception: retain PENDING as unresolved
        # for explicit operator recovery rather than prematurely marking it resolved.
        _append_audit_record(
            resolved_audit,
            {**base_record, "outcome": "ALIAS_UPDATE_ERROR", "error": sanitize_error_message(exc)},
        )
        raise
    _append_audit_record(resolved_audit, {**base_record, "outcome": "COMMITTED"})
    return {**base_record, "outcome": "COMMITTED"}


def recover_pending_operation(
    *,
    operation_id: str,
    tracking_uri: str | None = None,
    model_name: str = SUPERVISED_MODEL_NAME,
    operator: str,
    reason: str,
    approved: bool = False,
    m8_artifacts_dir: Path = DEFAULT_M8_ARTIFACTS_DIR,
    audit_path: Path | None = None,
    ledger_path: Path | None = None,
    project_root: Path | None = None,
) -> dict[str, object]:
    """Explicitly recover an interrupted PENDING lifecycle operation when state is unambiguous."""
    from mlflow.tracking import MlflowClient

    if not approved:
        raise LifecycleError("Recovery rejected: explicit operator approval required (approved=True).")
    if not operator or not operator.strip() or not reason or not reason.strip():
        raise LifecycleError("Recovery rejected: non-empty operator and reason required.")

    resolved_root = (project_root if project_root is not None else DEFAULT_PROJECT_ROOT).resolve(strict=False)
    resolved_audit = _resolve_audit_path(audit_path, resolved_root)
    resolved_ledger = _resolve_ledger_path(ledger_path, resolved_root)
    uri = validate_tracking_uri(tracking_uri or get_default_tracking_uri(resolved_root), project_root=resolved_root)

    history = read_audit_history(audit_path=resolved_audit, project_root=resolved_root)
    pending_recs = [r for r in history if r.get("operation_id") == operation_id and r.get("outcome") == "PENDING"]
    if len(pending_recs) != 1:
        raise LifecycleError(f"Recovery rejected: operation_id '{operation_id}' does not match a unique PENDING record.")
    already_resolved = [
        r for r in history
        if r.get("operation_id") == operation_id and r.get("outcome") in ("COMMITTED", "FAILED", "RECOVERY_COMMITTED", "RECOVERY_FAILED")
    ]
    if already_resolved:
        raise LifecycleError(f"Recovery rejected: operation_id '{operation_id}' is already resolved.")

    pending = pending_recs[0]
    if pending.get("registered_model") != model_name:
        raise LifecycleError("Recovery rejected: registered_model mismatch.")

    champ = get_current_champion(tracking_uri=uri, model_name=model_name, project_root=resolved_root)
    live_version = str(champ["version"]) if champ else None
    prev_version = str(pending["previous_version"]) if pending.get("previous_version") is not None else None
    target_version = str(pending["new_version"])

    if live_version == target_version:
        ledger_entry = verify_registered_version_integrity(
            model_name=model_name,
            version=target_version,
            tracking_uri=uri,
            ledger_path=resolved_ledger,
            project_root=resolved_root,
        )
        trusted_policy, trusted_policy_sha = _verify_trusted_m8_policy(
            m8_artifacts_dir,
            expected_model_sha256=str(ledger_entry["source_artifact_sha256"]),
            expected_dataset_sha256=str(ledger_entry["dataset_sha256"]),
            project_root=resolved_root,
        )
        if pending.get("policy_sha256") is not None and pending["policy_sha256"] != trusted_policy_sha:
            raise LifecycleError(
                "Recovery failed closed: recorded policy_sha256 does not match current trusted M8 policy."
            )
        if pending.get("policy_version") is not None and pending["policy_version"] != trusted_policy["policy_version"]:
            raise LifecycleError(
                "Recovery failed closed: recorded policy_version does not match current trusted M8 policy."
            )
        client = MlflowClient(tracking_uri=uri)
        target_mv = client.get_model_version(model_name, target_version)
        tags = dict(getattr(target_mv, "tags", {}) or {})
        elig = check_promotion_eligibility(
            model_name=model_name,
            version_tags=tags,
            policy=trusted_policy,
            approved=True,
            operator=operator,
            reason=reason,
            expected_dataset_sha256=str(ledger_entry["dataset_sha256"]),
        )
        if not elig["eligible"]:
            raise LifecycleError(
                f"Recovery failed closed: target version ineligible ({'; '.join(elig['reasons'])})"  # type: ignore[arg-type]
            )
        outcome = "RECOVERY_COMMITTED"
    elif live_version == prev_version:
        outcome = "RECOVERY_FAILED"
    else:
        raise LifecycleError(
            f"Recovery failed closed: live champion version ({live_version!r}) matches neither "
            f"previous_version ({prev_version!r}) nor intended target_version ({target_version!r})."
        )

    rec = {
        **pending,
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "recovery_operator": operator,
        "recovery_reason": sanitize_error_message(reason),
        "observed_live_version": live_version,
        "outcome": outcome,
    }
    _append_audit_record(resolved_audit, rec)
    return rec


def list_registered_models(
    *,
    tracking_uri: str | None = None,
    project_root: Path | None = None,
) -> list[dict[str, object]]:
    from mlflow.exceptions import MlflowException
    from mlflow.tracking import MlflowClient

    resolved_root = (project_root if project_root is not None else DEFAULT_PROJECT_ROOT).resolve(strict=False)
    uri = validate_tracking_uri(tracking_uri or get_default_tracking_uri(resolved_root), project_root=resolved_root)
    client = MlflowClient(tracking_uri=uri)
    out: list[dict[str, object]] = []
    for name in (SUPERVISED_MODEL_NAME, ANOMALY_MODEL_NAME):
        try:
            rm = client.get_registered_model(name)
        except MlflowException as exc:
            if _is_not_found_error(exc):
                continue
            raise
        aliases = dict(getattr(rm, "aliases", {}) or {})
        versions = client.search_model_versions(f"name='{name}'")
        for mv in versions:
            tags = dict(getattr(mv, "tags", {}) or {})
            mv_aliases = [al for al, v in aliases.items() if str(v) == str(mv.version)]
            out.append(
                {
                    "registered_model": name,
                    "version": str(mv.version),
                    "aliases": mv_aliases,
                    "model_family": tags.get("model_family"),
                    "model_sha256": tags.get("model_sha256"),
                    "score_semantics": tags.get("score_semantics"),
                    "signature_interface": tags.get("signature_interface"),
                    "policy_compatible": tags.get("policy_compatible"),
                }
            )
    return out
