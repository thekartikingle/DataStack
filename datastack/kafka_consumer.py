"""Bounded Apache Kafka verification consumer with strict offset handling (Milestone 4)."""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from dataclasses import asdict, dataclass
from typing import Any, Callable, Collection, Sequence

from datastack.contracts import (
    LABEL_COLUMN,
    TRANSACTION_SCHEMA_VERSION,
    V_FEATURE_COLUMNS,
    TransactionEvent,
)
from datastack.kafka_config import (
    DEFAULT_BOOTSTRAP_SERVERS,
    DEFAULT_GROUP_ID,
    DEFAULT_TIMEOUT_SECONDS,
    DEFAULT_TOPIC,
    KafkaConfig,
    KafkaConfigError,
    _emit_kafka_error,
    _is_kafka_client_error,
    validate_timeout_seconds,
)
from datastack.manifest import ManifestError, _safe_write_stream

_FORBIDDEN_LABEL_KEYS = frozenset({LABEL_COLUMN, "class", "label", "ground_truth"})
_REQUIRED_EVENT_KEYS = frozenset(
    {
        "schema_version",
        "dataset_sha256",
        "source_row_id",
        "event_id",
        "replay_run_id",
        "processing_timestamp_utc",
        "Time",
        "Amount",
        *V_FEATURE_COLUMNS,
    }
)


def _reject_duplicate_json_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key detected: {key!r}")
        result[key] = value
    return result


def validate_consumed_payload(
    raw_value: bytes | str | None,
    raw_key: bytes | str | None,
) -> TransactionEvent:
    """Deserialize and strictly validate a Kafka inference payload, key, and absence of labels."""
    if raw_key is None:
        raise ValueError("Kafka message key is required and must match canonical event_id.")
    try:
        key_text = raw_key.decode("utf-8") if isinstance(raw_key, bytes) else raw_key
    except UnicodeDecodeError as exc:
        raise ValueError(f"Malformed UTF-8 message key: {exc}") from exc
    if not isinstance(key_text, str) or not key_text.strip():
        raise ValueError("Kafka message key must be a non-empty UTF-8 string matching event_id.")

    if raw_value is None:
        raise ValueError("Kafka message value is empty/None.")
    try:
        text = raw_value.decode("utf-8") if isinstance(raw_value, bytes) else raw_value
        payload = json.loads(text, object_pairs_hook=_reject_duplicate_json_keys)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"Malformed UTF-8 JSON payload: {exc}") from exc

    if not isinstance(payload, dict):
        raise ValueError("Kafka message payload must be a JSON object.")

    leaked = _FORBIDDEN_LABEL_KEYS.intersection(payload.keys())
    if leaked:
        raise ValueError(f"Forbidden ground-truth label fields present: {sorted(leaked)}")

    actual_keys = set(payload.keys())
    missing = sorted(_REQUIRED_EVENT_KEYS - actual_keys)
    extra = sorted(actual_keys - _REQUIRED_EVENT_KEYS)
    if missing or extra:
        raise ValueError(f"Payload schema mismatch (missing={missing}, extra={extra}).")

    if payload["schema_version"] != TRANSACTION_SCHEMA_VERSION:
        raise ValueError(
            f"Unsupported schema_version {payload['schema_version']!r}; "
            f"expected {TRANSACTION_SCHEMA_VERSION!r}."
        )

    if payload["replay_run_id"] is None or payload["processing_timestamp_utc"] is None:
        raise ValueError("Consumed event must include replay_run_id and processing_timestamp_utc.")

    v_features = {col: payload[col] for col in V_FEATURE_COLUMNS}
    event = TransactionEvent(
        schema_version=payload["schema_version"],
        dataset_sha256=payload["dataset_sha256"],
        source_row_id=payload["source_row_id"],
        event_id=payload["event_id"],
        time_seconds=payload["Time"],
        amount=payload["Amount"],
        v_features=v_features,
        replay_run_id=payload["replay_run_id"],
        processing_timestamp_utc=payload["processing_timestamp_utc"],
    )

    if key_text != event.event_id:
        raise ValueError("Kafka message key does not match payload event_id.")

    return event


