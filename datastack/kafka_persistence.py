"""Dedicated Kafka-to-PostgreSQL persistence consumer with transactional lineage (M5).

Guarantees at-least-once delivery with idempotent PostgreSQL storage:
1. Receive Kafka message.
2. Validate key, schema, event identity, and payload (rejecting ground-truth labels).
3. Verify PostgreSQL connection is IDLE (no outer transaction/savepoint nesting).
4. Begin top-level PostgreSQL transaction and persist canonical transaction + lineage.
5. Commit PostgreSQL transaction.
6. Commit Kafka offset synchronously.
7. Verify Kafka commit result.

Filtered consumption (``filter_run_id``) is restricted exclusively to isolated
verification consumer groups (never the normal persistence group).
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import asdict, dataclass
from typing import Any, Callable, Sequence

from datastack.db import (
    DEFAULT_SCHEMA,
    ConflictingPayloadError,
    DatabaseConfig,
    DatabaseError,
    connect_db,
    ensure_connection_idle,
    persist_transaction_and_lineage,
    sanitize_db_error,
)
from datastack.kafka_config import (
    DEFAULT_BOOTSTRAP_SERVERS,
    DEFAULT_TIMEOUT_SECONDS,
    DEFAULT_TOPIC,
    KafkaConfig,
    KafkaConfigError,
    _emit_kafka_error,
    _is_kafka_client_error,
    validate_timeout_seconds,
)
from datastack.kafka_consumer import (
    _commit_message_sync,
    _create_consumer,
    validate_consumed_payload,
)
from datastack.manifest import ManifestError, _safe_write_stream

DEFAULT_PERSIST_GROUP_ID = "datastack-pg-persist-v1"
_ISOLATED_FILTER_GROUP_PREFIXES: tuple[str, ...] = (
    "datastack-verify-",
    "datastack-it-",
    "datastack-m5-it-",
)


def validate_filter_group_safety(group_id: str, filter_run_id: str | None) -> None:
    """Reject filtered consumption on normal persistence groups."""
    if filter_run_id is None:
        return
    if group_id == DEFAULT_PERSIST_GROUP_ID:
        raise KafkaConfigError(
            f"Filtered consumption (filter_run_id) is forbidden on default persistence group "
            f"'{DEFAULT_PERSIST_GROUP_ID}'. Use an isolated verification group "
            f"({', '.join(p + '*' for p in _ISOLATED_FILTER_GROUP_PREFIXES)})."
        )
    if not group_id.startswith(_ISOLATED_FILTER_GROUP_PREFIXES):
        raise KafkaConfigError(
            f"Filtered consumption requires an isolated verification group starting with "
            f"{_ISOLATED_FILTER_GROUP_PREFIXES}; got '{group_id}'."
        )


@dataclass(frozen=True)
class PersistenceSummary:
    """Actual persistence, conflict, lineage, and confirmed offset-commit counts."""

    bootstrap_servers: str
    topic: str
    group_id: str
    schema: str
    filter_run_id: str | None
    requested_max_events: int
    messages_received: int
    validated_events: int
    inserted_transactions: int
    existing_identical_transactions: int
    conflicting_events: int
    inserted_lineage: int
    duplicate_lineage: int
    skipped_stale_run_messages: int
    invalid_messages: int
    database_failures: int
    confirmed_offset_commits: int
    commit_errors: int
    timed_out: bool
    failed_fast: bool
    completed_target: bool
    persisted_event_ids: tuple[str, ...]
    errors: tuple[str, ...]

    def to_dict(self) -> dict[str, object]:
        data = asdict(self)
        data["persisted_event_ids"] = list(self.persisted_event_ids)
        data["errors"] = list(self.errors)
        return data


def persist_kafka_events(
    kafka_config: KafkaConfig,
    conn: Any,
    *,
    schema: str = DEFAULT_SCHEMA,
    max_events: int = 100,
    idle_timeout_seconds: float = 15.0,
    group_id: str = DEFAULT_PERSIST_GROUP_ID,
    auto_offset_reset: str = "earliest",
    filter_run_id: str | None = None,
    consumer: Any = None,
    monotonic_fn: Callable[[], float] = time.monotonic,
) -> PersistenceSummary:
    """Consume Kafka messages and atomically persist transactions + lineage before offset commit."""
    if isinstance(max_events, bool) or not isinstance(max_events, int) or max_events < 1:
        raise ValueError("max_events must be a positive integer (>= 1).")
    idle_timeout = validate_timeout_seconds(idle_timeout_seconds, "idle_timeout_seconds")
    validate_filter_group_safety(group_id, filter_run_id)
    ensure_connection_idle(conn)

    client = (
        consumer
        if consumer is not None
        else _create_consumer(kafka_config, group_id=group_id, auto_offset_reset=auto_offset_reset)
    )

    messages_received = 0
    validated_events = 0
    inserted_transactions = 0
    existing_identical_transactions = 0
    conflicting_events = 0
    inserted_lineage = 0
    duplicate_lineage = 0
    skipped_stale_run_messages = 0
    invalid_messages = 0
    database_failures = 0
    confirmed_offset_commits = 0
    commit_errors = 0
    timed_out = False
    failed_fast = False
    persisted_event_ids: list[str] = []
    errors: list[str] = []

    try:
        client.subscribe([kafka_config.topic])
        last_activity = monotonic_fn()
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
            messages_received += 1

            try:
                event = validate_consumed_payload(msg.value(), msg.key())
            except ValueError as exc:
                invalid_messages += 1
                failed_fast = True
                if len(errors) < 10:
                    errors.append(str(exc))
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
                confirmed_offset_commits += 1
                continue

            try:
                ensure_connection_idle(conn)
                partition_id = int(msg.partition())
                kafka_offset = int(msg.offset())
                topic_name = str(msg.topic() or kafka_config.topic)
                with conn.transaction():
                    outcome = persist_transaction_and_lineage(
                        conn,
                        event,
                        consumer_group=group_id,
                        topic=topic_name,
                        partition_id=partition_id,
                        kafka_offset=kafka_offset,
                    )
            except ConflictingPayloadError as exc:
                conflicting_events += 1
                failed_fast = True
                if len(errors) < 10:
                    errors.append(str(exc))
                break
            except Exception as exc:
                database_failures += 1
                failed_fast = True
                if len(errors) < 10:
                    errors.append(f"Database failure: {sanitize_db_error(exc)}")
                break

            if outcome.transaction_status == "inserted":
                inserted_transactions += 1
            else:
                existing_identical_transactions += 1

            if outcome.lineage_status == "inserted":
                inserted_lineage += 1
            else:
                duplicate_lineage += 1

            validated_events += 1
            persisted_event_ids.append(event.event_id)

            commit_err = _commit_message_sync(client, msg)
            if commit_err is not None:
                commit_errors += 1
                failed_fast = True
                if len(errors) < 10:
                    errors.append(commit_err)
                break
            confirmed_offset_commits += 1
    finally:
        client.close()

    completed_target = (
        (not failed_fast)
        and (validated_events == max_events)
        and (invalid_messages == 0)
        and (conflicting_events == 0)
        and (database_failures == 0)
        and (commit_errors == 0)
    )
    summary = PersistenceSummary(
        bootstrap_servers=kafka_config.bootstrap_servers,
        topic=kafka_config.topic,
        group_id=group_id,
        schema=schema,
        filter_run_id=filter_run_id,
        requested_max_events=max_events,
        messages_received=messages_received,
        validated_events=validated_events,
        inserted_transactions=inserted_transactions,
        existing_identical_transactions=existing_identical_transactions,
        conflicting_events=conflicting_events,
        inserted_lineage=inserted_lineage,
        duplicate_lineage=duplicate_lineage,
        skipped_stale_run_messages=skipped_stale_run_messages,
        invalid_messages=invalid_messages,
        database_failures=database_failures,
        confirmed_offset_commits=confirmed_offset_commits,
        commit_errors=commit_errors,
        timed_out=timed_out,
        failed_fast=failed_fast,
        completed_target=completed_target,
        persisted_event_ids=tuple(persisted_event_ids),
        errors=tuple(errors),
    )

    from datastack.metrics import write_cli_metric_snapshot

    write_cli_metric_snapshot(
        "kafka_persistence",
        {
            "group_id": group_id,
            "validated_events": validated_events,
            "inserted_transactions": inserted_transactions,
            "existing_identical_transactions": existing_identical_transactions,
            "conflicting_events": conflicting_events,
            "database_failures": database_failures,
            "completed_target": completed_target,
        },
    )
    return summary


def format_persistence_human(summary: PersistenceSummary) -> str:
    return "\n".join(
        [
            "DataStack Kafka-to-PostgreSQL Persistence Summary",
            f"  Topic / Group:           {summary.topic} / {summary.group_id}",
            f"  Schema:                  {summary.schema}",
            f"  Filter Run ID:           {summary.filter_run_id or 'none'}",
            f"  Requested Max:           {summary.requested_max_events}",
            f"  Messages Received:       {summary.messages_received}",
            f"  Validated Events:        {summary.validated_events}",
            f"  Inserted Transactions:   {summary.inserted_transactions}",
            f"  Existing Identical:      {summary.existing_identical_transactions}",
            f"  Conflicting Events:      {summary.conflicting_events}",
            f"  Inserted Lineage:        {summary.inserted_lineage}",
            f"  Duplicate Lineage:       {summary.duplicate_lineage}",
            f"  Skipped Stale Runs:      {summary.skipped_stale_run_messages}",
            f"  Invalid Messages:        {summary.invalid_messages}",
            f"  Database Failures:       {summary.database_failures}",
            f"  Confirmed Offset Commits:{summary.confirmed_offset_commits}",
            f"  Commit Errors:           {summary.commit_errors}",
            f"  Timed Out:               {summary.timed_out}",
            f"  Failed Fast:             {summary.failed_fast}",
            f"  Completed Target:        {summary.completed_target}",
        ]
    )


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="datastack.kafka_persistence",
        description="Consume Kafka inference events and persist atomically to PostgreSQL.",
    )
    parser.add_argument("--bootstrap-servers", default=DEFAULT_BOOTSTRAP_SERVERS)
    parser.add_argument("--topic", default=DEFAULT_TOPIC)
    parser.add_argument("--group-id", default=DEFAULT_PERSIST_GROUP_ID)
    parser.add_argument("--auto-offset-reset", choices=("earliest", "latest"), default="earliest")
    parser.add_argument("--schema", default=DEFAULT_SCHEMA)
    parser.add_argument("--max-events", type=int, default=100)
    parser.add_argument("--idle-timeout", type=float, default=15.0)
    parser.add_argument("--filter-run-id", default=None)
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_SECONDS)
    parser.add_argument("--format", choices=("human", "json"), default="human")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    conn = None
    try:
        validate_filter_group_safety(args.group_id, args.filter_run_id)
        kafka_config = KafkaConfig(
            bootstrap_servers=args.bootstrap_servers,
            topic=args.topic,
            group_id=args.group_id,
            timeout_seconds=args.timeout,
        )
        db_config = DatabaseConfig.from_env(schema=args.schema)
        conn = connect_db(db_config)
        summary = persist_kafka_events(
            kafka_config,
            conn,
            schema=args.schema,
            max_events=args.max_events,
            idle_timeout_seconds=args.idle_timeout,
            group_id=args.group_id,
            auto_offset_reset=args.auto_offset_reset,
            filter_run_id=args.filter_run_id,
        )
    except Exception as exc:
        if isinstance(exc, ManifestError):
            return _emit_kafka_error(exc, args.format, args.topic)
        if isinstance(exc, (ValueError, OSError, DatabaseError)) or _is_kafka_client_error(exc):
            return _emit_kafka_error(KafkaConfigError(sanitize_db_error(exc)), args.format, args.topic)
        raise
    finally:
        if conn is not None:
            conn.close()

    if args.format == "json":
        _safe_write_stream(json.dumps(summary.to_dict(), indent=2, ensure_ascii=True), sys.stdout)
    else:
        _safe_write_stream(format_persistence_human(summary), sys.stdout)
    return 0 if summary.completed_target else 1


if __name__ == "__main__":
    raise SystemExit(main())
