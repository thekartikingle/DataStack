"""Unit tests for DataStack M5 PostgreSQL config, migrations, repository, and persistence consumer.

Uses isolated fakes and synthetic unit-test fixtures only — no Docker services required
and distinct from genuine ULB / Worldline dataset verification.
"""

from __future__ import annotations

import json
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from datastack.contracts import (
    V_FEATURE_COLUMNS,
    GroundTruthLabel,
    TransactionEvent,
    derive_event_id,
)
from datastack.db import (
    ConflictingLabelError,
    ConflictingLineageError,
    ConflictingPayloadError,
    DatabaseConfig,
    DatabaseConfigError,
    MigrationIntegrityError,
    import_ground_truth_label,
    persist_transaction_and_lineage,
    run_migrations,
    sanitize_db_error,
    validate_schema_name,
)
from datastack.kafka_config import KafkaConfig, KafkaConfigError
from datastack.kafka_persistence import (
    DEFAULT_PERSIST_GROUP_ID,
    persist_kafka_events,
    validate_filter_group_safety,
)
from datastack.kafka_producer import serialize_inference_event


def _make_event(sha: str = "a" * 64, row_id: int = 1, amount: float = 2.5, run_id: str = "replay-m5") -> TransactionEvent:
    return TransactionEvent(
        schema_version="1.0",
        dataset_sha256=sha,
        source_row_id=row_id,
        event_id=derive_event_id(sha, row_id),
        time_seconds=float(row_id),
        amount=amount,
        v_features={col: 0.0 for col in V_FEATURE_COLUMNS},
        replay_run_id=run_id,
        processing_timestamp_utc="2026-12-30T04:00:00+00:00",
    )


class _FakeTxConn:
    """Tracks commit/rollback ordering and routes SQL calls to scripted handlers."""

    def __init__(self, *, fail_on_insert: bool = False) -> None:
        self.events: list[str] = []
        self.fail_on_insert = fail_on_insert
        self.migrations: dict[str, str] = {}
        self.transactions: dict[str, tuple[object, ...]] = {}
        self.replay_runs: dict[str, str] = {}
        self.lineage: set[tuple[object, ...]] = set()
        self._lineage_rows: dict[tuple[object, ...], tuple[object, ...]] = {}
        self.labels: dict[str, tuple[object, ...]] = {}
        self._last_result: list[tuple[Any, ...]] = []
        self._snapshot: Any = None

    @contextmanager
    def transaction(self) -> Any:
        self.events.append("db_begin")
        self._snapshot = (
            dict(self.transactions),
            dict(self.replay_runs),
            set(self.lineage),
            dict(self._lineage_rows),
            dict(self.labels),
            dict(self.migrations),
        )
        try:
            yield
        except Exception:
            (
                self.transactions,
                self.replay_runs,
                self.lineage,
                self._lineage_rows,
                self.labels,
                self.migrations,
            ) = self._snapshot
            self.events.append("db_rollback")
            raise
        else:
            self.events.append("db_commit")

    def cursor(self) -> "_FakeCursor":
        return _FakeCursor(self)


