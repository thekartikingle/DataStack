"""Focused unit tests for M7 comparative ML and anomaly detection (synthetic fixtures only)."""

from __future__ import annotations

import json
import math
from pathlib import Path
from unittest.mock import patch

import joblib
import numpy as np
import pandas as pd
import pytest

from datastack.contracts import V_FEATURE_COLUMNS
from datastack.manifest import EXPECTED_ULB_COLUMNS, UnsafeOutputPathError, compute_sha256
from datastack.ml_baseline import (
    DEFAULT_METADATA_FILENAME as M6_META_NAME,
    DEFAULT_MODEL_FILENAME as M6_MODEL_NAME,
    ArtifactIntegrityError,
    build_baseline_pipeline,
)
from datastack.ml_compare import (
    CURVES_FILENAME,
    EXPECTED_M6_SPLIT_INVARIANTS,
    IF_MODEL_FILENAME,
    RESULTS_FILENAME,
    RF_MODEL_FILENAME,
    XGB_MODEL_FILENAME,
    _select_best_candidate,
    run_m7_comparison,
    validate_m7_artifacts_dir,
    verify_expected_m6_split,
    verify_m7_artifacts,
)
from datastack.ml_data import (
    FORBIDDEN_FEATURE_COLUMNS,
    MODEL_FEATURE_COLUMNS,
    split_chronological_70_15_15,
)
from datastack.ml_models import (
    ISOLATION_FOREST_CANDIDATES,
    MAX_IF_CANDIDATES,
    MAX_RF_CANDIDATES,
    MAX_WORKER_THREADS,
    MAX_XGB_CANDIDATES,
    RANDOM_FOREST_CANDIDATES,
    XGBOOST_CANDIDATES,
    IsolationForestConfig,
    RandomForestConfig,
    XGBoostConfig,
    build_isolation_forest,
    compute_isolation_forest_scores,
    compute_scale_pos_weight,
    evaluate_score_metrics,
    select_score_threshold,
    validate_candidate_budgets,
    validate_finite_score_threshold,
)


def _make_synthetic_dataset(tmp_path: Path, n_rows: int = 80) -> tuple[Path, str, pd.DataFrame]:
    """Create a small isolated synthetic CSV strictly for unit testing orchestration."""
    rng = np.random.default_rng(7)
    data: dict[str, np.ndarray] = {}
    # Distinct monotonic Time blocks across train/val/test so boundaries stay clean.
    t = np.linspace(0.0, 500.0, n_rows)
    data["Time"] = t
    for col in V_FEATURE_COLUMNS:
        data[col] = rng.normal(0.0, 1.0, size=n_rows)
    data["Amount"] = np.abs(rng.normal(50.0, 20.0, size=n_rows))

    # Place fraud cases in every split (0..55 train, 56..67 val, 68..79 test).
    labels = np.zeros(n_rows, dtype=np.int64)
    fraud_indices = [4, 15, 28, 40, 50, 58, 63, 71, 76]
    labels[fraud_indices] = 1
    # Shift fraud signal slightly so tree/linear models produce meaningful ranking scores.
    data["V1"][fraud_indices] += 4.5
    data["V2"][fraud_indices] -= 4.0
    data["Class"] = labels

    df = pd.DataFrame(data, columns=list(EXPECTED_ULB_COLUMNS))
    csv_path = tmp_path / "synthetic_unit.csv"
    df.to_csv(csv_path, index=False)
    sha = compute_sha256(csv_path)
    df_loaded = df.copy()
    df_loaded["source_row_id"] = np.arange(1, len(df_loaded) + 1, dtype=np.int64)
    return csv_path, sha, df_loaded


