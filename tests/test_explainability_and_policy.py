"""Focused unit tests for M8 SHAP explainability, risk policy, and artifact safety (synthetic fixtures only)."""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
from unittest.mock import patch

import joblib
import numpy as np
import pandas as pd
import pytest
from sklearn.ensemble import RandomForestClassifier

from datastack.contracts import V_FEATURE_COLUMNS
from datastack.explainability import (
    EXPLAINED_CLASS,
    ExplainabilityError,
    _extract_class_shap_values,
    compute_global_shap_importance,
    explain_single_transaction,
    find_fraud_class_index,
)
from datastack.manifest import EXPECTED_ULB_COLUMNS, UnsafeOutputPathError, compute_sha256
from datastack.ml_compare import (
    CURVES_FILENAME,
    IF_MODEL_FILENAME,
    RESULTS_FILENAME,
    RF_MODEL_FILENAME,
    XGB_MODEL_FILENAME,
)
from datastack.ml_data import MODEL_FEATURE_COLUMNS, split_chronological_70_15_15
from datastack.ml_baseline import ArtifactIntegrityError
from datastack.ml_risk import (
    GLOBAL_SHAP_FILENAME,
    MANIFEST_FILENAME,
    POLICY_FILENAME,
    build_and_publish_m8_bundle,
    load_verified_policy,
    validate_m8_artifacts_dir,
    verify_m8_artifacts,
)
from datastack.risk_policy import (
    POLICY_SCHEMA_VERSION,
    RiskPolicyError,
    build_policy_document,
    classify_risk_score,
    evaluate_policy_thresholds,
    parse_strict_policy_json,
    select_validation_risk_thresholds,
    validate_policy_document,
    validate_threshold_pair,
)


def _make_synthetic_dataset(tmp_path: Path, n_rows: int = 80) -> tuple[Path, str, pd.DataFrame]:
    rng = np.random.default_rng(11)
    data: dict[str, np.ndarray] = {"Time": np.linspace(0.0, 500.0, n_rows)}
    for col in V_FEATURE_COLUMNS:
        data[col] = rng.normal(0.0, 1.0, size=n_rows)
    data["Amount"] = np.abs(rng.normal(40.0, 15.0, size=n_rows))

    labels = np.zeros(n_rows, dtype=np.int64)
    fraud_indices = [4, 15, 28, 40, 50, 58, 63, 71, 76]
    labels[fraud_indices] = 1
    data["V1"][fraud_indices] += 4.5
    data["V2"][fraud_indices] -= 4.0
    data["Class"] = labels

    df = pd.DataFrame(data, columns=list(EXPECTED_ULB_COLUMNS))
    csv_path = tmp_path / "m8_synthetic.csv"
    df.to_csv(csv_path, index=False)
    sha = compute_sha256(csv_path)
    df_loaded = df.copy()
    df_loaded["source_row_id"] = np.arange(1, len(df_loaded) + 1, dtype=np.int64)
    return csv_path, sha, df_loaded


def _seed_fake_m6_and_m7(project_root: Path, df: pd.DataFrame, dataset_sha: str) -> tuple[str, str]:
    splits = split_chronological_70_15_15(df, dataset_sha256=dataset_sha)
    X_train = splits.train.loc[:, list(MODEL_FEATURE_COLUMNS)]
    y_train = splits.train["Class"].to_numpy(dtype=np.int64)

    rf = RandomForestClassifier(n_estimators=12, max_depth=4, class_weight="balanced", random_state=42)
    rf.fit(X_train, y_train)

    m6_dir = project_root / "artifacts" / "m6"
    m6_dir.mkdir(parents=True, exist_ok=True)
    m6_model = m6_dir / "baseline_logreg.joblib"
    joblib.dump(rf, m6_model)
    m6_sha = compute_sha256(m6_model)
    (m6_dir / "baseline_metadata.json").write_text(json.dumps({"artifact_sha256": m6_sha}), encoding="utf-8")

    m7_dir = project_root / "artifacts" / "m7"
    m7_dir.mkdir(parents=True, exist_ok=True)
    rf_path = m7_dir / RF_MODEL_FILENAME
    xgb_path = m7_dir / XGB_MODEL_FILENAME
    if_path = m7_dir / IF_MODEL_FILENAME
    curves_path = m7_dir / CURVES_FILENAME
    joblib.dump(rf, rf_path)
    xgb_path.write_bytes(b"placeholder-xgb")
    if_path.write_bytes(b"placeholder-if")
    curves_path.write_text('{"models": {}}\n', encoding="utf-8")

    rf_sha = compute_sha256(rf_path)
    results = {
        "recommended_model_family": "random_forest",
        "curves_filename": CURVES_FILENAME,
        "curves_sha256": compute_sha256(curves_path),
        "models": {
            "random_forest": {"artifact_filename": RF_MODEL_FILENAME, "artifact_sha256": rf_sha},
            "xgboost": {"artifact_filename": XGB_MODEL_FILENAME, "artifact_sha256": compute_sha256(xgb_path)},
            "isolation_forest": {"artifact_filename": IF_MODEL_FILENAME, "artifact_sha256": compute_sha256(if_path)},
        },
    }
    (m7_dir / RESULTS_FILENAME).write_text(json.dumps(results), encoding="utf-8")
    return m6_sha, rf_sha