@dataclass(frozen=True)
class ReconciliationResult:
    """Order-independent event identity reconciliation between publish and consume sets."""

    expected_count: int
    consumed_count: int
    unique_expected_count: int
    unique_consumed_count: int
    missing_event_ids: tuple[str, ...]
    unexpected_event_ids: tuple[str, ...]
    duplicate_expected_event_ids: tuple[str, ...]
    duplicate_consumed_event_ids: tuple[str, ...]
    reconciled: bool

    def to_dict(self) -> dict[str, object]:
        data = asdict(self)
        for key in (
            "missing_event_ids",
            "unexpected_event_ids",
            "duplicate_expected_event_ids",
            "duplicate_consumed_event_ids",
        ):
            data[key] = list(data[key])
        return data


def _find_duplicates(values: Collection[str]) -> tuple[str, ...]:
    counts = Counter(values)
    return tuple(sorted(item for item, count in counts.items() if count > 1))


def reconcile_event_identities(
    expected_event_ids: Collection[str],
    consumed_event_ids: Collection[str],
) -> ReconciliationResult:
    """Compare full published and consumed event_id collections order-independently."""
    expected_set = set(expected_event_ids)
    consumed_set = set(consumed_event_ids)
    missing = tuple(sorted(expected_set - consumed_set))
    unexpected = tuple(sorted(consumed_set - expected_set))
    dup_expected = _find_duplicates(expected_event_ids)
    dup_consumed = _find_duplicates(consumed_event_ids)
    reconciled = not (missing or unexpected or dup_expected or dup_consumed)
    return ReconciliationResult(
        expected_count=len(expected_event_ids),
        consumed_count=len(consumed_event_ids),
        unique_expected_count=len(expected_set),
        unique_consumed_count=len(consumed_set),
        missing_event_ids=missing,
        unexpected_event_ids=unexpected,
        duplicate_expected_event_ids=dup_expected,
        duplicate_consumed_event_ids=dup_consumed,
        reconciled=reconciled,
    )


@dataclass(frozen=True)
class ConsumeSummary:
    """Actual consumption, validation, duplicate, and confirmed offset-commit summary."""

    bootstrap_servers: str
    topic: str
    group_id: str
    filter_run_id: str | None
    requested_max_events: int
    consumed_messages: int
    validated_events: int
    unique_validated_events: int
    duplicate_event_ids: tuple[str, ...]
    invalid_messages: int
    skipped_stale_run_messages: int
    committed_offsets: int
    commit_errors: int
    timed_out: bool
    failed_fast: bool
    completed_target: bool
    partition_counts: dict[str, int]
    first_event_id: str | None
    last_event_id: str | None
    validated_event_ids: tuple[str, ...]
    errors: tuple[str, ...]

    def to_dict(self) -> dict[str, object]:
        data = asdict(self)
        data["duplicate_event_ids"] = list(self.duplicate_event_ids)
        data["validated_event_ids"] = list(self.validated_event_ids)
        data["errors"] = list(self.errors)
        return data


def _create_consumer(
    config: KafkaConfig,
    *,
    group_id: str | None = None,
    auto_offset_reset: str = "earliest",
) -> Any:
    from confluent_kafka import Consumer

    return Consumer(config.consumer_config(group_id=group_id, auto_offset_reset=auto_offset_reset))


def _commit_message_sync(client: Any, msg: Any) -> str | None:
    """Execute synchronous commit and verify returned TopicPartition errors."""
    try:
        committed = client.commit(message=msg, asynchronous=False)
    except Exception as exc:
        return f"Offset commit failed: {exc}"
    if committed is not None:
        for tp in committed:
            tp_error = getattr(tp, "error", None)
            if tp_error is not None:
                return f"Offset commit error on partition {getattr(tp, 'partition', '?')}: {tp_error}"
    return None


