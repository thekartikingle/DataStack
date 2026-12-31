"""Kafka producer integrating the M3 historical replay generator (Milestone 4)."""

from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable, Sequence

from datastack.contracts import LABEL_COLUMN, TransactionEvent
from datastack.kafka_config import (
    DEFAULT_BOOTSTRAP_SERVERS,
    DEFAULT_PARTITIONS,
    DEFAULT_REPLICATION_FACTOR,
    DEFAULT_TIMEOUT_SECONDS,
    DEFAULT_TOPIC,
    KafkaConfig,
    KafkaConfigError,
    KafkaDeliveryError,
    _emit_kafka_error,
    _is_kafka_client_error,
    ensure_topic_ready,
)
from datastack.manifest import (
    DEFAULT_DATASET_PATH,
    VERIFIED_ULB_SHA256,
    ManifestError,
    _safe_write_stream,
)
from datastack.replay import (
    ReplayConfig,
    generate_replay_run_id,
    iter_replayed_events,
)

_FORBIDDEN_LABEL_KEYS = frozenset({LABEL_COLUMN, "class", "label", "ground_truth"})


def serialize_inference_event(event: TransactionEvent) -> tuple[bytes, bytes]:
    """Serialize TransactionEvent to UTF-8 (key, value) bytes excluding ground-truth labels."""
    payload = event.to_inference_payload()
    leaked = _FORBIDDEN_LABEL_KEYS.intersection(payload.keys())
    if leaked:
        raise KafkaConfigError(f"Refusing to publish forbidden label fields: {sorted(leaked)}")
    key_bytes = event.event_id.encode("utf-8")
    value_bytes = json.dumps(payload, ensure_ascii=True, separators=(",", ":")).encode("utf-8")
    return key_bytes, value_bytes


@dataclass(frozen=True)
class PublishSummary:
    """Actual delivery accounting for one Kafka replay publish run."""

    bootstrap_servers: str
    topic: str
    replay_run_id: str
    requested_max_events: int | None
    attempted: int
    acknowledged: int
    failed: int
    remaining_unflushed: int
    queue_full_retries: int
    reconciled: bool
    interrupted: bool
    first_event_id: str | None
    last_event_id: str | None
    acknowledged_event_ids: tuple[str, ...]
    delivery_errors: tuple[str, ...]

    def to_dict(self) -> dict[str, object]:
        data = asdict(self)
        data["acknowledged_event_ids"] = list(self.acknowledged_event_ids)
        data["delivery_errors"] = list(self.delivery_errors)
        return data


def _create_producer(config: KafkaConfig) -> Any:
    from confluent_kafka import Producer

    return Producer(config.producer_config())


def _safe_flush(client: Any, timeout_seconds: float) -> tuple[int, str | None]:
    """Perform bounded flush while preserving delivery callback accounting."""
    try:
        return int(client.flush(timeout=timeout_seconds)), None
    except Exception as exc:
        return -1, f"Flush error: {exc}"


