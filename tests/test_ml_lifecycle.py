"""Focused unit & isolated MLflow integration tests for M9 (tracking, registry, recovery, drift)."""

from __future__ import annotations

import json
import math
from pathlib import Path
from unittest.mock import patch

import joblib
import numpy as np
import pandas as pd
import pytest
from sklearn.ensemble import IsolationForest, RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from xgboost import XGBClassifier

from datastack.contracts import V_FEATURE_COLUMNS
from datastack.drift import (
    DriftError,
    benjamini_hochberg_adjust,
    build_chronological_windows,
    compute_ks_two_sample,
    compute_psi,
    compute_reference_bins,
    generate_historical_drift_report,
)
from datastack.manifest import EXPECTED_ULB_COLUMNS, UnsafeOutputPathError, compute_sha256
from datastack.ml_baseline import ArtifactIntegrityError
from datastack.ml_compare import (
    CURVES_FILENAME,
    IF_MODEL_FILENAME,
    RESULTS_FILENAME,
    RF_MODEL_FILENAME,
    XGB_MODEL_FILENAME,
)
from datastack.ml_data import MODEL_FEATURE_COLUMNS, split_chronological_70_15_15
from datastack.ml_lifecycle import (
    DRIFT_REPORT_FILENAME,
    M9_MANIFEST_FILENAME,
    verify_m9_artifacts,
)
from datastack.ml_risk import GLOBAL_SHAP_FILENAME, MANIFEST_FILENAME, POLICY_FILENAME
from datastack.ml_tracking import (
    HISTORICAL_SOURCE_COMMITS,
    import_historical_runs,
    validate_m9_artifacts_dir,
    validate_m9_local_path,
    validate_tracking_uri,
    verify_tracking_imports,
)
from datastack.model_registry import (
    ANOMALY_MODEL_NAME,
    CHAMPION_ALIAS,
    SUPERVISED_MODEL_NAME,
    LifecycleError,
    _append_audit_record,
    _is_not_found_error,
    check_promotion_eligibility,
    get_current_champion,
    promote_model_version,
    reconcile_lifecycle_state,
    recover_pending_operation,
    register_verified_models,
    verify_registered_version_integrity,
)
from datastack.risk_policy import build_policy_document, select_validation_risk_thresholds


