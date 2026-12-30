-- DataStack Milestone 5 — Initial relational schema for persistence & data lineage.
-- Strict separation: inference-safe ``transactions`` never stores ``Class``;
-- ground-truth labels live exclusively in ``transaction_labels``.

CREATE TABLE IF NOT EXISTS schema_migrations (
    version TEXT PRIMARY KEY CHECK (length(btrim(version)) > 0),
    checksum_sha256 TEXT NOT NULL CHECK (checksum_sha256 ~ '^[0-9a-f]{64}$'),
    applied_at_utc TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS datasets (
    dataset_sha256 TEXT PRIMARY KEY CHECK (dataset_sha256 ~ '^[0-9a-f]{64}$'),
    dataset_name TEXT NOT NULL,
    publisher TEXT NOT NULL,
    primary_source_url TEXT NOT NULL,
    license_status TEXT NOT NULL,
    registered_at_utc TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS replay_runs (
    replay_run_id TEXT PRIMARY KEY CHECK (length(btrim(replay_run_id)) > 0),
    dataset_sha256 TEXT NOT NULL REFERENCES datasets(dataset_sha256),
    started_at_utc TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS transactions (
    event_id TEXT PRIMARY KEY CHECK (event_id ~ '^[0-9a-f]{64}$'),
    dataset_sha256 TEXT NOT NULL REFERENCES datasets(dataset_sha256),
    source_row_id BIGINT NOT NULL CHECK (source_row_id >= 1),
    schema_version TEXT NOT NULL CHECK (length(btrim(schema_version)) > 0),
    time_seconds DOUBLE PRECISION NOT NULL CHECK (
        time_seconds >= 0
        AND time_seconds <> 'NaN'::double precision
        AND time_seconds <> 'Infinity'::double precision
        AND time_seconds <> '-Infinity'::double precision
    ),
    amount DOUBLE PRECISION NOT NULL CHECK (
        amount >= 0
        AND amount <> 'NaN'::double precision
        AND amount <> 'Infinity'::double precision
        AND amount <> '-Infinity'::double precision
    ),
    v1 DOUBLE PRECISION NOT NULL CHECK (v1 <> 'NaN'::double precision AND v1 <> 'Infinity'::double precision AND v1 <> '-Infinity'::double precision),
    v2 DOUBLE PRECISION NOT NULL CHECK (v2 <> 'NaN'::double precision AND v2 <> 'Infinity'::double precision AND v2 <> '-Infinity'::double precision),
    v3 DOUBLE PRECISION NOT NULL CHECK (v3 <> 'NaN'::double precision AND v3 <> 'Infinity'::double precision AND v3 <> '-Infinity'::double precision),
    v4 DOUBLE PRECISION NOT NULL CHECK (v4 <> 'NaN'::double precision AND v4 <> 'Infinity'::double precision AND v4 <> '-Infinity'::double precision),
    v5 DOUBLE PRECISION NOT NULL CHECK (v5 <> 'NaN'::double precision AND v5 <> 'Infinity'::double precision AND v5 <> '-Infinity'::double precision),
    v6 DOUBLE PRECISION NOT NULL CHECK (v6 <> 'NaN'::double precision AND v6 <> 'Infinity'::double precision AND v6 <> '-Infinity'::double precision),
    v7 DOUBLE PRECISION NOT NULL CHECK (v7 <> 'NaN'::double precision AND v7 <> 'Infinity'::double precision AND v7 <> '-Infinity'::double precision),
    v8 DOUBLE PRECISION NOT NULL CHECK (v8 <> 'NaN'::double precision AND v8 <> 'Infinity'::double precision AND v8 <> '-Infinity'::double precision),
    v9 DOUBLE PRECISION NOT NULL CHECK (v9 <> 'NaN'::double precision AND v9 <> 'Infinity'::double precision AND v9 <> '-Infinity'::double precision),
    v10 DOUBLE PRECISION NOT NULL CHECK (v10 <> 'NaN'::double precision AND v10 <> 'Infinity'::double precision AND v10 <> '-Infinity'::double precision),
    v11 DOUBLE PRECISION NOT NULL CHECK (v11 <> 'NaN'::double precision AND v11 <> 'Infinity'::double precision AND v11 <> '-Infinity'::double precision),
    v12 DOUBLE PRECISION NOT NULL CHECK (v12 <> 'NaN'::double precision AND v12 <> 'Infinity'::double precision AND v12 <> '-Infinity'::double precision),
    v13 DOUBLE PRECISION NOT NULL CHECK (v13 <> 'NaN'::double precision AND v13 <> 'Infinity'::double precision AND v13 <> '-Infinity'::double precision),
    v14 DOUBLE PRECISION NOT NULL CHECK (v14 <> 'NaN'::double precision AND v14 <> 'Infinity'::double precision AND v14 <> '-Infinity'::double precision),
    v15 DOUBLE PRECISION NOT NULL CHECK (v15 <> 'NaN'::double precision AND v15 <> 'Infinity'::double precision AND v15 <> '-Infinity'::double precision),
    v16 DOUBLE PRECISION NOT NULL CHECK (v16 <> 'NaN'::double precision AND v16 <> 'Infinity'::double precision AND v16 <> '-Infinity'::double precision),
    v17 DOUBLE PRECISION NOT NULL CHECK (v17 <> 'NaN'::double precision AND v17 <> 'Infinity'::double precision AND v17 <> '-Infinity'::double precision),
    v18 DOUBLE PRECISION NOT NULL CHECK (v18 <> 'NaN'::double precision AND v18 <> 'Infinity'::double precision AND v18 <> '-Infinity'::double precision),
    v19 DOUBLE PRECISION NOT NULL CHECK (v19 <> 'NaN'::double precision AND v19 <> 'Infinity'::double precision AND v19 <> '-Infinity'::double precision),
    v20 DOUBLE PRECISION NOT NULL CHECK (v20 <> 'NaN'::double precision AND v20 <> 'Infinity'::double precision AND v20 <> '-Infinity'::double precision),
    v21 DOUBLE PRECISION NOT NULL CHECK (v21 <> 'NaN'::double precision AND v21 <> 'Infinity'::double precision AND v21 <> '-Infinity'::double precision),
    v22 DOUBLE PRECISION NOT NULL CHECK (v22 <> 'NaN'::double precision AND v22 <> 'Infinity'::double precision AND v22 <> '-Infinity'::double precision),
    v23 DOUBLE PRECISION NOT NULL CHECK (v23 <> 'NaN'::double precision AND v23 <> 'Infinity'::double precision AND v23 <> '-Infinity'::double precision),
    v24 DOUBLE PRECISION NOT NULL CHECK (v24 <> 'NaN'::double precision AND v24 <> 'Infinity'::double precision AND v24 <> '-Infinity'::double precision),
    v25 DOUBLE PRECISION NOT NULL CHECK (v25 <> 'NaN'::double precision AND v25 <> 'Infinity'::double precision AND v25 <> '-Infinity'::double precision),
    v26 DOUBLE PRECISION NOT NULL CHECK (v26 <> 'NaN'::double precision AND v26 <> 'Infinity'::double precision AND v26 <> '-Infinity'::double precision),
    v27 DOUBLE PRECISION NOT NULL CHECK (v27 <> 'NaN'::double precision AND v27 <> 'Infinity'::double precision AND v27 <> '-Infinity'::double precision),
    v28 DOUBLE PRECISION NOT NULL CHECK (v28 <> 'NaN'::double precision AND v28 <> 'Infinity'::double precision AND v28 <> '-Infinity'::double precision),
    first_seen_at_utc TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT uq_transactions_dataset_row UNIQUE (dataset_sha256, source_row_id),
    CONSTRAINT uq_transactions_identity_triple UNIQUE (event_id, dataset_sha256, source_row_id)
);

CREATE INDEX IF NOT EXISTS idx_transactions_dataset_time
    ON transactions (dataset_sha256, time_seconds);

CREATE TABLE IF NOT EXISTS transaction_labels (
    event_id TEXT PRIMARY KEY,
    dataset_sha256 TEXT NOT NULL,
    source_row_id BIGINT NOT NULL CHECK (source_row_id >= 1),
    schema_version TEXT NOT NULL CHECK (length(btrim(schema_version)) > 0),
    label SMALLINT NOT NULL CHECK (label IN (0, 1)),
    imported_at_utc TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_labels_transaction_identity
        FOREIGN KEY (event_id, dataset_sha256, source_row_id)
        REFERENCES transactions (event_id, dataset_sha256, source_row_id),
    CONSTRAINT uq_labels_dataset_row UNIQUE (dataset_sha256, source_row_id)
);

CREATE TABLE IF NOT EXISTS kafka_ingestion_lineage (
    lineage_id BIGSERIAL PRIMARY KEY,
    event_id TEXT NOT NULL REFERENCES transactions(event_id),
    replay_run_id TEXT NOT NULL REFERENCES replay_runs(replay_run_id),
    consumer_group TEXT NOT NULL CHECK (length(btrim(consumer_group)) > 0),
    topic TEXT NOT NULL CHECK (length(btrim(topic)) > 0),
    partition_id INTEGER NOT NULL CHECK (partition_id >= 0),
    kafka_offset BIGINT NOT NULL CHECK (kafka_offset >= 0),
    processing_timestamp_utc TIMESTAMPTZ NOT NULL,
    ingested_at_utc TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT uq_kafka_lineage_observation
        UNIQUE (topic, partition_id, kafka_offset, consumer_group)
);

CREATE INDEX IF NOT EXISTS idx_lineage_event_id
    ON kafka_ingestion_lineage (event_id);

CREATE INDEX IF NOT EXISTS idx_lineage_replay_run_id
    ON kafka_ingestion_lineage (replay_run_id);

CREATE INDEX IF NOT EXISTS idx_lineage_topic_partition_offset
    ON kafka_ingestion_lineage (topic, partition_id, kafka_offset);