# ---------------------------------------------------------------------------
# Explainability tests
# ---------------------------------------------------------------------------


def test_find_fraud_class_index_handles_reversed_order():
    class _ReversedModel:
        classes_ = np.array([1, 0], dtype=np.int64)

    class _StandardModel:
        classes_ = np.array([0, 1], dtype=np.int64)

    class _BadModel:
        classes_ = np.array([0, 2], dtype=np.int64)

    assert find_fraud_class_index(_ReversedModel()) == 0
    assert find_fraud_class_index(_StandardModel()) == 1
    with pytest.raises(ExplainabilityError, match="binary classes"):
        find_fraud_class_index(_BadModel())


def test_extract_class_shap_values_supports_3d_and_legacy_list_and_rejects_bad():
    c0 = np.full((2, 3), -0.1, dtype=np.float64)
    c1 = np.full((2, 3), 0.2, dtype=np.float64)
    arr3d = np.stack([c0, c1], axis=2)

    vals_3d, base_3d = _extract_class_shap_values(
        arr3d,
        np.array([0.4, 0.6]),
        n_rows=2,
        n_features=3,
        class_index=1,
    )
    assert np.allclose(vals_3d, 0.2)
    assert base_3d == pytest.approx(0.6)

    vals_list, base_list = _extract_class_shap_values(
        [c0, c1],
        np.array([0.4, 0.6]),
        n_rows=2,
        n_features=3,
        class_index=1,
    )
    assert np.allclose(vals_list, 0.2)
    assert base_list == pytest.approx(0.6)

    # Ambiguous 2D array rejected.
    with pytest.raises(ExplainabilityError, match="Ambiguous 2D"):
        _extract_class_shap_values(c1, np.array([0.4, 0.6]), n_rows=2, n_features=3, class_index=1)

    # Non-finite values rejected.
    bad_arr = arr3d.copy()
    bad_arr[0, 1, 1] = np.nan
    with pytest.raises(ExplainabilityError, match="non-finite"):
        _extract_class_shap_values(bad_arr, np.array([0.4, 0.6]), n_rows=2, n_features=3, class_index=1)

    # Non-finite base value rejected.
    with pytest.raises(ExplainabilityError, match="non-finite"):
        _extract_class_shap_values(arr3d, np.array([0.4, np.inf]), n_rows=2, n_features=3, class_index=1)


