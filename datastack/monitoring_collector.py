"""Live Kafka lag, PostgreSQL health, and CLI snapshot collector/exporter (Milestone 12)."""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from dataclasses import asdict, dataclass
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, Sequence

from prometheus_client import CONTENT_TYPE_LATEST

from datastack.db import DatabaseConfig, connect_db, sanitize_db_error
from datastack.kafka_config import DEFAULT_BOOTSTRAP_SERVERS, DEFAULT_TOPIC, KafkaConfig
from datastack.kafka_persistence import DEFAULT_PERSIST_GROUP_ID
from datastack.logging_utils import get_structured_logger, log_operational_event
from datastack.manifest import _safe_write_stream
from datastack.metrics import DataStackMetrics, read_cli_metric_snapshots
from datastack.ml_baseline import DEFAULT_PROJECT_ROOT

DEFAULT_EXPORTER_HOST = "127.0.0.1"
DEFAULT_EXPORTER_PORT = 9101
_LOGGER = get_structured_logger("datastack.monitoring")


@dataclass(frozen=True)
class PartitionLagObservation:
    topic: str
    partition: int
    consumer_group: str
    committed_offset: int | None
    high_watermark: int | None
    lag: int | None
    status: str  # "ok" | "no_committed_offset" | "error"


@dataclass(frozen=True)
class KafkaLagProbeResult:
    broker_up: bool
    topic: str
    consumer_group: str
    status: str  # "ok" | "unavailable_offsets" | "broker_unreachable" | "error"
    partitions: tuple[PartitionLagObservation, ...]
    error: str | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "broker_up": self.broker_up,
            "topic": self.topic,
            "consumer_group": self.consumer_group,
            "status": self.status,
            "partitions": [asdict(p) for p in self.partitions],
            "error": self.error,
        }


def probe_kafka_consumer_lag(
    kafka_config: KafkaConfig,
    *,
    consumer_group: str = DEFAULT_PERSIST_GROUP_ID,
    admin_client: Any = None,
    offset_consumer: Any = None,
) -> KafkaLagProbeResult:
    """Measure actual Kafka consumer lag from committed offsets and partition end offsets."""
    from confluent_kafka import Consumer, TopicPartition
    from confluent_kafka.admin import AdminClient

    admin = admin_client or AdminClient(kafka_config.admin_config())
    consumer = offset_consumer or Consumer(
        {
            "bootstrap.servers": kafka_config.bootstrap_servers,
            "group.id": consumer_group,
            "enable.auto.commit": False,
            "broker.address.family": "v4",
        }
    )
    own_consumer = offset_consumer is None
    try:
        md = admin.list_topics(topic=kafka_config.topic, timeout=kafka_config.timeout_seconds)
        topic_md = md.topics.get(kafka_config.topic)
        if topic_md is None or topic_md.error is not None:
            err_msg = str(topic_md.error) if topic_md is not None else f"Topic '{kafka_config.topic}' not found."
            return KafkaLagProbeResult(
                broker_up=True,
                topic=kafka_config.topic,
                consumer_group=consumer_group,
                status="unavailable_offsets",
                partitions=(),
                error=err_msg,
            )

        part_ids = sorted(topic_md.partitions.keys())
        tps = [TopicPartition(kafka_config.topic, pid) for pid in part_ids]
        committed = consumer.committed(tps, timeout=kafka_config.timeout_seconds)

        observations: list[PartitionLagObservation] = []
        any_missing = False
        for tp in committed:
            try:
                _low, high = consumer.get_watermark_offsets(
                    TopicPartition(kafka_config.topic, tp.partition),
                    timeout=kafka_config.timeout_seconds,
                    cached=False,
                )
            except Exception:
                any_missing = True
                observations.append(
                    PartitionLagObservation(
                        topic=kafka_config.topic,
                        partition=tp.partition,
                        consumer_group=consumer_group,
                        committed_offset=None,
                        high_watermark=None,
                        lag=None,
                        status="error",
                    )
                )
                continue

            if tp.offset is None or tp.offset < 0:
                any_missing = True
                observations.append(
                    PartitionLagObservation(
                        topic=kafka_config.topic,
                        partition=tp.partition,
                        consumer_group=consumer_group,
                        committed_offset=None,
                        high_watermark=int(high),
                        lag=None,
                        status="no_committed_offset",
                    )
                )
            else:
                lag_val = max(0, int(high) - int(tp.offset))
                observations.append(
                    PartitionLagObservation(
                        topic=kafka_config.topic,
                        partition=tp.partition,
                        consumer_group=consumer_group,
                        committed_offset=int(tp.offset),
                        high_watermark=int(high),
                        lag=lag_val,
                        status="ok",
                    )
                )

        return KafkaLagProbeResult(
            broker_up=True,
            topic=kafka_config.topic,
            consumer_group=consumer_group,
            status="unavailable_offsets" if any_missing else "ok",
            partitions=tuple(observations),
        )
    except Exception as exc:
        return KafkaLagProbeResult(
            broker_up=False,
            topic=kafka_config.topic,
            consumer_group=consumer_group,
            status="broker_unreachable",
            partitions=(),
            error=str(exc),
        )
    finally:
        if own_consumer:
            try:
                consumer.close()
            except Exception:
                pass