def _seed_isolated_m6_m7_m8(tmp_path: Path) -> dict[str, object]:
    """Create a small isolated synthetic repository with real LR/RF/XGB/IF models for M9 unit tests."""
    root = tmp_path / "repo"
    rng = np.random.default_rng(19)
    n_rows = 80
    data: dict[str, np.ndarray] = {"Time": np.linspace(0.0, 500.0, n_rows)}
    for col in V_FEATURE_COLUMNS:
        data[col] = rng.normal(0.0, 1.0, size=n_rows)
    data["Amount"] = np.abs(rng.normal(40.0, 15.0, size=n_rows))
    labels = np.zeros(n_rows, dtype=np.int64)
    fraud_idx = [4, 15, 28, 40, 50, 58, 63, 71, 76]
    labels[fraud_idx] = 1
    data["V1"][fraud_idx] += 4.5
    data["V2"][fraud_idx] -= 4.0
    data["Class"] = labels
    df = pd.DataFrame(data, columns=list(EXPECTED_ULB_COLUMNS))
    csv_path = root / "synth.csv"
    root.mkdir(parents=True, exist_ok=True)
    df.to_csv(csv_path, index=False)
    ds_sha = compute_sha256(csv_path)
    df["source_row_id"] = np.arange(1, n_rows + 1, dtype=np.int64)

    splits = split_chronological_70_15_15(df, dataset_sha256=ds_sha)
    X_tr = splits.train.loc[:, list(MODEL_FEATURE_COLUMNS)]
    y_tr = splits.train["Class"].to_numpy(dtype=np.int64)
    X_va = splits.validation.loc[:, list(MODEL_FEATURE_COLUMNS)]
    y_va = splits.validation["Class"].to_numpy(dtype=np.int64)

    lr = LogisticRegression(class_weight="balanced", max_iter=300, random_state=42).fit(X_tr, y_tr)
    rf = RandomForestClassifier(n_estimators=10, max_depth=4, class_weight="balanced", random_state=42).fit(X_tr, y_tr)
    xgb = XGBClassifier(n_estimators=10, max_depth=2, learning_rate=0.1, tree_method="hist", device="cpu", random_state=42).fit(X_tr, y_tr)
    iso = IsolationForest(n_estimators=10, max_samples=32, random_state=42).fit(X_tr)

    m6_dir = root / "artifacts" / "m6"
    m6_dir.mkdir(parents=True, exist_ok=True)
    lr_path = m6_dir / "baseline_logreg.joblib"
    joblib.dump(lr, lr_path)
    lr_sha = compute_sha256(lr_path)
    (m6_dir / "baseline_metadata.json").write_text(json.dumps({"artifact_sha256": lr_sha}), encoding="utf-8")
    (m6_dir / "baseline_curves.json").write_text('{"pr": []}\n', encoding="utf-8")

    m7_dir = root / "artifacts" / "m7"
    m7_dir.mkdir(parents=True, exist_ok=True)
    rf_path, xgb_path, if_path = m7_dir / RF_MODEL_FILENAME, m7_dir / XGB_MODEL_FILENAME, m7_dir / IF_MODEL_FILENAME
    joblib.dump(rf, rf_path)
    joblib.dump(xgb, xgb_path)
    joblib.dump(iso, if_path)
    rf_sha, xgb_sha, if_sha = compute_sha256(rf_path), compute_sha256(xgb_path), compute_sha256(if_path)
    curves_path = m7_dir / CURVES_FILENAME
    curves_path.write_text('{"models": {}}\n', encoding="utf-8")
    curves_sha = compute_sha256(curves_path)

    def _entry(fam, fname, sha, sem, val_ap):
        return {
            "artifact_filename": fname,
            "artifact_sha256": sha,
            "preprocessing": "none",
            "score_semantics": sem,
            "hyperparameters": {"seed": 42},
            "validation_threshold_selection": {
                "selected_threshold": 0.5,
                "validation_metrics_reference": {"average_precision": val_ap, "roc_auc": 0.9},
                "validation_metrics_selected": {"average_precision": val_ap, "roc_auc": 0.9},
            },
            "test_metrics_reference": {"average_precision": val_ap, "roc_auc": 0.9},
            "test_metrics_selected": {"average_precision": val_ap, "roc_auc": 0.9},
            "train_duration_seconds": 0.1,
        }

    results = {
        "dataset_sha256": ds_sha,
        "recommended_model_family": "random_forest",
        "curves_filename": CURVES_FILENAME,
        "curves_sha256": curves_sha,
        "splits": splits.metadata_dict(),
        "models": {
            "logistic_regression": _entry("logistic_regression", "baseline_logreg.joblib", lr_sha, "uncalibrated_supervised_probability", 0.8),
            "random_forest": _entry("random_forest", RF_MODEL_FILENAME, rf_sha, "uncalibrated_supervised_probability", 0.9),
            "xgboost": _entry("xgboost", XGB_MODEL_FILENAME, xgb_sha, "uncalibrated_supervised_probability", 0.85),
            "isolation_forest": _entry("isolation_forest", IF_MODEL_FILENAME, if_sha, "unsupervised_anomaly_score_not_probability", 0.2),
        },
    }
    (m7_dir / RESULTS_FILENAME).write_text(json.dumps(results), encoding="utf-8")

    # Seed valid M8 policy bound to rf_sha.
    rf_probs = np.asarray(rf.predict_proba(X_va)[:, 1], dtype=np.float64)
    sel = select_validation_risk_thresholds(y_va, rf_probs, min_high_precision=0.5, max_combined_alert_rate=0.5)
    policy = build_policy_document(
        selection_result=sel,
        model_family="random_forest",
        model_id="m7_random_forest_rf_06",
        model_sha256=rf_sha,
        dataset_sha256=ds_sha,
    )
    m8_dir = root / "artifacts" / "m8"
    m8_dir.mkdir(parents=True, exist_ok=True)
    p_path = m8_dir / POLICY_FILENAME
    g_path = m8_dir / GLOBAL_SHAP_FILENAME
    p_path.write_text(json.dumps(policy), encoding="utf-8")
    g_path.write_text(json.dumps({"model_id": "m7_random_forest_rf_06", "model_sha256": rf_sha, "dataset_sha256": ds_sha}), encoding="utf-8")
    (m8_dir / MANIFEST_FILENAME).write_text(
        json.dumps(
            {
                "milestone": "M8",
                "model_id": "m7_random_forest_rf_06",
                "model_family": "random_forest",
                "model_sha256": rf_sha,
                "dataset_sha256": ds_sha,
                "artifact_sha256": {
                    POLICY_FILENAME: compute_sha256(p_path),
                    GLOBAL_SHAP_FILENAME: compute_sha256(g_path),
                },
            }
        ),
        encoding="utf-8",
    )

    m9_dir = root / "artifacts" / "m9" / "mlflow"
    m9_dir.mkdir(parents=True, exist_ok=True)
    uri = f"sqlite:///{(m9_dir / 'mlflow.db').resolve().as_posix()}"
    art_loc = (m9_dir / "mlruns").resolve().as_uri()
    return {
        "root": root,
        "ds_sha": ds_sha,
        "rf": rf,
        "rf_sha": rf_sha,
        "lr_sha": lr_sha,
        "policy": policy,
        "policy_sha": compute_sha256(p_path),
        "uri": uri,
        "art_loc": art_loc,
        "splits": splits,
    }


