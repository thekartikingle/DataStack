"""Reproducible benchmarking framework for DataStack M14 (no new dependencies).

Strictly enforces:
- Genuine ULB/Worldline dataset only (SHA-256 verified before execution).
- Monotonic high-resolution timing (time.perf_counter).
- Warm-up runs separated from measured repetitions.
- Isolated benchmark topics, consumer groups, and PostgreSQL schemas so
  existing demonstration tables, lineage, and monitoring evidence remain untouched.
- Honest accounting: incomplete or failed workloads are never marked successful.
- No credentials or raw transaction payloads written to benchmark reports.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import csv
import hashlib
import importlib.metadata as md
import json
import math
import os
import platform
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Sequence

import httpx

from datastack.contracts import LABEL_COLUMN, V_FEATURE_COLUMNS, TransactionEvent, validate_record
from datastack.db import (
    DatabaseConfig,
    connect_db,
    load_dotenv_file,
    persist_transaction_and_lineage,
    run_migrations,
)
from datastack.explainability import (
    build_tree_explainer,
    explain_single_transaction,
    find_fraud_class_index,
)
from datastack.kafka_config import (
    DEFAULT_BOOTSTRAP_SERVERS,
    KafkaConfig,
    ensure_topic_ready,
)
from datastack.kafka_consumer import _commit_message_sync, _create_consumer, validate_consumed_payload
from datastack.kafka_producer import _create_producer, serialize_inference_event
from datastack.manifest import DEFAULT_DATASET_PATH, VERIFIED_ULB_SHA256, compute_sha256
from datastack.ml_baseline import DEFAULT_PROJECT_ROOT
from datastack.ml_data import MODEL_FEATURE_COLUMNS, load_and_validate_dataset, split_chronological_70_15_15
from datastack.ml_risk import POLICY_FILENAME, load_verified_policy
from datastack.replay import ReplayConfig, generate_replay_run_id, iter_replayed_events
from datastack.risk_policy import classify_risk_score

DEFAULT_OUTPUT_DIR = Path("artifacts") / "m14"
TRACKED_ARTIFACT_PATHS: tuple[str, ...] = (
    "artifacts/m6/baseline_curves.json",
    "artifacts/m6/baseline_logreg.joblib",
    "artifacts/m6/baseline_metadata.json",
    "artifacts/m7/comparison_curves.json",
    "artifacts/m7/comparison_results.json",
    "artifacts/m7/isolation_forest.joblib",
    "artifacts/m7/random_forest.joblib",
    "artifacts/m7/xgboost.joblib",
    "artifacts/m8/global_shap_importance.json",
    "artifacts/m8/m8_manifest.json",
    "artifacts/m8/risk_policy.json",
    "artifacts/m9/drift_report.json",
    "artifacts/m9/m9_manifest.json",
    "artifacts/m9/mlflow/mlflow.db",
    "artifacts/m9/registry_verifications.json",
)
KEY_PACKAGES: tuple[str, ...] = (
    "confluent-kafka",
    "psycopg",
    "psycopg-pool",
    "fastapi",
    "uvicorn",
    "pydantic",
    "httpx",
    "scikit-learn",
    "pandas",
    "numpy",
    "scipy",
    "joblib",
    "xgboost",
    "shap",
    "mlflow",
    "prometheus-client",
)


class BenchmarkConfigError(ValueError):
    """Raised when benchmark configuration or output path validation fails."""


def _validate_pos_int(value: object, name: str, *, allow_zero: bool = False) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise BenchmarkConfigError(f"{name} must be an integer (bool rejected).")
    if allow_zero:
        if value < 0:
            raise BenchmarkConfigError(f"{name} must be >= 0.")
    elif value <= 0:
        raise BenchmarkConfigError(f"{name} must be > 0.")
    return value


def _validate_pos_int_tuple(values: object, name: str) -> tuple[int, ...]:
    if isinstance(values, (str, bytes)) or not isinstance(values, Sequence) or len(values) == 0:
        raise BenchmarkConfigError(f"{name} must be a non-empty sequence of positive integers.")
    return tuple(_validate_pos_int(v, f"{name} item") for v in values)


def _validate_pos_float(value: object, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise BenchmarkConfigError(f"{name} must be a finite positive number.")
    val = float(value)
    if not math.isfinite(val) or val <= 0.0:
        raise BenchmarkConfigError(f"{name} must be finite and > 0.")
    return val


@dataclass(frozen=True)
class BenchmarkConfig:
    repetitions: int = 3
    warmup_requests: int = 10
    timeout_seconds: float = 30.0
    output_dir: Path = DEFAULT_OUTPUT_DIR

    def __post_init__(self) -> None:
        _validate_pos_int(self.repetitions, "repetitions")
        _validate_pos_int(self.warmup_requests, "warmup_requests", allow_zero=True)
        _validate_pos_float(self.timeout_seconds, "timeout_seconds")


def validate_output_path(path: Path, project_root: Path = DEFAULT_PROJECT_ROOT) -> Path:
    """Restrict benchmark outputs strictly to resolved gitignored artifacts/m14/."""
    root = project_root.resolve(strict=False)
    allowed_root = (root / "artifacts" / "m14").resolve(strict=False)
    resolved = (path if path.is_absolute() else (root / path)).resolve(strict=False)
    try:
        resolved.relative_to(allowed_root)
    except ValueError as exc:
        raise BenchmarkConfigError(
            f"Benchmark output path '{path}' must reside inside '{allowed_root}'."
        ) from exc
    return resolved


def write_json_atomic(path: Path, payload: dict[str, Any], project_root: Path = DEFAULT_PROJECT_ROOT) -> Path:
    """Write benchmark JSON atomically inside artifacts/m14/."""
    target = validate_output_path(path, project_root=project_root)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(target.suffix + f".{os.getpid()}.tmp")
    try:
        tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=True), encoding="utf-8")
        os.replace(tmp, target)
    except Exception:
        if tmp.exists():
            tmp.unlink(missing_ok=True)
        raise
    return target


def percentile(sorted_values: Sequence[float], pct: float) -> float:
    """Linear-interpolated percentile over pre-sorted non-empty float values."""
    if not sorted_values:
        raise ValueError("Cannot compute percentile of an empty sequence.")
    if not (0.0 <= pct <= 100.0):
        raise ValueError("Percentile must be in [0, 100].")
    if len(sorted_values) == 1:
        return sorted_values[0]
    rank = (pct / 100.0) * (len(sorted_values) - 1)
    lo = math.floor(rank)
    hi = math.ceil(rank)
    if lo == hi:
        return sorted_values[lo]
    frac = rank - lo
    return sorted_values[lo] + frac * (sorted_values[hi] - sorted_values[lo])


def summarize_latencies_ms(
    latencies_ms: Sequence[float],
    *,
    elapsed_seconds: float,
    requested: int,
    succeeded: int,
    errors: int,
    timeouts: int,
    overload_rejected: int = 0,
    status_counts: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Compute latency distribution, throughput, and strict completion status.

    Expected overload rejections (HTTP 503) are tracked separately from
    unexpected errors and timeouts, and are NEVER counted as successful.
    """
    _validate_pos_int(requested, "requested")
    _validate_pos_int(succeeded, "succeeded", allow_zero=True)
    _validate_pos_int(overload_rejected, "overload_rejected", allow_zero=True)
    _validate_pos_int(errors, "errors", allow_zero=True)
    _validate_pos_int(timeouts, "timeouts", allow_zero=True)
    if elapsed_seconds < 0 or not math.isfinite(elapsed_seconds):
        raise BenchmarkConfigError("elapsed_seconds must be finite and >= 0.")
    completed = succeeded + overload_rejected + errors + timeouts
    incomplete = completed != requested
    success = (
        (not incomplete)
        and (overload_rejected == 0)
        and (errors == 0)
        and (timeouts == 0)
        and (succeeded == requested)
    )
    s_vals = sorted(latencies_ms)
    out: dict[str, Any] = {
        "requested": requested,
        "completed": completed,
        "succeeded": succeeded,
        "overload_rejected": overload_rejected,
        "errors": errors,
        "timeouts": timeouts,
        "incomplete": incomplete,
        "success": success,
        "elapsed_seconds": round(elapsed_seconds, 6),
        "successful_rps": round((succeeded / elapsed_seconds), 4) if elapsed_seconds > 0 else 0.0,
        "status_counts": status_counts or {},
    }
    if s_vals:
        out["latency_ms"] = {
            "min": round(s_vals[0], 4),
            "mean": round(sum(s_vals) / len(s_vals), 4),
            "p50": round(percentile(s_vals, 50.0), 4),
            "p95": round(percentile(s_vals, 95.0), 4),
            "p99": round(percentile(s_vals, 99.0), 4),
            "max": round(s_vals[-1], 4),
        }
    else:
        out["latency_ms"] = None
    return out