def probe_postgres_status(db_config: DatabaseConfig | None) -> dict[str, Any]:
    """Check PostgreSQL connectivity, query duration, and canonical table counts."""
    if db_config is None:
        return {"up": False, "duration_seconds": None, "counts": {}, "error": "DatabaseConfig unavailable"}
    start = time.monotonic()
    conn = None
    try:
        conn = connect_db(db_config)
        counts: dict[str, int] = {}
        with conn.cursor() as cur:
            cur.execute("SELECT 1")
            cur.fetchone()
            for tbl in ("transactions", "transaction_labels", "kafka_ingestion_lineage"):
                cur.execute(f"SELECT COUNT(*) FROM {tbl}")
                counts[tbl] = int(cur.fetchone()[0])
        conn.rollback()
        return {
            "up": True,
            "duration_seconds": time.monotonic() - start,
            "counts": counts,
            "error": None,
        }
    except Exception as exc:
        return {
            "up": False,
            "duration_seconds": time.monotonic() - start,
            "counts": {},
            "error": sanitize_db_error(exc, secret=db_config.password),
        }
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def collect_monitoring_state(
    metrics: DataStackMetrics,
    *,
    kafka_config: KafkaConfig,
    db_config: DatabaseConfig | None,
    consumer_group: str = DEFAULT_PERSIST_GROUP_ID,
    project_root: Path | None = None,
) -> dict[str, Any]:
    """Collect live Kafka/PostgreSQL observations and bounded CLI snapshots into Prometheus metrics."""
    lag_res = probe_kafka_consumer_lag(kafka_config, consumer_group=consumer_group)
    metrics.kafka_broker_up.set(1.0 if lag_res.broker_up else 0.0)
    for st in ("ok", "unavailable_offsets", "broker_unreachable", "error"):
        metrics.kafka_lag_status.labels(
            topic=lag_res.topic,
            consumer_group=lag_res.consumer_group,
            status=st,
        ).set(1.0 if lag_res.status == st else 0.0)
    for part in lag_res.partitions:
        if part.lag is not None:
            metrics.kafka_consumer_lag.labels(
                topic=part.topic,
                partition=str(part.partition),
                consumer_group=part.consumer_group,
            ).set(float(part.lag))

    pg_res = probe_postgres_status(db_config)
    metrics.pg_connectivity_up.set(1.0 if pg_res["up"] else 0.0)
    if pg_res["duration_seconds"] is not None:
        metrics.pg_operation_duration_seconds.labels(operation="health_probe").observe(
            float(pg_res["duration_seconds"])
        )
    for tbl, cnt in pg_res["counts"].items():
        metrics.pg_canonical_counts.labels(table=tbl).set(float(cnt))

    snapshots = read_cli_metric_snapshots(project_root=project_root)
    if "kafka_producer" in snapshots:
        s = snapshots["kafka_producer"]
        metrics.kafka_producer_events.labels(outcome="acknowledged").set(float(s.get("acknowledged", 0)))
        metrics.kafka_producer_events.labels(outcome="failed").set(float(s.get("failed", 0)))
        metrics.reconciliation_failures.labels(pipeline="kafka_producer").set(
            0.0 if s.get("reconciled") else 1.0
        )
    if "kafka_consumer" in snapshots:
        s = snapshots["kafka_consumer"]
        metrics.kafka_consumer_events.labels(outcome="validated").set(float(s.get("validated_events", 0)))
        metrics.kafka_consumer_events.labels(outcome="invalid").set(float(s.get("invalid_messages", 0)))
        metrics.reconciliation_failures.labels(pipeline="kafka_consumer").set(
            0.0 if s.get("reconciled") else 1.0
        )
    if "kafka_persistence" in snapshots:
        s = snapshots["kafka_persistence"]
        metrics.pg_persistence_events.labels(outcome="inserted").set(float(s.get("inserted_transactions", 0)))
        metrics.pg_persistence_events.labels(outcome="existing_identical").set(
            float(s.get("existing_identical_transactions", 0))
        )
        metrics.pg_persistence_events.labels(outcome="failed").set(
            float(s.get("database_failures", 0) + s.get("conflicting_events", 0))
        )
        metrics.reconciliation_failures.labels(pipeline="kafka_persistence").set(
            0.0 if s.get("completed_target") else 1.0
        )
    if "audit" in snapshots:
        s = snapshots["audit"]
        metrics.reliability_audit_records.labels(outcome="valid").set(float(s.get("valid_records", 0)))
        metrics.reliability_audit_records.labels(outcome="rejected").set(float(s.get("rejected_records", 0)))
        metrics.reconciliation_failures.labels(pipeline="audit").set(
            0.0 if s.get("reconciled") else 1.0
        )
    if "replay" in snapshots:
        s = snapshots["replay"]
        metrics.reliability_replay_events.labels(outcome="emitted").set(float(s.get("emitted_events", 0)))
        metrics.reliability_replay_events.labels(outcome="rejected").set(float(s.get("rejected_records", 0)))
        metrics.reconciliation_failures.labels(pipeline="replay").set(
            0.0 if s.get("reconciled") else 1.0
        )

    return {
        "kafka": lag_res.to_dict(),
        "postgres": pg_res,
        "cli_snapshots_present": sorted(snapshots.keys()),
    }