class _FakeCursor:
    def __init__(self, conn: _FakeTxConn) -> None:
        self.conn = conn

    def __enter__(self) -> "_FakeCursor":
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> None:
        s = " ".join(sql.split())
        self.conn._last_result = []
        if "SELECT version, checksum_sha256 FROM schema_migrations" in s:
            self.conn._last_result = sorted(self.conn.migrations.items())
        elif "INSERT INTO schema_migrations" in s:
            self.conn.migrations[params[0]] = params[1]
        elif "INSERT INTO transactions" in s:
            if self.conn.fail_on_insert:
                raise RuntimeError("Simulated DB write failure")
            eid = params[0]
            if eid not in self.conn.transactions:
                self.conn.transactions[eid] = params
                self.conn._last_result = [(eid,)]
        elif "SELECT event_id, dataset_sha256" in s and "FROM transactions WHERE event_id" in s:
            row = self.conn.transactions.get(params[0])
            self.conn._last_result = [row] if row is not None else []
        elif "INSERT INTO kafka_ingestion_lineage" in s:
            key = (params[4], params[5], params[6], params[3])
            if key not in self.conn.lineage:
                self.conn.lineage.add(key)
                self.conn._lineage_rows[key] = (params[0], params[1], params[2], params[7])
                self.conn._last_result = [(1,)]
        elif "FROM kafka_ingestion_lineage WHERE topic" in s:
            key = (params[0], params[1], params[2], params[3])
            row = self.conn._lineage_rows.get(key)
            self.conn._last_result = [row] if row is not None else []
        elif "INSERT INTO replay_runs" in s:
            run_id, sha = params[0], params[1]
            if run_id not in self.conn.replay_runs:
                self.conn.replay_runs[run_id] = sha
                self.conn._last_result = [(run_id,)]
        elif "SELECT dataset_sha256 FROM replay_runs WHERE replay_run_id" in s:
            sha = self.conn.replay_runs.get(params[0])
            self.conn._last_result = [(sha,)] if sha is not None else []
        elif "SELECT event_id FROM transactions WHERE event_id" in s:
            row = self.conn.transactions.get(params[0])
            if row is not None and row[1] == params[1] and row[2] == params[2]:
                self.conn._last_result = [(params[0],)]
        elif "INSERT INTO transaction_labels" in s:
            eid = params[0]
            if eid not in self.conn.labels:
                self.conn.labels[eid] = (params[1], params[2], params[3], params[4])
                self.conn._last_result = [(eid,)]
        elif "FROM transaction_labels WHERE event_id" in s:
            row = self.conn.labels.get(params[0])
            self.conn._last_result = [row] if row is not None else []

    def fetchone(self) -> tuple[Any, ...] | None:
        return self.conn._last_result[0] if self.conn._last_result else None

    def fetchall(self) -> list[tuple[Any, ...]]:
        return list(self.conn._last_result)


class _FakeKafkaMessage:
    def __init__(self, value: bytes, key: bytes, *, partition: int = 0, offset: int = 0, topic: str = "datastack.transactions.v1") -> None:
        self._value = value
        self._key = key
        self._partition = partition
        self._offset = offset
        self._topic = topic

    def value(self) -> bytes:
        return self._value

    def key(self) -> bytes:
        return self._key

    def partition(self) -> int:
        return self._partition

    def offset(self) -> int:
        return self._offset

    def topic(self) -> str:
        return self._topic

    def error(self) -> None:
        return None


class _FakeConsumer:
    def __init__(self, messages: list[_FakeKafkaMessage], events_log: list[str], *, commit_tp_error: object = None) -> None:
        self._messages = list(messages)
        self.events_log = events_log
        self.commit_tp_error = commit_tp_error
        self.committed: list[_FakeKafkaMessage] = []
        self.closed = False

    def subscribe(self, topics: list[str]) -> None:
        return None

    def poll(self, timeout: float = 1.0) -> _FakeKafkaMessage | None:
        return self._messages.pop(0) if self._messages else None

    def commit(self, message: _FakeKafkaMessage, asynchronous: bool = False) -> list[object]:
        assert asynchronous is False
        self.events_log.append("kafka_commit_attempt")
        if self.commit_tp_error is not None:
            return [SimpleNamespace(partition=message.partition(), error=self.commit_tp_error)]
        self.committed.append(message)
        self.events_log.append("kafka_commit_ok")
        return [SimpleNamespace(partition=message.partition(), error=None)]

    def close(self) -> None:
        self.closed = True


def test_database_config_validation_and_password_redaction() -> None:
    cfg = DatabaseConfig(
        host="127.0.0.1",
        port=5433,
        dbname="datastack",
        user="datastack_app",
        password="super-secret-value",
    )
    assert "super-secret-value" not in repr(cfg)
    assert "password" not in cfg.to_safe_dict()

    with pytest.raises(DatabaseConfigError):
        validate_schema_name("bad-schema; DROP TABLE x")

    for bad_env in (
        {"POSTGRES_HOST": "", "POSTGRES_DB": "d", "POSTGRES_USER": "u", "POSTGRES_PASSWORD": "p"},
        {"POSTGRES_HOST": "127.0.0.1", "POSTGRES_PORT": "99999", "POSTGRES_DB": "d", "POSTGRES_USER": "u", "POSTGRES_PASSWORD": "p"},
        {"POSTGRES_HOST": "127.0.0.1", "POSTGRES_PORT": "5433", "POSTGRES_DB": "d", "POSTGRES_USER": "u", "POSTGRES_PASSWORD": ""},
        {"POSTGRES_HOST": "127.0.0.1", "POSTGRES_PORT": "5433", "POSTGRES_DB": "d", "POSTGRES_USER": "u", "POSTGRES_PASSWORD": "p", "POSTGRES_STATEMENT_TIMEOUT_MS": "50"},
    ):
        with pytest.raises(DatabaseConfigError):
            DatabaseConfig.from_env(bad_env, env_path=None)