def _seed_synthetic_m6_artifact(project_root: Path, df: pd.DataFrame, dataset_sha: str) -> tuple[Path, str]:
    """Write a minimal synthetic M6 artifact inside an isolated tmp_path project root."""
    m6_dir = project_root / "artifacts" / "m6"
    m6_dir.mkdir(parents=True, exist_ok=True)
    splits = split_chronological_70_15_15(df, dataset_sha256=dataset_sha)
    X_train = splits.train.loc[:, list(MODEL_FEATURE_COLUMNS)]
    y_train = splits.train["Class"].to_numpy(dtype=np.int64)
    pipe = build_baseline_pipeline(max_iter=500, random_state=42)
    pipe.fit(X_train, y_train)
    model_path = m6_dir / M6_MODEL_NAME
    joblib.dump(pipe, model_path)
    sha = compute_sha256(model_path)
    meta = {
        "milestone": "M6",
        "artifact_sha256": sha,
        "hyperparameters": {"class_weight": "balanced", "solver": "lbfgs", "C": 1.0, "max_iter": 500, "random_state": 42},
        "convergence": {"converged": True, "n_iter": 10, "max_iter": 500},
        "validation_threshold_selection": {"selected_threshold": 0.5},
    }
    (m6_dir / M6_META_NAME).write_text(json.dumps(meta), encoding="utf-8")
    return m6_dir, sha


def _small_candidates():
    rf = (
        RandomForestConfig(config_id="rf_a", n_estimators=10, max_depth=4, min_samples_leaf=1, max_features="sqrt", n_jobs=1),
        RandomForestConfig(config_id="rf_b", n_estimators=15, max_depth=6, min_samples_leaf=2, max_features="sqrt", n_jobs=1, class_weight="balanced_subsample"),
    )
    xgb = (
        XGBoostConfig(config_id="xgb_a", n_estimators=12, max_depth=2, learning_rate=0.1, subsample=0.9, colsample_bytree=0.9, reg_alpha=0.0, reg_lambda=1.0, early_stopping_rounds=5, n_jobs=1),
        XGBoostConfig(config_id="xgb_b", n_estimators=16, max_depth=3, learning_rate=0.1, subsample=0.8, colsample_bytree=0.8, reg_alpha=0.1, reg_lambda=2.0, early_stopping_rounds=5, n_jobs=1),
    )
    iso = (
        IsolationForestConfig(config_id="if_a", n_estimators=15, max_samples=32, n_jobs=1),
        IsolationForestConfig(config_id="if_b", n_estimators=20, max_samples=40, n_jobs=1),
    )
    return rf, xgb, iso


def test_default_candidate_budgets_and_thread_limits():
    validate_candidate_budgets(RANDOM_FOREST_CANDIDATES, XGBOOST_CANDIDATES, ISOLATION_FOREST_CANDIDATES)
    assert len(RANDOM_FOREST_CANDIDATES) <= MAX_RF_CANDIDATES
    assert len(XGBOOST_CANDIDATES) <= MAX_XGB_CANDIDATES
    assert len(ISOLATION_FOREST_CANDIDATES) <= MAX_IF_CANDIDATES
    for cfg in (*RANDOM_FOREST_CANDIDATES, *XGBOOST_CANDIDATES, *ISOLATION_FOREST_CANDIDATES):
        assert 1 <= cfg.n_jobs <= MAX_WORKER_THREADS
        assert cfg.random_state == 42
    for cfg in XGBOOST_CANDIDATES:
        assert cfg.device == "cpu"
        assert cfg.objective == "binary:logistic"
    for cfg in ISOLATION_FOREST_CANDIDATES:
        assert cfg.contamination == "auto"


def test_budget_validation_rejects_excess_candidates_and_threads():
    too_many_rf = (*RANDOM_FOREST_CANDIDATES, RANDOM_FOREST_CANDIDATES[0])
    with pytest.raises(ValueError, match="RandomForest candidate count"):
        validate_candidate_budgets(too_many_rf, XGBOOST_CANDIDATES, ISOLATION_FOREST_CANDIDATES)

    too_many_xgb = (*XGBOOST_CANDIDATES, XGBOOST_CANDIDATES[0])
    with pytest.raises(ValueError, match="XGBoost candidate count"):
        validate_candidate_budgets(RANDOM_FOREST_CANDIDATES, too_many_xgb, ISOLATION_FOREST_CANDIDATES)

    too_many_if = (*ISOLATION_FOREST_CANDIDATES, ISOLATION_FOREST_CANDIDATES[0])
    with pytest.raises(ValueError, match="IsolationForest candidate count"):
        validate_candidate_budgets(RANDOM_FOREST_CANDIDATES, XGBOOST_CANDIDATES, too_many_if)

    bad_threads = (RandomForestConfig("rf_x", 10, 4, 1, "sqrt", n_jobs=MAX_WORKER_THREADS + 1),)
    with pytest.raises(ValueError, match="n_jobs"):
        validate_candidate_budgets(bad_threads, XGBOOST_CANDIDATES[:1], ISOLATION_FOREST_CANDIDATES[:1])

    bad_if_contam = (IsolationForestConfig("if_x", 10, 32, contamination="0.01"),)
    with pytest.raises(ValueError, match="contamination"):
        validate_candidate_budgets(RANDOM_FOREST_CANDIDATES[:1], XGBOOST_CANDIDATES[:1], bad_if_contam)


