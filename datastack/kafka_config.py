"""Centralized Apache Kafka configuration, topic initialization, and readiness CLI (M4)."""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from dataclasses import asdict, dataclass
from typing import Any, Sequence

from datastack.manifest import ManifestError, _safe_write_stream

DEFAULT_BOOTSTRAP_SERVERS = "localhost:9092"
DEFAULT_TOPIC = "datastack.transactions.v1"
DEFAULT_PARTITIONS = 3
DEFAULT_REPLICATION_FACTOR = 1
DEFAULT_GROUP_ID = "datastack-verifier-v1"
DEFAULT_TIMEOUT_SECONDS = 10.0
MIN_TIMEOUT_SECONDS = 1.0
MAX_TIMEOUT_SECONDS = 300.0

_TOPIC_RE = re.compile(r"\A[a-zA-Z0-9._-]{1,249}\Z")
_VALID_OFFSET_RESETS = frozenset({"earliest", "latest"})


class KafkaConfigError(ManifestError):
    """Raised on invalid Kafka configuration, broker errors, or topic mismatches."""


class KafkaDeliveryError(ManifestError):
    """Raised when one or more Kafka deliveries fail, remain unacknowledged, or are incomplete."""

    def __init__(self, message: str, *, summary: Any = None) -> None:
        super().__init__(message)
        self.summary = summary