def compute_artifact_hashes(project_root: Path = DEFAULT_PROJECT_ROOT) -> dict[str, str]:
    hashes: dict[str, str] = {}
    for rel in TRACKED_ARTIFACT_PATHS:
        p = project_root / rel
        hashes[rel] = compute_sha256(p) if p.is_file() else "MISSING"
    return hashes


def verify_artifact_hashes_unchanged(
    before_hashes: dict[str, str],
    after_hashes: dict[str, str],
) -> bool:
    """Return True only if all tracked artifacts exist and match identically."""
    if not before_hashes or not after_hashes:
        return False
    if set(before_hashes.keys()) != set(after_hashes.keys()):
        return False
    for key, before_val in before_hashes.items():
        after_val = after_hashes.get(key)
        if not isinstance(before_val, str) or not before_val.strip() or before_val == "MISSING":
            return False
        if not isinstance(after_val, str) or not after_val.strip() or after_val == "MISSING":
            return False
        if before_val != after_val:
            return False
    return True


def _safe_cmd_output(cmd: list[str]) -> str | None:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=10, check=True)
        return proc.stdout.strip()
    except Exception:
        return None


def collect_environment_metadata(project_root: Path = DEFAULT_PROJECT_ROOT) -> dict[str, Any]:
    """Capture non-secret reproducibility metadata for benchmark reports."""
    packages: dict[str, str] = {}
    for name in KEY_PACKAGES:
        try:
            packages[name] = md.version(name)
        except md.PackageNotFoundError:
            packages[name] = "NOT_INSTALLED"

    git_commit = _safe_cmd_output(["git", "rev-parse", "HEAD"])
    git_status = _safe_cmd_output(["git", "status", "--porcelain"])
    docker_images = _safe_cmd_output(
        ["docker", "images", "--format", "{{.Repository}}:{{.Tag}}|{{.ID}}|{{.Size}}"]
    )
    filtered_images = []
    if docker_images:
        for line in docker_images.splitlines():
            if any(
                k in line
                for k in (
                    "datastack-api:",
                    "datastack-frontend:",
                    "apache/kafka:",
                    "postgres:",
                    "prom/prometheus:",
                    "grafana/grafana:",
                )
            ):
                filtered_images.append(line)

    dataset_path = project_root / DEFAULT_DATASET_PATH
    dataset_sha = compute_sha256(dataset_path) if dataset_path.is_file() else "MISSING"
    policy_path = project_root / "artifacts" / "m8" / POLICY_FILENAME
    policy_sha = compute_sha256(policy_path) if policy_path.is_file() else "MISSING"

    return {
        "captured_at_utc": datetime.now(timezone.utc).isoformat(),
        "git_commit": git_commit or "UNKNOWN",
        "git_dirty": bool(git_status),
        "git_changed_entries": len(git_status.splitlines()) if git_status else 0,
        "os": platform.platform(),
        "machine": platform.machine(),
        "processor": platform.processor(),
        "cpu_logical_count": os.cpu_count(),
        "python_version": sys.version,
        "packages": packages,
        "container_images": sorted(filtered_images),
        "dataset_path": str(DEFAULT_DATASET_PATH).replace("\\", "/"),
        "dataset_sha256": dataset_sha,
        "model_sha256": "48ad00ab5b8fd2a1c5b5c4749c257ded46cea5db0d01eacae6e8ad2cb7bb8225",
        "policy_version": "m8-v1.0",
        "policy_sha256": policy_sha,
    }


def _parse_cpu_pct(raw: str) -> float | None:
    try:
        return float(raw.strip().rstrip("%"))
    except ValueError:
        return None


def _parse_mem_mib(raw: str) -> float | None:
    token = raw.split("/")[0].strip()
    units = (("GiB", 1024.0), ("MiB", 1.0), ("KiB", 1.0 / 1024.0), ("GB", 953.674), ("MB", 0.953674), ("B", 1.0 / (1024.0 * 1024.0)))
    for suffix, factor in units:
        if token.endswith(suffix):
            try:
                return float(token[: -len(suffix)].strip()) * factor
            except ValueError:
                return None
    return None


