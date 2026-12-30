"""Unit tests for DataStack M6 data loading, splitting, baseline training, and artifacts.

Uses small isolated synthetic fixtures strictly for unit testing — never for genuine
model evaluation or portfolio demo metrics.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from datastack.audit import ChecksumMismatchError
from datastack.manifest import EXPECTED_ULB_COLUMNS, compute_sha256
from datastack.ml_baseline import (
    ArtifactIntegrityError,
    build_baseline_pipeline,
    evaluate_predictions,
    load_verified_artifact,
    predict_single_record,
    select_validation_threshold,
    train_and_evaluate,
)
from datastack.ml_data import (
    MODEL_FEATURE_COLUMNS,
    TARGET_COLUMN,
    extract_features_and_target,
    load_and_validate_dataset,
    split_chronological_70_15_15,
    validate_inference_features,
)


def _make_synthetic_df(n_rows: int = 40) -> pd.DataFrame:
    """Create a small deterministic synthetic frame with both classes in 70/15/15 splits."""
    rng = np.random.default_rng(7)
    times = np.repeat(np.arange(n_rows // 2, dtype=np.float64), 2)[:n_rows]
    data: dict[str, object] = {
        "Time": times,
    }
    for i in range(1, 29):
        data[f"V{i}"] = rng.normal(0.0, 1.0, size=n_rows)
    data["Amount"] = np.linspace(1.0, 40.0, num=n_rows)
    labels = np.zeros(n_rows, dtype=np.int64)
    # Place fraud examples in each of train (0..27), val (28..33), and test (34..39).
    labels[[3, 10, 29, 36]] = 1
    data["Class"] = labels
    df = pd.DataFrame(data, columns=list(EXPECTED_ULB_COLUMNS))
    df["source_row_id"] = np.arange(1, n_rows + 1, dtype=np.int64)
    return df


def _write_synthetic_csv(path: Path, df: pd.DataFrame) -> tuple[Path, str]:
    df[list(EXPECTED_ULB_COLUMNS)].to_csv(path, index=False)
    return path, compute_sha256(path)


def test_load_and_validate_dataset_verifies_checksum_and_schema(tmp_path: Path) -> None:
    csv_path, sha = _write_synthetic_csv(tmp_path / "synth_ok.csv", _make_synthetic_df())
    loaded, actual_sha = load_and_validate_dataset(csv_path, expected_sha256=sha)
    assert actual_sha == sha
    assert len(loaded) == 40
    assert "source_row_id" in loaded.columns

    with pytest.raises(ChecksumMismatchError):
        load_and_validate_dataset(csv_path, expected_sha256="0" * 64)


def test_feature_and_target_separation_and_inference_validation() -> None:
    df = _make_synthetic_df(40)
    X, y = extract_features_and_target(df)
    assert tuple(X.columns) == MODEL_FEATURE_COLUMNS
    assert TARGET_COLUMN not in X.columns
    assert "source_row_id" not in X.columns
    assert "event_id" not in X.columns
    assert y.name == TARGET_COLUMN

    valid_record = {col: 1.0 for col in MODEL_FEATURE_COLUMNS}
    validated = validate_inference_features(valid_record)
    assert tuple(validated.columns) == MODEL_FEATURE_COLUMNS

    with pytest.raises(ValueError, match="Forbidden"):
        validate_inference_features({**valid_record, "Class": 0})
    with pytest.raises(ValueError, match="Forbidden"):
        validate_inference_features({**valid_record, "event_id": "abc"})
    with pytest.raises(ValueError, match="bool"):
        validate_inference_features({**valid_record, "Amount": True})
    with pytest.raises(ValueError, match="finite"):
        validate_inference_features({**valid_record, "V1": float("nan")})
    with pytest.raises(ValueError, match="non-negative"):
        validate_inference_features({**valid_record, "Time": -1.0})


def test_chronological_split_keeps_equal_time_groups_and_no_overlap() -> None:
    df = _make_synthetic_df(40)
    splits = split_chronological_70_15_15(df, dataset_sha256="a" * 64)

    assert splits.train_stats.max_time <= splits.validation_stats.min_time
    assert splits.validation_stats.max_time <= splits.test_stats.min_time
    # Equal Time groups must not be split across boundaries.
    assert splits.train["Time"].iloc[-1] != splits.validation["Time"].iloc[0]
    assert splits.validation["Time"].iloc[-1] != splits.test["Time"].iloc[0]

    assert splits.train_stats.fraud_count >= 1
    assert splits.validation_stats.fraud_count >= 1
    assert splits.test_stats.fraud_count >= 1
    assert (
        splits.train_stats.row_count
        + splits.validation_stats.row_count
        + splits.test_stats.row_count
        == len(df)
    )


def test_split_fails_when_any_split_lacks_fraud_class() -> None:
    df = _make_synthetic_df(40)
    df["Class"] = 0
    df.loc[0, "Class"] = 1  # fraud only in train
    with pytest.raises(ValueError, match="missing required class"):
        split_chronological_70_15_15(df, dataset_sha256="a" * 64)


def test_training_only_scaler_fit() -> None:
    df = _make_synthetic_df(40)
    splits = split_chronological_70_15_15(df, dataset_sha256="a" * 64)
    X_train, y_train = extract_features_and_target(splits.train)
    pipe = build_baseline_pipeline(max_iter=200)
    pipe.fit(X_train, y_train)

    scaler = pipe.named_steps["scaler"]
    expected_amount_mean = float(X_train["Amount"].mean())
    amount_idx = MODEL_FEATURE_COLUMNS.index("Amount")
    assert scaler.mean_[amount_idx] == pytest.approx(expected_amount_mean)


def test_metrics_and_validation_threshold_selection() -> None:
    y_true = np.array([0, 0, 1, 1], dtype=np.int64)
    probs = np.array([0.1, 0.4, 0.6, 0.9], dtype=np.float64)
    metrics = evaluate_predictions(y_true, probs, threshold=0.5)
    assert metrics["confusion_matrix"] == {"tn": 2, "fp": 0, "fn": 0, "tp": 2}
    assert metrics["precision"] == pytest.approx(1.0)
    assert metrics["recall"] == pytest.approx(1.0)
    assert metrics["f1"] == pytest.approx(1.0)
    assert metrics["false_positive_rate"] == pytest.approx(0.0)
    assert metrics["false_negative_rate"] == pytest.approx(0.0)
    assert metrics["predicted_fraud_count"] == 2

    sel = select_validation_threshold(y_true, probs)
    assert sel["objective"] == "max_f1_validation_only"
    assert 0.0 <= float(sel["selected_threshold"]) <= 1.0


def test_train_save_checksum_verify_reload_and_tamper_detection(tmp_path: Path) -> None:
    df = _make_synthetic_df(40)
    csv_path, sha = _write_synthetic_csv(tmp_path / "synth_train.csv", df)
    art_dir = tmp_path / "artifacts" / "m6"

    meta = train_and_evaluate(
        csv_path,
        expected_sha256=sha,
        artifacts_dir=art_dir,
        project_root=tmp_path,
        max_iter=500,
    )
    assert meta["reload_consistency_verified"] is True
    model_path = art_dir / "baseline_logreg.joblib"
    metadata_path = art_dir / "baseline_metadata.json"
    assert model_path.exists() and metadata_path.exists()

    reloaded = load_verified_artifact(model_path, metadata_path)
    sample = {col: float(df[col].iloc[0]) for col in MODEL_FEATURE_COLUMNS}
    pred = predict_single_record(reloaded, sample, threshold=0.5)
    assert 0.0 <= float(pred["model_score"]) <= 1.0
    assert pred["predicted_class"] in (0, 1)

    # Tamper with artifact bytes -> checksum verification must fail before joblib.load.
    model_path.write_bytes(model_path.read_bytes() + b"corrupt")
    with pytest.raises(ArtifactIntegrityError, match="checksum mismatch"):
        load_verified_artifact(model_path, metadata_path)


def test_persisted_reload_verified_metadata_and_training_only_scaler(tmp_path: Path) -> None:
    df = _make_synthetic_df(40)
    csv_path, sha = _write_synthetic_csv(tmp_path / "synth_meta.csv", df)
    art_dir = tmp_path / "artifacts" / "m6"
    meta = train_and_evaluate(
        csv_path,
        expected_sha256=sha,
        artifacts_dir=art_dir,
        project_root=tmp_path,
        max_iter=500,
    )
    persisted = json.loads((art_dir / "baseline_metadata.json").read_text(encoding="utf-8"))
    assert persisted["reload_consistency_verified"] is True
    assert persisted["artifact_sha256"] == meta["artifact_sha256"]

    # Verify training-only preprocessing via actual train_and_evaluate orchestration.
    splits = split_chronological_70_15_15(df, dataset_sha256=sha)
    reloaded = load_verified_artifact(art_dir / "baseline_logreg.joblib", art_dir / "baseline_metadata.json")
    scaler = reloaded.named_steps["scaler"]
    amount_idx = MODEL_FEATURE_COLUMNS.index("Amount")
    assert scaler.mean_[amount_idx] == pytest.approx(float(splits.train["Amount"].mean()))


@pytest.mark.parametrize("bad_thr", [True, False, float("nan"), float("inf"), -0.01, 1.01, "0.5"])
def test_invalid_inference_thresholds_rejected(bad_thr: object) -> None:
    df = _make_synthetic_df(40)
    X_train, y_train = extract_features_and_target(df)
    pipe = build_baseline_pipeline(max_iter=200)
    pipe.fit(X_train, y_train)
    sample = {col: 0.0 for col in MODEL_FEATURE_COLUMNS}
    with pytest.raises(ValueError):
        predict_single_record(pipe, sample, threshold=bad_thr)  # type: ignore[arg-type]


def test_non_converged_training_is_rejected_without_publishing(tmp_path: Path) -> None:
    df = _make_synthetic_df(40)
    csv_path, sha = _write_synthetic_csv(tmp_path / "synth_nonconv.csv", df)
    art_dir = tmp_path / "artifacts" / "m6"
    with pytest.raises(RuntimeError, match="did not converge"):
        train_and_evaluate(
            csv_path,
            expected_sha256=sha,
            artifacts_dir=art_dir,
            project_root=tmp_path,
            max_iter=1,
        )
    assert not (art_dir / "baseline_logreg.joblib").exists()


@pytest.mark.parametrize("fail_on_call", [1, 2, 3])
def test_artifact_output_path_protection_and_failed_bundle_cleanup(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fail_on_call: int,
) -> None:
    import os as _os

    from datastack.manifest import UnsafeOutputPathError
    from datastack.ml_baseline import (
        DEFAULT_CURVES_FILENAME,
        DEFAULT_METADATA_FILENAME,
        DEFAULT_MODEL_FILENAME,
        validate_artifacts_dir,
    )

    allowed = validate_artifacts_dir(tmp_path / "artifacts" / "m6", project_root=tmp_path)
    assert allowed.is_relative_to((tmp_path / "artifacts").resolve())

    for bad in (
        tmp_path / "artifacts",
        tmp_path / "artifacts" / ".." / "datastack",
        tmp_path / "data" / "raw",
        tmp_path / "other",
    ):
        with pytest.raises(UnsafeOutputPathError):
            validate_artifacts_dir(bad, project_root=tmp_path)

    # Failed staged publish on 1st, 2nd, or 3rd os.replace rolls back ALL three files and cleans temps.
    df = _make_synthetic_df(40)
    csv_path, sha = _write_synthetic_csv(tmp_path / "synth_failpub.csv", df)
    art_dir = tmp_path / "artifacts" / "m6"
    art_dir.mkdir(parents=True)
    sentinels = {
        DEFAULT_MODEL_FILENAME: b"previous-valid-model",
        DEFAULT_METADATA_FILENAME: b'{"previous": "metadata"}\n',
        DEFAULT_CURVES_FILENAME: b'{"previous": "curves"}\n',
    }
    for fname, content in sentinels.items():
        (art_dir / fname).write_bytes(content)

    real_replace = _os.replace
    calls = 0

    def _flaky_replace(src: object, dst: object) -> None:
        nonlocal calls
        calls += 1
        if calls == fail_on_call:
            raise OSError(f"Simulated replace fail #{fail_on_call}")
        real_replace(src, dst)

    monkeypatch.setattr(_os, "replace", _flaky_replace)
    with pytest.raises(OSError, match=f"Simulated replace fail #{fail_on_call}"):
        train_and_evaluate(csv_path, expected_sha256=sha, artifacts_dir=art_dir, project_root=tmp_path)

    for fname, content in sentinels.items():
        assert (art_dir / fname).read_bytes() == content
    assert list((tmp_path / "artifacts").glob(".m6_stage_*")) == []
    assert list((tmp_path / "artifacts").glob(".m6_backup_*")) == []


def test_train_and_evaluate_always_enforces_artifacts_validation(tmp_path: Path) -> None:
    from datastack.manifest import UnsafeOutputPathError

    df = _make_synthetic_df(40)
    csv_path, sha = _write_synthetic_csv(tmp_path / "synth_outside.csv", df)
    # project_root omitted -> validated against DEFAULT_PROJECT_ROOT/artifacts -> rejected.
    with pytest.raises(UnsafeOutputPathError):
        train_and_evaluate(csv_path, expected_sha256=sha, artifacts_dir=tmp_path / "outside")


def test_redirected_artifacts_root_and_reparse_point_rejected(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import os as _os
    import stat as _stat
    from types import SimpleNamespace

    from datastack.manifest import UnsafeOutputPathError
    from datastack.ml_baseline import validate_artifacts_dir

    # Deterministic reparse-point/junction simulation (Windows NTFS junction guard).
    proj = tmp_path / "proj"
    raw_artifacts = proj / "artifacts"
    raw_artifacts.mkdir(parents=True)
    reparse_flag = getattr(_stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    real_lstat = _os.lstat

    def _fake_lstat(path: object) -> object:
        if Path(str(path)) == raw_artifacts:
            return SimpleNamespace(st_mode=_stat.S_IFDIR, st_file_attributes=reparse_flag)
        return real_lstat(path)

    monkeypatch.setattr(_stat, "FILE_ATTRIBUTE_REPARSE_POINT", reparse_flag, raising=False)
    monkeypatch.setattr(_os, "lstat", _fake_lstat)
    with pytest.raises(UnsafeOutputPathError, match="symlink or reparse point"):
        validate_artifacts_dir(raw_artifacts / "m6", project_root=proj)


def test_symlinked_artifacts_root_rejected(tmp_path: Path) -> None:
    from datastack.manifest import UnsafeOutputPathError
    from datastack.ml_baseline import validate_artifacts_dir

    proj = tmp_path / "proj_sym"
    proj.mkdir()
    outside = tmp_path / "outside_dir"
    outside.mkdir()
    link_path = proj / "artifacts"
    try:
        link_path.symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("Directory symlinks unavailable")

    with pytest.raises(UnsafeOutputPathError, match="symlink or reparse point"):
        validate_artifacts_dir(link_path / "m6", project_root=proj)


def test_equal_time_group_crossing_boundary_stays_intact() -> None:
    df = _make_synthetic_df(40)
    # Force an identical Time group spanning rows 26..30 across raw 70% index (28).
    df.loc[26:30, "Time"] = 100.0
    df.loc[31:35, "Time"] = 200.0
    df.loc[36:, "Time"] = 300.0
    df["Class"] = 0
    df.loc[[1, 32, 37], "Class"] = 1
    splits = split_chronological_70_15_15(df, dataset_sha256="a" * 64)
    assert splits.train["Time"].iloc[-1] == 100.0
    assert splits.validation["Time"].iloc[0] == 200.0


def test_exact_validation_threshold_selection() -> None:
    y_val = np.array([0, 0, 1, 1], dtype=np.int64)
    probs = np.array([0.1, 0.4, 0.6, 0.9], dtype=np.float64)
    sel = select_validation_threshold(y_val, probs)
    # Highest F1 (1.0) achieved at threshold 0.6 (TP=2, FP=0, FN=0).
    assert sel["selected_threshold"] == pytest.approx(0.6)
    assert sel["validation_metrics_selected"]["f1"] == pytest.approx(1.0)