def test_local_shap_additivity_and_forbidden_features(tmp_path: Path):
    _, sha, df = _make_synthetic_dataset(tmp_path, n_rows=80)
    X = df.loc[:, list(MODEL_FEATURE_COLUMNS)]
    y = df["Class"].to_numpy(dtype=np.int64)
    rf = RandomForestClassifier(n_estimators=10, max_depth=4, class_weight="balanced", random_state=42)
    rf.fit(X, y)

    rec = {col: float(X.iloc[0][col]) for col in MODEL_FEATURE_COLUMNS}
    exp = explain_single_transaction(rf, rec, model_id="synth_rf", model_sha256=sha, top_k=5)
    assert exp["additivity_verified"] is True
    assert abs(float(exp["additivity_residual"])) <= float(exp["additivity_tolerance"])
    assert len(exp["contributions"]) == 30
    assert len(exp["top_features"]) == 5
    assert exp["explained_class"] == EXPLAINED_CLASS

    # Reject Class / metadata in inference record.
    bad_rec = dict(rec)
    bad_rec["Class"] = 1
    with pytest.raises(ValueError, match="Forbidden label/metadata"):
        explain_single_transaction(rf, bad_rec, model_id="synth_rf", model_sha256=sha)

    # Reject additivity mismatch loudly.
    with pytest.raises(ExplainabilityError, match="additivity check failed"):
        class _BadExplainer:
            expected_value = np.array([0.5, 0.5])

            def shap_values(self, _X):
                return np.zeros((1, 30, 2), dtype=np.float64)

        explain_single_transaction(
            rf,
            rec,
            model_id="synth_rf",
            model_sha256=sha,
            explainer=_BadExplainer(),
            additivity_tolerance=1e-9,
        )


def test_global_shap_deterministic_validation_only(tmp_path: Path):
    _, sha, df = _make_synthetic_dataset(tmp_path, n_rows=80)
    X = df.loc[:, list(MODEL_FEATURE_COLUMNS)]
    y = df["Class"].to_numpy(dtype=np.int64)
    rf = RandomForestClassifier(n_estimators=10, max_depth=4, class_weight="balanced", random_state=42)
    rf.fit(X, y)

    with pytest.raises(ExplainabilityError, match="validation"):
        compute_global_shap_importance(rf, X, model_id="m", model_sha256=sha, dataset_sha256=sha, split_name="test")

    g1 = compute_global_shap_importance(rf, X, model_id="m", model_sha256=sha, dataset_sha256=sha, sample_size=20, random_seed=42)
    g2 = compute_global_shap_importance(rf, X, model_id="m", model_sha256=sha, dataset_sha256=sha, sample_size=20, random_seed=42)
    assert g1["ranking"] == g2["ranking"]
    assert g1["actual_sample_count"] == 20
    assert g1["test_data_used"] is False
    assert g1["labels_used_in_sampling_or_shap"] is False
    assert g1["additivity_verified"] is True


# ---------------------------------------------------------------------------
# Risk policy tests
# ---------------------------------------------------------------------------


def test_classify_risk_boundaries_and_invalid_inputs():
    assert classify_risk_score(0.0, lower_threshold=0.2, upper_threshold=0.8)["risk_tier"] == "LOW"
    assert classify_risk_score(0.1999, lower_threshold=0.2, upper_threshold=0.8)["risk_tier"] == "LOW"
    assert classify_risk_score(0.2, lower_threshold=0.2, upper_threshold=0.8)["risk_tier"] == "MEDIUM"
    assert classify_risk_score(0.7999, lower_threshold=0.2, upper_threshold=0.8)["risk_tier"] == "MEDIUM"
    assert classify_risk_score(0.8, lower_threshold=0.2, upper_threshold=0.8)["risk_tier"] == "HIGH"
    assert classify_risk_score(1.0, lower_threshold=0.2, upper_threshold=0.8)["risk_tier"] == "HIGH"

    for bad_l, bad_h in ((0.5, 0.5), (0.8, 0.2), (-0.1, 0.5), (0.2, 1.1), (True, 0.5), (math.nan, 0.5)):
        with pytest.raises(RiskPolicyError):
            validate_threshold_pair(bad_l, bad_h)

    for bad_score in (-0.01, 1.01, math.nan, math.inf, True, "0.5"):
        with pytest.raises(RiskPolicyError):
            classify_risk_score(bad_score, lower_threshold=0.2, upper_threshold=0.8)


