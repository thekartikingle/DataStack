"""Live PostgreSQL + Apache Kafka integration tests for Milestone 5.

Uses an isolated temporary schema (``it_m5_<hex>``) and unique Kafka consumer groups
so application data in ``public`` is never modified or deleted.
"""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest
from psycopg import sql

from datastack.contracts import V_FEATURE_COLUMNS, GroundTruthLabel, TransactionEvent, derive_event_id
from datastack.db import (
    ConflictingLineageError,
    ConflictingPayloadError,
    DatabaseConfig,
    DatabaseError,
    connect_db,
    persist_transaction_and_lineage,
    reconcile_database,
    run_migrations,
)
from datastack.manifest import EXPECTED_ULB_COLUMNS, compute_sha256
from datastack.kafka_config import KafkaConfig, ensure_topic_ready
from datastack.kafka_consumer import reconcile_event_identities
from datastack.kafka_persistence import persist_kafka_events
from datastack.kafka_producer import publish_replay_events
from datastack.label_import import import_labels_from_csv
from datastack.manifest import DEFAULT_DATASET_PATH
from datastack.replay import ReplayConfig


@pytest.mark.integration
def test_m5_end_to_end_postgres_kafka_lineage_and_labels() -> None:
    dataset_path = Path(DEFAULT_DATASET_PATH)
    if not dataset_path.exists():
        pytest.fail(f"Genuine dataset missing at {dataset_path}")

    test_schema = f"it_m5_{uuid.uuid4().hex[:10]}"
    base_cfg = DatabaseConfig.from_env()
    admin_conn = connect_db(base_cfg)
    conn = None
    try:
        with admin_conn.cursor() as cur:
            cur.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(test_schema)))
        admin_conn.commit()

        test_cfg = DatabaseConfig.from_env(schema=test_schema)
        conn = connect_db(test_cfg)

        # Migrations repeatability (001 + 002 + 003).
        m1 = run_migrations(conn)
        assert m1.applied_versions == (
            "001_initial_schema",
            "002_lineage_dataset_integrity",
            "003_least_privilege_roles",
        )
        m2 = run_migrations(conn)
        assert m2.applied_versions == ()
        assert m2.skipped_versions == (
            "001_initial_schema",
            "002_lineage_dataset_integrity",
            "003_least_privilege_roles",
        )

        # Ensure Kafka topic ready.
        kafka_cfg = KafkaConfig(bootstrap_servers="localhost:9092", timeout_seconds=10.0)
        ensure_topic_ready(kafka_cfg)

        # Publish 100 genuine historical transactions (Run 1).
        pub1 = publish_replay_events(
            dataset_path,
            ReplayConfig(unpaced=True, speed=None, max_events=100),
            kafka_cfg,
            ensure_topic=False,
        )
        assert pub1.acknowledged == 100

        group_id = f"datastack-m5-it-{uuid.uuid4().hex[:10]}"
        per1 = persist_kafka_events(
            kafka_cfg,
            conn,
            schema=test_schema,
            max_events=100,
            idle_timeout_seconds=15.0,
            group_id=group_id,
            filter_run_id=pub1.replay_run_id,
        )
        assert per1.completed_target is True
        assert per1.inserted_transactions == 100
        assert per1.existing_identical_transactions == 0
        assert per1.inserted_lineage == 100
        assert per1.confirmed_offset_commits == 100 + per1.skipped_stale_run_messages

        rec1 = reconcile_event_identities(pub1.acknowledged_event_ids, per1.persisted_event_ids)
        assert rec1.reconciled is True

        # Import genuine ground-truth labels offline (first 100 rows match persisted events).
        lbl1 = import_labels_from_csv(dataset_path, conn, schema=test_schema, max_rows=100)
        assert lbl1.completed is True
        assert lbl1.inserted_labels == 100
        assert lbl1.unmatched_skipped == 0

        # Idempotent repeated label import.
        lbl2 = import_labels_from_csv(dataset_path, conn, schema=test_schema, max_rows=100)
        assert lbl2.inserted_labels == 0
        assert lbl2.existing_identical_labels == 100

        # Replay the same 100 genuine transactions in a NEW run (Run 2).
        pub2 = publish_replay_events(
            dataset_path,
            ReplayConfig(unpaced=True, speed=None, max_events=100),
            kafka_cfg,
            ensure_topic=False,
        )
        per2 = persist_kafka_events(
            kafka_cfg,
            conn,
            schema=test_schema,
            max_events=100,
            idle_timeout_seconds=15.0,
            group_id=group_id,
            filter_run_id=pub2.replay_run_id,
        )
        assert per2.completed_target is True
        assert per2.inserted_transactions == 0
        assert per2.existing_identical_transactions == 100
        assert per2.inserted_lineage == 100

        db_report = reconcile_database(conn, replay_run_id=pub2.replay_run_id)
        assert db_report.transactions == 100
        assert db_report.transaction_labels == 100
        assert db_report.unlabeled_transactions == 0
        assert db_report.kafka_ingestion_lineage == 200
        assert db_report.run_unique_events == 100
        assert db_report.run_lineage_observations == 100

        # Verify conflicting payload with existing event_id fails and leaves canonical row untouched.
        with conn.cursor() as cur:
            cur.execute("SELECT event_id, dataset_sha256, source_row_id, time_seconds, amount FROM transactions ORDER BY source_row_id LIMIT 1")
            eid, dsha, row_id, ts, amt = cur.fetchone()
        conflicting = TransactionEvent(
            schema_version="1.0",
            dataset_sha256=dsha,
            source_row_id=row_id,
            event_id=eid,
            time_seconds=ts,
            amount=amt + 1.0,
            v_features={col: 0.0 for col in V_FEATURE_COLUMNS},
            replay_run_id="replay-conflict-check",
            processing_timestamp_utc="2026-12-30T04:00:00+00:00",
        )
        with pytest.raises(ConflictingPayloadError):
            with conn.transaction():
                persist_transaction_and_lineage(
                    conn,
                    conflicting,
                    consumer_group="conflict-test",
                    topic="datastack.transactions.v1",
                    partition_id=0,
                    kafka_offset=999999,
                )
        assert reconcile_database(conn).kafka_ingestion_lineage == 200
    finally:
        if conn is not None:
            conn.close()
        with admin_conn.cursor() as cur:
            cur.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(test_schema)))
        admin_conn.commit()
        admin_conn.close()