def _validate_nonempty_str(value: object, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise KafkaConfigError(f"{field_name} must be a non-empty string.")
    return value.strip()


def _validate_positive_int(value: object, field_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise KafkaConfigError(f"{field_name} must be a positive integer (>= 1, bool rejected).")
    return value


def validate_timeout_seconds(
    value: object,
    field_name: str = "timeout_seconds",
    *,
    min_seconds: float = MIN_TIMEOUT_SECONDS,
    max_seconds: float = MAX_TIMEOUT_SECONDS,
) -> float:
    """Validate timeout as finite, positive, non-boolean, and within client limits."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise KafkaConfigError(f"{field_name} must be a positive finite number (bool rejected).")
    try:
        timeout_float = float(value)
    except OverflowError as exc:
        raise KafkaConfigError(f"{field_name} overflows finite float range.") from exc
    if not math.isfinite(timeout_float) or timeout_float <= 0.0:
        raise KafkaConfigError(f"{field_name} must be a positive finite number (> 0).")
    if timeout_float < min_seconds or timeout_float > max_seconds:
        raise KafkaConfigError(
            f"{field_name} must be within [{min_seconds}, {max_seconds}] seconds for Kafka client compatibility."
        )
    return timeout_float


@dataclass(frozen=True)
class KafkaConfig:
    """Validated Kafka client and topic configuration for local development."""

    bootstrap_servers: str = DEFAULT_BOOTSTRAP_SERVERS
    topic: str = DEFAULT_TOPIC
    partitions: int = DEFAULT_PARTITIONS
    replication_factor: int = DEFAULT_REPLICATION_FACTOR
    group_id: str = DEFAULT_GROUP_ID
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "bootstrap_servers",
            _validate_nonempty_str(self.bootstrap_servers, "bootstrap_servers"),
        )
        topic = _validate_nonempty_str(self.topic, "topic")
        if topic in (".", "..") or not _TOPIC_RE.fullmatch(topic):
            raise KafkaConfigError(
                f"Invalid Kafka topic name {topic!r}; expected [a-zA-Z0-9._-]{{1,249}}."
            )
        object.__setattr__(self, "topic", topic)
        object.__setattr__(self, "partitions", _validate_positive_int(self.partitions, "partitions"))
        object.__setattr__(
            self,
            "replication_factor",
            _validate_positive_int(self.replication_factor, "replication_factor"),
        )
        object.__setattr__(self, "group_id", _validate_nonempty_str(self.group_id, "group_id"))
        object.__setattr__(
            self,
            "timeout_seconds",
            validate_timeout_seconds(self.timeout_seconds, "timeout_seconds"),
        )

    def _timeout_ms(self) -> int:
        return int(self.timeout_seconds * 1000)

    def admin_config(self) -> dict[str, object]:
        return {
            "bootstrap.servers": self.bootstrap_servers,
            "broker.address.family": "v4",
            "socket.timeout.ms": self._timeout_ms(),
        }

    def producer_config(self) -> dict[str, object]:
        """Return idempotent producer configuration (not end-to-end exactly-once)."""
        timeout_ms = self._timeout_ms()
        return {
            "bootstrap.servers": self.bootstrap_servers,
            "broker.address.family": "v4",
            "enable.idempotence": True,
            "acks": "all",
            "retries": 5,
            "max.in.flight.requests.per.connection": 5,
            "socket.timeout.ms": timeout_ms,
            "request.timeout.ms": timeout_ms,
            "delivery.timeout.ms": max(timeout_ms * 3, 30000),
        }

    def consumer_config(
        self,
        *,
        group_id: str | None = None,
        auto_offset_reset: str = "earliest",
    ) -> dict[str, object]:
        """Return consumer configuration with auto-commit and auto-offset-store disabled."""
        resolved_group = _validate_nonempty_str(group_id, "group_id") if group_id is not None else self.group_id
        if auto_offset_reset not in _VALID_OFFSET_RESETS:
            raise KafkaConfigError(
                f"Invalid auto_offset_reset {auto_offset_reset!r}; expected {sorted(_VALID_OFFSET_RESETS)}."
            )
        timeout_ms = self._timeout_ms()
        session_timeout_ms = max(timeout_ms, 10000)
        return {
            "bootstrap.servers": self.bootstrap_servers,
            "broker.address.family": "v4",
            "group.id": resolved_group,
            "enable.auto.commit": False,
            "enable.auto.offset.store": False,
            "auto.offset.reset": auto_offset_reset,
            "socket.timeout.ms": timeout_ms,
            "session.timeout.ms": session_timeout_ms,
            "max.poll.interval.ms": max(session_timeout_ms * 3, 300000),
        }


@dataclass(frozen=True)
class TopicStatus:
    """Verified Kafka broker and topic initialization status."""

    bootstrap_servers: str
    topic: str
    created: bool
    partitions: int
    replication_factor: int
    broker_count: int

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def _create_admin_client(config: KafkaConfig) -> Any:
    from confluent_kafka.admin import AdminClient

    return AdminClient(config.admin_config())


def _build_new_topic(config: KafkaConfig) -> Any:
    from confluent_kafka.admin import NewTopic

    return NewTopic(
        topic=config.topic,
        num_partitions=config.partitions,
        replication_factor=config.replication_factor,
    )


def _is_kafka_client_error(exc: Exception) -> bool:
    try:
        from confluent_kafka import KafkaException
    except ImportError:
        return False
    return isinstance(exc, KafkaException)


def ensure_topic_ready(
    config: KafkaConfig,
    *,
    admin_client: Any = None,
    new_topic_factory: Any = None,
) -> TopicStatus:
    """Verify broker readiness, explicitly create topic if absent, and validate config."""
    client = admin_client if admin_client is not None else _create_admin_client(config)
    topic_factory = new_topic_factory if new_topic_factory is not None else _build_new_topic

    try:
        metadata = client.list_topics(timeout=config.timeout_seconds)
    except Exception as exc:
        raise KafkaConfigError(
            f"Unable to reach Kafka broker at '{config.bootstrap_servers}': {exc}"
        ) from exc

    broker_count = len(getattr(metadata, "brokers", {}) or {})
    if broker_count < 1:
        raise KafkaConfigError(
            f"No Kafka brokers reported at '{config.bootstrap_servers}'."
        )

    topics_map = getattr(metadata, "topics", {}) or {}
    created = False
    if config.topic not in topics_map:
        futures = client.create_topics(
            [topic_factory(config)],
            operation_timeout=config.timeout_seconds,
            request_timeout=config.timeout_seconds,
        )
        future = futures[config.topic]
        try:
            future.result(timeout=config.timeout_seconds)
            created = True
        except Exception as exc:
            raise KafkaConfigError(
                f"Failed to create Kafka topic '{config.topic}': {exc}"
            ) from exc

        try:
            metadata = client.list_topics(topic=config.topic, timeout=config.timeout_seconds)
        except Exception as exc:
            raise KafkaConfigError(
                f"Failed to verify created topic '{config.topic}': {exc}"
            ) from exc
        topics_map = getattr(metadata, "topics", {}) or {}

    topic_meta = topics_map.get(config.topic)
    if topic_meta is None:
        raise KafkaConfigError(f"Kafka topic '{config.topic}' not found after initialization.")
    topic_error = getattr(topic_meta, "error", None)
    if topic_error is not None:
        raise KafkaConfigError(f"Kafka topic '{config.topic}' reported error: {topic_error}")

    partitions_map = getattr(topic_meta, "partitions", {}) or {}
    actual_partitions = len(partitions_map)
    if actual_partitions != config.partitions:
        raise KafkaConfigError(
            f"Topic '{config.topic}' partition mismatch: "
            f"expected {config.partitions}, got {actual_partitions}."
        )

    replica_counts = {len(getattr(p, "replicas", ()) or ()) for p in partitions_map.values()}
    if replica_counts != {config.replication_factor}:
        raise KafkaConfigError(
            f"Topic '{config.topic}' replication factor mismatch: "
            f"expected {config.replication_factor}, got {sorted(replica_counts)}."
        )

    return TopicStatus(
        bootstrap_servers=config.bootstrap_servers,
        topic=config.topic,
        created=created,
        partitions=actual_partitions,
        replication_factor=config.replication_factor,
        broker_count=broker_count,
    )


def format_topic_status_human(status: TopicStatus) -> str:
    return "\n".join(
        [
            "DataStack Kafka Broker & Topic Status",
            f"  Bootstrap Servers:   {status.bootstrap_servers}",
            f"  Brokers Available:   {status.broker_count}",
            f"  Topic:               {status.topic}",
            f"  Created Now:         {status.created}",
            f"  Partitions:          {status.partitions}",
            f"  Replication Factor:  {status.replication_factor}",
        ]
    )


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="datastack.kafka_config",
        description="Verify Kafka broker readiness and explicitly initialize the DataStack topic.",
    )
    parser.add_argument("--bootstrap-servers", default=DEFAULT_BOOTSTRAP_SERVERS)
    parser.add_argument("--topic", default=DEFAULT_TOPIC)
    parser.add_argument("--partitions", type=int, default=DEFAULT_PARTITIONS)
    parser.add_argument("--replication-factor", type=int, default=DEFAULT_REPLICATION_FACTOR)
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_SECONDS)
    parser.add_argument("--format", choices=("human", "json"), default="human")
    return parser.parse_args(argv)


def _emit_kafka_error(exc: ManifestError, output_format: str, target: str) -> int:
    if output_format == "json":
        err_payload = {
            "status": "error",
            "error_type": type(exc).__name__,
            "message": str(exc),
            "target": target,
        }
        summary = getattr(exc, "summary", None)
        if summary is not None and hasattr(summary, "to_dict"):
            err_payload["partial_summary"] = summary.to_dict()
        _safe_write_stream(json.dumps(err_payload, indent=2, ensure_ascii=True), sys.stderr)
    else:
        _safe_write_stream(f"Error ({type(exc).__name__}): {exc}", sys.stderr)
    return 1


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        config = KafkaConfig(
            bootstrap_servers=args.bootstrap_servers,
            topic=args.topic,
            partitions=args.partitions,
            replication_factor=args.replication_factor,
            timeout_seconds=args.timeout,
        )
        status = ensure_topic_ready(config)
    except Exception as exc:
        if isinstance(exc, ManifestError):
            return _emit_kafka_error(exc, args.format, args.topic)
        if isinstance(exc, (ValueError, OSError)) or _is_kafka_client_error(exc):
            return _emit_kafka_error(KafkaConfigError(str(exc)), args.format, args.topic)
        raise

    if args.format == "json":
        _safe_write_stream(json.dumps(status.to_dict(), indent=2, ensure_ascii=True), sys.stdout)
    else:
        _safe_write_stream(format_topic_status_human(status), sys.stdout)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