def consume_and_validate_events(
    kafka_config: KafkaConfig,
    *,
    max_events: int = 100,
    idle_timeout_seconds: float = 10.0,
    group_id: str | None = None,
    auto_offset_reset: str = "earliest",
    filter_run_id: str | None = None,
    consumer: Any = None,
    monotonic_fn: Callable[[], float] = time.monotonic,
) -> ConsumeSummary:
    """Consume bounded Kafka messages failing fast on invalid messages or commit errors."""
    if isinstance(max_events, bool) or not isinstance(max_events, int) or max_events < 1:
        raise ValueError("max_events must be a positive integer (>= 1).")
    idle_timeout = validate_timeout_seconds(idle_timeout_seconds, "idle_timeout_seconds")

    resolved_group = group_id if group_id is not None else kafka_config.group_id
    client = (
        consumer
        if consumer is not None
        else _create_consumer(kafka_config, group_id=resolved_group, auto_offset_reset=auto_offset_reset)
    )

    consumed_messages = 0
    validated_events = 0
    invalid_messages = 0
    skipped_stale_run_messages = 0
    committed_offsets = 0
    commit_errors = 0
    timed_out = False
    failed_fast = False
    first_event_id: str | None = None
    last_event_id: str | None = None
    validated_event_ids: list[str] = []
    seen_event_ids: set[str] = set()
    duplicate_event_ids: list[str] = []
    errors: list[str] = []
    partition_counts: Counter[str] = Counter()

    client.subscribe([kafka_config.topic])
    last_activity = monotonic_fn()
    try:
        while validated_events < max_events:
            msg = client.poll(timeout=min(1.0, idle_timeout))
            if msg is None:
                if (monotonic_fn() - last_activity) >= idle_timeout:
                    timed_out = True
                    break
                continue

            msg_error = msg.error()
            if msg_error is not None:
                error_code = getattr(msg_error, "code", lambda: None)()
                # Ignore end-of-partition notification (-191) without resetting idle timer.
                if error_code == -191:
                    if (monotonic_fn() - last_activity) >= idle_timeout:
                        timed_out = True
                        break
                    continue
                invalid_messages += 1
                failed_fast = True
                if len(errors) < 10:
                    errors.append(f"Broker message error: {msg_error}")
                break

            last_activity = monotonic_fn()
            consumed_messages += 1
            try:
                event = validate_consumed_payload(msg.value(), msg.key())
            except ValueError as exc:
                invalid_messages += 1
                failed_fast = True
                if len(errors) < 10:
                    errors.append(str(exc))
                # Fail fast: never commit a later offset past an invalid message.
                break

            if filter_run_id is not None and event.replay_run_id != filter_run_id:
                commit_err = _commit_message_sync(client, msg)
                if commit_err is not None:
                    commit_errors += 1
                    failed_fast = True
                    if len(errors) < 10:
                        errors.append(commit_err)
                    break
                skipped_stale_run_messages += 1
                committed_offsets += 1
                continue

            if event.event_id in seen_event_ids:
                duplicate_event_ids.append(event.event_id)
                failed_fast = True
                if len(errors) < 10:
                    errors.append(f"Duplicate event_id within target run: {event.event_id}")
                break

            commit_err = _commit_message_sync(client, msg)
            if commit_err is not None:
                commit_errors += 1
                failed_fast = True
                if len(errors) < 10:
                    errors.append(commit_err)
                break

            seen_event_ids.add(event.event_id)
            validated_event_ids.append(event.event_id)
            validated_events += 1
            committed_offsets += 1
            partition = msg.partition()
            if partition is not None:
                partition_counts[str(partition)] += 1
            if first_event_id is None:
                first_event_id = event.event_id
            last_event_id = event.event_id
    finally:
        client.close()

    completed_target = (
        (not failed_fast)
        and (validated_events == max_events)
        and (len(seen_event_ids) == max_events)
        and (invalid_messages == 0)
        and (commit_errors == 0)
        and (len(duplicate_event_ids) == 0)
    )
    summary = ConsumeSummary(
        bootstrap_servers=kafka_config.bootstrap_servers,
        topic=kafka_config.topic,
        group_id=resolved_group,
        filter_run_id=filter_run_id,
        requested_max_events=max_events,
        consumed_messages=consumed_messages,
        validated_events=validated_events,
        unique_validated_events=len(seen_event_ids),
        duplicate_event_ids=tuple(duplicate_event_ids),
        invalid_messages=invalid_messages,
        skipped_stale_run_messages=skipped_stale_run_messages,
        committed_offsets=committed_offsets,
        commit_errors=commit_errors,
        timed_out=timed_out,
        failed_fast=failed_fast,
        completed_target=completed_target,
        partition_counts=dict(sorted(partition_counts.items())),
        first_event_id=first_event_id,
        last_event_id=last_event_id,
        validated_event_ids=tuple(validated_event_ids),
        errors=tuple(errors),
    )

    from datastack.metrics import write_cli_metric_snapshot

    write_cli_metric_snapshot(
        "kafka_consumer",
        {
            "group_id": resolved_group,
            "validated_events": validated_events,
            "invalid_messages": invalid_messages,
            "reconciled": completed_target,
        },
    )
    return summary