# ---------------------------------------------------------------------------
# Drift correctness & validation tests
# ---------------------------------------------------------------------------


def test_psi_identical_and_shifted_distributions():
    rng = np.random.default_rng(7)
    ref = rng.normal(0.0, 1.0, size=5000)
    res_same = compute_psi(ref, ref)
    assert res_same["psi"] == pytest.approx(0.0, abs=1e-9)
    assert res_same["status"] == "stable"
    assert res_same["ref_count"] == 5000
    assert sum(res_same["ref_bin_counts"]) == 5000

    shifted = rng.normal(2.5, 1.0, size=5000)
    res_shift = compute_psi(ref, shifted)
    assert float(res_shift["psi"]) >= 0.25
    assert res_shift["status"] == "significant_drift"
    assert int(res_shift["above_ref_max_count"]) > 0


def test_collapsed_quantile_binary_shift_nonzero_psi():
    """Regression: non-constant binary distribution collapsing to 2 endpoints must NOT return 0 PSI."""
    ref_bin = np.array([0.0] * 95 + [1.0] * 5, dtype=np.float64)
    mon_bin = np.array([0.0] * 10 + [1.0] * 90, dtype=np.float64)
    bins = compute_reference_bins(ref_bin, n_bins=10)
    assert bins["is_constant"] is False
    assert int(bins["n_bins_actual"]) == 2
    assert bins["bin_strategy"] == "quantile_collapsed_midpoint_fallback"

    res = compute_psi(ref_bin, mon_bin, ref_bins=bins)
    assert float(res["psi"]) > 0.25
    assert res["status"] == "significant_drift"
    assert res["ref_bin_counts"] == [95, 5]
    assert res["mon_bin_counts"] == [10, 90]