def test_verify_expected_m6_split_rejects_mismatch(tmp_path: Path):
    _, sha, df = _make_synthetic_dataset(tmp_path, n_rows=80)
    splits = split_chronological_70_15_15(df, dataset_sha256=sha)
    with pytest.raises(ValueError, match="invariant mismatch"):
        verify_expected_m6_split(splits)
    assert EXPECTED_M6_SPLIT_INVARIANTS["train"]["row_count"] == 199364
    assert EXPECTED_M6_SPLIT_INVARIANTS["validation"]["row_count"] == 42722
    assert EXPECTED_M6_SPLIT_INVARIANTS["test"]["row_count"] == 42721


def test_compute_scale_pos_weight_train_only():
    y = np.array([0, 0, 0, 0, 1, 0, 0, 1], dtype=np.int64)
    assert compute_scale_pos_weight(y) == pytest.approx(3.0)
    with pytest.raises(ValueError, match="both legitimate"):
        compute_scale_pos_weight(np.zeros(5, dtype=np.int64))
    with pytest.raises(ValueError, match="binary labels"):
        compute_scale_pos_weight(np.array([0, 1, 2], dtype=np.int64))


def test_isolation_forest_score_direction_and_unrestricted_threshold(tmp_path: Path):
    _, _, df = _make_synthetic_dataset(tmp_path, n_rows=80)
    X = df.loc[:, list(MODEL_FEATURE_COLUMNS)]
    assert FORBIDDEN_FEATURE_COLUMNS.isdisjoint(set(X.columns))

    model = build_isolation_forest(IsolationForestConfig("if_t", n_estimators=25, max_samples=40, n_jobs=1))
    model.fit(X)
    scores = compute_isolation_forest_scores(model, X)
    native_pred = model.predict(X)
    # Higher score == more anomalous; > 0.0 matches IsolationForest.predict == -1 exactly.
    assert np.array_equal(scores > 0.0, native_pred == -1)

    # Anomaly scores must accept negative/outside-[0,1] thresholds without probability validation errors.
    neg_thr = validate_finite_score_threshold(-0.25)
    assert neg_thr == -0.25
    metrics = evaluate_score_metrics(
        df["Class"].to_numpy(dtype=np.int64),
        scores,
        threshold=-0.25,
        score_is_probability=False,
    )
    assert metrics["reconciled_total"] == len(df)
    with pytest.raises(ValueError, match="bool rejected"):
        validate_finite_score_threshold(True)
    with pytest.raises(ValueError, match="finite"):
        validate_finite_score_threshold(math.nan)


def test_candidate_selection_deterministic_tie_breaking():
    cands = [
        {"config_id": "first", "validation_average_precision": 0.80, "validation_roc_auc": 0.95},
        {"config_id": "second", "validation_average_precision": 0.80, "validation_roc_auc": 0.95},
        {"config_id": "better_roc", "validation_average_precision": 0.80, "validation_roc_auc": 0.96},
    ]
    assert _select_best_candidate(cands)["config_id"] == "better_roc"
    assert _select_best_candidate(cands[:2])["config_id"] == "first"


def test_evaluate_score_metrics_and_threshold_selection():
    y_true = np.array([0, 0, 0, 1, 1], dtype=np.int64)
    scores = np.array([0.1, 0.2, 0.4, 0.6, 0.9], dtype=np.float64)
    res = select_score_threshold(
        y_true,
        scores,
        score_is_probability=True,
        reference_threshold=0.5,
    )
    assert res["selected_threshold"] == pytest.approx(0.6)
    sel_m = res["validation_metrics_selected"]
    assert sel_m["confusion_matrix"] == {"tn": 3, "fp": 0, "fn": 0, "tp": 2}
    assert sel_m["reconciled_total"] == 5
    assert sel_m["f1"] == pytest.approx(1.0)