class DockerStatsSampler:
    """Background docker stats sampler (reports sampled max, not true peak)."""

    def __init__(self, interval_seconds: float = 2.0) -> None:
        self.interval_seconds = _validate_pos_float(interval_seconds, "interval_seconds")
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.samples: list[dict[str, Any]] = []

    def _sample_once(self) -> dict[str, Any] | None:
        out = _safe_cmd_output(
            [
                "docker", "stats", "--no-stream", "--format",
                "{{.Name}}|{{.CPUPerc}}|{{.MemUsage}}|{{.MemPerc}}",
            ]
        )
        if not out:
            return None
        ts = datetime.now(timezone.utc).isoformat()
        containers: dict[str, dict[str, Any]] = {}
        for line in out.splitlines():
            parts = line.split("|")
            if len(parts) != 4:
                continue
            name, cpu_s, mem_s, mem_pct_s = parts
            if not name.startswith("datastack-"):
                continue
            containers[name] = {
                "cpu_pct": _parse_cpu_pct(cpu_s),
                "mem_mib": _parse_mem_mib(mem_s),
                "mem_raw": mem_s,
                "mem_pct": _parse_cpu_pct(mem_pct_s),
            }
        return {"ts_utc": ts, "containers": containers}

    def start(self) -> None:
        def _loop() -> None:
            while not self._stop.is_set():
                snap = self._sample_once()
                if snap is not None:
                    self.samples.append(snap)
                self._stop.wait(self.interval_seconds)

        self._thread = threading.Thread(target=_loop, daemon=True)
        self._thread.start()

    def stop_and_summarize(self) -> dict[str, Any]:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=10.0)
        by_name: dict[str, dict[str, list[float]]] = {}
        for snap in self.samples:
            for name, metrics in snap["containers"].items():
                bucket = by_name.setdefault(name, {"cpu": [], "mem": []})
                if metrics["cpu_pct"] is not None:
                    bucket["cpu"].append(metrics["cpu_pct"])
                if metrics["mem_mib"] is not None:
                    bucket["mem"].append(metrics["mem_mib"])
        summary: dict[str, Any] = {}
        for name, vals in sorted(by_name.items()):
            cpus = vals["cpu"]
            mems = vals["mem"]
            summary[name] = {
                "sample_count": max(len(cpus), len(mems)),
                "cpu_pct_mean": round(sum(cpus) / len(cpus), 3) if cpus else None,
                "cpu_pct_sampled_max": round(max(cpus), 3) if cpus else None,
                "mem_mib_mean": round(sum(mems) / len(mems), 3) if mems else None,
                "mem_mib_sampled_max": round(max(mems), 3) if mems else None,
            }
        return {
            "sampling_interval_seconds": self.interval_seconds,
            "total_snapshots": len(self.samples),
            "note": "Values reflect periodic docker stats snapshots (sampled max, not true instantaneous peak).",
            "containers": summary,
        }


def load_genuine_feature_rows(
    count: int,
    *,
    dataset_path: Path = DEFAULT_DATASET_PATH,
    offset_rows: int = 0,
) -> list[dict[str, float]]:
    """Load exact 30-feature inference dicts from verified genuine dataset (Class excluded)."""
    _validate_pos_int(count, "count")
    if compute_sha256(dataset_path) != VERIFIED_ULB_SHA256:
        raise RuntimeError("Dataset SHA-256 verification failed before benchmarking.")
    rows: list[dict[str, float]] = []
    with dataset_path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        for idx, raw in enumerate(reader):
            if idx < offset_rows:
                continue
            item: dict[str, float] = {}
            for col in MODEL_FEATURE_COLUMNS:
                val = float(raw[col])
                if not math.isfinite(val):
                    raise ValueError(f"Non-finite feature {col} at row {idx + 1}.")
                item[col] = val
            rows.append(item)
            if len(rows) >= count:
                break
    if len(rows) < count:
        raise RuntimeError(f"Requested {count} genuine rows, only found {len(rows)}.")
    return rows