def test_migrations_apply_repeatably_and_detect_modified_checksum(tmp_path: Path) -> None:
    mig_file = tmp_path / "001_test.sql"
    mig_file.write_text("CREATE TABLE sample (id INT);", encoding="utf-8")
    conn = _FakeTxConn()

    res1 = run_migrations(conn, migrations_dir=tmp_path)
    assert res1.applied_versions == ("001_test",)
    assert res1.skipped_versions == ()

    res2 = run_migrations(conn, migrations_dir=tmp_path)
    assert res2.applied_versions == ()
    assert res2.skipped_versions == ("001_test",)

    mig_file.write_text("CREATE TABLE sample (id BIGINT);", encoding="utf-8")
    with pytest.raises(MigrationIntegrityError, match="checksum mismatch"):
        run_migrations(conn, migrations_dir=tmp_path)


def test_persist_idempotency_conflict_and_labels() -> None:
    conn = _FakeTxConn()
    ev = _make_event(row_id=1, amount=5.0)
    ev_same = _make_event(row_id=1, amount=5.0, run_id="replay-2")
    ev_conflict = _make_event(row_id=1, amount=99.0, run_id="replay-3")

    o1 = persist_transaction_and_lineage(
        conn, ev, consumer_group="g", topic="t", partition_id=0, kafka_offset=10
    )
    assert o1.transaction_status == "inserted"
    assert o1.lineage_status == "inserted"

    # Identical redelivery (same topic/partition/offset/group) is fully idempotent.
    o_redeliv = persist_transaction_and_lineage(
        conn, ev, consumer_group="g", topic="t", partition_id=0, kafka_offset=10
    )
    assert o_redeliv.transaction_status == "existing_identical"
    assert o_redeliv.lineage_status == "existing_duplicate"

    # Replayed in a new run (new offset): canonical stays existing_identical, lineage inserts.
    o_replay = persist_transaction_and_lineage(
        conn, ev_same, consumer_group="g", topic="t", partition_id=0, kafka_offset=11
    )
    assert o_replay.transaction_status == "existing_identical"
    assert o_replay.lineage_status == "inserted"

    with pytest.raises(ConflictingPayloadError, match="Amount"):
        persist_transaction_and_lineage(
            conn, ev_conflict, consumer_group="g", topic="t", partition_id=0, kafka_offset=12
        )

    # Label handling: unmatched, insert, identical, conflict.
    unmatched = GroundTruthLabel("1.0", derive_event_id("a" * 64, 99), "a" * 64, 99, 0)
    assert import_ground_truth_label(conn, unmatched) == "unmatched"

    gt_ok = GroundTruthLabel("1.0", ev.event_id, ev.dataset_sha256, ev.source_row_id, 1)
    assert import_ground_truth_label(conn, gt_ok) == "inserted"
    assert import_ground_truth_label(conn, gt_ok) == "existing_identical"

    gt_bad = GroundTruthLabel("1.0", ev.event_id, ev.dataset_sha256, ev.source_row_id, 0)
    with pytest.raises(ConflictingLabelError):
        import_ground_truth_label(conn, gt_bad)


def test_persistence_consumer_commits_db_before_kafka_offset() -> None:
    conn = _FakeTxConn()
    ev = _make_event()
    k, v = serialize_inference_event(ev)
    consumer = _FakeConsumer([_FakeKafkaMessage(v, k, offset=0)], conn.events)

    summary = persist_kafka_events(KafkaConfig(), conn, max_events=1, consumer=consumer)

    assert consumer.closed is True
    assert summary.completed_target is True
    assert summary.inserted_transactions == 1
    assert summary.inserted_lineage == 1
    assert summary.confirmed_offset_commits == 1
    assert conn.events == ["db_begin", "db_commit", "kafka_commit_attempt", "kafka_commit_ok"]


def test_persistence_consumer_db_failure_rolls_back_and_skips_kafka_commit() -> None:
    conn = _FakeTxConn(fail_on_insert=True)
    ev = _make_event()
    k, v = serialize_inference_event(ev)
    consumer = _FakeConsumer([_FakeKafkaMessage(v, k, offset=0)], conn.events)

    summary = persist_kafka_events(KafkaConfig(), conn, max_events=1, consumer=consumer)

    assert consumer.closed is True
    assert summary.database_failures == 1
    assert summary.confirmed_offset_commits == 0
    assert summary.failed_fast is True
    assert summary.completed_target is False
    assert conn.events == ["db_begin", "db_rollback"]
    assert consumer.committed == []