def serve_exporter(
    *,
    host: str = DEFAULT_EXPORTER_HOST,
    port: int = DEFAULT_EXPORTER_PORT,
    kafka_config: KafkaConfig,
    db_config: DatabaseConfig | None,
    consumer_group: str = DEFAULT_PERSIST_GROUP_ID,
    project_root: Path | None = None,
) -> None:
    """Serve live Kafka, PostgreSQL, and CLI snapshot metrics for Prometheus on loopback."""
    metrics = DataStackMetrics()

    class _Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            if self.path == "/health":
                body = b'{"status":"ok"}\n'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if self.path == "/metrics":
                collect_monitoring_state(
                    metrics,
                    kafka_config=kafka_config,
                    db_config=db_config,
                    consumer_group=consumer_group,
                    project_root=project_root,
                )
                body = metrics.render_prometheus_text()
                self.send_response(200)
                self.send_header("Content-Type", CONTENT_TYPE_LATEST)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(404)
            self.end_headers()

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            # Silence default BaseHTTPRequestHandler stderr prints; structured logging is used.
            return

    server = HTTPServer((host, port), _Handler)
    log_operational_event(
        _LOGGER,
        logging.INFO,
        component="monitoring_exporter",
        operation="startup",
        outcome="ready",
        message=f"Listening on {host}:{port}",
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="datastack.monitoring_collector",
        description="DataStack M12 Kafka/PostgreSQL/CLI metrics collector and Prometheus exporter.",
    )
    parser.add_argument("mode", choices=("once", "serve"))
    parser.add_argument("--host", default=DEFAULT_EXPORTER_HOST)
    parser.add_argument("--port", type=int, default=DEFAULT_EXPORTER_PORT)
    parser.add_argument("--bootstrap-servers", default=DEFAULT_BOOTSTRAP_SERVERS)
    parser.add_argument("--topic", default=DEFAULT_TOPIC)
    parser.add_argument("--group-id", default=DEFAULT_PERSIST_GROUP_ID)
    args = parser.parse_args(argv)

    kafka_cfg = KafkaConfig(bootstrap_servers=args.bootstrap_servers, topic=args.topic)
    try:
        db_cfg = DatabaseConfig.from_env()
    except Exception:
        db_cfg = None

    if args.mode == "once":
        metrics = DataStackMetrics()
        state = collect_monitoring_state(
            metrics,
            kafka_config=kafka_cfg,
            db_config=db_cfg,
            consumer_group=args.group_id,
            project_root=DEFAULT_PROJECT_ROOT,
        )
        _safe_write_stream(json.dumps(state, indent=2, ensure_ascii=True), sys.stdout)
        return 0

    serve_exporter(
        host=args.host,
        port=args.port,
        kafka_config=kafka_cfg,
        db_config=db_cfg,
        consumer_group=args.group_id,
        project_root=DEFAULT_PROJECT_ROOT,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