@pytest.mark.integration
def test_m5_real_postgres_visibility_before_kafka_commit_and_label_rollback(tmp_path: Path) -> None:
    """Prove with real PostgreSQL that:
    1. Open outer transactions are rejected (no accidental savepoint hiding uncommitted writes).
    2. A separate DB connection sees committed rows *before* Kafka consumer.commit() executes.
    3. Conflicting labels roll back atomically and report inserted_labels=0.
    4. DB composite FK rejects lineage mixing an event from dataset A with a run from dataset B.
    """
    from types import SimpleNamespace
    from datastack.kafka_producer import serialize_inference_event

    test_schema = f"it_m5_vis_{uuid.uuid4().hex[:10]}"
    base_cfg = DatabaseConfig.from_env()
    admin_conn = connect_db(base_cfg)
    conn = None
    observer_conn = None
    try:
        with admin_conn.cursor() as cur:
            cur.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(test_schema)))
        admin_conn.commit()

        test_cfg = DatabaseConfig.from_env(schema=test_schema)
        conn = connect_db(test_cfg)
        observer_conn = connect_db(test_cfg)
        run_migrations(conn)

        # 1. Reject open outer transaction on migrations & persistence.
        with conn.cursor() as cur:
            cur.execute("SELECT 1")
        with pytest.raises(DatabaseError, match="IDLE"):
            run_migrations(conn)
        conn.rollback()

        # 2. Separate connection observes persisted row BEFORE Kafka commit runs.
        sha_a = "a" * 64
        ev = TransactionEvent(
            schema_version="1.0",
            dataset_sha256=sha_a,
            source_row_id=1,
            event_id=derive_event_id(sha_a, 1),
            time_seconds=0.0,
            amount=10.0,
            v_features={col: 0.0 for col in V_FEATURE_COLUMNS},
            replay_run_id="replay-vis-1",
            processing_timestamp_utc="2026-12-30T05:00:00+00:00",
        )
        k, v = serialize_inference_event(ev)
        seen_before_commit: dict[str, int] = {}

        class _CheckingConsumer:
            def __init__(self) -> None:
                self._msgs = [
                    SimpleNamespace(
                        value=lambda: v,
                        key=lambda: k,
                        partition=lambda: 0,
                        offset=lambda: 42,
                        topic=lambda: "datastack.transactions.v1",
                        error=lambda: None,
                    )
                ]
                self.closed = False

            def subscribe(self, topics: list[str]) -> None:
                return None

            def poll(self, timeout: float = 1.0) -> object:
                return self._msgs.pop(0) if self._msgs else None

            def commit(self, message: object, asynchronous: bool = False) -> list[object]:
                # Separate connection must see committed transaction & lineage NOW.
                with observer_conn.cursor() as o_cur:
                    o_cur.execute("SELECT COUNT(*) FROM transactions WHERE event_id = %s", (ev.event_id,))
                    seen_before_commit["tx"] = int(o_cur.fetchone()[0])
                    o_cur.execute("SELECT COUNT(*) FROM kafka_ingestion_lineage WHERE event_id = %s", (ev.event_id,))
                    seen_before_commit["lineage"] = int(o_cur.fetchone()[0])
                observer_conn.commit()
                return [SimpleNamespace(partition=0, error=None)]

            def close(self) -> None:
                self.closed = True

        summary = persist_kafka_events(
            KafkaConfig(),
            conn,
            schema=test_schema,
            max_events=1,
            group_id="datastack-m5-it-vis",
            consumer=_CheckingConsumer(),
        )
        assert summary.completed_target is True
        assert seen_before_commit == {"tx": 1, "lineage": 1}

        # 3. Label import rollback accounting on conflict (using isolated synthetic CSV).
        ev2 = TransactionEvent(
            schema_version="1.0",
            dataset_sha256=sha_a,
            source_row_id=2,
            event_id=derive_event_id(sha_a, 2),
            time_seconds=1.0,
            amount=20.0,
            v_features={col: 0.0 for col in V_FEATURE_COLUMNS},
            replay_run_id="replay-vis-1",
            processing_timestamp_utc="2026-12-30T05:00:01+00:00",
        )
        with conn.transaction():
            persist_transaction_and_lineage(
                conn, ev2, consumer_group="g", topic="t", partition_id=0, kafka_offset=1
            )
            from datastack.db import import_ground_truth_label
            import_ground_truth_label(conn, GroundTruthLabel("1.0", ev2.event_id, sha_a, 2, 1))

        synth_csv = tmp_path / "label_rollback.csv"
        header = ",".join(EXPECTED_ULB_COLUMNS)
        r1 = ",".join(["0.0", *(["0.0"] * 28), "10.0", "0"])  # would insert
        r2 = ",".join(["1.0", *(["0.0"] * 28), "20.0", "0"])  # conflicts with stored label=1
        synth_csv.write_text(f"{header}\n{r1}\n{r2}\n", encoding="utf-8", newline="")
        # Re-use real sha_a only if expected_sha matches file sha; test conflict directly:
        csv_sha = compute_sha256(synth_csv)
        ev_c1 = TransactionEvent("1.0", csv_sha, 1, derive_event_id(csv_sha, 1), 0.0, 10.0, {c: 0.0 for c in V_FEATURE_COLUMNS}, "replay-c", "2026-12-30T05:00:00+00:00")
        ev_c2 = TransactionEvent("1.0", csv_sha, 2, derive_event_id(csv_sha, 2), 1.0, 20.0, {c: 0.0 for c in V_FEATURE_COLUMNS}, "replay-c", "2026-12-30T05:00:01+00:00")
        with conn.transaction():
            persist_transaction_and_lineage(conn, ev_c1, consumer_group="gc", topic="t", partition_id=0, kafka_offset=10)
            persist_transaction_and_lineage(conn, ev_c2, consumer_group="gc", topic="t", partition_id=0, kafka_offset=11)
            import_ground_truth_label(conn, GroundTruthLabel("1.0", ev_c2.event_id, csv_sha, 2, 1))

        lbl_res = import_labels_from_csv(synth_csv, conn, expected_sha256=csv_sha, schema=test_schema)
        assert lbl_res.rolled_back is True
        assert lbl_res.attempted_inserts == 1
        assert lbl_res.inserted_labels == 0
        assert lbl_res.conflicting_labels == 1
        assert lbl_res.completed is False
        with observer_conn.cursor() as o_cur:
            o_cur.execute("SELECT COUNT(*) FROM transaction_labels WHERE event_id = %s", (ev_c1.event_id,))
            assert int(o_cur.fetchone()[0]) == 0
        observer_conn.commit()

        # 4. Lineage conflict detection on real PostgreSQL.
        with pytest.raises(ConflictingLineageError):
            with conn.transaction():
                persist_transaction_and_lineage(
                    conn,
                    TransactionEvent("1.0", csv_sha, 1, ev_c1.event_id, 0.0, 10.0, {c: 0.0 for c in V_FEATURE_COLUMNS}, "replay-c", "2026-12-30T06:00:00+00:00"),
                    consumer_group="gc",
                    topic="t",
                    partition_id=0,
                    kafka_offset=10,
                )

        # 5. Composite FK rejects reusing replay_run_id with a different dataset_sha256.
        with pytest.raises(ConflictingPayloadError):
            with conn.transaction():
                persist_transaction_and_lineage(
                    conn,
                    TransactionEvent("1.0", sha_a, 1, ev.event_id, 0.0, 10.0, {c: 0.0 for c in V_FEATURE_COLUMNS}, "replay-c", "2026-12-30T05:00:00+00:00"),
                    consumer_group="gc2",
                    topic="t",
                    partition_id=0,
                    kafka_offset=20,
                )
    finally:
        if observer_conn is not None:
            observer_conn.close()
        if conn is not None:
            conn.close()
        with admin_conn.cursor() as cur:
            cur.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(test_schema)))
        admin_conn.commit()
        admin_conn.close()
