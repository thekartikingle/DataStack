"""PostgreSQL configuration, migrations, parameterized repository, and CLI (Milestone 5)."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import sys
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

from datastack.contracts import (
    V_FEATURE_COLUMNS,
    GroundTruthLabel,
    TransactionEvent,
    validate_sha256,
)
from datastack.manifest import (
    KNOWN_DATASETS,
    ManifestError,
    _safe_write_stream,
)

DEFAULT_MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "migrations"
DEFAULT_ENV_PATH = Path(__file__).resolve().parent.parent / ".env"
DEFAULT_SCHEMA = "public"
DEFAULT_CONNECT_TIMEOUT_SECONDS = 10
DEFAULT_STATEMENT_TIMEOUT_MS = 15000

_IDENT_RE = re.compile(r"\A[a-zA-Z_][a-zA-Z0-9_]*\Z")
_V_SQL_COLS: tuple[str, ...] = tuple(col.lower() for col in V_FEATURE_COLUMNS)
_TX_SELECT_COLS = ", ".join(
    ["event_id", "dataset_sha256", "source_row_id", "schema_version", "time_seconds", "amount", *_V_SQL_COLS]
)
_TX_INSERT_COLS = ", ".join(
    ["event_id", "dataset_sha256", "source_row_id", "schema_version", "time_seconds", "amount", *_V_SQL_COLS]
)
_TX_PLACEHOLDERS = ", ".join(["%s"] * (6 + len(_V_SQL_COLS)))


class DatabaseError(ManifestError):
    """Base error for DataStack PostgreSQL operations."""


class DatabaseConfigError(DatabaseError):
    """Raised on invalid database configuration or missing required credentials."""


class MigrationIntegrityError(DatabaseError):
    """Raised when a previously applied SQL migration is missing or modified."""


class ConflictingPayloadError(DatabaseError):
    """Raised when an existing canonical event_id or replay_run_id receives conflicting data."""


class ConflictingLineageError(ConflictingPayloadError):
    """Raised when an existing Kafka lineage observation conflicts on identity or timestamp."""


class ConflictingLabelError(DatabaseError):
    """Raised when an existing ground-truth label conflicts with an imported label."""


def _validate_nonempty_str(value: object, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise DatabaseConfigError(f"{field_name} must be a non-empty string.")
    return value.strip()


def validate_schema_name(schema: str) -> str:
    """Validate a PostgreSQL schema identifier strictly."""
    if not isinstance(schema, str) or not _IDENT_RE.fullmatch(schema):
        raise DatabaseConfigError(f"Invalid PostgreSQL schema name {schema!r}.")
    return schema


def sanitize_db_error(exc: Exception, *, secret: str = "") -> str:
    """Return a concise error message without credentials or unrestricted row payloads."""
    diag = getattr(exc, "diag", None)
    primary = getattr(diag, "message_primary", None) if diag is not None else None
    raw = str(primary) if primary else str(exc).splitlines()[0] if str(exc) else type(exc).__name__
    if secret:
        raw = raw.replace(secret, "***REDACTED***")
    # Never leak DETAIL lines containing bound row values.
    return f"{type(exc).__name__}: {raw[:240]}"


def ensure_connection_idle(conn: Any) -> None:
    """Reject connections already inside an open transaction to prevent accidental savepoints."""
    info = getattr(conn, "info", None)
    if info is None:
        return
    status = getattr(info, "transaction_status", None)
    if status is None:
        return
    try:
        from psycopg.pq import TransactionStatus
    except ImportError:
        return
    if status != TransactionStatus.IDLE:
        raise DatabaseError(
            f"PostgreSQL connection must be IDLE before starting a top-level transaction "
            f"(current status={getattr(status, 'name', status)})."
        )


def load_dotenv_file(env_path: Path = DEFAULT_ENV_PATH) -> None:
    """Load simple KEY=VALUE entries from a local .env file without overwriting env vars."""
    if not env_path.exists() or not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if key and key not in os.environ:
            os.environ[key] = value


@dataclass(frozen=True)
class DatabaseConfig:
    """Validated PostgreSQL connection config (password excluded from repr)."""

    host: str
    port: int
    dbname: str
    user: str
    password: str = field(repr=False)
    connect_timeout_seconds: int = DEFAULT_CONNECT_TIMEOUT_SECONDS
    statement_timeout_ms: int = DEFAULT_STATEMENT_TIMEOUT_MS
    schema: str = DEFAULT_SCHEMA

    def __post_init__(self) -> None:
        object.__setattr__(self, "host", _validate_nonempty_str(self.host, "POSTGRES_HOST"))
        if isinstance(self.port, bool) or not isinstance(self.port, int) or not (1 <= self.port <= 65535):
            raise DatabaseConfigError("POSTGRES_PORT must be an integer between 1 and 65535.")
        object.__setattr__(self, "dbname", _validate_nonempty_str(self.dbname, "POSTGRES_DB"))
        object.__setattr__(self, "user", _validate_nonempty_str(self.user, "POSTGRES_USER"))
        if not isinstance(self.password, str) or not self.password:
            raise DatabaseConfigError("POSTGRES_PASSWORD must be a non-empty string.")
        if (
            isinstance(self.connect_timeout_seconds, bool)
            or not isinstance(self.connect_timeout_seconds, int)
            or not (1 <= self.connect_timeout_seconds <= 300)
        ):
            raise DatabaseConfigError("POSTGRES_CONNECT_TIMEOUT must be an integer in [1, 300].")
        if (
            isinstance(self.statement_timeout_ms, bool)
            or not isinstance(self.statement_timeout_ms, int)
            or not (100 <= self.statement_timeout_ms <= 300000)
        ):
            raise DatabaseConfigError("POSTGRES_STATEMENT_TIMEOUT_MS must be an integer in [100, 300000].")
        object.__setattr__(self, "schema", validate_schema_name(self.schema))

    @classmethod
    def from_env(
        cls,
        env: Mapping[str, str] | None = None,
        *,
        env_path: Path | None = DEFAULT_ENV_PATH,
        schema: str = DEFAULT_SCHEMA,
    ) -> "DatabaseConfig":
        if env is None and env_path is not None:
            load_dotenv_file(env_path)
        source = os.environ if env is None else env
        raw_port = source.get("POSTGRES_PORT", "5433")
        raw_conn_timeout = source.get("POSTGRES_CONNECT_TIMEOUT", str(DEFAULT_CONNECT_TIMEOUT_SECONDS))
        raw_stmt_timeout = source.get("POSTGRES_STATEMENT_TIMEOUT_MS", str(DEFAULT_STATEMENT_TIMEOUT_MS))
        try:
            port = int(raw_port)
            conn_timeout = int(raw_conn_timeout)
            stmt_timeout = int(raw_stmt_timeout)
        except ValueError as exc:
            raise DatabaseConfigError(f"Invalid numeric database environment variable: {exc}") from exc

        return cls(
            host=source.get("POSTGRES_HOST", ""),
            port=port,
            dbname=source.get("POSTGRES_DB", ""),
            user=source.get("POSTGRES_USER", ""),
            password=source.get("POSTGRES_PASSWORD", ""),
            connect_timeout_seconds=conn_timeout,
            statement_timeout_ms=stmt_timeout,
            schema=schema,
        )

    def to_safe_dict(self) -> dict[str, object]:
        return {
            "host": self.host,
            "port": self.port,
            "dbname": self.dbname,
            "user": self.user,
            "connect_timeout_seconds": self.connect_timeout_seconds,
            "statement_timeout_ms": self.statement_timeout_ms,
            "schema": self.schema,
        }


def connect_db(config: DatabaseConfig) -> Any:
    """Open a psycopg 3 connection with bounded timeouts and UTC session timezone."""
    import psycopg
    from psycopg import sql

    options = f"-c statement_timeout={config.statement_timeout_ms} -c TimeZone=UTC"
    try:
        conn = psycopg.connect(
            host=config.host,
            port=config.port,
            dbname=config.dbname,
            user=config.user,
            password=config.password,
            connect_timeout=config.connect_timeout_seconds,
            options=options,
            autocommit=False,
        )
    except Exception as exc:
        raise DatabaseError(
            f"Unable to connect to PostgreSQL at {config.host}:{config.port}/{config.dbname}: "
            f"{sanitize_db_error(exc, secret=config.password)}"
        ) from exc

    if config.schema != DEFAULT_SCHEMA:
        try:
            with conn.cursor() as cur:
                cur.execute(
                    sql.SQL("SET search_path TO {}").format(sql.Identifier(config.schema))
                )
            conn.commit()
        except Exception as exc:
            conn.close()
            raise DatabaseError(
                f"Failed to set search_path to schema '{config.schema}': "
                f"{sanitize_db_error(exc, secret=config.password)}"
            ) from exc
    return conn


@dataclass(frozen=True)
class MigrationResult:
    applied_versions: tuple[str, ...]
    skipped_versions: tuple[str, ...]
    total_migrations: int

    def to_dict(self) -> dict[str, object]:
        return {
            "applied_versions": list(self.applied_versions),
            "skipped_versions": list(self.skipped_versions),
            "total_migrations": self.total_migrations,
        }


def _discover_migrations(migrations_dir: Path) -> list[tuple[str, str, str]]:
    """Read each migration once so executed SQL strictly matches its recorded SHA-256."""
    if not migrations_dir.exists() or not migrations_dir.is_dir():
        raise DatabaseError(f"Migrations directory not found: '{migrations_dir.as_posix()}'.")
    files = sorted(p for p in migrations_dir.iterdir() if p.is_file() and p.suffix == ".sql")
    entries: list[tuple[str, str, str]] = []
    for path in files:
        raw_bytes = path.read_bytes()
        checksum = hashlib.sha256(raw_bytes).hexdigest()
        sql_text = raw_bytes.decode("utf-8")
        entries.append((path.stem, sql_text, checksum))
    return entries


def run_migrations(
    conn: Any,
    migrations_dir: Path = DEFAULT_MIGRATIONS_DIR,
) -> MigrationResult:
    """Apply versioned SQL migrations transactionally; reject missing or modified scripts."""
    ensure_connection_idle(conn)
    migrations = _discover_migrations(migrations_dir)
    disk_versions = {version for version, _, _ in migrations}
    applied_versions: list[str] = []
    skipped_versions: list[str] = []

    with conn.transaction():
        with conn.cursor() as cur:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version TEXT PRIMARY KEY CHECK (length(btrim(version)) > 0),
                    checksum_sha256 TEXT NOT NULL CHECK (checksum_sha256 ~ '^[0-9a-f]{64}$'),
                    applied_at_utc TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            cur.execute("SELECT version, checksum_sha256 FROM schema_migrations ORDER BY version")
            applied_map: dict[str, str] = {row[0]: row[1] for row in cur.fetchall()}

        missing_applied = sorted(set(applied_map.keys()) - disk_versions)
        if missing_applied:
            raise MigrationIntegrityError(
                f"Previously applied migration file(s) missing: {missing_applied}."
            )

        for version, sql_text, checksum in migrations:
            existing_checksum = applied_map.get(version)
            if existing_checksum is not None:
                if existing_checksum != checksum:
                    raise MigrationIntegrityError(
                        f"Migration '{version}' checksum mismatch: "
                        f"recorded={existing_checksum}, file={checksum}."
                    )
                skipped_versions.append(version)
                continue

            with conn.cursor() as cur:
                cur.execute(sql_text)
                cur.execute(
                    "INSERT INTO schema_migrations (version, checksum_sha256) VALUES (%s, %s)",
                    (version, checksum),
                )
            applied_versions.append(version)

    return MigrationResult(
        applied_versions=tuple(applied_versions),
        skipped_versions=tuple(skipped_versions),
        total_migrations=len(migrations),
    )


def _norm_float(value: float) -> float:
    return 0.0 if value == 0.0 else float(value)


def _floats_equal(a: float, b: float) -> bool:
    return math.isclose(_norm_float(a), _norm_float(b), rel_tol=0.0, abs_tol=0.0)


def _parse_utc_timestamp(value: datetime | str) -> datetime:
    if isinstance(value, datetime):
        dt = value
    else:
        dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _dataset_row_for_sha(dataset_sha256: str) -> tuple[str, str, str, str, str]:
    known = KNOWN_DATASETS.get(dataset_sha256.lower())
    if known is not None:
        return (
            dataset_sha256.lower(),
            known.provenance.dataset_name,
            known.provenance.publisher,
            known.provenance.primary_source_url,
            known.licensing.license_status,
        )
    return (
        dataset_sha256.lower(),
        "unverified",
        "unverified",
        "unverified",
        "unverified",
    )


def ensure_dataset_and_run(
    conn: Any,
    dataset_sha256: str,
    replay_run_id: str | None = None,
) -> None:
    """Register dataset provenance and replay_run_id, rejecting dataset checksum reuse conflicts."""
    normalized_sha = validate_sha256(dataset_sha256)
    dataset_row = _dataset_row_for_sha(normalized_sha)
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO datasets (
                dataset_sha256, dataset_name, publisher, primary_source_url, license_status
            ) VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (dataset_sha256) DO NOTHING
            """,
            dataset_row,
        )
        if replay_run_id is not None:
            cur.execute(
                """
                INSERT INTO replay_runs (replay_run_id, dataset_sha256)
                VALUES (%s, %s)
                ON CONFLICT (replay_run_id) DO NOTHING
                RETURNING replay_run_id
                """,
                (replay_run_id, normalized_sha),
            )
            if cur.fetchone() is None:
                cur.execute(
                    "SELECT dataset_sha256 FROM replay_runs WHERE replay_run_id = %s",
                    (replay_run_id,),
                )
                existing_run = cur.fetchone()
                if existing_run is None or existing_run[0] != normalized_sha:
                    raise ConflictingPayloadError(
                        f"replay_run_id '{replay_run_id}' already belongs to a different dataset checksum."
                    )


