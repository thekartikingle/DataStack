"""Integration tests requiring a running local Apache Kafka broker (Docker Compose).

Marked with ``@pytest.mark.integration`` so ordinary unit test runs do not require Docker.
Uses the genuine local ULB / Worldline dataset (data/raw/creditcard.csv) for end-to-end
100-event replay verification with an isolated consumer group, run-aware filtering, and
order-independent reconciliation of complete event identity collections.
"""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest

from datastack.kafka_config import KafkaConfig, KafkaConfigError, ensure_topic_ready
from datastack.kafka_consumer import consume_and_validate_events, reconcile_event_identities
from datastack.kafka_producer import publish_replay_events
from datastack.manifest import DEFAULT_DATASET_PATH
from datastack.replay import ReplayConfig


@pytest.mark.integration
def test_kafka_roundtrip_100_genuine_transactions() -> None:
    dataset_path = Path(DEFAULT_DATASET_PATH)
    if not dataset_path.exists():
        pytest.fail(f"Genuine dataset missing at {dataset_path}")

    kafka_cfg = KafkaConfig(bootstrap_servers="localhost:9092", timeout_seconds=10.0)
    try:
        topic_status = ensure_topic_ready(kafka_cfg)
    except KafkaConfigError as exc:
        pytest.fail(f"Local Kafka broker unavailable at {kafka_cfg.bootstrap_servers}: {exc}")

    assert topic_status.partitions == 3
    assert topic_status.replication_factor == 1

    pub_summary = publish_replay_events(
        dataset_path,
        ReplayConfig(unpaced=True, speed=None, max_events=100),
        kafka_cfg,
        ensure_topic=False,
    )
    assert pub_summary.attempted == 100
    assert pub_summary.acknowledged == 100
    assert pub_summary.failed == 0
    assert pub_summary.remaining_unflushed == 0
    assert pub_summary.reconciled is True
    assert len(set(pub_summary.acknowledged_event_ids)) == 100

    isolated_group = f"datastack-it-{uuid.uuid4().hex[:12]}"
    con_summary = consume_and_validate_events(
        kafka_cfg,
        max_events=100,
        idle_timeout_seconds=15.0,
        group_id=isolated_group,
        auto_offset_reset="earliest",
        filter_run_id=pub_summary.replay_run_id,
    )

    assert con_summary.completed_target is True
    assert con_summary.validated_events == 100
    assert con_summary.unique_validated_events == 100
    assert con_summary.duplicate_event_ids == ()
    assert con_summary.invalid_messages == 0
    assert con_summary.commit_errors == 0
    assert con_summary.committed_offsets == 100 + con_summary.skipped_stale_run_messages

    reconciliation = reconcile_event_identities(
        pub_summary.acknowledged_event_ids,
        con_summary.validated_event_ids,
    )
    assert reconciliation.reconciled is True
    assert reconciliation.unique_expected_count == 100
    assert reconciliation.unique_consumed_count == 100
    assert reconciliation.missing_event_ids == ()
    assert reconciliation.unexpected_event_ids == ()