def test_persistence_consumer_kafka_commit_failure_preserves_db_and_allows_redelivery() -> None:
    conn = _FakeTxConn()
    ev = _make_event()
    k, v = serialize_inference_event(ev)
    msg = _FakeKafkaMessage(v, k, offset=7)

    c_fail = _FakeConsumer([msg], conn.events, commit_tp_error="BROKER_NOT_AVAILABLE")
    s1 = persist_kafka_events(KafkaConfig(), conn, max_events=1, consumer=c_fail)
    assert s1.commit_errors == 1
    assert s1.confirmed_offset_commits == 0
    assert s1.completed_target is False
    assert len(conn.transactions) == 1
    assert len(conn.lineage) == 1


def test_filtered_consumption_rejected_on_default_or_non_isolated_group() -> None:
    with pytest.raises(KafkaConfigError, match="forbidden"):
        validate_filter_group_safety(DEFAULT_PERSIST_GROUP_ID, "replay-123")
    with pytest.raises(KafkaConfigError, match="isolated verification group"):
        validate_filter_group_safety("some-other-group", "replay-123")
    # Allowed on explicitly isolated verification prefixes.
    validate_filter_group_safety("datastack-verify-abc", "replay-123")
    validate_filter_group_safety("datastack-m5-it-abc", "replay-123")
    # Normal unfiltered persistence allowed on default group.
    validate_filter_group_safety(DEFAULT_PERSIST_GROUP_ID, None)


def test_lineage_conflict_and_replay_run_dataset_conflict_rejected() -> None:
    conn = _FakeTxConn()
    ev = _make_event(sha="a" * 64, row_id=1, run_id="replay-r1")
    persist_transaction_and_lineage(
        conn, ev, consumer_group="g", topic="t", partition_id=0, kafka_offset=5
    )

    # Same Kafka coordinate with a different processing_timestamp_utc must fail.
    ev_diff_ts = TransactionEvent(
        schema_version="1.0",
        dataset_sha256=ev.dataset_sha256,
        source_row_id=ev.source_row_id,
        event_id=ev.event_id,
        time_seconds=ev.time_seconds,
        amount=ev.amount,
        v_features=ev.v_features,
        replay_run_id="replay-r1",
        processing_timestamp_utc="2026-12-30T09:99:00+00:00".replace("99", "59"),
    )
    with pytest.raises(ConflictingLineageError, match="Conflicting Kafka lineage"):
        persist_transaction_and_lineage(
            conn, ev_diff_ts, consumer_group="g", topic="t", partition_id=0, kafka_offset=5
        )

    # Reusing replay_run_id with a different dataset SHA-256 must fail.
    ev_other_ds = _make_event(sha="b" * 64, row_id=1, run_id="replay-r1")
    with pytest.raises(ConflictingPayloadError, match="different dataset checksum"):
        persist_transaction_and_lineage(
            conn, ev_other_ds, consumer_group="g", topic="t", partition_id=0, kafka_offset=6
        )


def test_missing_previously_applied_migration_raises_integrity_error(tmp_path: Path) -> None:
    mig_file = tmp_path / "001_test.sql"
    mig_file.write_text("CREATE TABLE sample (id INT);", encoding="utf-8")
    conn = _FakeTxConn()
    run_migrations(conn, migrations_dir=tmp_path)

    mig_file.unlink()
    with pytest.raises(MigrationIntegrityError, match="missing"):
        run_migrations(conn, migrations_dir=tmp_path)


def test_consumer_closes_on_subscribe_failure() -> None:
    conn = _FakeTxConn()

    class _BoomConsumer:
        def __init__(self) -> None:
            self.closed = False

        def subscribe(self, topics: list[str]) -> None:
            raise RuntimeError("Subscribe failed")

        def close(self) -> None:
            self.closed = True

    boom = _BoomConsumer()
    with pytest.raises(RuntimeError, match="Subscribe failed"):
        persist_kafka_events(KafkaConfig(), conn, max_events=1, consumer=boom)
    assert boom.closed is True