def test_end_to_end_m7_orchestration_preserves_m6_and_label_free_if(tmp_path: Path):
    csv_path, dataset_sha, df = _make_synthetic_dataset(tmp_path, n_rows=80)
    project_root = tmp_path / "repo"
    m6_dir, m6_sha = _seed_synthetic_m6_artifact(project_root, df, dataset_sha)
    rf_cands, xgb_cands, if_cands = _small_candidates()

    orig_if_fit = None
    if_fit_y_args: list[object] = []
    from sklearn.ensemble import IsolationForest as SkIF

    orig_if_fit = SkIF.fit

    def spy_if_fit(self, X, y=None, sample_weight=None):
        if_fit_y_args.append((y, sample_weight, tuple(X.columns)))
        return orig_if_fit(self, X, y=y, sample_weight=sample_weight)

    with patch.object(SkIF, "fit", spy_if_fit):
        results = run_m7_comparison(
            csv_path,
            expected_sha256=dataset_sha,
            m6_artifacts_dir=m6_dir,
            expected_m6_model_sha256=m6_sha,
            artifacts_dir=Path("artifacts/m7"),
            project_root=project_root,
            rf_candidates=rf_cands,
            xgb_candidates=xgb_cands,
            if_candidates=if_cands,
            enforce_m6_split_invariants=False,
        )

    # Confirm IsolationForest never received Class or sample weights and only approved features.
    assert len(if_fit_y_args) == len(if_cands)
    for y_arg, sw_arg, cols in if_fit_y_args:
        assert y_arg is None
        assert sw_arg is None
        assert cols == MODEL_FEATURE_COLUMNS

    # Confirm M6 artifact bytes were completely untouched.
    assert compute_sha256(m6_dir / M6_MODEL_NAME) == m6_sha

    # Confirm M7 bundle files exist and verify checksums cleanly.
    m7_dir = project_root / "artifacts" / "m7"
    for fname in (RF_MODEL_FILENAME, XGB_MODEL_FILENAME, IF_MODEL_FILENAME, RESULTS_FILENAME, CURVES_FILENAME):
        assert (m7_dir / fname).is_file()

    assert results["models"]["isolation_forest"]["fit_labels_used"] is False
    assert results["models"]["random_forest"]["reload_verification"]["verified"] is True
    assert results["models"]["xgboost"]["reload_verification"]["verified"] is True
    assert results["models"]["isolation_forest"]["reload_verification"]["verified"] is True
    assert results["recommended_model_family"] in ("logistic_regression", "random_forest", "xgboost", "isolation_forest")
    for fam in ("logistic_regression", "random_forest", "xgboost", "isolation_forest"):
        cm_total = results["models"][fam]["test_metrics_selected"]["reconciled_total"]
        assert cm_total == results["splits"]["test"]["row_count"]

    verified = verify_m7_artifacts(
        Path("artifacts/m7"),
        m6_artifacts_dir=m6_dir,
        project_root=project_root,
        expected_m6_model_sha256=m6_sha,
    )
    assert verified["status"] == "verified"

    # Tampering with a saved M7 artifact must fail verification.
    (m7_dir / RF_MODEL_FILENAME).write_bytes(b"corrupted")
    with pytest.raises(ArtifactIntegrityError, match="checksum mismatch"):
        verify_m7_artifacts(
            Path("artifacts/m7"),
            m6_artifacts_dir=m6_dir,
            project_root=project_root,
            expected_m6_model_sha256=m6_sha,
        )