def test_psi_constant_feature_invalid_inputs_and_chronology():
    ref_const = np.full(100, 3.0, dtype=np.float64)
    assert compute_psi(ref_const, np.full(50, 3.0))["psi"] == 0.0
    shifted_const = compute_psi(ref_const, np.array([3.0, 4.0]))
    assert shifted_const["psi"] is None and shifted_const["status"] == "constant_value_shift"

    valid = np.array([0.1, 0.2, 0.3], dtype=np.float64)
    for bad in (np.array([]), np.array([0.1, math.nan, 0.3]), np.array([0.1, math.inf, 0.3]), np.array([True, False, True])):
        with pytest.raises(DriftError):
            compute_psi(valid, bad)
        with pytest.raises(DriftError):
            compute_ks_two_sample(valid, bad)

    with pytest.raises(DriftError, match="interior_edges"):
        compute_psi(valid, valid, ref_bins={"is_constant": False, "ref_min": 0.1, "ref_max": 0.3, "interior_edges": [0.2, 0.2], "n_bins_actual": 3})

    with pytest.raises(DriftError, match="chronological"):
        build_chronological_windows(pd.DataFrame({"source_row_id": [1, 2, 3], "Time": [10.0, 5.0, 12.0]}), window_size=2)


def test_ks_correctness_bh_fdr_and_score_validation(tmp_path: Path):
    rng = np.random.default_rng(42)
    a = rng.normal(0.0, 1.0, size=1000)
    c = rng.normal(2.0, 1.0, size=1000)
    assert compute_ks_two_sample(a, a)["ks_statistic"] == 0.0
    assert float(compute_ks_two_sample(a, c)["ks_statistic"]) > 0.5
    adj = benjamini_hochberg_adjust([0.001, 0.02, 0.50])
    assert adj[0] <= adj[1] <= adj[2]

    env = _seed_isolated_m6_m7_m8(tmp_path)
    splits = env["splits"]
    with pytest.raises(DriftError, match="ks_alpha"):
        generate_historical_drift_report(
            train_df=splits.train,
            validation_df=splits.validation,
            model=env["rf"],
            model_id="m",
            model_sha256=env["rf_sha"],
            policy=env["policy"],
            policy_sha256=env["policy_sha"],
            dataset_sha256=env["ds_sha"],
            ks_alpha=1.5,
        )


# ---------------------------------------------------------------------------
# Tracking, registry integrity, recovery & path protection tests
# ---------------------------------------------------------------------------