@dataclass(frozen=True)
class PersistOutcome:
    transaction_status: str  # "inserted" | "existing_identical"
    lineage_status: str      # "inserted" | "existing_duplicate"


def _event_tx_tuple(event: TransactionEvent) -> tuple[object, ...]:
    return (
        event.event_id,
        event.dataset_sha256,
        event.source_row_id,
        event.schema_version,
        _norm_float(event.time_seconds),
        _norm_float(event.amount),
        *(_norm_float(event.v_features[col]) for col in V_FEATURE_COLUMNS),
    )


def _check_existing_tx_matches(existing_row: Sequence[Any], event: TransactionEvent) -> None:
    expected = _event_tx_tuple(event)
    if tuple(existing_row[:4]) != expected[:4]:
        raise ConflictingPayloadError(
            f"Conflicting identity metadata for event_id '{event.event_id}'."
        )
    for idx in range(4, len(expected)):
        if not _floats_equal(float(existing_row[idx]), float(expected[idx])):  # type: ignore[arg-type]
            field_name = "Time" if idx == 4 else ("Amount" if idx == 5 else V_FEATURE_COLUMNS[idx - 6])
            raise ConflictingPayloadError(
                f"Conflicting value in field '{field_name}' for event_id '{event.event_id}'."
            )


def persist_transaction_and_lineage(
    conn: Any,
    event: TransactionEvent,
    *,
    consumer_group: str,
    topic: str,
    partition_id: int,
    kafka_offset: int,
) -> PersistOutcome:
    """Persist canonical transaction and Kafka observation lineage within caller transaction."""
    if not event.replay_run_id or not event.processing_timestamp_utc:
        raise DatabaseError("TransactionEvent must include replay_run_id and processing_timestamp_utc.")
    if isinstance(partition_id, bool) or partition_id < 0:
        raise DatabaseError("partition_id must be a non-negative integer.")
    if isinstance(kafka_offset, bool) or kafka_offset < 0:
        raise DatabaseError("kafka_offset must be a non-negative integer.")
    _validate_nonempty_str(consumer_group, "consumer_group")
    _validate_nonempty_str(topic, "topic")

    ensure_dataset_and_run(conn, event.dataset_sha256, replay_run_id=event.replay_run_id)

    tx_params = _event_tx_tuple(event)
    expected_ts_utc = _parse_utc_timestamp(event.processing_timestamp_utc)
    with conn.cursor() as cur:
        cur.execute(
            f"""
            INSERT INTO transactions ({_TX_INSERT_COLS})
            VALUES ({_TX_PLACEHOLDERS})
            ON CONFLICT (event_id) DO NOTHING
            RETURNING event_id
            """,
            tx_params,
        )
        inserted_tx = cur.fetchone() is not None
        if not inserted_tx:
            cur.execute(
                f"SELECT {_TX_SELECT_COLS} FROM transactions WHERE event_id = %s",
                (event.event_id,),
            )
            existing = cur.fetchone()
            if existing is None:
                raise ConflictingPayloadError(
                    f"Transaction insert conflicted on unique dataset_sha256/source_row_id "
                    f"at event_id '{event.event_id}'."
                )
            _check_existing_tx_matches(existing, event)

        cur.execute(
            """
            INSERT INTO kafka_ingestion_lineage (
                event_id, dataset_sha256, replay_run_id, consumer_group, topic,
                partition_id, kafka_offset, processing_timestamp_utc
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (topic, partition_id, kafka_offset, consumer_group) DO NOTHING
            RETURNING lineage_id
            """,
            (
                event.event_id,
                event.dataset_sha256,
                event.replay_run_id,
                consumer_group,
                topic,
                partition_id,
                kafka_offset,
                expected_ts_utc,
            ),
        )
        inserted_lineage = cur.fetchone() is not None
        if not inserted_lineage:
            cur.execute(
                """
                SELECT event_id, dataset_sha256, replay_run_id, processing_timestamp_utc
                FROM kafka_ingestion_lineage
                WHERE topic = %s AND partition_id = %s AND kafka_offset = %s AND consumer_group = %s
                """,
                (topic, partition_id, kafka_offset, consumer_group),
            )
            existing_lineage = cur.fetchone()
            if existing_lineage is None:
                raise ConflictingLineageError(
                    f"Lineage conflict lookup failed for {topic}[{partition_id}]@{kafka_offset}."
                )
            ex_event_id, ex_sha, ex_run_id, ex_ts = existing_lineage
            if (
                ex_event_id != event.event_id
                or ex_sha != event.dataset_sha256
                or ex_run_id != event.replay_run_id
                or _parse_utc_timestamp(ex_ts) != expected_ts_utc
            ):
                raise ConflictingLineageError(
                    f"Conflicting Kafka lineage observation at {topic}[{partition_id}]@{kafka_offset} "
                    f"for group '{consumer_group}'."
                )

    return PersistOutcome(
        transaction_status="inserted" if inserted_tx else "existing_identical",
        lineage_status="inserted" if inserted_lineage else "existing_duplicate",
    )