def publish_replay_events(
    dataset_path: Path | str,
    replay_config: ReplayConfig,
    kafka_config: KafkaConfig,
    *,
    replay_run_id: str | None = None,
    producer: Any = None,
    ensure_topic: bool = True,
    max_poll_retries: int = 100,
    backpressure_sleep_fn: Callable[[float], None] = time.sleep,
) -> PublishSummary:
    """Stream M3 replay events into Kafka with bounded cleanup and exact identity tracking."""
    if isinstance(max_poll_retries, bool) or not isinstance(max_poll_retries, int) or max_poll_retries < 0:
        raise KafkaConfigError("max_poll_retries must be a non-negative integer.")

    if ensure_topic:
        ensure_topic_ready(kafka_config)

    run_id = replay_run_id if replay_run_id is not None else generate_replay_run_id()
    client = producer if producer is not None else _create_producer(kafka_config)

    attempted = 0
    acknowledged = 0
    failed = 0
    queue_full_retries = 0
    remaining = 0
    interrupted = False
    first_event_id: str | None = None
    last_event_id: str | None = None
    attempted_event_ids: list[str] = []
    acknowledged_event_ids: list[str] = []
    delivery_errors: list[str] = []
    pending_error: BaseException | None = None

    def _on_delivery(err: Any, msg: Any) -> None:
        nonlocal acknowledged, failed
        if err is not None:
            failed += 1
            if len(delivery_errors) < 10:
                delivery_errors.append(str(err))
        else:
            acknowledged += 1
            if msg is not None and hasattr(msg, "key"):
                raw_key = msg.key()
                if raw_key is not None:
                    key_text = raw_key.decode("utf-8") if isinstance(raw_key, bytes) else str(raw_key)
                    acknowledged_event_ids.append(key_text)

    try:
        for event in iter_replayed_events(dataset_path, replay_config, replay_run_id=run_id):
            key_bytes, value_bytes = serialize_inference_event(event)
            if first_event_id is None:
                first_event_id = event.event_id
            last_event_id = event.event_id

            enqueued = False
            retries = 0
            while not enqueued:
                try:
                    client.produce(
                        topic=kafka_config.topic,
                        key=key_bytes,
                        value=value_bytes,
                        on_delivery=_on_delivery,
                    )
                    attempted += 1
                    attempted_event_ids.append(event.event_id)
                    enqueued = True
                except BufferError as exc:
                    retries += 1
                    queue_full_retries += 1
                    if retries > max_poll_retries:
                        raise KafkaDeliveryError(
                            f"Producer queue remained full after {max_poll_retries} poll retries: {exc}"
                        ) from exc
                    client.poll(0.1)
                    backpressure_sleep_fn(0.01)

            client.poll(0)
    except KeyboardInterrupt as exc:
        interrupted = True
        pending_error = exc
    except BaseException as exc:
        pending_error = exc
    finally:
        remaining, flush_error = _safe_flush(client, kafka_config.timeout_seconds)
        if flush_error is not None and len(delivery_errors) < 10:
            delivery_errors.append(flush_error)

    expected_count_met = (
        replay_config.max_events is None or acknowledged == replay_config.max_events
    )
    unique_acks = set(acknowledged_event_ids)
    identities_matched = (
        len(acknowledged_event_ids) == len(unique_acks)
        and unique_acks == set(attempted_event_ids)
    )
    reconciled = (
        (pending_error is None)
        and (attempted == (acknowledged + failed))
        and (remaining == 0)
        and (failed == 0)
        and expected_count_met
        and identities_matched
    )

    summary = PublishSummary(
        bootstrap_servers=kafka_config.bootstrap_servers,
        topic=kafka_config.topic,
        replay_run_id=run_id,
        requested_max_events=replay_config.max_events,
        attempted=attempted,
        acknowledged=acknowledged,
        failed=failed,
        remaining_unflushed=remaining,
        queue_full_retries=queue_full_retries,
        reconciled=reconciled,
        interrupted=interrupted,
        first_event_id=first_event_id,
        last_event_id=last_event_id,
        acknowledged_event_ids=tuple(acknowledged_event_ids),
        delivery_errors=tuple(delivery_errors),
    )

    from datastack.metrics import write_cli_metric_snapshot

    write_cli_metric_snapshot(
        "kafka_producer",
        {
            "replay_run_id": run_id,
            "attempted": attempted,
            "acknowledged": acknowledged,
            "failed": failed,
            "reconciled": reconciled,
        },
    )

    if pending_error is not None:
        if isinstance(pending_error, KeyboardInterrupt):
            raise KafkaDeliveryError(
                f"Kafka publish interrupted: attempted={attempted}, acknowledged={acknowledged}, "
                f"failed={failed}, remaining_unflushed={remaining}.",
                summary=summary,
            ) from pending_error
        raise KafkaDeliveryError(
            f"Kafka publish aborted ({type(pending_error).__name__}): {pending_error} "
            f"[attempted={attempted}, acknowledged={acknowledged}, failed={failed}, "
            f"remaining_unflushed={remaining}]",
            summary=summary,
        ) from pending_error

    if not reconciled:
        reasons: list[str] = []
        if failed > 0:
            reasons.append(f"failed={failed}")
        if remaining != 0:
            reasons.append(f"remaining_unflushed={remaining}")
        if not expected_count_met:
            reasons.append(f"requested_max_events={replay_config.max_events}")
        if not identities_matched:
            reasons.append("acknowledged_identity_mismatch")
        detail = ", ".join(reasons) or "unreconciled_counts"
        raise KafkaDeliveryError(
            f"Kafka publish incomplete ({detail}): attempted={attempted}, "
            f"acknowledged={acknowledged}, failed={failed}, remaining_unflushed={remaining}.",
            summary=summary,
        )

    return summary