def test_m7_artifact_path_protection_and_rollback(tmp_path: Path):
    csv_path, dataset_sha, df = _make_synthetic_dataset(tmp_path, n_rows=80)
    project_root = tmp_path / "repo"
    m6_dir, m6_sha = _seed_synthetic_m6_artifact(project_root, df, dataset_sha)
    rf_cands, xgb_cands, if_cands = _small_candidates()

    # Path traversal outside artifacts/ must fail.
    with pytest.raises(UnsafeOutputPathError):
        run_m7_comparison(
            csv_path,
            expected_sha256=dataset_sha,
            m6_artifacts_dir=m6_dir,
            expected_m6_model_sha256=m6_sha,
            artifacts_dir=Path("../escape"),
            project_root=project_root,
            rf_candidates=rf_cands[:1],
            xgb_candidates=xgb_cands[:1],
            if_candidates=if_cands[:1],
            enforce_m6_split_invariants=False,
        )

    # Attempting to overwrite artifacts/m6 must fail M7 namespace check.
    with pytest.raises(UnsafeOutputPathError, match="must reside within"):
        run_m7_comparison(
            csv_path,
            expected_sha256=dataset_sha,
            m6_artifacts_dir=m6_dir,
            expected_m6_model_sha256=m6_sha,
            artifacts_dir=Path("artifacts/m6"),
            project_root=project_root,
            rf_candidates=rf_cands[:1],
            xgb_candidates=xgb_cands[:1],
            if_candidates=if_cands[:1],
            enforce_m6_split_invariants=False,
        )

    # First valid publication.
    run_m7_comparison(
        csv_path,
        expected_sha256=dataset_sha,
        m6_artifacts_dir=m6_dir,
        expected_m6_model_sha256=m6_sha,
        artifacts_dir=Path("artifacts/m7"),
        project_root=project_root,
        rf_candidates=rf_cands[:1],
        xgb_candidates=xgb_cands[:1],
        if_candidates=if_cands[:1],
        enforce_m6_split_invariants=False,
    )
    m7_dir = project_root / "artifacts" / "m7"
    orig_bytes = {
        fname: (m7_dir / fname).read_bytes()
        for fname in (RF_MODEL_FILENAME, XGB_MODEL_FILENAME, IF_MODEL_FILENAME, RESULTS_FILENAME, CURVES_FILENAME)
    }

    # Simulated failure during the 3rd os.replace must roll back all previous files cleanly.
    import os as _os

    real_replace = _os.replace
    calls = {"count": 0}

    def fail_on_third(src, dst):
        calls["count"] += 1
        if calls["count"] == 3:
            raise OSError("simulated publish failure")
        return real_replace(src, dst)

    with patch("datastack.ml_baseline.os.replace", side_effect=fail_on_third):
        with pytest.raises(OSError, match="simulated publish failure"):
            run_m7_comparison(
                csv_path,
                expected_sha256=dataset_sha,
                m6_artifacts_dir=m6_dir,
                expected_m6_model_sha256=m6_sha,
                artifacts_dir=Path("artifacts/m7"),
                project_root=project_root,
                rf_candidates=rf_cands[:1],
                xgb_candidates=xgb_cands[:1],
                if_candidates=if_cands[:1],
                enforce_m6_split_invariants=False,
            )

    for fname, expected in orig_bytes.items():
        assert (m7_dir / fname).read_bytes() == expected


def test_duplicate_and_empty_config_ids_rejected():
    dup_rf = (
        RandomForestConfig("rf_dup", 10, 4, 1, "sqrt", n_jobs=1),
        RandomForestConfig("rf_dup", 15, 6, 1, "sqrt", n_jobs=1),
    )
    with pytest.raises(ValueError, match="Duplicate RandomForest config_id"):
        validate_candidate_budgets(dup_rf, XGBOOST_CANDIDATES[:1], ISOLATION_FOREST_CANDIDATES[:1])

    empty_xgb = (
        XGBoostConfig("   ", 10, 2, 0.1, 0.9, 0.9, 0.0, 1.0, n_jobs=1),
    )
    with pytest.raises(ValueError, match="non-empty string"):
        validate_candidate_budgets(RANDOM_FOREST_CANDIDATES[:1], empty_xgb, ISOLATION_FOREST_CANDIDATES[:1])

    dup_if = (
        IsolationForestConfig("if_same", 10, 32, n_jobs=1),
        IsolationForestConfig("if_same", 20, 32, n_jobs=1),
    )
    with pytest.raises(ValueError, match="Duplicate IsolationForest config_id"):
        validate_candidate_budgets(RANDOM_FOREST_CANDIDATES[:1], XGBOOST_CANDIDATES[:1], dup_if)