def import_ground_truth_label(conn: Any, label: GroundTruthLabel) -> str:
    """Import one ground-truth label separately with FK check and conflict rejection."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT event_id FROM transactions
            WHERE event_id = %s AND dataset_sha256 = %s AND source_row_id = %s
            """,
            (label.event_id, label.dataset_sha256, label.source_row_id),
        )
        if cur.fetchone() is None:
            return "unmatched"

        cur.execute(
            """
            INSERT INTO transaction_labels (
                event_id, dataset_sha256, source_row_id, schema_version, label
            ) VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (event_id) DO NOTHING
            RETURNING event_id
            """,
            (
                label.event_id,
                label.dataset_sha256,
                label.source_row_id,
                label.schema_version,
                label.label,
            ),
        )
        if cur.fetchone() is not None:
            return "inserted"

        cur.execute(
            """
            SELECT dataset_sha256, source_row_id, schema_version, label
            FROM transaction_labels
            WHERE event_id = %s
            """,
            (label.event_id,),
        )
        existing = cur.fetchone()
        expected = (label.dataset_sha256, label.source_row_id, label.schema_version, label.label)
        if existing is None or tuple(existing) != expected:
            raise ConflictingLabelError(
                f"Conflicting ground-truth label for event_id '{label.event_id}'."
            )
        return "existing_identical"