def format_publish_human(summary: PublishSummary) -> str:
    return "\n".join(
        [
            "DataStack Kafka Publish Summary",
            f"  Bootstrap Servers:   {summary.bootstrap_servers}",
            f"  Topic:               {summary.topic}",
            f"  Replay Run ID:       {summary.replay_run_id}",
            f"  Requested Max:       {summary.requested_max_events if summary.requested_max_events is not None else 'none'}",
            f"  Attempted:           {summary.attempted}",
            f"  Acknowledged:        {summary.acknowledged}",
            f"  Failed:              {summary.failed}",
            f"  Remaining Unflushed: {summary.remaining_unflushed}",
            f"  Queue Full Retries:  {summary.queue_full_retries}",
            f"  Unique Ack IDs:      {len(set(summary.acknowledged_event_ids))}",
            f"  Reconciled:          {summary.reconciled}",
            f"  First Event ID:      {summary.first_event_id}",
            f"  Last Event ID:       {summary.last_event_id}",
        ]
    )


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="datastack.kafka_producer",
        description="Publish genuine historical replay inference events to Apache Kafka.",
    )
    parser.add_argument("--path", type=Path, default=DEFAULT_DATASET_PATH)
    parser.add_argument("--expected-sha256", default=VERIFIED_ULB_SHA256)
    pacing = parser.add_mutually_exclusive_group()
    pacing.add_argument("--speed", type=float, default=None)
    pacing.add_argument("--unpaced", action="store_true")
    parser.add_argument("--max-events", type=int, default=None)
    parser.add_argument("--bootstrap-servers", default=DEFAULT_BOOTSTRAP_SERVERS)
    parser.add_argument("--topic", default=DEFAULT_TOPIC)
    parser.add_argument("--partitions", type=int, default=DEFAULT_PARTITIONS)
    parser.add_argument("--replication-factor", type=int, default=DEFAULT_REPLICATION_FACTOR)
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_SECONDS)
    parser.add_argument("--format", choices=("human", "json"), default="human")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        replay_config = ReplayConfig(
            expected_sha256=args.expected_sha256,
            speed=None if args.unpaced else (1.0 if args.speed is None else args.speed),
            unpaced=args.unpaced,
            max_events=args.max_events,
        )
        kafka_config = KafkaConfig(
            bootstrap_servers=args.bootstrap_servers,
            topic=args.topic,
            partitions=args.partitions,
            replication_factor=args.replication_factor,
            timeout_seconds=args.timeout,
        )
        summary = publish_replay_events(args.path, replay_config, kafka_config)
    except Exception as exc:
        if isinstance(exc, ManifestError):
            return _emit_kafka_error(exc, args.format, args.topic)
        if isinstance(exc, (ValueError, OSError)) or _is_kafka_client_error(exc):
            return _emit_kafka_error(KafkaConfigError(str(exc)), args.format, args.topic)
        raise

    if args.format == "json":
        _safe_write_stream(json.dumps(summary.to_dict(), indent=2, ensure_ascii=True), sys.stdout)
    else:
        _safe_write_stream(format_publish_human(summary), sys.stdout)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
