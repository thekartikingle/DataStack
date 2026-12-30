"""Read-only PostgreSQL repository backed by bounded psycopg_pool (M10)."""

from __future__ import annotations

import math
from typing import Any

from datastack.contracts import V_FEATURE_COLUMNS, validate_sha256
from datastack.db import DatabaseConfig, sanitize_db_error

MAX_PAGE = 10000
MAX_PAGE_SIZE = 100
MAX_POOL_TIMEOUT_SECONDS = 60.0

_V_LOWER = tuple(c.lower() for c in V_FEATURE_COLUMNS)
_SELECT_TX_COLS = ", ".join(
    ["event_id", "dataset_sha256", "source_row_id", "schema_version", "time_seconds", "amount", *_V_LOWER, "first_seen_at_utc"]
)


class DatabaseUnavailableError(RuntimeError):
    """Raised when the PostgreSQL pool is uninitialized or unreachable."""


class ReadOnlyTransactionRepository:
    """Bounded read-only Psycopg pool wrapper for M5 persisted historical transactions."""

    def __init__(
        self,
        db_config: DatabaseConfig | None,
        *,
        min_size: int = 1,
        max_size: int = 4,
        pool_timeout_seconds: float = 5.0,
    ) -> None:
        if isinstance(min_size, bool) or not isinstance(min_size, int) or min_size < 1:
            raise ValueError("min_size must be an integer >= 1.")
        if isinstance(max_size, bool) or not isinstance(max_size, int) or max_size < min_size:
            raise ValueError("max_size must be an integer >= min_size.")
        if (
            isinstance(pool_timeout_seconds, bool)
            or not isinstance(pool_timeout_seconds, (int, float))
            or not math.isfinite(float(pool_timeout_seconds))
            or float(pool_timeout_seconds) <= 0.0
            or float(pool_timeout_seconds) > MAX_POOL_TIMEOUT_SECONDS
        ):
            raise ValueError(f"pool_timeout_seconds must be finite and in (0, {MAX_POOL_TIMEOUT_SECONDS}].")
        self._db_config = db_config
        self._min_size = min_size
        self._max_size = max_size
        self._pool_timeout = float(pool_timeout_seconds)
        self._pool: Any = None

    def open(self) -> None:
        if self._db_config is None:
            raise DatabaseUnavailableError("PostgreSQL configuration is unavailable.")
        if self._pool is not None:
            return
        from psycopg_pool import ConnectionPool

        cfg = self._db_config
        options = f"-c statement_timeout={cfg.statement_timeout_ms} -c TimeZone=UTC"
        pool: Any = None
        try:
            pool = ConnectionPool(
                conninfo="",
                min_size=self._min_size,
                max_size=self._max_size,
                timeout=self._pool_timeout,
                open=False,
                kwargs={
                    "host": cfg.host,
                    "port": cfg.port,
                    "dbname": cfg.dbname,
                    "user": cfg.user,
                    "password": cfg.password,
                    "connect_timeout": cfg.connect_timeout_seconds,
                    "options": options,
                    "autocommit": False,
                },
            )
            pool.open(wait=True, timeout=self._pool_timeout)
            self._pool = pool
        except Exception as exc:
            self._pool = None
            if pool is not None:
                try:
                    pool.close(timeout=self._pool_timeout)
                except Exception:
                    pass
            raise DatabaseUnavailableError(
                sanitize_db_error(exc, secret=self._db_config.password)
            ) from exc

    def close(self) -> None:
        pool = self._pool
        self._pool = None
        if pool is not None:
            pool.close(timeout=self._pool_timeout)

    def ping(self) -> bool:
        if self._pool is None:
            return False
        try:
            with self._pool.connection(timeout=self._pool_timeout) as conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT 1")
                    cur.fetchone()
                conn.rollback()
            return True
        except Exception:
            return False

    def _row_to_dict(self, row: tuple[Any, ...]) -> dict[str, Any]:
        # Strictly exclude Class; map SQL v1..v28 back to canonical V1..V28.
        idx = 0
        out: dict[str, Any] = {
            "event_id": str(row[idx]),
            "dataset_sha256": str(row[idx + 1]),
            "source_row_id": int(row[idx + 2]),
            "schema_version": str(row[idx + 3]),
            "time_seconds": float(row[idx + 4]),
            "amount": float(row[idx + 5]),
        }
        idx += 6
        for v_name in V_FEATURE_COLUMNS:
            out[v_name] = float(row[idx])
            idx += 1
        ts = row[idx]
        out["first_seen_at_utc"] = ts.isoformat() if hasattr(ts, "isoformat") else str(ts)
        out["persisted_predictions_available"] = False
        out["record_origin"] = "persisted_historical_transaction"
        return out

    def list_transactions(self, *, page: int = 1, page_size: int = 50) -> dict[str, Any]:
        if isinstance(page, bool) or not isinstance(page, int) or page < 1 or page > MAX_PAGE:
            raise ValueError(f"page must be an integer between 1 and {MAX_PAGE}.")
        if isinstance(page_size, bool) or not isinstance(page_size, int) or page_size < 1 or page_size > MAX_PAGE_SIZE:
            raise ValueError(f"page_size must be an integer between 1 and {MAX_PAGE_SIZE}.")
        if self._pool is None or self._db_config is None:
            raise DatabaseUnavailableError("PostgreSQL connection pool is unavailable.")
        offset = (page - 1) * page_size
        try:
            with self._pool.connection(timeout=self._pool_timeout) as conn:
                with conn.cursor() as cur:
                    cur.execute("SET TRANSACTION READ ONLY")
                    cur.execute("SELECT COUNT(*) FROM transactions")
                    total_count = int(cur.fetchone()[0])
                    cur.execute(
                        f"SELECT {_SELECT_TX_COLS} FROM transactions "
                        "ORDER BY dataset_sha256 ASC, source_row_id ASC, event_id ASC "
                        "LIMIT %s OFFSET %s",
                        (page_size, offset),
                    )
                    rows = cur.fetchall()
                conn.rollback()
        except Exception as exc:
            raise DatabaseUnavailableError(
                sanitize_db_error(exc, secret=self._db_config.password)
            ) from exc

        items = [self._row_to_dict(r) for r in rows]
        return {
            "items": items,
            "page": page,
            "page_size": page_size,
            "total_count": total_count,
            "has_more": (offset + len(items)) < total_count,
            "persisted_predictions_available": False,
            "record_origin": "persisted_historical_transaction",
        }

    def get_transaction(self, event_id: str) -> dict[str, Any] | None:
        normalized_id = validate_sha256(event_id)
        if self._pool is None or self._db_config is None:
            raise DatabaseUnavailableError("PostgreSQL connection pool is unavailable.")
        try:
            with self._pool.connection(timeout=self._pool_timeout) as conn:
                with conn.cursor() as cur:
                    cur.execute("SET TRANSACTION READ ONLY")
                    cur.execute(
                        f"SELECT {_SELECT_TX_COLS} FROM transactions WHERE event_id = %s",
                        (normalized_id,),
                    )
                    row = cur.fetchone()
                conn.rollback()
        except Exception as exc:
            raise DatabaseUnavailableError(
                sanitize_db_error(exc, secret=self._db_config.password)
            ) from exc
        return self._row_to_dict(row) if row is not None else None