@dataclass(frozen=True)
class DatabaseReconciliationReport:
    datasets: int
    replay_runs: int
    transactions: int
    transaction_labels: int
    kafka_ingestion_lineage: int
    unlabeled_transactions: int
    applied_migrations: tuple[str, ...]
    replay_run_id: str | None
    run_unique_events: int | None
    run_lineage_observations: int | None
    run_event_ids: tuple[str, ...]

    def to_dict(self) -> dict[str, object]:
        data = asdict(self)
        data["applied_migrations"] = list(self.applied_migrations)
        data["run_event_ids"] = list(self.run_event_ids)
        return data


def reconcile_database(
    conn: Any,
    *,
    replay_run_id: str | None = None,
) -> DatabaseReconciliationReport:
    """Query actual PostgreSQL counts and optional replay-run lineage identities."""
    with conn.cursor() as cur:
        cur.execute("SELECT version FROM schema_migrations ORDER BY version")
        applied = tuple(row[0] for row in cur.fetchall())

        cur.execute("SELECT COUNT(*) FROM datasets")
        datasets_count = int(cur.fetchone()[0])

        cur.execute("SELECT COUNT(*) FROM replay_runs")
        runs_count = int(cur.fetchone()[0])

        cur.execute("SELECT COUNT(*) FROM transactions")
        tx_count = int(cur.fetchone()[0])

        cur.execute("SELECT COUNT(*) FROM transaction_labels")
        labels_count = int(cur.fetchone()[0])

        cur.execute("SELECT COUNT(*) FROM kafka_ingestion_lineage")
        lineage_count = int(cur.fetchone()[0])

        cur.execute(
            """
            SELECT COUNT(*) FROM transactions t
            LEFT JOIN transaction_labels l ON l.event_id = t.event_id
            WHERE l.event_id IS NULL
            """
        )
        unlabeled_count = int(cur.fetchone()[0])

        run_unique_events: int | None = None
        run_lineage_obs: int | None = None
        run_event_ids: tuple[str, ...] = ()
        if replay_run_id is not None:
            cur.execute(
                """
                SELECT COUNT(*), COUNT(DISTINCT event_id)
                FROM kafka_ingestion_lineage
                WHERE replay_run_id = %s
                """,
                (replay_run_id,),
            )
            obs_row = cur.fetchone()
            run_lineage_obs = int(obs_row[0])
            run_unique_events = int(obs_row[1])
            cur.execute(
                """
                SELECT DISTINCT event_id
                FROM kafka_ingestion_lineage
                WHERE replay_run_id = %s
                ORDER BY event_id
                """,
                (replay_run_id,),
            )
            run_event_ids = tuple(row[0] for row in cur.fetchall())

    return DatabaseReconciliationReport(
        datasets=datasets_count,
        replay_runs=runs_count,
        transactions=tx_count,
        transaction_labels=labels_count,
        kafka_ingestion_lineage=lineage_count,
        unlabeled_transactions=unlabeled_count,
        applied_migrations=applied,
        replay_run_id=replay_run_id,
        run_unique_events=run_unique_events,
        run_lineage_observations=run_lineage_obs,
        run_event_ids=run_event_ids,
    )


