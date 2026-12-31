"""Centralized Prometheus metrics and bounded CLI metric snapshots (Milestone 12)."""

from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram, generate_latest

from datastack.ml_baseline import DEFAULT_PROJECT_ROOT

DEFAULT_CLI_METRICS_DIR = Path("artifacts/m12/cli_metrics")
_HTTP_DURATION_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0)
_INFERENCE_DURATION_BUCKETS = (0.002, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5)
_DB_DURATION_BUCKETS = (0.001, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 5.0)


class DataStackMetrics:
    """Isolated-registry-safe Prometheus metrics suite for DataStack M12."""

    def __init__(self, registry: CollectorRegistry | None = None) -> None:
        self.registry = registry if registry is not None else CollectorRegistry()

        # --- FastAPI HTTP & Inference Metrics ---
        self.http_requests_total = Counter(
            "datastack_http_requests_total",
            "Total HTTP requests handled by DataStack API.",
            labelnames=("method", "route", "status_code"),
            registry=self.registry,
        )
        self.http_request_duration_seconds = Histogram(
            "datastack_http_request_duration_seconds",
            "HTTP request latency in seconds by normalized route template.",
            labelnames=("method", "route"),
            buckets=_HTTP_DURATION_BUCKETS,
            registry=self.registry,
        )
        self.http_error_responses_total = Counter(
            "datastack_http_error_responses_total",
            "Total HTTP 4xx and 5xx error responses.",
            labelnames=("method", "route", "status_code"),
            registry=self.registry,
        )
        self.http_active_requests = Gauge(
            "datastack_http_active_requests",
            "Number of currently in-flight HTTP requests.",
            registry=self.registry,
        )
        self.prediction_duration_seconds = Histogram(
            "datastack_inference_prediction_duration_seconds",
            "Synchronous model prediction latency in seconds.",
            buckets=_INFERENCE_DURATION_BUCKETS,
            registry=self.registry,
        )
        self.explanation_duration_seconds = Histogram(
            "datastack_inference_explanation_duration_seconds",
            "TreeSHAP explanation latency in seconds.",
            buckets=_INFERENCE_DURATION_BUCKETS,
            registry=self.registry,
        )
        self.inference_failures_total = Counter(
            "datastack_inference_failures_total",
            "Total prediction and explanation failures by operation and error type.",
            labelnames=("operation", "error_type"),
            registry=self.registry,
        )

        # --- PostgreSQL Metrics (Live + Exporter) ---
        self.pg_connectivity_up = Gauge(
            "datastack_postgres_connectivity_up",
            "PostgreSQL connectivity status (1 = reachable, 0 = unreachable).",
            registry=self.registry,
        )
        self.pg_operation_duration_seconds = Histogram(
            "datastack_postgres_operation_duration_seconds",
            "PostgreSQL query or persistence operation duration in seconds.",
            labelnames=("operation",),
            buckets=_DB_DURATION_BUCKETS,
            registry=self.registry,
        )
        self.pg_pool_connections = Gauge(
            "datastack_postgres_pool_connections",
            "PostgreSQL connection pool statistics where supported.",
            labelnames=("stat",),
            registry=self.registry,
        )

        # --- Kafka Live Broker & Lag Metrics (Exporter) ---
        self.kafka_broker_up = Gauge(
            "datastack_kafka_broker_up",
            "Kafka broker connectivity status (1 = reachable, 0 = unreachable).",
            registry=self.registry,
        )
        self.kafka_consumer_lag = Gauge(
            "datastack_kafka_consumer_lag",
            "Actual Kafka consumer lag (high_watermark - committed_offset) per topic/partition/group.",
            labelnames=("topic", "partition", "consumer_group"),
            registry=self.registry,
        )
        self.kafka_lag_status = Gauge(
            "datastack_kafka_lag_probe_status",
            "Kafka lag probe status (1 = valid observation, 0 = missing group/offset or probe error).",
            labelnames=("topic", "consumer_group", "status"),
            registry=self.registry,
        )

        # --- Bounded CLI Execution Snapshot Gauges (Exporter) ---
        self.kafka_producer_events = Gauge(
            "datastack_kafka_producer_last_run_events",
            "Events from the latest bounded Kafka producer run.",
            labelnames=("outcome",),
            registry=self.registry,
        )
        self.kafka_consumer_events = Gauge(
            "datastack_kafka_consumer_last_run_events",
            "Events from the latest bounded Kafka verification consumer run.",
            labelnames=("outcome",),
            registry=self.registry,
        )
        self.pg_persistence_events = Gauge(
            "datastack_postgres_persistence_last_run_events",
            "Records from the latest bounded PostgreSQL persistence run.",
            labelnames=("outcome",),
            registry=self.registry,
        )
        self.reliability_audit_records = Gauge(
            "datastack_reliability_audit_last_run_records",
            "Records from the latest streaming data quality audit run.",
            labelnames=("outcome",),
            registry=self.registry,
        )
        self.reliability_replay_events = Gauge(
            "datastack_reliability_replay_last_run_events",
            "Events from the latest bounded historical replay run.",
            labelnames=("outcome",),
            registry=self.registry,
        )
        self.reconciliation_failures = Gauge(
            "datastack_reconciliation_last_run_failures",
            "Latest observed reconciliation failure indicators (1 = failed, 0 = reconciled).",
            labelnames=("pipeline",),
            registry=self.registry,
        )
        self.pg_canonical_counts = Gauge(
            "datastack_postgres_canonical_table_rows",
            "Actual row counts in PostgreSQL canonical tables.",
            labelnames=("table",),
            registry=self.registry,
        )

    def render_prometheus_text(self) -> bytes:
        return generate_latest(self.registry)