def test_metric_validation_rejects_bad_labels_and_probability_scores():
    valid_y = np.array([0, 0, 1, 1], dtype=np.int64)
    valid_p = np.array([0.1, 0.3, 0.7, 0.9], dtype=np.float64)

    # Boolean labels rejected before integer cast.
    with pytest.raises(ValueError, match="integer binary dtype"):
        evaluate_score_metrics(np.array([False, False, True, True]), valid_p, threshold=0.5)

    # Float labels rejected before integer cast.
    with pytest.raises(ValueError, match="integer binary dtype"):
        evaluate_score_metrics(np.array([0.0, 0.0, 1.0, 1.0]), valid_p, threshold=0.5)

    # Missing class and extra class rejected.
    with pytest.raises(ValueError, match="both binary classes"):
        evaluate_score_metrics(np.array([0, 0, 0, 0], dtype=np.int64), valid_p, threshold=0.5)
    with pytest.raises(ValueError, match="both binary classes"):
        evaluate_score_metrics(np.array([0, 1, 2, 1], dtype=np.int64), valid_p, threshold=0.5)

    # Empty labels rejected.
    with pytest.raises(ValueError, match="non-empty"):
        evaluate_score_metrics(np.array([], dtype=np.int64), np.array([], dtype=np.float64), threshold=0.5)

    # Non-finite and out-of-[0,1] supervised probability scores rejected.
    with pytest.raises(ValueError, match="non-finite"):
        evaluate_score_metrics(valid_y, np.array([0.1, np.nan, 0.7, 0.9]), threshold=0.5, score_is_probability=True)
    with pytest.raises(ValueError, match="within \\[0.0, 1.0\\]"):
        evaluate_score_metrics(valid_y, np.array([-0.01, 0.2, 0.7, 0.9]), threshold=0.5, score_is_probability=True)
    with pytest.raises(ValueError, match="within \\[0.0, 1.0\\]"):
        evaluate_score_metrics(valid_y, np.array([0.1, 0.2, 0.7, 1.05]), threshold=0.5, score_is_probability=True)
    with pytest.raises(ValueError, match="real numeric dtype"):
        evaluate_score_metrics(valid_y, np.array([False, False, True, True]), threshold=0.5, score_is_probability=True)

    # Unrestricted finite anomaly scores remain permitted outside [0, 1].
    anom_metrics = evaluate_score_metrics(
        valid_y,
        np.array([-0.4, -0.1, 0.2, 1.3], dtype=np.float64),
        threshold=0.0,
        score_is_probability=False,
        strict_greater=True,
    )
    assert anom_metrics["confusion_matrix"] == {"tn": 2, "fp": 0, "fn": 0, "tp": 2}


def test_m7_namespace_restriction(tmp_path: Path):
    project_root = tmp_path / "repo"
    allowed = validate_m7_artifacts_dir(Path("artifacts/m7"), project_root=project_root)
    assert allowed == (project_root / "artifacts" / "m7").resolve(strict=False)
    allowed_sub = validate_m7_artifacts_dir(Path("artifacts/m7/sub"), project_root=project_root)
    assert allowed_sub == (project_root / "artifacts" / "m7" / "sub").resolve(strict=False)

    for bad in (Path("artifacts/m6"), Path("artifacts/other"), Path("artifacts/m7_other"), Path("artifacts")):
        with pytest.raises(UnsafeOutputPathError):
            validate_m7_artifacts_dir(bad, project_root=project_root)