def _emit_db_error(exc: Exception, output_format: str, command: str) -> int:
    msg = sanitize_db_error(exc) if not isinstance(exc, ManifestError) else str(exc)
    if output_format == "json":
        payload = {
            "status": "error",
            "error_type": type(exc).__name__,
            "message": msg,
            "command": command,
        }
        _safe_write_stream(json.dumps(payload, indent=2, ensure_ascii=True), sys.stderr)
    else:
        _safe_write_stream(f"Error ({type(exc).__name__}): {msg}", sys.stderr)
    return 1


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="datastack.db",
        description="PostgreSQL readiness, migrations, and lineage reconciliation CLI.",
    )
    parser.add_argument("command", choices=("status", "migrate", "reconcile"))
    parser.add_argument("--schema", default=DEFAULT_SCHEMA)
    parser.add_argument("--replay-run-id", default=None)
    parser.add_argument("--format", choices=("human", "json"), default="human")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    conn = None
    try:
        config = DatabaseConfig.from_env(schema=args.schema)
        conn = connect_db(config)
        if args.command == "status":
            with conn.cursor() as cur:
                cur.execute("SELECT current_database(), current_schema(), current_setting('TimeZone')")
                db_name, schema_name, tz = cur.fetchone()
            payload: dict[str, object] = {
                "status": "ready",
                "database": db_name,
                "schema": schema_name,
                "timezone": tz,
                "host": config.host,
                "port": config.port,
            }
            if args.format == "json":
                _safe_write_stream(json.dumps(payload, indent=2, ensure_ascii=True), sys.stdout)
            else:
                _safe_write_stream(
                    f"DataStack PostgreSQL Ready: {config.host}:{config.port}/{db_name} "
                    f"(schema={schema_name}, tz={tz})",
                    sys.stdout,
                )
            return 0

        if args.command == "migrate":
            result = run_migrations(conn)
            if args.format == "json":
                _safe_write_stream(json.dumps(result.to_dict(), indent=2, ensure_ascii=True), sys.stdout)
            else:
                _safe_write_stream(
                    f"DataStack Migrations Complete: applied={list(result.applied_versions)}, "
                    f"skipped={list(result.skipped_versions)}, total={result.total_migrations}",
                    sys.stdout,
                )
            return 0

        report = reconcile_database(conn, replay_run_id=args.replay_run_id)
        if args.format == "json":
            _safe_write_stream(json.dumps(report.to_dict(), indent=2, ensure_ascii=True), sys.stdout)
        else:
            lines = [
                "DataStack PostgreSQL Reconciliation",
                f"  Applied Migrations:      {list(report.applied_migrations)}",
                f"  Datasets:                {report.datasets}",
                f"  Replay Runs:             {report.replay_runs}",
                f"  Canonical Transactions:  {report.transactions}",
                f"  Ground-Truth Labels:     {report.transaction_labels}",
                f"  Unlabeled Transactions:  {report.unlabeled_transactions}",
                f"  Lineage Observations:    {report.kafka_ingestion_lineage}",
            ]
            if report.replay_run_id is not None:
                lines.append(f"  Run ID:                  {report.replay_run_id}")
                lines.append(f"  Run Unique Events:       {report.run_unique_events}")
                lines.append(f"  Run Lineage Obs:         {report.run_lineage_observations}")
            _safe_write_stream("\n".join(lines), sys.stdout)
        return 0
    except Exception as exc:
        return _emit_db_error(exc, args.format, args.command)
    finally:
        if conn is not None:
            conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