def test_sanitize_db_error_redacts_secret_and_drops_detail_lines() -> None:
    exc = RuntimeError("auth failed for secret123\nDETAIL: Key (amount)=(999.99) already exists")
    sanitized = sanitize_db_error(exc, secret="secret123")
    assert "secret123" not in sanitized
    assert "999.99" not in sanitized
    assert "***REDACTED***" in sanitized

    # Safe redelivery of the exact same Kafka message: no duplicate tx or lineage.
    c_ok = _FakeConsumer([msg], conn.events)
    s2 = persist_kafka_events(KafkaConfig(), conn, max_events=1, consumer=c_ok)
    assert s2.completed_target is True
    assert s2.existing_identical_transactions == 1
    assert s2.duplicate_lineage == 1
    assert s2.confirmed_offset_commits == 1
    assert len(conn.transactions) == 1
    assert len(conn.lineage) == 1


def test_filtered_consumption_rejected_on_default_or_non_isolated_group() -> None:
    with pytest.raises(KafkaConfigError, match="forbidden"):
        validate_filter_group_safety(DEFAULT_PERSIST_GROUP_ID, "replay-123")
    with pytest.raises(KafkaConfigError, match="isolated verification group"):
        validate_filter_group_safety("some-other-group", "replay-123")
    # Allowed on explicitly isolated verification prefixes.
    validate_filter_group_safety("datastack-verify-abc", "replay-123")
    validate_filter_group_safety("datastack-m5-it-abc", "replay-123")
    # Normal unfiltered persistence allowed on default group.
    validate_filter_group_safety(DEFAULT_PERSIST_GROUP_ID, None)


def test_lineage_conflict_and_replay_run_dataset_conflict_rejected() -> None:
    conn = _FakeTxConn()
    ev = _make_event(sha="a" * 64, row_id=1, run_id="replay-r1")
    persist_transaction_and_lineage(
        conn, ev, consumer_group="g", topic="t", partition_id=0, kafka_offset=5
    )

    # Same Kafka coordinate with a different processing_timestamp_utc must fail.
    ev_diff_ts = TransactionEvent(
        schema_version="1.0",
        dataset_sha256=ev.dataset_sha256,
        source_row_id=ev.source_row_id,
        event_id=ev.event_id,
        time_seconds=ev.time_seconds,
        amount=ev.amount,
        v_features=ev.v_features,
        replay_run_id="replay-r1",
        processing_timestamp_utc="2026-12-30T09:99:00+00:00".replace("99", "59"),
    )
    with pytest.raises(ConflictingLineageError, match="Conflicting Kafka lineage"):
        persist_transaction_and_lineage(
            conn, ev_diff_ts, consumer_group="g", topic="t", partition_id=0, kafka_offset=5
        )

    # Reusing replay_run_id with a different dataset SHA-256 must fail.
    ev_other_ds = _make_event(sha="b" * 64, row_id=1, run_id="replay-r1")
    with pytest.raises(ConflictingPayloadError, match="different dataset checksum"):
        persist_transaction_and_lineage(
            conn, ev_other_ds, consumer_group="g", topic="t", partition_id=0, kafka_offset=6
        )


def test_missing_previously_applied_migration_raises_integrity_error(tmp_path: Path) -> None:
    mig_file = tmp_path / "001_test.sql"
    mig_file.write_text("CREATE TABLE sample (id INT);", encoding="utf-8")
    conn = _FakeTxConn()
    run_migrations(conn, migrations_dir=tmp_path)

    mig_file.unlink()
    with pytest.raises(MigrationIntegrityError, match="missing"):
        run_migrations(conn, migrations_dir=tmp_path)


def test_consumer_closes_on_subscribe_failure() -> None:
    conn = _FakeTxConn()

    class _BoomConsumer:
        def __init__(self) -> None:
            self.closed = False

        def subscribe(self, topics: list[str]) -> None:
            raise RuntimeError("Subscribe failed")

        def close(self) -> None:
            self.closed = True

    boom = _BoomConsumer()
    with pytest.raises(RuntimeError, match="Subscribe failed"):
        persist_kafka_events(KafkaConfig(), conn, max_events=1, consumer=boom)
    assert boom.closed is True


def test_sanitize_db_error_redacts_secret_and_drops_detail_lines() -> None:
    exc = RuntimeError("auth failed for secret123\nDETAIL: Key (amount)=(999.99) already exists")
    sanitized = sanitize_db_error(exc, secret="secret123")
    assert "secret123" not in sanitized
    assert "999.99" not in sanitized
    assert "***REDACTED***" in sanitized