def test_policy_selection_feasible_infeasible_and_tie_handling():
    # Feasible case with 1000 rows (budget = 5 alerts at 0.005).
    y = np.zeros(1000, dtype=np.int64)
    s = np.linspace(0.0, 0.05, 1000)
    y[-5:] = 1
    s[-5:] = [0.6, 0.7, 0.9, 0.95, 0.99]
    y[-6] = 0
    s[-6] = 0.55

    sel = select_validation_risk_thresholds(y, s, min_high_precision=0.80, max_combined_alert_rate=0.005)
    assert sel["feasible"] is True
    assert sel["constraints_satisfied"] is True
    assert sel["validation_metrics"]["combined_alert_count"] <= 5
    assert sel["validation_metrics"]["high_precision"] >= 0.80
    assert sel["lower_threshold"] < sel["upper_threshold"]

    # Deterministic repeat check.
    sel2 = select_validation_risk_thresholds(y, s, min_high_precision=0.80, max_combined_alert_rate=0.005)
    assert sel["lower_threshold"] == sel2["lower_threshold"]
    assert sel["upper_threshold"] == sel2["upper_threshold"]

    # Tie-splitting check: 10 rows tied at 0.9 exceeds alert budget of 5, so cannot split arbitrarily.
    s_tie = s.copy()
    s_tie[-10:] = 0.9
    sel_tie = select_validation_risk_thresholds(y, s_tie, min_high_precision=0.80, max_combined_alert_rate=0.005)
    assert sel_tie["feasible"] is False
    assert sel_tie["constraints_satisfied"] is False

    # Empty HIGH tier never satisfies precision target.
    ev_empty_high = evaluate_policy_thresholds(y, s, lower_threshold=0.5, upper_threshold=1.0, min_high_precision=0.80, max_combined_alert_rate=0.01)
    assert ev_empty_high["tiers"]["HIGH"]["transaction_count"] == 0
    assert ev_empty_high["high_precision_target_met"] is False


def test_strict_policy_json_and_document_validation():
    with pytest.raises(RiskPolicyError, match="Duplicate JSON key"):
        parse_strict_policy_json('{"lower_threshold": 0.1, "lower_threshold": 0.2}')
    with pytest.raises(RiskPolicyError, match="non-finite"):
        parse_strict_policy_json('{"lower_threshold": NaN}')

    fake_sha = "a" * 64
    y = np.array([0] * 995 + [1] * 5, dtype=np.int64)
    s = np.linspace(0.0, 0.05, 1000)
    s[-5:] = [0.6, 0.7, 0.85, 0.9, 0.95]
    sel = select_validation_risk_thresholds(y, s, min_high_precision=0.80, max_combined_alert_rate=0.005)
    doc = build_policy_document(
        selection_result=sel,
        model_family="random_forest",
        model_id="m_test",
        model_sha256=fake_sha,
        dataset_sha256=fake_sha,
    )
    validate_policy_document(doc, expected_model_sha256=fake_sha)

    with pytest.raises(RiskPolicyError, match="model_sha256 mismatch"):
        validate_policy_document(doc, expected_model_sha256="b" * 64)

    bad_ver = dict(doc, policy_schema_version="9.9")
    with pytest.raises(RiskPolicyError, match="policy_schema_version"):
        validate_policy_document(bad_ver)

    bad_tier = dict(doc, risk_tiers={"LOW": "ALLOW_RECOMMENDATION", "MEDIUM": "MANUAL_REVIEW", "HIGH": "AUTO_BLOCK"})
    with pytest.raises(RiskPolicyError, match="risk_tiers"):
        validate_policy_document(bad_tier)

    assert doc["policy_schema_version"] == POLICY_SCHEMA_VERSION


# ---------------------------------------------------------------------------
# Artifact integrity, namespace & rollback tests
# ---------------------------------------------------------------------------