def format_consume_human(summary: ConsumeSummary) -> str:
    return "\n".join(
        [
            "DataStack Kafka Consume & Validate Summary",
            f"  Bootstrap Servers:   {summary.bootstrap_servers}",
            f"  Topic:               {summary.topic}",
            f"  Consumer Group:      {summary.group_id}",
            f"  Filter Run ID:       {summary.filter_run_id or 'none'}",
            f"  Requested Max:       {summary.requested_max_events}",
            f"  Consumed Messages:   {summary.consumed_messages}",
            f"  Validated Events:    {summary.validated_events}",
            f"  Unique Validated:    {summary.unique_validated_events}",
            f"  Duplicate IDs:       {len(summary.duplicate_event_ids)}",
            f"  Invalid Messages:    {summary.invalid_messages}",
            f"  Skipped Stale Runs:  {summary.skipped_stale_run_messages}",
            f"  Committed Offsets:   {summary.committed_offsets}",
            f"  Commit Errors:       {summary.commit_errors}",
            f"  Timed Out:           {summary.timed_out}",
            f"  Failed Fast:         {summary.failed_fast}",
            f"  Completed Target:    {summary.completed_target}",
            f"  Partition Counts:    {json.dumps(summary.partition_counts, ensure_ascii=True)}",
            f"  First Event ID:      {summary.first_event_id}",
            f"  Last Event ID:       {summary.last_event_id}",
        ]
    )


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="datastack.kafka_consumer",
        description="Consume and strictly validate bounded inference events from Apache Kafka.",
    )
    parser.add_argument("--bootstrap-servers", default=DEFAULT_BOOTSTRAP_SERVERS)
    parser.add_argument("--topic", default=DEFAULT_TOPIC)
    parser.add_argument("--group-id", default=DEFAULT_GROUP_ID)
    parser.add_argument("--auto-offset-reset", choices=("earliest", "latest"), default="earliest")
    parser.add_argument("--max-events", type=int, default=100)
    parser.add_argument("--idle-timeout", type=float, default=DEFAULT_TIMEOUT_SECONDS)
    parser.add_argument("--filter-run-id", default=None)
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_SECONDS)
    parser.add_argument("--format", choices=("human", "json"), default="human")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        kafka_config = KafkaConfig(
            bootstrap_servers=args.bootstrap_servers,
            topic=args.topic,
            group_id=args.group_id,
            timeout_seconds=args.timeout,
        )
        summary = consume_and_validate_events(
            kafka_config,
            max_events=args.max_events,
            idle_timeout_seconds=args.idle_timeout,
            group_id=args.group_id,
            auto_offset_reset=args.auto_offset_reset,
            filter_run_id=args.filter_run_id,
        )
    except Exception as exc:
        if isinstance(exc, ManifestError):
            return _emit_kafka_error(exc, args.format, args.topic)
        if isinstance(exc, (ValueError, OSError)) or _is_kafka_client_error(exc):
            return _emit_kafka_error(KafkaConfigError(str(exc)), args.format, args.topic)
        raise

    if args.format == "json":
        _safe_write_stream(json.dumps(summary.to_dict(), indent=2, ensure_ascii=True), sys.stdout)
    else:
        _safe_write_stream(format_consume_human(summary), sys.stdout)
    return 0 if summary.completed_target else 1


if __name__ == "__main__":
    raise SystemExit(main())