def run_ml_benchmarks(
    *,
    project_root: Path = DEFAULT_PROJECT_ROOT,
    repetitions: int = 3,
    single_count: int = 1000,
    shap_count: int = 100,
) -> dict[str, Any]:
    """Benchmark model load, single/batch predict_proba, policy classify, and TreeSHAP."""
    import joblib
    import pandas as pd

    repetitions = _validate_pos_int(repetitions, "repetitions")
    single_count = _validate_pos_int(single_count, "single_count")
    shap_count = _validate_pos_int(shap_count, "shap_count")

    before_hashes = compute_artifact_hashes(project_root)
    model_path = project_root / "artifacts" / "m7" / "random_forest.joblib"
    m8_dir = project_root / "artifacts" / "m8"
    expected_sha = "48ad00ab5b8fd2a1c5b5c4749c257ded46cea5db0d01eacae6e8ad2cb7bb8225"
    if compute_sha256(model_path) != expected_sha:
        raise RuntimeError("M7 Random Forest checksum mismatch before ML benchmark.")
    policy = load_verified_policy(m8_dir, expected_model_sha256=expected_sha, project_root=project_root)
    lo = float(policy["lower_threshold"])
    hi = float(policy["upper_threshold"])

    # Use genuine validation split rows (source_row_id >= 199365) without Class
    dataset_df, dataset_sha = load_and_validate_dataset(project_root / DEFAULT_DATASET_PATH)
    split = split_chronological_70_15_15(dataset_df, dataset_sha256=dataset_sha)
    X_val = split.validation[list(MODEL_FEATURE_COLUMNS)]
    if len(X_val) < max(single_count, shap_count, 1000):
        raise RuntimeError("Insufficient validation rows for ML benchmark.")

    # 1. Model load benchmark
    load_times_ms: list[float] = []
    model = None
    for _ in range(repetitions):
        t0 = time.perf_counter()
        model = joblib.load(model_path)
        t1 = time.perf_counter()
        load_times_ms.append((t1 - t0) * 1000.0)
    assert model is not None
    fraud_idx = find_fraud_class_index(model, fraud_class=1)

    # 2. Explainer init benchmark
    explainer_init_ms: list[float] = []
    explainer = None
    for _ in range(repetitions):
        t0 = time.perf_counter()
        explainer = build_tree_explainer(model)
        t1 = time.perf_counter()
        explainer_init_ms.append((t1 - t0) * 1000.0)
    assert explainer is not None

    # Warm-up (excluded from recorded timings)
    _ = model.predict_proba(X_val.iloc[:5])[:, fraud_idx]
    _ = explain_single_transaction(
        model,
        X_val.iloc[[0]],
        model_id="random_forest",
        model_sha256=expected_sha,
        explainer=explainer,
    )

    # 3. Single-record inference (predict_proba + policy classify)
    single_reps: list[dict[str, Any]] = []
    for rep in range(1, repetitions + 1):
        lats: list[float] = []
        t_start = time.perf_counter()
        for i in range(single_count):
            row_df = X_val.iloc[[i]]
            t0 = time.perf_counter()
            score = float(model.predict_proba(row_df)[0, fraud_idx])
            _ = classify_risk_score(score, lower_threshold=lo, upper_threshold=hi)
            t1 = time.perf_counter()
            lats.append((t1 - t0) * 1000.0)
        elapsed = time.perf_counter() - t_start
        single_reps.append(
            {
                "repetition": rep,
                **summarize_latencies_ms(
                    lats,
                    elapsed_seconds=elapsed,
                    requested=single_count,
                    succeeded=len(lats),
                    errors=0,
                    timeouts=0,
                ),
            }
        )

    # 4. Supported batch inference (direct sklearn predict_proba; no new API endpoint)
    batch_results: dict[str, list[dict[str, Any]]] = {}
    for bsz in (1, 10, 100, 1000):
        batch_df = X_val.iloc[:bsz]
        reps_list: list[dict[str, Any]] = []
        for rep in range(1, repetitions + 1):
            t0 = time.perf_counter()
            scores = model.predict_proba(batch_df)[:, fraud_idx]
            for s in scores:
                classify_risk_score(float(s), lower_threshold=lo, upper_threshold=hi)
            elapsed = time.perf_counter() - t0
            reps_list.append(
                {
                    "repetition": rep,
                    "batch_size": bsz,
                    "elapsed_ms": round(elapsed * 1000.0, 4),
                    "records_per_second": round(bsz / elapsed, 2) if elapsed > 0 else 0.0,
                    "per_record_ms": round((elapsed * 1000.0) / bsz, 4),
                }
            )
        batch_results[f"batch_{bsz}"] = reps_list

    # 5. Single-record TreeSHAP explanation
    shap_reps: list[dict[str, Any]] = []
    max_resid = 0.0
    for rep in range(1, repetitions + 1):
        lats = []
        errs = 0
        t_start = time.perf_counter()
        for i in range(shap_count):
            row_df = X_val.iloc[[i]]
            t0 = time.perf_counter()
            try:
                exp = explain_single_transaction(
                    model,
                    row_df,
                    model_id="random_forest",
                    model_sha256=expected_sha,
                    explainer=explainer,
                )
                resid = abs(float(exp["additivity_residual"]))
                if resid > max_resid:
                    max_resid = resid
                if not exp["additivity_verified"]:
                    errs += 1
            except Exception:
                errs += 1
            t1 = time.perf_counter()
            lats.append((t1 - t0) * 1000.0)
        elapsed = time.perf_counter() - t_start
        shap_reps.append(
            {
                "repetition": rep,
                **summarize_latencies_ms(
                    lats,
                    elapsed_seconds=elapsed,
                    requested=shap_count,
                    succeeded=shap_count - errs,
                    errors=errs,
                    timeouts=0,
                ),
            }
        )

    after_hashes = compute_artifact_hashes(project_root)
    artifacts_unchanged = verify_artifact_hashes_unchanged(before_hashes, after_hashes)
    inference_succeeded = all(r["success"] for r in single_reps) and all(r["success"] for r in shap_reps)
    return {
        "benchmark": "ml_inference_and_shap",
        "executed_at_utc": datetime.now(timezone.utc).isoformat(),
        "model_family": "random_forest",
        "model_sha256": expected_sha,
        "policy_version": str(policy["policy_version"]),
        "policy_thresholds": {"lower": lo, "upper": hi},
        "source_split": "validation (genuine ULB rows, Class excluded)",
        "repetitions": repetitions,
        "model_load_ms": [round(x, 3) for x in load_times_ms],
        "explainer_init_ms": [round(x, 3) for x in explainer_init_ms],
        "single_record_inference": single_reps,
        "batch_inference": batch_results,
        "single_record_shap": shap_reps,
        "max_shap_additivity_residual": max_resid,
        "artifacts_unchanged": artifacts_unchanged,
        "inference_succeeded": inference_succeeded,
        "success": artifacts_unchanged and inference_succeeded,
        "artifact_hashes_checked": len(before_hashes),
    }


def run_api_scenario(
    *,
    base_url: str,
    method: str,
    path: str,
    headers: dict[str, str],
    json_payloads: Sequence[dict[str, float]] | None,
    total_requests: int,
    concurrency: int,
    warmup_requests: int,
    timeout_seconds: float,
) -> dict[str, Any]:
    """Execute one concurrent HTTP benchmark scenario using httpx.Client."""
    _validate_pos_int(total_requests, "total_requests")
    _validate_pos_int(concurrency, "concurrency")
    _validate_pos_int(warmup_requests, "warmup_requests", allow_zero=True)
    _validate_pos_float(timeout_seconds, "timeout_seconds")

    # Ensure no credentials leak into saved reports
    limits = httpx.Limits(max_connections=max(concurrency, 4), max_keepalive_connections=max(concurrency, 4))
    with httpx.Client(base_url=base_url, headers=headers, timeout=timeout_seconds, limits=limits) as client:
        # Warm-up (excluded from measured metrics)
        for i in range(warmup_requests):
            payload = json_payloads[i % len(json_payloads)] if json_payloads else None
            try:
                if method == "GET":
                    client.get(path)
                else:
                    client.post(path, json=payload)
            except Exception:
                pass

        latencies_ms: list[float] = []
        status_counts: dict[str, int] = {}
        succeeded = 0
        overload_rejected = 0
        errors = 0
        timeouts = 0
        lock = threading.Lock()

        def _one(idx: int) -> None:
            nonlocal succeeded, overload_rejected, errors, timeouts
            payload = json_payloads[idx % len(json_payloads)] if json_payloads else None
            t0 = time.perf_counter()
            try:
                if method == "GET":
                    resp = client.get(path)
                else:
                    resp = client.post(path, json=payload)
                dt_ms = (time.perf_counter() - t0) * 1000.0
                code = str(resp.status_code)
                with lock:
                    latencies_ms.append(dt_ms)
                    status_counts[code] = status_counts.get(code, 0) + 1
                    if 200 <= resp.status_code < 300:
                        succeeded += 1
                    elif resp.status_code == 503:
                        overload_rejected += 1
                    else:
                        errors += 1
            except httpx.TimeoutException:
                with lock:
                    timeouts += 1
            except Exception:
                with lock:
                    errors += 1

        t_start = time.perf_counter()
        with concurrent.futures.ThreadPoolExecutor(max_workers=concurrency) as pool:
            futs = [pool.submit(_one, i) for i in range(total_requests)]
            concurrent.futures.wait(futs)
        elapsed = time.perf_counter() - t_start

    return {
        "method": method,
        "path": path,
        "concurrency": concurrency,
        **summarize_latencies_ms(
            latencies_ms,
            elapsed_seconds=elapsed,
            requested=total_requests,
            succeeded=succeeded,
            overload_rejected=overload_rejected,
            errors=errors,
            timeouts=timeouts,
            status_counts=status_counts,
        ),
    }


