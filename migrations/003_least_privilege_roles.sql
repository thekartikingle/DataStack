-- DataStack M13: Least-privilege PostgreSQL roles (idempotent, schema-aware).
-- Does NOT modify existing tables, rows, or the existing administrative role.
-- Restricted login identities are provisioned separately outside Git with generated passwords.

DO $$
DECLARE
    target_schema text := current_schema();
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'datastack_readonly') THEN
        CREATE ROLE datastack_readonly NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'datastack_ingest') THEN
        CREATE ROLE datastack_ingest NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
    END IF;

    EXECUTE format('GRANT USAGE ON SCHEMA %I TO datastack_readonly, datastack_ingest', target_schema);

    -- Read-only role for FastAPI serving repository & monitoring exporter
    EXECUTE format(
        'GRANT SELECT ON TABLE %I.transactions, %I.transaction_labels, %I.kafka_ingestion_lineage, %I.replay_runs, %I.datasets TO datastack_readonly',
        target_schema, target_schema, target_schema, target_schema, target_schema
    );

    -- Ingestion role for Kafka persistence consumer (no DDL/DROP/TRUNCATE/DELETE)
    EXECUTE format(
        'GRANT SELECT, INSERT ON TABLE %I.datasets, %I.replay_runs, %I.transactions, %I.kafka_ingestion_lineage TO datastack_ingest',
        target_schema, target_schema, target_schema, target_schema
    );
    EXECUTE format(
        'GRANT SELECT ON TABLE %I.transaction_labels TO datastack_ingest',
        target_schema
    );
END
$$;