def test_m8_bundle_namespace_checksum_and_rollback(tmp_path: Path):
    csv_path, dataset_sha, df = _make_synthetic_dataset(tmp_path, n_rows=80)
    project_root = tmp_path / "repo"
    m6_sha, rf_sha = _seed_fake_m6_and_m7(project_root, df, dataset_sha)

    # Namespace enforcement.
    for bad_dir in (Path("artifacts/m7"), Path("artifacts/m6"), Path("../escape"), Path("artifacts/m8_other")):
        with pytest.raises(UnsafeOutputPathError):
            validate_m8_artifacts_dir(bad_dir, project_root=project_root)

    # Build valid bundle with permissive alert rate for tiny 12-row synthetic validation split.
    build_and_publish_m8_bundle(
        dataset_path=csv_path,
        expected_dataset_sha256=dataset_sha,
        m7_artifacts_dir=Path("artifacts/m7"),
        expected_rf_sha256=rf_sha,
        expected_m6_model_sha256=m6_sha,
        artifacts_dir=Path("artifacts/m8"),
        project_root=project_root,
        min_high_precision=0.50,
        max_combined_alert_rate=0.50,
        global_sample_size=10,
        global_seed=42,
        enforce_m6_split_invariants=False,
    )
    verified = verify_m8_artifacts(
        Path("artifacts/m8"),
        m7_artifacts_dir=Path("artifacts/m7"),
        expected_rf_sha256=rf_sha,
        expected_m6_model_sha256=m6_sha,
        project_root=project_root,
    )
    assert verified["status"] == "verified"

    # M6 and M7 model binaries untouched.
    assert compute_sha256(project_root / "artifacts" / "m6" / "baseline_logreg.joblib") == m6_sha
    assert compute_sha256(project_root / "artifacts" / "m7" / RF_MODEL_FILENAME) == rf_sha

    m8_dir = project_root / "artifacts" / "m8"
    orig_bytes = {
        fn: (m8_dir / fn).read_bytes()
        for fn in (POLICY_FILENAME, GLOBAL_SHAP_FILENAME, MANIFEST_FILENAME)
    }

    # Simulated failure on 2nd os.replace must roll back all previous files cleanly.
    real_replace = os.replace
    calls = {"n": 0}

    def fail_second(src, dst):
        calls["n"] += 1
        if calls["n"] == 2:
            raise OSError("simulated m8 publish error")
        return real_replace(src, dst)

    with patch("datastack.ml_baseline.os.replace", side_effect=fail_second):
        with pytest.raises(OSError, match="simulated m8 publish error"):
            build_and_publish_m8_bundle(
                dataset_path=csv_path,
                expected_dataset_sha256=dataset_sha,
                m7_artifacts_dir=Path("artifacts/m7"),
                expected_rf_sha256=rf_sha,
                expected_m6_model_sha256=m6_sha,
                artifacts_dir=Path("artifacts/m8"),
                project_root=project_root,
                min_high_precision=0.50,
                max_combined_alert_rate=0.50,
                global_sample_size=10,
                global_seed=42,
                enforce_m6_split_invariants=False,
            )

    for fn, exp_bytes in orig_bytes.items():
        assert (m8_dir / fn).read_bytes() == exp_bytes

    # Tampering with risk_policy.json fails closed.
    (m8_dir / POLICY_FILENAME).write_bytes(orig_bytes[POLICY_FILENAME] + b" ")
    with pytest.raises(ArtifactIntegrityError, match="checksum mismatch"):
        load_verified_policy(Path("artifacts/m8"), expected_model_sha256=rf_sha, project_root=project_root)