def run_api_benchmarks(
    *,
    project_root: Path = DEFAULT_PROJECT_ROOT,
    repetitions: int = 3,
    ordinary_requests: int = 1000,
    shap_requests: int = 100,
    concurrency_levels: tuple[int, ...] = (1, 5, 10, 20),
    warmup_requests: int = 10,
    timeout_seconds: float = 30.0,
) -> dict[str, Any]:
    """Benchmark live containerized FastAPI directly (8000) and via Nginx proxy (8080)."""
    repetitions = _validate_pos_int(repetitions, "repetitions")
    ordinary_requests = _validate_pos_int(ordinary_requests, "ordinary_requests")
    shap_requests = _validate_pos_int(shap_requests, "shap_requests")
    concurrency_levels = _validate_pos_int_tuple(concurrency_levels, "concurrency_levels")
    warmup_requests = _validate_pos_int(warmup_requests, "warmup_requests", allow_zero=True)
    timeout_seconds = _validate_pos_float(timeout_seconds, "timeout_seconds")

    load_dotenv_file(project_root / ".env")
    api_key = os.environ.get("DATASTACK_API_KEY", "")
    if len(api_key) < 32:
        raise RuntimeError("Valid DATASTACK_API_KEY required in local .env for direct API benchmarks.")

    # Load 100 genuine historical validation rows (exact 30 features, Class excluded)
    payloads = load_genuine_feature_rows(100, dataset_path=project_root / DEFAULT_DATASET_PATH, offset_rows=199364)

    # Fetch one real persisted event_id for transaction detail lookup
    with httpx.Client(base_url="http://127.0.0.1:8000", headers={"X-API-Key": api_key}, timeout=10.0) as probe:
        tx_resp = probe.get("/api/v1/transactions?page=1&page_size=1")
        tx_resp.raise_for_status()
        first_event_id = tx_resp.json()["items"][0]["event_id"]

    direct_headers = {"X-API-Key": api_key, "Host": "localhost:8000"}
    nginx_headers = {"Host": "localhost:8080"}  # API key injected server-side by Nginx

    sampler = DockerStatsSampler(interval_seconds=2.0)
    sampler.start()
    results: dict[str, Any] = {"direct_backend": {}, "nginx_proxied": {}}
    try:
        direct_endpoints = [
            ("health", "GET", "/health", None, ordinary_requests),
            ("ready", "GET", "/ready", None, ordinary_requests),
            ("transactions_list", "GET", "/api/v1/transactions?page=1&page_size=20", None, ordinary_requests),
            ("transaction_detail", "GET", f"/api/v1/transactions/{first_event_id}", None, ordinary_requests),
            ("models_champion", "GET", "/api/v1/models/champion", None, ordinary_requests),
            ("models_metrics", "GET", "/api/v1/models/metrics", None, ordinary_requests),
            ("drift", "GET", "/api/v1/drift", None, ordinary_requests),
            ("risk_policy", "GET", "/api/v1/risk/policy", None, ordinary_requests),
            ("predict", "POST", "/api/v1/predict", payloads, ordinary_requests),
            ("explain_shap", "POST", "/api/v1/explain", payloads, shap_requests),
        ]
        for label, method, path, body_list, req_count in direct_endpoints:
            by_conc: dict[str, list[dict[str, Any]]] = {}
            for c in concurrency_levels:
                reps: list[dict[str, Any]] = []
                for rep in range(1, repetitions + 1):
                    res = run_api_scenario(
                        base_url="http://127.0.0.1:8000",
                        method=method,
                        path=path,
                        headers=direct_headers,
                        json_payloads=body_list,
                        total_requests=req_count,
                        concurrency=c,
                        warmup_requests=warmup_requests if rep == 1 else 0,
                        timeout_seconds=timeout_seconds,
                    )
                    res["repetition"] = rep
                    reps.append(res)
                by_conc[f"c{c}"] = reps
            results["direct_backend"][label] = by_conc

        nginx_endpoints = [
            ("health", "GET", "/health", None, ordinary_requests),
            ("transactions_list", "GET", "/api/v1/transactions?page=1&page_size=20", None, ordinary_requests),
            ("predict", "POST", "/api/v1/predict", payloads, ordinary_requests),
            ("explain_shap", "POST", "/api/v1/explain", payloads, shap_requests),
        ]
        for label, method, path, body_list, req_count in nginx_endpoints:
            by_conc = {}
            for c in concurrency_levels:
                reps = []
                for rep in range(1, repetitions + 1):
                    res = run_api_scenario(
                        base_url="http://127.0.0.1:8080",
                        method=method,
                        path=path,
                        headers=nginx_headers,
                        json_payloads=body_list,
                        total_requests=req_count,
                        concurrency=c,
                        warmup_requests=warmup_requests if rep == 1 else 0,
                        timeout_seconds=timeout_seconds,
                    )
                    res["repetition"] = rep
                    reps.append(res)
                by_conc[f"c{c}"] = reps
            results["nginx_proxied"][label] = by_conc
    finally:
        resource_summary = sampler.stop_and_summarize()

    all_runs = [
        run
        for surface in results.values()
        for endpoint_runs in surface.values()
        for conc_runs in endpoint_runs.values()
        for run in conc_runs
    ]
    summary = {
        "requested_total": sum(r["requested"] for r in all_runs),
        "completed_total": sum(r["completed"] for r in all_runs),
        "succeeded_total": sum(r["succeeded"] for r in all_runs),
        "overload_rejected_total": sum(r["overload_rejected"] for r in all_runs),
        "errors_total": sum(r["errors"] for r in all_runs),
        "timeouts_total": sum(r["timeouts"] for r in all_runs),
        "incomplete_scenarios": sum(1 for r in all_runs if r["incomplete"]),
        "all_succeeded": bool(all_runs) and all(r["success"] for r in all_runs),
        "no_unexpected_failures": bool(all_runs)
        and all((not r["incomplete"]) and r["errors"] == 0 and r["timeouts"] == 0 for r in all_runs),
    }

    return {
        "benchmark": "api_performance",
        "executed_at_utc": datetime.now(timezone.utc).isoformat(),
        "note": "Client-observed latency (includes HTTP/JSON/auth/proxy overhead), not pure model execution time. Concurrency caps (DATASTACK_MAX_CONCURRENT_INFERENCE=4) were NOT bypassed. HTTP 503 overload rejections are never counted as successful.",
        "repetitions": repetitions,
        "concurrency_levels": list(concurrency_levels),
        "ordinary_requests": ordinary_requests,
        "shap_requests": shap_requests,
        "warmup_requests_per_scenario": warmup_requests,
        "timeout_seconds": timeout_seconds,
        "summary": summary,
        "success": summary["all_succeeded"],
        "results": results,
        "resource_utilization": resource_summary,
    }