_DEFAULT_METRICS: DataStackMetrics | None = None


def get_default_metrics() -> DataStackMetrics:
    global _DEFAULT_METRICS
    if _DEFAULT_METRICS is None:
        _DEFAULT_METRICS = DataStackMetrics()
    return _DEFAULT_METRICS


def write_cli_metric_snapshot(
    component: str,
    payload: dict[str, Any],
    *,
    project_root: Path | None = None,
) -> Path | None:
    """Atomically write a bounded CLI execution metric snapshot for exporter scraping."""
    if not re_safe_name(component):
        raise ValueError(f"Invalid component name for CLI metric snapshot: {component!r}")
    root = (project_root if project_root is not None else DEFAULT_PROJECT_ROOT).resolve(strict=False)
    target_dir = root / DEFAULT_CLI_METRICS_DIR
    try:
        target_dir.mkdir(parents=True, exist_ok=True)
        target_path = target_dir / f"{component}.json"
        record = {
            "component": component,
            "recorded_at_utc": datetime.now(timezone.utc).isoformat(),
            **payload,
        }
        tmp_fd, tmp_name = tempfile.mkstemp(prefix=f".{component}.", suffix=".tmp", dir=str(target_dir))
        try:
            with os.fdopen(tmp_fd, "w", encoding="utf-8", newline="\n") as handle:
                json.dump(record, handle, indent=2, ensure_ascii=True)
                handle.write("\n")
            os.replace(tmp_name, target_path)
        except Exception:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
            raise
        return target_path
    except OSError:
        return None


def read_cli_metric_snapshots(*, project_root: Path | None = None) -> dict[str, dict[str, Any]]:
    """Read all bounded CLI metric snapshots from disk."""
    root = (project_root if project_root is not None else DEFAULT_PROJECT_ROOT).resolve(strict=False)
    target_dir = root / DEFAULT_CLI_METRICS_DIR
    out: dict[str, dict[str, Any]] = {}
    if not target_dir.is_dir():
        return out
    for item in sorted(target_dir.glob("*.json")):
        try:
            data = json.loads(item.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                out[item.stem] = data
        except (OSError, json.JSONDecodeError):
            continue
    return out


def re_safe_name(value: str) -> bool:
    return bool(value) and all(ch.isalnum() or ch in ("_", "-") for ch in value)