def test_threshold_optimizer_empty_medium_single_group_and_bruteforce_match():
    # 1. Feasible policy with empty MEDIUM tier (all caught fraud is in HIGH, no gain from widening).
    y_empty = np.array([1, 1, 0, 0, 0, 0, 0, 0, 0, 0], dtype=np.int64)
    s_empty = np.array([0.95, 0.90, 0.10, 0.08, 0.06, 0.05, 0.04, 0.03, 0.02, 0.01], dtype=np.float64)
    res_empty = select_validation_risk_thresholds(y_empty, s_empty, min_high_precision=0.80, max_combined_alert_rate=0.30)
    assert res_empty["feasible"] is True
    assert res_empty["validation_metrics"]["tiers"]["MEDIUM"]["transaction_count"] == 0
    assert res_empty["validation_metrics"]["tiers"]["HIGH"]["transaction_count"] == 2
    assert res_empty["lower_threshold"] < res_empty["upper_threshold"]

    # 2. Single score group containing both classes within alert budget (precision 4/5 = 0.80).
    y_single = np.array([1, 1, 1, 1, 0], dtype=np.int64)
    s_single = np.array([0.75, 0.75, 0.75, 0.75, 0.75], dtype=np.float64)
    res_single = select_validation_risk_thresholds(y_single, s_single, min_high_precision=0.80, max_combined_alert_rate=1.0)
    assert res_single["feasible"] is True
    assert res_single["validation_metrics"]["tiers"]["LOW"]["transaction_count"] == 0
    assert res_single["validation_metrics"]["tiers"]["MEDIUM"]["transaction_count"] == 0
    assert res_single["validation_metrics"]["tiers"]["HIGH"]["transaction_count"] == 5
    assert 0.0 <= res_single["lower_threshold"] < res_single["upper_threshold"] <= 1.0

    # 3. Compare optimizer against brute-force reference across small synthetic arrays with ties.
    rng = np.random.default_rng(123)
    for _ in range(15):
        n = 12
        y_bf = np.zeros(n, dtype=np.int64)
        y_bf[rng.choice(n, size=3, replace=False)] = 1
        s_bf = rng.choice([0.05, 0.10, 0.25, 0.50, 0.80, 0.95], size=n)
        min_hp = 0.60
        max_ar = 0.50

        fast = select_validation_risk_thresholds(y_bf, s_bf, min_high_precision=min_hp, max_combined_alert_rate=max_ar)

        # Brute force over all valid (L, H) with H in unique scores and L either unique < H or empty-MEDIUM boundary.
        uniq = sorted({float(v) for v in s_bf}, reverse=True)
        bf_best_key = None
        for i_h, h_val in enumerate(uniq):
            high_m = s_bf >= h_val
            high_c = int(np.sum(high_m))
            high_tp = int(np.sum(y_bf[high_m] == 1))
            if high_c == 0 or (high_tp / high_c) < (min_hp - 1e-12):
                continue
            cand_ls: list[float] = []
            if h_val > 0.0:
                el = math.nextafter(h_val, -math.inf)
                nxt = uniq[i_h + 1] if i_h + 1 < len(uniq) else -1.0
                if el >= 0.0 and el > nxt:
                    cand_ls.append(el)
            cand_ls.extend(v for v in uniq if v < h_val)
            for l_val in cand_ls:
                comb_m = s_bf >= l_val
                comb_c = int(np.sum(comb_m))
                if (comb_c / n) > (max_ar + 1e-12):
                    continue
                comb_tp = int(np.sum(y_bf[comb_m] == 1))
                key = (comb_tp, high_tp, -comb_c, h_val, l_val)
                if bf_best_key is None or key > bf_best_key:
                    bf_best_key = key

        if bf_best_key is None:
            assert fast["feasible"] is False
        else:
            assert fast["feasible"] is True
            vm = fast["validation_metrics"]
            fast_key = (
                vm["tiers"]["MEDIUM"]["fraud_count"] + vm["tiers"]["HIGH"]["fraud_count"],
                vm["tiers"]["HIGH"]["fraud_count"],
                -vm["combined_alert_count"],
                fast["upper_threshold"],
                fast["lower_threshold"],
            )
            assert fast_key == bf_best_key


def test_partial_publish_rejects_tampered_retained_and_mismatched_identity(tmp_path: Path):
    csv_path, dataset_sha, df = _make_synthetic_dataset(tmp_path, n_rows=80)
    project_root = tmp_path / "repo"
    m6_sha, rf_sha = _seed_fake_m6_and_m7(project_root, df, dataset_sha)

    build_and_publish_m8_bundle(
        dataset_path=csv_path,
        expected_dataset_sha256=dataset_sha,
        m7_artifacts_dir=Path("artifacts/m7"),
        expected_rf_sha256=rf_sha,
        expected_m6_model_sha256=m6_sha,
        artifacts_dir=Path("artifacts/m8"),
        project_root=project_root,
        min_high_precision=0.50,
        max_combined_alert_rate=0.50,
        global_sample_size=10,
        enforce_m6_split_invariants=False,
    )
    m8_dir = project_root / "artifacts" / "m8"
    shap_path = m8_dir / GLOBAL_SHAP_FILENAME
    orig_shap = shap_path.read_bytes()

    # Tampered retained global SHAP must fail before partial policy republish.
    shap_path.write_bytes(orig_shap + b" ")
    with pytest.raises(ArtifactIntegrityError, match="checksum mismatch"):
        build_and_publish_m8_bundle(
            dataset_path=csv_path,
            expected_dataset_sha256=dataset_sha,
            m7_artifacts_dir=Path("artifacts/m7"),
            expected_rf_sha256=rf_sha,
            expected_m6_model_sha256=m6_sha,
            artifacts_dir=Path("artifacts/m8"),
            project_root=project_root,
            min_high_precision=0.50,
            max_combined_alert_rate=0.50,
            include_policy=True,
            include_global_shap=False,
            enforce_m6_split_invariants=False,
        )
    shap_path.write_bytes(orig_shap)

    # Mismatched manifest dataset_sha256 must fail before partial republish.
    manifest_path = m8_dir / MANIFEST_FILENAME
    orig_manifest = manifest_path.read_text(encoding="utf-8")
    bad_manifest = json.loads(orig_manifest)
    bad_manifest["dataset_sha256"] = "0" * 64
    manifest_path.write_text(json.dumps(bad_manifest), encoding="utf-8")
    with pytest.raises(ArtifactIntegrityError, match="dataset_sha256"):
        build_and_publish_m8_bundle(
            dataset_path=csv_path,
            expected_dataset_sha256=dataset_sha,
            m7_artifacts_dir=Path("artifacts/m7"),
            expected_rf_sha256=rf_sha,
            expected_m6_model_sha256=m6_sha,
            artifacts_dir=Path("artifacts/m8"),
            project_root=project_root,
            min_high_precision=0.50,
            max_combined_alert_rate=0.50,
            include_policy=True,
            include_global_shap=False,
            enforce_m6_split_invariants=False,
        )
    manifest_path.write_text(orig_manifest, encoding="utf-8")