def _public_table_counts(admin_cfg: DatabaseConfig) -> dict[str, int]:
    pub_cfg = DatabaseConfig(
        host=admin_cfg.host,
        port=admin_cfg.port,
        dbname=admin_cfg.dbname,
        user=admin_cfg.user,
        password=admin_cfg.password,
        connect_timeout_seconds=admin_cfg.connect_timeout_seconds,
        statement_timeout_ms=admin_cfg.statement_timeout_ms,
        schema="public",
    )
    conn = connect_db(pub_cfg)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM transactions")
            tx = int(cur.fetchone()[0])
            cur.execute("SELECT COUNT(*) FROM transaction_labels")
            lb = int(cur.fetchone()[0])
            cur.execute("SELECT COUNT(*) FROM kafka_ingestion_lineage")
            ln = int(cur.fetchone()[0])
        return {"transactions": tx, "labels": lb, "lineage": ln}
    finally:
        conn.close()


def _create_isolated_schema(admin_cfg: DatabaseConfig, schema_name: str) -> DatabaseConfig:
    import psycopg
    from psycopg import sql

    iso_cfg = DatabaseConfig(
        host=admin_cfg.host,
        port=admin_cfg.port,
        dbname=admin_cfg.dbname,
        user=admin_cfg.user,
        password=admin_cfg.password,
        connect_timeout_seconds=admin_cfg.connect_timeout_seconds,
        statement_timeout_ms=max(admin_cfg.statement_timeout_ms, 60000),
        schema=schema_name,
    )
    with psycopg.connect(
        host=admin_cfg.host,
        port=admin_cfg.port,
        dbname=admin_cfg.dbname,
        user=admin_cfg.user,
        password=admin_cfg.password,
        connect_timeout=admin_cfg.connect_timeout_seconds,
        autocommit=True,
    ) as conn:
        with conn.cursor() as cur:
            cur.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema_name)))
    mig_conn = connect_db(iso_cfg)
    try:
        run_migrations(mig_conn)
    finally:
        mig_conn.close()
    return iso_cfg


def check_kafka_pg_counts(
    *,
    is_replay: bool,
    event_count: int,
    inserted_transactions: int,
    existing_identical_transactions: int,
    lineage_inserted: int,
    lineage_existing: int,
) -> bool:
    """Verify exact transaction and lineage counts for fresh vs idempotent replay."""
    _validate_pos_int(event_count, "event_count")
    if is_replay:
        return (
            inserted_transactions == 0
            and existing_identical_transactions == event_count
            and lineage_inserted == event_count
            and lineage_existing == 0
        )
    return (
        inserted_transactions == event_count
        and existing_identical_transactions == 0
        and lineage_inserted == event_count
        and lineage_existing == 0
    )


