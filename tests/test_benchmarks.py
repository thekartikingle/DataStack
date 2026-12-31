"""Focused unit tests for M14 benchmarking framework (isolated synthetic checks only)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from datastack.benchmarks import (
    BenchmarkConfig,
    BenchmarkConfigError,
    check_kafka_pg_counts,
    main as benchmarks_main,
    percentile,
    run_api_benchmarks,
    run_kafka_pg_benchmarks,
    run_ml_benchmarks,
    summarize_latencies_ms,
    validate_output_path,
    verify_artifact_hashes_unchanged,
    write_json_atomic,
)


def test_benchmark_config_validation():
    cfg = BenchmarkConfig(repetitions=3, warmup_requests=10, timeout_seconds=15.0)
    assert cfg.repetitions == 3

    with pytest.raises(BenchmarkConfigError):
        BenchmarkConfig(repetitions=0)
    with pytest.raises(BenchmarkConfigError):
        BenchmarkConfig(repetitions=True)  # type: ignore[arg-type]
    with pytest.raises(BenchmarkConfigError):
        BenchmarkConfig(warmup_requests=-1)
    with pytest.raises(BenchmarkConfigError):
        BenchmarkConfig(timeout_seconds=0.0)
    with pytest.raises(BenchmarkConfigError):
        BenchmarkConfig(timeout_seconds=float("nan"))
    with pytest.raises(BenchmarkConfigError):
        BenchmarkConfig(timeout_seconds=float("inf"))


def test_percentile_and_summary_reconciliation():
    vals = [1.0, 2.0, 3.0, 4.0, 5.0]
    assert percentile(vals, 0.0) == 1.0
    assert percentile(vals, 50.0) == 3.0
    assert percentile(vals, 100.0) == 5.0
    assert pytest.approx(percentile(vals, 95.0), rel=1e-6) == 4.8

    with pytest.raises(ValueError):
        percentile([], 50.0)

    # Complete clean run
    ok = summarize_latencies_ms(
        [10.0, 20.0, 30.0, 40.0],
        elapsed_seconds=2.0,
        requested=4,
        succeeded=4,
        errors=0,
        timeouts=0,
        status_counts={"200": 4},
    )
    assert ok["success"] is True
    assert ok["incomplete"] is False
    assert ok["completed"] == 4
    assert ok["successful_rps"] == 2.0
    assert ok["latency_ms"]["p50"] == 25.0

    # Incomplete workload MUST NOT be reported as successful
    inc = summarize_latencies_ms(
        [10.0, 20.0],
        elapsed_seconds=1.0,
        requested=4,
        succeeded=2,
        errors=0,
        timeouts=0,
    )
    assert inc["incomplete"] is True
    assert inc["success"] is False

    # Errors / timeouts MUST NOT be reported as successful
    err = summarize_latencies_ms(
        [10.0, 20.0],
        elapsed_seconds=1.0,
        requested=4,
        succeeded=2,
        errors=1,
        timeouts=1,
    )
    assert err["incomplete"] is False
    assert err["success"] is False


def test_benchmark_output_path_restriction(tmp_path: Path):
    target = validate_output_path(Path("artifacts/m14/test_report.json"), project_root=tmp_path)
    assert target.name == "test_report.json"

    with pytest.raises(BenchmarkConfigError):
        validate_output_path(Path("outputs/leak.json"), project_root=tmp_path)
    with pytest.raises(BenchmarkConfigError):
        validate_output_path(Path("artifacts/m14/../../outside.json"), project_root=tmp_path)

    written = write_json_atomic(Path("artifacts/m14/sub/ok.json"), {"k": 1}, project_root=tmp_path)
    assert json.loads(written.read_text(encoding="utf-8")) == {"k": 1}


def test_overload_503_never_counts_as_success():
    res = summarize_latencies_ms(
        [10.0, 12.0, 14.0, 16.0],
        elapsed_seconds=1.0,
        requested=4,
        succeeded=2,
        overload_rejected=2,
        errors=0,
        timeouts=0,
        status_counts={"200": 2, "503": 2},
    )
    assert res["completed"] == 4
    assert res["succeeded"] == 2
    assert res["overload_rejected"] == 2
    assert res["errors"] == 0
    assert res["incomplete"] is False
    assert res["success"] is False

    # Overshoot (completed > requested) must also be flagged incomplete / unsuccessful
    over = summarize_latencies_ms(
        [10.0, 12.0],
        elapsed_seconds=1.0,
        requested=1,
        succeeded=2,
        errors=0,
        timeouts=0,
    )
    assert over["incomplete"] is True
    assert over["success"] is False


def test_missing_or_mismatched_artifacts_fail_verification():
    assert verify_artifact_hashes_unchanged({"a": "abc123"}, {"a": "abc123"}) is True
    assert verify_artifact_hashes_unchanged({"a": "MISSING"}, {"a": "MISSING"}) is False
    assert verify_artifact_hashes_unchanged({"a": ""}, {"a": ""}) is False
    assert verify_artifact_hashes_unchanged({}, {}) is False
    assert verify_artifact_hashes_unchanged({"a": "abc123"}, {"a": "def456"}) is False
    assert verify_artifact_hashes_unchanged({"a": "abc123"}, {"a": "MISSING"}) is False
    assert verify_artifact_hashes_unchanged({"a": "abc123"}, {"b": "abc123"}) is False


def test_kafka_pg_count_expectations():
    # Fresh insert must insert all events with zero pre-existing transactions
    assert (
        check_kafka_pg_counts(
            is_replay=False,
            event_count=100,
            inserted_transactions=100,
            existing_identical_transactions=0,
            lineage_inserted=100,
            lineage_existing=0,
        )
        is True
    )
    assert (
        check_kafka_pg_counts(
            is_replay=False,
            event_count=100,
            inserted_transactions=99,
            existing_identical_transactions=1,
            lineage_inserted=100,
            lineage_existing=0,
        )
        is False
    )
    # Idempotent replay (new replay_run_id) must insert 0 canonical tx and all existing identical + new lineage
    assert (
        check_kafka_pg_counts(
            is_replay=True,
            event_count=100,
            inserted_transactions=0,
            existing_identical_transactions=100,
            lineage_inserted=100,
            lineage_existing=0,
        )
        is True
    )
    assert (
        check_kafka_pg_counts(
            is_replay=True,
            event_count=100,
            inserted_transactions=1,
            existing_identical_transactions=99,
            lineage_inserted=100,
            lineage_existing=0,
        )
        is False
    )
    assert (
        check_kafka_pg_counts(
            is_replay=True,
            event_count=100,
            inserted_transactions=0,
            existing_identical_transactions=100,
            lineage_inserted=99,
            lineage_existing=1,
        )
        is False
    )


def test_runner_input_validation_before_execution():
    with pytest.raises(BenchmarkConfigError):
        run_ml_benchmarks(repetitions=0)
    with pytest.raises(BenchmarkConfigError):
        run_ml_benchmarks(single_count=False)  # type: ignore[arg-type]
    with pytest.raises(BenchmarkConfigError):
        run_ml_benchmarks(shap_count=-5)

    with pytest.raises(BenchmarkConfigError):
        run_api_benchmarks(repetitions=0)
    with pytest.raises(BenchmarkConfigError):
        run_api_benchmarks(ordinary_requests=0)
    with pytest.raises(BenchmarkConfigError):
        run_api_benchmarks(shap_requests=True)  # type: ignore[arg-type]
    with pytest.raises(BenchmarkConfigError):
        run_api_benchmarks(concurrency_levels=())
    with pytest.raises(BenchmarkConfigError):
        run_api_benchmarks(concurrency_levels=(1, 0))
    with pytest.raises(BenchmarkConfigError):
        run_api_benchmarks(warmup_requests=-1)
    with pytest.raises(BenchmarkConfigError):
        run_api_benchmarks(timeout_seconds=float("inf"))

    with pytest.raises(BenchmarkConfigError):
        run_kafka_pg_benchmarks(sizes=())
    with pytest.raises(BenchmarkConfigError):
        run_kafka_pg_benchmarks(sizes=(100, -1))
    with pytest.raises(BenchmarkConfigError):
        run_kafka_pg_benchmarks(sizes=(True,))  # type: ignore[arg-type]
    with pytest.raises(BenchmarkConfigError):
        run_kafka_pg_benchmarks(repetitions=0)


def test_cli_exit_codes_reflect_reconciliation_and_validation(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    import datastack.benchmarks as mod

    monkeypatch.setattr(mod, "DEFAULT_PROJECT_ROOT", tmp_path)

    # Invalid CLI --sizes exits 2 without calling runner
    assert benchmarks_main(["kafka-pg", "--sizes", "abc"]) == 2
    assert benchmarks_main(["kafka-pg", "--sizes", " , "]) == 2
    assert benchmarks_main(["kafka-pg", "--sizes", "0,10"]) == 2

    # ML CLI fails when inference fails even if artifacts_unchanged is True
    monkeypatch.setattr(
        mod,
        "run_ml_benchmarks",
        lambda **_: {"artifacts_unchanged": True, "inference_succeeded": False, "success": False},
    )
    assert benchmarks_main(["ml"]) == 1

    # Kafka/PG CLI fails when reconciliation fails even if public counts match
    monkeypatch.setattr(
        mod,
        "run_kafka_pg_benchmarks",
        lambda **_: {"all_reconciled": False, "public_counts_unchanged": True, "success": False},
    )
    assert benchmarks_main(["kafka-pg", "--sizes", "10"]) == 1

    # API CLI fails when HTTP 503 overload rejections occurred
    monkeypatch.setattr(
        mod,
        "run_api_benchmarks",
        lambda **_: {
            "success": False,
            "summary": {"overload_rejected_total": 10, "errors_total": 0, "timeouts_total": 0},
        },
    )
    assert benchmarks_main(["api"]) == 1

    # Clean ML run exits 0
    monkeypatch.setattr(
        mod,
        "run_ml_benchmarks",
        lambda **_: {"artifacts_unchanged": True, "inference_succeeded": True, "success": True},
    )
    assert benchmarks_main(["ml"]) == 0