def test_m9_paths_and_manifest_identity_mismatch(tmp_path: Path):
    root = tmp_path / "repo"
    for bad in (Path("artifacts/m8"), Path("../escape"), Path("artifacts/m9_other")):
        with pytest.raises(UnsafeOutputPathError):
            validate_m9_artifacts_dir(bad, project_root=root)
            validate_m9_local_path(bad / "x.db", project_root=root)

    with pytest.raises(UnsafeOutputPathError):
        validate_tracking_uri("http://evil.example.com:5000", project_root=root)
    assert validate_tracking_uri("http://127.0.0.1:5000", project_root=root) == "http://127.0.0.1:5000"

    env = _seed_isolated_m6_m7_m8(tmp_path)
    m9_dir = env["root"] / "artifacts" / "m9"
    report_path = m9_dir / DRIFT_REPORT_FILENAME
    report_path.write_text(
        json.dumps({"dataset_sha256": "0" * 64, "model_sha256": env["rf_sha"], "policy_sha256": env["policy_sha"], "policy_version": "m8-v1.0"}),
        encoding="utf-8",
    )
    (m9_dir / M9_MANIFEST_FILENAME).write_text(
        json.dumps(
            {
                "dataset_sha256": env["ds_sha"],
                "model_sha256": env["rf_sha"],
                "policy_version": "m8-v1.0",
                "policy_sha256": env["policy_sha"],
                "artifact_sha256": {DRIFT_REPORT_FILENAME: compute_sha256(report_path)},
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ArtifactIntegrityError, match="identity mismatch"):
        verify_m9_artifacts(
            Path("artifacts/m9"),
            expected_dataset_sha256=env["ds_sha"],
            expected_m6_model_sha256=env["lr_sha"],
            project_root=env["root"],
        )

    # Mismatched manifest.policy_version must also fail verification.
    report_path.write_text(
        json.dumps({"dataset_sha256": env["ds_sha"], "model_sha256": env["rf_sha"], "policy_sha256": env["policy_sha"], "policy_version": "m8-v1.0"}),
        encoding="utf-8",
    )
    (m9_dir / M9_MANIFEST_FILENAME).write_text(
        json.dumps(
            {
                "dataset_sha256": env["ds_sha"],
                "model_sha256": env["rf_sha"],
                "policy_version": "m8-v9.9",
                "policy_sha256": env["policy_sha"],
                "artifact_sha256": {DRIFT_REPORT_FILENAME: compute_sha256(report_path)},
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ArtifactIntegrityError, match="manifest.policy_version"):
        verify_m9_artifacts(
            Path("artifacts/m9"),
            expected_dataset_sha256=env["ds_sha"],
            expected_m6_model_sha256=env["lr_sha"],
            project_root=env["root"],
        )


def test_isolated_tracking_idempotency_tamper_and_partial_retry(tmp_path: Path):
    env = _seed_isolated_m6_m7_m8(tmp_path)
    root, uri, art_loc = env["root"], env["uri"], env["art_loc"]

    r1 = import_historical_runs(tracking_uri=uri, artifact_location=art_loc, expected_m6_model_sha256=env["lr_sha"], project_root=root, import_git_commit="testabc")
    assert all(v["status"] == "imported" for v in r1["runs"].values())

    # Second import skips cleanly after verifying all tags/params/metrics/curves.
    r2 = import_historical_runs(tracking_uri=uri, artifact_location=art_loc, expected_m6_model_sha256=env["lr_sha"], project_root=root, import_git_commit="testabc")
    assert all(v["status"] == "skipped_existing" for v in r2["runs"].values())

    ver = verify_tracking_imports(tracking_uri=uri, expected_m6_model_sha256=env["lr_sha"], project_root=root)
    assert ver["status"] == "verified"
    assert ver["verified_runs"]["logistic_regression"]["source_git_commit"] == HISTORICAL_SOURCE_COMMITS["M6"]
    assert ver["verified_runs"]["random_forest"]["source_git_commit"] == HISTORICAL_SOURCE_COMMITS["M7"]

    # Tamper a tag on imported run -> verify_tracking_imports and repeat import must FAIL.
    from mlflow.tracking import MlflowClient

    client = MlflowClient(tracking_uri=uri)
    rf_run_id = ver["verified_runs"]["random_forest"]["run_id"]
    client.set_tag(rf_run_id, "source_git_commit", "tampered")
    with pytest.raises(ValueError, match="Tag mismatch"):
        verify_tracking_imports(tracking_uri=uri, expected_m6_model_sha256=env["lr_sha"], project_root=root)
    with pytest.raises(ValueError, match="Tag mismatch"):
        import_historical_runs(tracking_uri=uri, artifact_location=art_loc, expected_m6_model_sha256=env["lr_sha"], project_root=root, import_git_commit="testabc")


def test_isolated_registry_integrity_rollback_and_recovery(tmp_path: Path):
    env = _seed_isolated_m6_m7_m8(tmp_path)
    root, uri, art_loc = env["root"], env["uri"], env["art_loc"]
    X_sample = env["splits"].validation.iloc[:8]

    reg = register_verified_models(
        X_val_sample=X_sample,
        tracking_uri=uri,
        artifact_location=art_loc,
        expected_m6_model_sha256=env["lr_sha"],
        project_root=root,
        operator="tester",
    )
    assert reg["champion"]["model_family"] == "random_forest"
    assert reg["registered"]["random_forest"]["signature_interface"] == "predict_proba"
    assert reg["registered"]["isolation_forest"]["signature_interface"] == "decision_function"
    assert reg["registered"]["xgboost"]["signature_interface"] == "predict_class_label_native_xgboost_pyfunc"

    # Re-running verifies existing bundle checksums & predictions (not skipped on tags alone).
    reg2 = register_verified_models(
        X_val_sample=X_sample,
        tracking_uri=uri,
        artifact_location=art_loc,
        expected_m6_model_sha256=env["lr_sha"],
        project_root=root,
        operator="tester",
    )
    assert all(v["status"] == "verified_existing" for v in reg2["registered"].values())

    rf_ver = reg["champion"]["version"]
    # Rollback to an arbitrary never-committed version must be rejected.
    with pytest.raises(LifecycleError, match="previously committed champion"):
        promote_model_version(
            model_name=SUPERVISED_MODEL_NAME,
            target_version="1",
            tracking_uri=uri,
            policy=env["policy"],
            policy_sha256=env["policy_sha"],
            operator="tester",
            reason="invalid rollback",
            approved=True,
            project_root=root,
            action="ROLLBACK",
        )

    # Forged tag on RF must be rejected despite valid ledger file hashes.
    from mlflow.tracking import MlflowClient

    client = MlflowClient(tracking_uri=uri)
    client.set_model_version_tag(SUPERVISED_MODEL_NAME, rf_ver, "score_semantics", "forged")
    with pytest.raises(LifecycleError, match="score_semantics"):
        verify_registered_version_integrity(model_name=SUPERVISED_MODEL_NAME, version=rf_ver, tracking_uri=uri, project_root=root)
    client.set_model_version_tag(SUPERVISED_MODEL_NAME, rf_ver, "score_semantics", "uncalibrated_supervised_probability")

    # Tampered MLmodel file in registered bundle must fail integrity verification.
    mv = client.get_model_version(SUPERVISED_MODEL_NAME, rf_ver)
    import mlflow.artifacts

    local_bundle = Path(mlflow.artifacts.download_artifacts(artifact_uri=str(mv.source), tracking_uri=uri))
    mlmodel_file = local_bundle / "MLmodel"
    orig_mlmodel = mlmodel_file.read_bytes()
    mlmodel_file.write_bytes(orig_mlmodel + b"\n# tampered\n")
    with pytest.raises(LifecycleError, match="checksum mismatch"):
        verify_registered_version_integrity(model_name=SUPERVISED_MODEL_NAME, version=rf_ver, tracking_uri=uri, project_root=root)
    mlmodel_file.write_bytes(orig_mlmodel)

    # Interrupted PENDING operation blocks promotion until explicit operator recovery.
    audit_path = root / "artifacts" / "m9" / "lifecycle_audit.jsonl"
    _append_audit_record(
        audit_path,
        {
            "operation_id": "promote-interrupted-1",
            "timestamp_utc": "2026-12-30T12:00:00+00:00",
            "action": "PROMOTE",
            "operator": "tester",
            "registered_model": SUPERVISED_MODEL_NAME,
            "previous_version": rf_ver,
            "new_version": "1",
            "outcome": "PENDING",
        },
    )
    assert reconcile_lifecycle_state(tracking_uri=uri, project_root=root)["reconciled"] is False
    with pytest.raises(LifecycleError, match="lifecycle state is not reconciled"):
        promote_model_version(
            model_name=SUPERVISED_MODEL_NAME,
            target_version=rf_ver,
            tracking_uri=uri,
            policy=env["policy"],
            policy_sha256=env["policy_sha"],
            operator="tester",
            reason="should block",
            approved=True,
            project_root=root,
        )

    rec = recover_pending_operation(
        operation_id="promote-interrupted-1",
        tracking_uri=uri,
        operator="tester",
        reason="confirmed alias stayed at previous champion",
        approved=True,
        project_root=root,
    )
    assert rec["outcome"] == "RECOVERY_FAILED"
    assert reconcile_lifecycle_state(tracking_uri=uri, project_root=root)["reconciled"] is True

    # Caller-supplied bogus policy_sha256 must be rejected against trusted disk policy artifact.
    with pytest.raises(LifecycleError, match="Caller-supplied policy_sha256"):
        promote_model_version(
            model_name=SUPERVISED_MODEL_NAME,
            target_version=rf_ver,
            tracking_uri=uri,
            policy=env["policy"],
            policy_sha256="f" * 64,
            operator="tester",
            reason="forged policy hash",
            approved=True,
            project_root=root,
        )

    # Alias update exception must leave PENDING unresolved (not prematurely resolved).
    with patch.object(MlflowClient, "set_registered_model_alias", side_effect=RuntimeError("unknown alias outcome")):
        with pytest.raises(RuntimeError, match="unknown alias outcome"):
            promote_model_version(
                model_name=SUPERVISED_MODEL_NAME,
                target_version=rf_ver,
                tracking_uri=uri,
                policy=env["policy"],
                policy_sha256=env["policy_sha"],
                operator="tester",
                reason="test unknown alias outcome",
                approved=True,
                project_root=root,
            )
    err_state = reconcile_lifecycle_state(tracking_uri=uri, project_root=root)
    assert err_state["reconciled"] is False
    assert len(err_state["unresolved_pending_operations"]) == 1
    pending_op_id = err_state["unresolved_pending_operations"][0]

    # Recovery must recheck trusted M8 policy before RECOVERY_COMMITTED.
    m8_policy_path = root / "artifacts" / "m8" / POLICY_FILENAME
    orig_policy_bytes = m8_policy_path.read_bytes()
    m8_policy_path.write_bytes(orig_policy_bytes + b" ")
    with pytest.raises(ArtifactIntegrityError, match="checksum mismatch"):
        recover_pending_operation(
            operation_id=pending_op_id,
            tracking_uri=uri,
            operator="tester",
            reason="should fail closed on tampered policy",
            approved=True,
            project_root=root,
        )
    assert reconcile_lifecycle_state(tracking_uri=uri, project_root=root)["reconciled"] is False
    m8_policy_path.write_bytes(orig_policy_bytes)

    rec_ok = recover_pending_operation(
        operation_id=pending_op_id,
        tracking_uri=uri,
        operator="tester",
        reason="verified policy and alias at target",
        approved=True,
        project_root=root,
    )
    assert rec_ok["outcome"] == "RECOVERY_COMMITTED"
    assert reconcile_lifecycle_state(tracking_uri=uri, project_root=root)["reconciled"] is True

    # Non-RESOURCE_DOES_NOT_EXIST MLflow exceptions must NOT be swallowed.
    from mlflow.exceptions import MlflowException
    from mlflow.protos.databricks_pb2 import INTERNAL_ERROR, RESOURCE_DOES_NOT_EXIST

    assert _is_not_found_error(MlflowException("missing", error_code=RESOURCE_DOES_NOT_EXIST)) is True
    assert _is_not_found_error(MlflowException("db locked", error_code=INTERNAL_ERROR)) is False
    with patch.object(MlflowClient, "get_model_version_by_alias", side_effect=MlflowException("db error", error_code=INTERNAL_ERROR)):
        with pytest.raises(MlflowException, match="db error"):
            get_current_champion(tracking_uri=uri, project_root=root)


def test_build_and_publish_drift_report_uses_expected_m6_sha(tmp_path: Path):
    """Regression test for undefined expected_m6_model_sha256 in build_and_publish_drift_report."""
    from datastack.ml_lifecycle import build_and_publish_drift_report

    env = _seed_isolated_m6_m7_m8(tmp_path)
    root = env["root"]
    report = build_and_publish_drift_report(
        dataset_path=root / "synth.csv",
        expected_dataset_sha256=env["ds_sha"],
        expected_m6_model_sha256=env["lr_sha"],
        m7_artifacts_dir=Path("artifacts/m7"),
        m8_artifacts_dir=Path("artifacts/m8"),
        artifacts_dir=Path("artifacts/m9"),
        window_size=6,
        project_root=root,
        enforce_m6_split_invariants=False,
    )
    assert report["dataset_sha256"] == env["ds_sha"]
    assert report["model_sha256"] == env["rf_sha"]
    assert report["policy_sha256"] == env["policy_sha"]
    status = verify_m9_artifacts(
        root / "artifacts" / "m9",
        m7_artifacts_dir=root / "artifacts" / "m7",
        m8_artifacts_dir=root / "artifacts" / "m8",
        expected_dataset_sha256=env["ds_sha"],
        expected_m6_model_sha256=env["lr_sha"],
        project_root=root,
    )
    assert status["status"] == "verified"