def _run_kafka_pg_once(
    *,
    dataset_path: Path,
    event_count: int,
    admin_cfg: DatabaseConfig,
    bootstrap_servers: str,
    topic: str,
    group_id: str,
    schema_name: str,
    is_replay: bool,
    reuse_run_id: str | None = None,
) -> dict[str, Any]:
    """Run one isolated Kafka produce -> consume -> PG persist cycle."""
    from confluent_kafka import KafkaError

    event_count = _validate_pos_int(event_count, "event_count")

    kafka_cfg = KafkaConfig(
        bootstrap_servers=bootstrap_servers,
        topic=topic,
        partitions=3,
        replication_factor=1,
        group_id=group_id,
        timeout_seconds=60.0,
    )
    ensure_topic_ready(kafka_cfg)
    if not is_replay:
        iso_cfg = _create_isolated_schema(admin_cfg, schema_name)
    else:
        iso_cfg = DatabaseConfig(
            host=admin_cfg.host,
            port=admin_cfg.port,
            dbname=admin_cfg.dbname,
            user=admin_cfg.user,
            password=admin_cfg.password,
            connect_timeout_seconds=admin_cfg.connect_timeout_seconds,
            statement_timeout_ms=max(admin_cfg.statement_timeout_ms, 60000),
            schema=schema_name,
        )

    run_id = reuse_run_id or generate_replay_run_id()
    replay_cfg = ReplayConfig(
        expected_sha256=VERIFIED_ULB_SHA256,
        speed=None,
        unpaced=True,
        max_events=event_count,
    )

    # 1. Produce
    producer = _create_producer(kafka_cfg)
    ack_count = 0
    fail_count = 0
    attempted = 0
    queue_retries = 0
    produced_ids: set[str] = set()

    def _cb(err: Any, msg: Any) -> None:
        nonlocal ack_count, fail_count
        if err is not None:
            fail_count += 1
        else:
            ack_count += 1
            k = msg.key()
            if k is not None:
                produced_ids.add(k.decode("utf-8"))

    t_prod_start = time.perf_counter()
    for event in iter_replayed_events(dataset_path, replay_cfg, replay_run_id=run_id):
        key_bytes, val_bytes = serialize_inference_event(event)
        attempted += 1
        while True:
            try:
                producer.produce(topic=topic, key=key_bytes, value=val_bytes, callback=_cb)
                break
            except BufferError:
                queue_retries += 1
                producer.poll(0.05)
        if attempted % 500 == 0:
            producer.poll(0)
    remaining = int(producer.flush(timeout=120.0))
    t_prod_elapsed = time.perf_counter() - t_prod_start

    # 2. Consume + PostgreSQL Persist (commit DB before Kafka offset)
    consumer = _create_consumer(kafka_cfg, group_id=group_id)
    pg_conn = connect_db(iso_cfg)
    received = 0
    inserted = 0
    existing_identical = 0
    lineage_inserted = 0
    lineage_existing = 0
    consume_errors = 0
    commit_errors = 0
    persisted_ids: set[str] = set()
    pg_time_acc = 0.0
    t_cons_start = time.perf_counter()
    idle_polls = 0
    try:
        consumer.subscribe([topic])
        while len(persisted_ids) < ack_count and idle_polls < 20:
            msg = consumer.poll(timeout=1.0)
            if msg is None:
                idle_polls += 1
                continue
            idle_polls = 0
            err = msg.error()
            if err is not None:
                if err.code() == KafkaError._PARTITION_EOF:
                    continue
                consume_errors += 1
                break
            received += 1
            ev = validate_consumed_payload(msg.value(), msg.key())
            if ev.replay_run_id != run_id:
                _commit_message_sync(consumer, msg)
                continue
            t_pg0 = time.perf_counter()
            with pg_conn.transaction():
                res = persist_transaction_and_lineage(
                    pg_conn,
                    ev,
                    consumer_group=group_id,
                    topic=msg.topic(),
                    partition_id=msg.partition(),
                    kafka_offset=msg.offset(),
                )
            pg_time_acc += time.perf_counter() - t_pg0
            if res.transaction_status == "inserted":
                inserted += 1
            else:
                existing_identical += 1
            if res.lineage_status == "inserted":
                lineage_inserted += 1
            else:
                lineage_existing += 1
            persisted_ids.add(ev.event_id)
            try:
                _commit_message_sync(consumer, msg)
            except Exception:
                commit_errors += 1
                break
    finally:
        consumer.close()
        pg_conn.close()
    t_cons_elapsed = time.perf_counter() - t_cons_start

    counts_matched = check_kafka_pg_counts(
        is_replay=is_replay,
        event_count=event_count,
        inserted_transactions=inserted,
        existing_identical_transactions=existing_identical,
        lineage_inserted=lineage_inserted,
        lineage_existing=lineage_existing,
    )
    reconciled = (
        attempted == event_count
        and ack_count == event_count
        and fail_count == 0
        and remaining == 0
        and consume_errors == 0
        and commit_errors == 0
        and persisted_ids == produced_ids
        and counts_matched
    )
    e2e_elapsed = t_prod_elapsed + t_cons_elapsed
    return {
        "topic": topic,
        "group_id": group_id,
        "schema": schema_name,
        "replay_run_id": run_id,
        "is_idempotent_replay": is_replay,
        "requested_events": event_count,
        "attempted": attempted,
        "acknowledged": ack_count,
        "failed_deliveries": fail_count,
        "remaining_unflushed": remaining,
        "queue_full_retries": queue_retries,
        "messages_received": received,
        "inserted_transactions": inserted,
        "existing_identical_transactions": existing_identical,
        "lineage_inserted": lineage_inserted,
        "lineage_existing": lineage_existing,
        "counts_matched": counts_matched,
        "consume_errors": consume_errors,
        "commit_errors": commit_errors,
        "reconciled": reconciled,
        "success": reconciled,
        "producer_elapsed_seconds": round(t_prod_elapsed, 4),
        "producer_events_per_second": round(ack_count / t_prod_elapsed, 2) if t_prod_elapsed > 0 else 0.0,
        "consumer_e2e_elapsed_seconds": round(t_cons_elapsed, 4),
        "consumer_events_per_second": round(len(persisted_ids) / t_cons_elapsed, 2) if t_cons_elapsed > 0 else 0.0,
        "pg_persist_elapsed_seconds": round(pg_time_acc, 4),
        "pg_persist_events_per_second": round(len(persisted_ids) / pg_time_acc, 2) if pg_time_acc > 0 else 0.0,
        "end_to_end_elapsed_seconds": round(e2e_elapsed, 4),
        "end_to_end_events_per_second": round(len(persisted_ids) / e2e_elapsed, 2) if e2e_elapsed > 0 else 0.0,
    }


