"""Unit tests for DataStack M4 Kafka configuration, producer, and consumer.

Uses isolated mocks and synthetic unit-test fixtures only — no Docker broker required
and completely distinct from genuine ULB / Worldline dataset replay integration tests.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from types import SimpleNamespace

import pytest

from datastack.contracts import V_FEATURE_COLUMNS, TransactionEvent, derive_event_id
from datastack.kafka_config import (
    DEFAULT_TOPIC,
    KafkaConfig,
    KafkaConfigError,
    KafkaDeliveryError,
    ensure_topic_ready,
    validate_timeout_seconds,
)
from datastack.kafka_consumer import (
    consume_and_validate_events,
    reconcile_event_identities,
    validate_consumed_payload,
)
from datastack.kafka_producer import publish_replay_events, serialize_inference_event
from datastack.manifest import EXPECTED_ULB_COLUMNS, compute_sha256
from datastack.replay import ReplayConfig


def _write_csv(path: Path, rows: list[list[str]]) -> Path:
    lines = [",".join(EXPECTED_ULB_COLUMNS)]
    lines.extend(",".join(row) for row in rows)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="")
    return path


def _row(time_s: str = "0.0", amount: str = "1.0", label: str = "0") -> list[str]:
    return [time_s, *(["0.0"] * 28), amount, label]


def _make_event(sha: str = "a" * 64, row_id: int = 1, run_id: str = "replay-test") -> TransactionEvent:
    return TransactionEvent(
        schema_version="1.0",
        dataset_sha256=sha,
        source_row_id=row_id,
        event_id=derive_event_id(sha, row_id),
        time_seconds=float(row_id),
        amount=2.5,
        v_features={col: 0.0 for col in V_FEATURE_COLUMNS},
        replay_run_id=run_id,
        processing_timestamp_utc="2026-12-29T12:00:00+00:00",
    )


class _FakeFuture:
    def __init__(self, error: Exception | None = None) -> None:
        self._error = error

    def result(self, timeout: float | None = None) -> None:
        if self._error is not None:
            raise self._error


class _FakeAdmin:
    def __init__(self, topics: dict[str, object], brokers: dict[int, str] | None = None) -> None:
        self.topics = topics
        self.brokers = brokers if brokers is not None else {1: "localhost:9092"}
        self.created_names: list[str] = []

    def list_topics(self, topic: str | None = None, timeout: float = 10.0) -> SimpleNamespace:
        if topic is not None:
            subset = {topic: self.topics[topic]} if topic in self.topics else {}
            return SimpleNamespace(brokers=self.brokers, topics=subset)
        return SimpleNamespace(brokers=self.brokers, topics=self.topics)

    def create_topics(self, new_topics: list[object], **kwargs: object) -> dict[str, _FakeFuture]:
        futures: dict[str, _FakeFuture] = {}
        for nt in new_topics:
            self.created_names.append(nt.topic)
            parts = {i: SimpleNamespace(replicas=[1] * nt.replication_factor) for i in range(nt.num_partitions)}
            self.topics[nt.topic] = SimpleNamespace(error=None, partitions=parts)
            futures[nt.topic] = _FakeFuture()
        return futures


class _FakeProducer:
    def __init__(
        self,
        *,
        fail_on: set[int] | None = None,
        buffer_error_once: bool = False,
        buffer_error_always: bool = False,
        remaining_on_flush: int = 0,
        interrupt_on: int | None = None,
        defer_callbacks_to_flush: bool = False,
    ) -> None:
        self.messages: list[tuple[str, bytes, bytes, object]] = []
        self.fail_on = fail_on or set()
        self.buffer_error_once = buffer_error_once
        self.buffer_error_always = buffer_error_always
        self.remaining_on_flush = remaining_on_flush
        self.interrupt_on = interrupt_on
        self.defer_callbacks_to_flush = defer_callbacks_to_flush
        self._pending_callbacks: list[tuple[object, object, object]] = []
        self.poll_calls = 0
        self.flush_calls = 0

    def produce(self, *, topic: str, key: bytes, value: bytes, on_delivery: object) -> None:
        idx = len(self.messages)
        if self.interrupt_on is not None and idx == self.interrupt_on:
            raise KeyboardInterrupt("Simulated interrupt")
        if self.buffer_error_always:
            raise BufferError("Local: Queue full")
        if self.buffer_error_once:
            self.buffer_error_once = False
            raise BufferError("Local: Queue full")
        self.messages.append((topic, key, value, on_delivery))
        err = "Broker delivery error" if idx in self.fail_on else None
        msg_obj = SimpleNamespace(topic=lambda: topic, key=lambda: key)
        if self.defer_callbacks_to_flush:
            self._pending_callbacks.append((on_delivery, err, msg_obj))
        else:
            on_delivery(err, msg_obj)  # type: ignore[operator]

    def poll(self, timeout: float) -> int:
        self.poll_calls += 1
        return 0

    def flush(self, timeout: float) -> int:
        self.flush_calls += 1
        while self._pending_callbacks:
            cb, err, msg_obj = self._pending_callbacks.pop(0)
            cb(err, msg_obj)  # type: ignore[operator]
        return self.remaining_on_flush


class _FakeMessage:
    def __init__(self, value: bytes | None, key: bytes | None, partition: int = 0, error: object = None) -> None:
        self._value = value
        self._key = key
        self._partition = partition
        self._error = error

    def value(self) -> bytes | None:
        return self._value

    def key(self) -> bytes | None:
        return self._key

    def partition(self) -> int:
        return self._partition

    def error(self) -> object:
        return self._error


class _FakeConsumer:
    def __init__(
        self,
        messages: list[_FakeMessage | None],
        *,
        commit_error: Exception | None = None,
        commit_tp_error: object = None,
    ) -> None:
        self._messages = list(messages)
        self.commit_error = commit_error
        self.commit_tp_error = commit_tp_error
        self.subscribed: list[str] = []
        self.committed: list[_FakeMessage] = []
        self.closed = False

    def subscribe(self, topics: list[str]) -> None:
        self.subscribed = list(topics)

    def poll(self, timeout: float = 1.0) -> _FakeMessage | None:
        if not self._messages:
            return None
        return self._messages.pop(0)

    def commit(self, message: _FakeMessage, asynchronous: bool = False) -> list[object]:
        assert asynchronous is False
        if self.commit_error is not None:
            raise self.commit_error
        if self.commit_tp_error is not None:
            return [SimpleNamespace(partition=message.partition(), error=self.commit_tp_error)]
        self.committed.append(message)
        return [SimpleNamespace(partition=message.partition(), error=None)]

    def close(self) -> None:
        self.closed = True


def test_kafka_config_validation_and_safe_defaults() -> None:
    cfg = KafkaConfig()
    assert cfg.topic == DEFAULT_TOPIC
    assert cfg.partitions == 3
    assert cfg.replication_factor == 1

    admin = cfg.admin_config()
    assert admin["broker.address.family"] == "v4"

    prod = cfg.producer_config()
    assert prod["enable.idempotence"] is True
    assert prod["acks"] == "all"
    assert prod["broker.address.family"] == "v4"

    cons = cfg.consumer_config(group_id="g1")
    assert cons["enable.auto.commit"] is False
    assert cons["enable.auto.offset.store"] is False
    assert cons["broker.address.family"] == "v4"
    assert cons["group.id"] == "g1"

    for bad in (
        {"bootstrap_servers": ""},
        {"topic": "bad topic!"},
        {"topic": ".."},
        {"partitions": 0},
        {"partitions": True},
        {"replication_factor": 0},
        {"group_id": "   "},
        {"timeout_seconds": 0},
        {"timeout_seconds": 0.1},
        {"timeout_seconds": 999.0},
        {"timeout_seconds": math.inf},
        {"timeout_seconds": math.nan},
        {"timeout_seconds": 10**400},
        {"timeout_seconds": True},
    ):
        with pytest.raises(KafkaConfigError):
            KafkaConfig(**bad)  # type: ignore[arg-type]

    with pytest.raises(KafkaConfigError):
        validate_timeout_seconds(0.5, "idle_timeout_seconds")


def test_ensure_topic_ready_creates_and_validates_config() -> None:
    cfg = KafkaConfig(topic="datastack.transactions.v1", partitions=3, replication_factor=1)
    admin = _FakeAdmin(topics={})
    factory = lambda c: SimpleNamespace(topic=c.topic, num_partitions=c.partitions, replication_factor=c.replication_factor)

    status = ensure_topic_ready(cfg, admin_client=admin, new_topic_factory=factory)
    assert status.created is True
    assert status.partitions == 3
    assert status.replication_factor == 1
    assert admin.created_names == [cfg.topic]

    bad_admin = _FakeAdmin(topics={cfg.topic: SimpleNamespace(error=None, partitions={0: SimpleNamespace(replicas=[1])})})
    with pytest.raises(KafkaConfigError, match="partition mismatch"):
        ensure_topic_ready(cfg, admin_client=bad_admin, new_topic_factory=factory)


def test_serialize_inference_event_uses_event_id_key_and_excludes_class() -> None:
    event = _make_event()
    key, value = serialize_inference_event(event)
    assert key.decode("utf-8") == event.event_id
    payload = json.loads(value.decode("utf-8"))
    assert "Class" not in payload
    assert payload["event_id"] == event.event_id


def test_producer_reconciles_callbacks_and_handles_backpressure(tmp_path: Path) -> None:
    csv_path = _write_csv(tmp_path / "isolated_prod.csv", rows=[_row("0.0"), _row("1.0")])
    sha = compute_sha256(csv_path)
    producer = _FakeProducer(buffer_error_once=True)
    sleeps: list[float] = []

    summary = publish_replay_events(
        csv_path,
        ReplayConfig(expected_sha256=sha, unpaced=True, speed=None),
        KafkaConfig(),
        producer=producer,
        ensure_topic=False,
        backpressure_sleep_fn=sleeps.append,
    )

    assert summary.attempted == 2
    assert summary.acknowledged == 2
    assert summary.failed == 0
    assert summary.remaining_unflushed == 0
    assert summary.queue_full_retries == 1
    assert summary.reconciled is True
    assert len(set(summary.acknowledged_event_ids)) == 2
    assert producer.flush_calls == 1
    assert len(sleeps) == 1


def test_producer_fails_on_delivery_failure_unflushed_and_incomplete_bounded_run(tmp_path: Path) -> None:
    csv_path = _write_csv(tmp_path / "isolated_prod_fail.csv", rows=[_row("0.0"), _row("1.0")])
    sha = compute_sha256(csv_path)

    with pytest.raises(KafkaDeliveryError, match="failed=1") as exc_fail:
        publish_replay_events(
            csv_path,
            ReplayConfig(expected_sha256=sha, unpaced=True, speed=None),
            KafkaConfig(),
            producer=_FakeProducer(fail_on={1}),
            ensure_topic=False,
        )
    assert exc_fail.value.summary.acknowledged == 1
    assert exc_fail.value.summary.failed == 1

    with pytest.raises(KafkaDeliveryError, match="remaining_unflushed=1"):
        publish_replay_events(
            csv_path,
            ReplayConfig(expected_sha256=sha, unpaced=True, speed=None),
            KafkaConfig(),
            producer=_FakeProducer(remaining_on_flush=1),
            ensure_topic=False,
        )

    # Bounded request of 5 events on a 2-row file must fail as incomplete.
    with pytest.raises(KafkaDeliveryError, match="requested_max_events=5"):
        publish_replay_events(
            csv_path,
            ReplayConfig(expected_sha256=sha, unpaced=True, speed=None, max_events=5),
            KafkaConfig(),
            producer=_FakeProducer(),
            ensure_topic=False,
        )


def test_producer_flushes_and_reports_partial_summary_on_interrupt_and_queue_exhaustion(tmp_path: Path) -> None:
    csv_path = _write_csv(tmp_path / "isolated_prod_interrupt.csv", rows=[_row("0.0"), _row("1.0")])
    sha = compute_sha256(csv_path)

    prod_interrupt = _FakeProducer(interrupt_on=1, defer_callbacks_to_flush=True)
    with pytest.raises(KafkaDeliveryError, match="interrupted") as exc_int:
        publish_replay_events(
            csv_path,
            ReplayConfig(expected_sha256=sha, unpaced=True, speed=None),
            KafkaConfig(),
            producer=prod_interrupt,
            ensure_topic=False,
        )
    assert prod_interrupt.flush_calls == 1
    assert exc_int.value.summary.interrupted is True
    assert exc_int.value.summary.attempted == 1
    assert exc_int.value.summary.acknowledged == 1

    prod_full = _FakeProducer(buffer_error_always=True)
    with pytest.raises(KafkaDeliveryError, match="Queue full|queue remained full") as exc_full:
        publish_replay_events(
            csv_path,
            ReplayConfig(expected_sha256=sha, unpaced=True, speed=None),
            KafkaConfig(),
            producer=prod_full,
            ensure_topic=False,
            max_poll_retries=2,
            backpressure_sleep_fn=lambda _: None,
        )
    assert prod_full.flush_calls == 1
    assert exc_full.value.summary.queue_full_retries == 3


def test_validate_consumed_payload_requires_key_and_rejects_duplicate_json_keys_and_labels() -> None:
    event = _make_event()
    key, value = serialize_inference_event(event)
    parsed = validate_consumed_payload(value, key)
    assert parsed.event_id == event.event_id

    with pytest.raises(ValueError, match="key is required"):
        validate_consumed_payload(value, None)

    with pytest.raises(ValueError, match="non-empty"):
        validate_consumed_payload(value, b"")

    dup_json = ('{"event_id":"x","event_id":"y"}').encode("utf-8")
    with pytest.raises(ValueError, match="Duplicate JSON key"):
        validate_consumed_payload(dup_json, key)

    leaked_dict = json.loads(value.decode("utf-8"))
    leaked_dict["Class"] = 1
    with pytest.raises(ValueError, match="Forbidden ground-truth"):
        validate_consumed_payload(json.dumps(leaked_dict).encode("utf-8"), key)

    with pytest.raises(ValueError, match="key does not match"):
        validate_consumed_payload(value, b"wrong-key")


def test_consumer_fails_fast_on_invalid_message_without_committing_later_offsets() -> None:
    ev_stale = _make_event(row_id=1, run_id="replay-old")
    ev_curr = _make_event(row_id=2, run_id="replay-new")
    k_stale, v_stale = serialize_inference_event(ev_stale)
    k_curr, v_curr = serialize_inference_event(ev_curr)
    stale_msg = _FakeMessage(v_stale, k_stale, partition=0)
    bad_msg = _FakeMessage(b"{not-json", b"bad-key", partition=0)
    curr_msg = _FakeMessage(v_curr, k_curr, partition=0)

    consumer = _FakeConsumer([stale_msg, bad_msg, curr_msg])
    summary = consume_and_validate_events(
        KafkaConfig(),
        max_events=1,
        idle_timeout_seconds=1.0,
        filter_run_id="replay-new",
        consumer=consumer,
    )

    assert consumer.closed is True
    assert summary.failed_fast is True
    assert summary.invalid_messages == 1
    assert summary.skipped_stale_run_messages == 1
    assert summary.validated_events == 0
    assert summary.committed_offsets == 1
    assert stale_msg in consumer.committed
    assert bad_msg not in consumer.committed
    assert curr_msg not in consumer.committed
    assert summary.completed_target is False


def test_consumer_detects_commit_errors_and_duplicate_run_events() -> None:
    ev_1 = _make_event(row_id=1, run_id="replay-dup")
    k1, v1 = serialize_inference_event(ev_1)

    c_err = _FakeConsumer([_FakeMessage(v1, k1)], commit_tp_error="OFFSET_OUT_OF_RANGE")
    sum_err = consume_and_validate_events(KafkaConfig(), max_events=1, consumer=c_err)
    assert sum_err.commit_errors == 1
    assert sum_err.committed_offsets == 0
    assert sum_err.failed_fast is True
    assert sum_err.completed_target is False

    c_dup = _FakeConsumer([_FakeMessage(v1, k1), _FakeMessage(v1, k1)])
    sum_dup = consume_and_validate_events(
        KafkaConfig(),
        max_events=2,
        filter_run_id="replay-dup",
        consumer=c_dup,
    )
    assert sum_dup.unique_validated_events == 1
    assert sum_dup.duplicate_event_ids == (ev_1.event_id,)
    assert sum_dup.failed_fast is True
    assert sum_dup.completed_target is False


def test_consumer_idle_timeout_reports_incomplete_and_closes() -> None:
    consumer = _FakeConsumer([None, None])
    ticks = iter([0.0, 0.5, 2.0])
    summary = consume_and_validate_events(
        KafkaConfig(),
        max_events=5,
        idle_timeout_seconds=1.0,
        consumer=consumer,
        monotonic_fn=lambda: next(ticks),
    )
    assert consumer.closed is True
    assert summary.timed_out is True
    assert summary.completed_target is False


def test_reconcile_event_identities_is_order_independent_and_detects_gaps_and_dups() -> None:
    ids = ["id-1", "id-2", "id-3"]
    ok = reconcile_event_identities(ids, ["id-3", "id-1", "id-2"])
    assert ok.reconciled is True

    bad = reconcile_event_identities(ids, ["id-1", "id-1", "id-9"])
    assert bad.reconciled is False
    assert bad.missing_event_ids == ("id-2", "id-3")
    assert bad.unexpected_event_ids == ("id-9",)
    assert bad.duplicate_consumed_event_ids == ("id-1",)