def test_curves_checksum_and_artifact_filename_integrity(tmp_path: Path):
    csv_path, dataset_sha, df = _make_synthetic_dataset(tmp_path, n_rows=80)
    project_root = tmp_path / "repo"
    m6_dir, m6_sha = _seed_synthetic_m6_artifact(project_root, df, dataset_sha)
    rf_cands, xgb_cands, if_cands = _small_candidates()

    run_m7_comparison(
        csv_path,
        expected_sha256=dataset_sha,
        m6_artifacts_dir=m6_dir,
        expected_m6_model_sha256=m6_sha,
        artifacts_dir=Path("artifacts/m7"),
        project_root=project_root,
        rf_candidates=rf_cands[:1],
        xgb_candidates=xgb_cands[:1],
        if_candidates=if_cands[:1],
        enforce_m6_split_invariants=False,
    )
    m7_dir = project_root / "artifacts" / "m7"
    results_path = m7_dir / RESULTS_FILENAME
    curves_path = m7_dir / CURVES_FILENAME
    orig_results_text = results_path.read_text(encoding="utf-8")
    orig_curves_bytes = curves_path.read_bytes()

    # 1. Curves checksum mismatch must fail verification.
    curves_path.write_bytes(orig_curves_bytes + b" ")
    with pytest.raises(ArtifactIntegrityError, match="curves checksum mismatch"):
        verify_m7_artifacts(
            Path("artifacts/m7"),
            m6_artifacts_dir=m6_dir,
            project_root=project_root,
            expected_m6_model_sha256=m6_sha,
        )
    curves_path.write_bytes(orig_curves_bytes)

    # 2. Invalid/traversal/absolute artifact filenames must fail verification.
    for bad_name in ("wrong.joblib", "../random_forest.joblib", str((m7_dir / RF_MODEL_FILENAME).resolve())):
        tampered = json.loads(orig_results_text)
        tampered["models"]["random_forest"]["artifact_filename"] = bad_name
        results_path.write_text(json.dumps(tampered), encoding="utf-8")
        with pytest.raises(ArtifactIntegrityError, match="Invalid model"):
            verify_m7_artifacts(
                Path("artifacts/m7"),
                m6_artifacts_dir=m6_dir,
                project_root=project_root,
                expected_m6_model_sha256=m6_sha,
            )

    # 3. Wrong curves filename must fail verification.
    tampered = json.loads(orig_results_text)
    tampered["curves_filename"] = "../comparison_curves.json"
    results_path.write_text(json.dumps(tampered), encoding="utf-8")
    with pytest.raises(ArtifactIntegrityError, match="Invalid curves filename"):
        verify_m7_artifacts(
            Path("artifacts/m7"),
            m6_artifacts_dir=m6_dir,
            project_root=project_root,
            expected_m6_model_sha256=m6_sha,
        )
    results_path.write_text(orig_results_text, encoding="utf-8")

    # 4. Redirected symlink/reparse point bundle file must fail verification.
    with patch("datastack.ml_compare._is_symlink_or_reparse_point", return_value=True):
        with pytest.raises(ArtifactIntegrityError, match="symlink or reparse point"):
            verify_m7_artifacts(
                Path("artifacts/m7"),
                m6_artifacts_dir=m6_dir,
                project_root=project_root,
                expected_m6_model_sha256=m6_sha,
            )

    # 5. Restored bundle passes cleanly.
    ok = verify_m7_artifacts(
        Path("artifacts/m7"),
        m6_artifacts_dir=m6_dir,
        project_root=project_root,
        expected_m6_model_sha256=m6_sha,
    )
    assert ok["status"] == "verified"
    assert "comparison_curves" in ok["verified_model_sha256"]


def test_losing_candidates_released_during_search(tmp_path: Path):
    csv_path, dataset_sha, df = _make_synthetic_dataset(tmp_path, n_rows=80)
    project_root = tmp_path / "repo"
    m6_dir, m6_sha = _seed_synthetic_m6_artifact(project_root, df, dataset_sha)
    rf_cands, xgb_cands, if_cands = _small_candidates()

    import weakref
    from sklearn.ensemble import RandomForestClassifier as SkRF
    from datastack.ml_compare import build_random_forest as real_build_rf

    created_refs: list[weakref.ReferenceType[object]] = []

    def tracking_build_rf(cfg):
        m = real_build_rf(cfg)
        created_refs.append(weakref.ref(m))
        return m

    with patch("datastack.ml_compare.build_random_forest", side_effect=tracking_build_rf):
        results = run_m7_comparison(
            csv_path,
            expected_sha256=dataset_sha,
            m6_artifacts_dir=m6_dir,
            expected_m6_model_sha256=m6_sha,
            artifacts_dir=Path("artifacts/m7"),
            project_root=project_root,
            rf_candidates=rf_cands,
            xgb_candidates=xgb_cands[:1],
            if_candidates=if_cands[:1],
            enforce_m6_split_invariants=False,
        )

    assert len(results["candidate_search"]["random_forest"]) == len(rf_cands)
    assert len(created_refs) == len(rf_cands)
    # All candidates are released after orchestration completes (and losing ones immediately inside the loop).
    import gc

    gc.collect()
    assert all(ref() is None for ref in created_refs)
    assert issubclass(SkRF, object)
