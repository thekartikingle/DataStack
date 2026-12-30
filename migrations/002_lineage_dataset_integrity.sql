-- DataStack Milestone 5 — Migration 002: Enforce dataset-level integrity across replay_runs,
-- transactions, and kafka_ingestion_lineage without modifying applied migration 001.

ALTER TABLE replay_runs
    ADD CONSTRAINT uq_replay_runs_id_dataset UNIQUE (replay_run_id, dataset_sha256);

ALTER TABLE transactions
    ADD CONSTRAINT uq_transactions_event_dataset UNIQUE (event_id, dataset_sha256);

ALTER TABLE kafka_ingestion_lineage
    ADD COLUMN dataset_sha256 TEXT;

UPDATE kafka_ingestion_lineage l
SET dataset_sha256 = r.dataset_sha256
FROM replay_runs r
WHERE r.replay_run_id = l.replay_run_id;

ALTER TABLE kafka_ingestion_lineage
    ALTER COLUMN dataset_sha256 SET NOT NULL;

ALTER TABLE kafka_ingestion_lineage
    ADD CONSTRAINT fk_lineage_run_dataset
        FOREIGN KEY (replay_run_id, dataset_sha256)
        REFERENCES replay_runs (replay_run_id, dataset_sha256);

ALTER TABLE kafka_ingestion_lineage
    ADD CONSTRAINT fk_lineage_event_dataset
        FOREIGN KEY (event_id, dataset_sha256)
        REFERENCES transactions (event_id, dataset_sha256);