def test_strict_policy_validation_rejects_inconsistent_fields():
    fake_sha = "a" * 64
    y = np.array([0] * 995 + [1] * 5, dtype=np.int64)
    s = np.linspace(0.0, 0.05, 1000)
    s[-5:] = [0.6, 0.7, 0.85, 0.9, 0.95]
    sel = select_validation_risk_thresholds(y, s, min_high_precision=0.80, max_combined_alert_rate=0.005)
    doc = build_policy_document(
        selection_result=sel,
        model_family="random_forest",
        model_id="m_test",
        model_sha256=fake_sha,
        dataset_sha256=fake_sha,
    )

    with pytest.raises(RiskPolicyError, match="policy_version"):
        validate_policy_document(dict(doc, policy_version="m8-v9.9"))
    with pytest.raises(RiskPolicyError, match="model_family"):
        validate_policy_document(dict(doc, model_family="xgboost"))
    with pytest.raises(RiskPolicyError, match="explained_class"):
        validate_policy_document(dict(doc, explained_class=True))
    with pytest.raises(RiskPolicyError, match="UTC-aware"):
        validate_policy_document(dict(doc, created_at_utc="2026-12-30T10:00:00"))
    with pytest.raises(RiskPolicyError, match="strict boolean True"):
        bad_cs = dict(doc["constraint_status"], constraints_satisfied=1)
        validate_policy_document(dict(doc, constraint_status=bad_cs))
    with pytest.raises(RiskPolicyError, match="selection_objective"):
        bad_so = dict(doc["selection_objective"], split="test")
        validate_policy_document(dict(doc, selection_objective=bad_so))
    with pytest.raises(RiskPolicyError, match="high_precision"):
        bad_vm = json.loads(json.dumps(doc["validation_metrics"]))
        bad_vm["high_precision"] = 0.99
        validate_policy_document(dict(doc, validation_metrics=bad_vm))
    with pytest.raises(RiskPolicyError, match="reconcile"):
        bad_vm = json.loads(json.dumps(doc["validation_metrics"]))
        bad_vm["tiers"]["LOW"]["transaction_count"] += 1
        validate_policy_document(dict(doc, validation_metrics=bad_vm))


def test_global_shap_sample_limit_and_complex_features(tmp_path: Path):
    _, sha, df = _make_synthetic_dataset(tmp_path, n_rows=80)
    X = df.loc[:, list(MODEL_FEATURE_COLUMNS)]
    y = df["Class"].to_numpy(dtype=np.int64)
    rf = RandomForestClassifier(n_estimators=10, max_depth=4, class_weight="balanced", random_state=42)
    rf.fit(X, y)

    with pytest.raises(ExplainabilityError, match="exceeds approved maximum 500"):
        compute_global_shap_importance(rf, X, model_id="m", model_sha256=sha, dataset_sha256=sha, sample_size=501)

    X_complex = X.copy()
    X_complex["V1"] = X_complex["V1"].astype(np.complex128) + 1j
    with pytest.raises(ExplainabilityError, match="complex rejected"):
        compute_global_shap_importance(rf, X_complex, model_id="m", model_sha256=sha, dataset_sha256=sha, sample_size=10)