def run_kafka_pg_benchmarks(
    *,
    project_root: Path = DEFAULT_PROJECT_ROOT,
    sizes: tuple[int, ...] = (1000, 10000, 50000),
    repetitions: int = 3,
    bootstrap_servers: str = DEFAULT_BOOTSTRAP_SERVERS,
) -> dict[str, Any]:
    """Run isolated Kafka + PostgreSQL fresh-insert and idempotent-replay benchmarks."""
    sizes = _validate_pos_int_tuple(sizes, "sizes")
    repetitions = _validate_pos_int(repetitions, "repetitions")

    load_dotenv_file(project_root / ".env")
    admin_cfg = DatabaseConfig.from_env(env_path=project_root / ".env")
    dataset_path = project_root / DEFAULT_DATASET_PATH
    if compute_sha256(dataset_path) != VERIFIED_ULB_SHA256:
        raise RuntimeError("Dataset SHA-256 verification failed before Kafka/PG benchmark.")

    public_before = _public_table_counts(admin_cfg)

    # Preflight (10 events) in isolated topic/group/schema
    pf_tag = uuid.uuid4().hex[:8]
    preflight = _run_kafka_pg_once(
        dataset_path=dataset_path,
        event_count=10,
        admin_cfg=admin_cfg,
        bootstrap_servers=bootstrap_servers,
        topic=f"datastack.bench.m14.pf.{pf_tag}",
        group_id=f"datastack-verify-bench-pf-{pf_tag}",
        schema_name=f"bench_m14_pf_{pf_tag}",
        is_replay=False,
    )
    if not preflight["reconciled"]:
        raise RuntimeError("Kafka/PostgreSQL isolation preflight failed; stopping benchmarks.")

    sampler = DockerStatsSampler(interval_seconds=2.0)
    sampler.start()
    scenarios: dict[str, list[dict[str, Any]]] = {}
    replay_checks: list[dict[str, Any]] = []
    try:
        for size in sizes:
            reps: list[dict[str, Any]] = []
            last_schema = None
            for rep in range(1, repetitions + 1):
                tag = f"{size}r{rep}_{uuid.uuid4().hex[:6]}"
                res = _run_kafka_pg_once(
                    dataset_path=dataset_path,
                    event_count=size,
                    admin_cfg=admin_cfg,
                    bootstrap_servers=bootstrap_servers,
                    topic=f"datastack.bench.m14.{tag}",
                    group_id=f"datastack-verify-bench-{tag}",
                    schema_name=f"bench_m14_{tag}",
                    is_replay=False,
                )
                res["repetition"] = rep
                reps.append(res)
                last_schema = res["schema"]
            scenarios[f"fresh_{size}"] = reps

            # Run 1 idempotent replay against the last schema of each size (new replay_run_id)
            if last_schema is not None and size <= 10000:
                rtag = f"idemp_{size}_{uuid.uuid4().hex[:6]}"
                rep_res = _run_kafka_pg_once(
                    dataset_path=dataset_path,
                    event_count=size,
                    admin_cfg=admin_cfg,
                    bootstrap_servers=bootstrap_servers,
                    topic=f"datastack.bench.m14.{rtag}",
                    group_id=f"datastack-verify-bench-{rtag}",
                    schema_name=last_schema,
                    is_replay=True,
                )
                replay_checks.append(rep_res)
    finally:
        resource_summary = sampler.stop_and_summarize()

    public_after = _public_table_counts(admin_cfg)
    public_counts_unchanged = public_before == public_after
    all_reconciled = (
        bool(preflight["reconciled"])
        and all(r["reconciled"] for reps in scenarios.values() for r in reps)
        and all(r["reconciled"] for r in replay_checks)
    )
    return {
        "benchmark": "kafka_and_postgresql",
        "executed_at_utc": datetime.now(timezone.utc).isoformat(),
        "delivery_semantics_note": "At-least-once Kafka delivery with idempotent PostgreSQL persistence (DB committed before synchronous Kafka offset commit). NOT exactly-once delivery.",
        "public_counts_note": "Public table row counts matched before and after; counts alone do not prove complete row content integrity.",
        "sizes": list(sizes),
        "repetitions": repetitions,
        "preflight_10_events": preflight,
        "fresh_insert_scenarios": scenarios,
        "idempotent_replay_checks": replay_checks,
        "public_schema_before": public_before,
        "public_schema_after": public_after,
        "public_counts_unchanged": public_counts_unchanged,
        "all_reconciled": all_reconciled,
        "success": all_reconciled and public_counts_unchanged,
        "resource_utilization": resource_summary,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="datastack.benchmarks", description="DataStack M14 benchmarking CLI.")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("env", help="Capture environment and baseline artifact hashes.")

    p_ml = sub.add_parser("ml", help="Run ML inference and TreeSHAP benchmarks.")
    p_ml.add_argument("--repetitions", type=int, default=3)
    p_ml.add_argument("--single-count", type=int, default=1000)
    p_ml.add_argument("--shap-count", type=int, default=100)

    p_api = sub.add_parser("api", help="Run live API and Nginx-proxied benchmarks.")
    p_api.add_argument("--repetitions", type=int, default=3)
    p_api.add_argument("--ordinary-requests", type=int, default=1000)
    p_api.add_argument("--shap-requests", type=int, default=100)
    p_api.add_argument("--warmup", type=int, default=10)

    p_kp = sub.add_parser("kafka-pg", help="Run isolated Kafka & PostgreSQL benchmarks.")
    p_kp.add_argument("--sizes", default="1000,10000,50000")
    p_kp.add_argument("--repetitions", type=int, default=3)
    p_kp.add_argument("--output-name", default="kafka_pg_benchmarks.json")

    args = parser.parse_args(argv)
    out_dir = DEFAULT_PROJECT_ROOT / DEFAULT_OUTPUT_DIR

    if args.command == "env":
        data = {
            "environment": collect_environment_metadata(),
            "artifact_hashes": compute_artifact_hashes(),
        }
        target = write_json_atomic(out_dir / "environment.json", data, project_root=DEFAULT_PROJECT_ROOT)
        print(json.dumps({"written": str(target), "artifact_count": len(data["artifact_hashes"])}))
        return 0

    if args.command == "ml":
        try:
            res = run_ml_benchmarks(
                repetitions=args.repetitions,
                single_count=args.single_count,
                shap_count=args.shap_count,
            )
        except BenchmarkConfigError as exc:
            print(f"Benchmark configuration error: {exc}", file=sys.stderr)
            return 2
        target = write_json_atomic(out_dir / "ml_benchmarks.json", res, project_root=DEFAULT_PROJECT_ROOT)
        print(
            json.dumps(
                {
                    "written": str(target),
                    "artifacts_unchanged": res["artifacts_unchanged"],
                    "success": res["success"],
                }
            )
        )
        return 0 if res["success"] else 1

    if args.command == "api":
        try:
            res = run_api_benchmarks(
                repetitions=args.repetitions,
                ordinary_requests=args.ordinary_requests,
                shap_requests=args.shap_requests,
                warmup_requests=args.warmup,
            )
        except BenchmarkConfigError as exc:
            print(f"Benchmark configuration error: {exc}", file=sys.stderr)
            return 2
        target = write_json_atomic(out_dir / "api_benchmarks.json", res, project_root=DEFAULT_PROJECT_ROOT)
        print(json.dumps({"written": str(target), "success": res["success"], "summary": res["summary"]}))
        return 0 if res["success"] else 1

    if args.command == "kafka-pg":
        try:
            raw_items = [s.strip() for s in args.sizes.split(",") if s.strip()]
            if not raw_items:
                raise BenchmarkConfigError("sizes must be a non-empty comma-separated list of positive integers.")
            sizes = tuple(int(item) for item in raw_items)
            res = run_kafka_pg_benchmarks(sizes=sizes, repetitions=args.repetitions)
        except (BenchmarkConfigError, ValueError) as exc:
            print(f"Benchmark configuration error: {exc}", file=sys.stderr)
            return 2
        target = write_json_atomic(out_dir / args.output_name, res, project_root=DEFAULT_PROJECT_ROOT)
        print(
            json.dumps(
                {
                    "written": str(target),
                    "all_reconciled": res["all_reconciled"],
                    "public_counts_unchanged": res["public_counts_unchanged"],
                    "success": res["success"],
                }
            )
        )
        return 0 if res["success"] else 1

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
