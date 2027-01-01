"""Environment-backed API configuration for DataStack M10 (no hardcoded usable secrets)."""

from __future__ import annotations

import math
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping
from urllib.parse import urlsplit

from datastack.db import DEFAULT_ENV_PATH, DatabaseConfig, load_dotenv_file
from datastack.kafka_config import DEFAULT_BOOTSTRAP_SERVERS, DEFAULT_TOPIC
from datastack.manifest import DEFAULT_DATASET_PATH
from datastack.ml_baseline import DEFAULT_PROJECT_ROOT
from datastack.ml_compare import DEFAULT_M7_ARTIFACTS_DIR, M6_EXPECTED_MODEL_SHA256
from datastack.ml_risk import DEFAULT_M8_ARTIFACTS_DIR
from datastack.ml_tracking import DEFAULT_M9_ARTIFACTS_DIR

MIN_API_KEY_LENGTH = 32
DEFAULT_API_HOST = "127.0.0.1"
DEFAULT_API_PORT = 8000
MAX_PORT = 65535
DEFAULT_CORS_ORIGINS: tuple[str, ...] = ("http://localhost:5173", "http://127.0.0.1:5173")
DEFAULT_MAX_BODY_BYTES = 65536
MIN_MAX_BODY_BYTES = 1024
MAX_MAX_BODY_BYTES = 10 * 1024 * 1024  # 10 MiB hard ceiling
DEFAULT_MAX_CONCURRENT_INFERENCE = 4
MAX_CONCURRENT_INFERENCE_LIMIT = 64
DEFAULT_POOL_MIN_SIZE = 1
MAX_POOL_MIN_SIZE = 32
DEFAULT_POOL_MAX_SIZE = 4
MAX_POOL_MAX_SIZE = 64
DEFAULT_POOL_TIMEOUT_SECONDS = 5.0
MAX_POOL_TIMEOUT_SECONDS = 60.0


class ApiConfigError(ValueError):
    """Raised when API configuration or security settings are invalid."""


def is_valid_api_key(key: object) -> bool:
    """Return True if key is a strong non-whitespace string of length >= 32."""
    if not isinstance(key, str) or len(key) < MIN_API_KEY_LENGTH:
        return False
    if any(ch.isspace() for ch in key):
        return False
    if key.startswith("replace_with_"):
        return False
    return True


def _validate_cors_origin(origin: str) -> None:
    if not isinstance(origin, str) or not origin or any(ch.isspace() for ch in origin):
        raise ApiConfigError(f"Invalid CORS origin: {origin!r}.")
    if "*" in origin:
        raise ApiConfigError("Wildcard CORS origins ('*') are forbidden.")
    parsed = urlsplit(origin)
    if parsed.scheme not in ("http", "https"):
        raise ApiConfigError(f"Invalid CORS origin scheme: {origin!r}.")
    if not parsed.netloc or parsed.hostname is None:
        raise ApiConfigError(f"Invalid CORS origin host: {origin!r}.")
    if parsed.username is not None or parsed.password is not None:
        raise ApiConfigError(f"CORS origin must not contain userinfo: {origin!r}.")
    if parsed.path not in ("", "/") or parsed.query or parsed.fragment:
        raise ApiConfigError(f"CORS origin must not contain path, query, or fragment: {origin!r}.")
    # Accessing parsed.port validates integer range if a port is specified.
    try:
        port = parsed.port
    except ValueError as exc:
        raise ApiConfigError(f"Invalid CORS origin port: {origin!r}.") from exc
    if port is not None and not (1 <= port <= MAX_PORT):
        raise ApiConfigError(f"Invalid CORS origin port: {origin!r}.")


def parse_cors_origins(raw: str | None) -> tuple[str, ...]:
    if raw is None or not raw.strip():
        return DEFAULT_CORS_ORIGINS
    origins = tuple(item.strip() for item in raw.split(",") if item.strip())
    if not origins:
        raise ApiConfigError("DATASTACK_CORS_ORIGINS must not be empty when set.")
    for origin in origins:
        _validate_cors_origin(origin)
    return origins


def _validate_strict_int(value: object, name: str, *, min_value: int, max_value: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ApiConfigError(f"{name} must be an integer.")
    if value < min_value or value > max_value:
        raise ApiConfigError(f"{name} must be between {min_value} and {max_value}.")
    return value


def _validate_finite_pos_float(value: object, name: str, *, max_value: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ApiConfigError(f"{name} must be a finite positive float.")
    try:
        val = float(value)
    except OverflowError as exc:
        raise ApiConfigError(f"{name} exceeds finite float range.") from exc
    if not math.isfinite(val) or val <= 0.0 or val > max_value:
        raise ApiConfigError(f"{name} must be finite and in (0, {max_value}].")
    return val


def _parse_bool(raw: str | None, default: bool) -> bool:
    if raw is None or not raw.strip():
        return default
    norm = raw.strip().lower()
    if norm in ("1", "true", "yes"):
        return True
    if norm in ("0", "false", "no"):
        return False
    raise ApiConfigError(f"Invalid boolean flag value: {raw!r}.")


def _parse_bounded_int(raw: str | None, default: int, name: str, *, min_value: int = 1, max_value: int) -> int:
    if raw is None or not raw.strip():
        return default
    try:
        val = int(raw.strip())
    except ValueError as exc:
        raise ApiConfigError(f"{name} must be an integer.") from exc
    return _validate_strict_int(val, name, min_value=min_value, max_value=max_value)


@dataclass(frozen=True)
class ApiConfig:
    api_key: str | None
    host: str = DEFAULT_API_HOST
    port: int = DEFAULT_API_PORT
    cors_origins: tuple[str, ...] = DEFAULT_CORS_ORIGINS
    max_body_bytes: int = DEFAULT_MAX_BODY_BYTES
    enable_docs: bool = False
    max_concurrent_inference: int = DEFAULT_MAX_CONCURRENT_INFERENCE
    pool_min_size: int = DEFAULT_POOL_MIN_SIZE
    pool_max_size: int = DEFAULT_POOL_MAX_SIZE
    pool_timeout_seconds: float = DEFAULT_POOL_TIMEOUT_SECONDS
    project_root: Path = DEFAULT_PROJECT_ROOT
    m7_artifacts_dir: Path = DEFAULT_M7_ARTIFACTS_DIR
    m8_artifacts_dir: Path = DEFAULT_M8_ARTIFACTS_DIR
    m9_artifacts_dir: Path = DEFAULT_M9_ARTIFACTS_DIR
    tracking_uri: str | None = None
    expected_m6_model_sha256: str | None = M6_EXPECTED_MODEL_SHA256
    db_config: DatabaseConfig | None = None
    ingest_db_config: DatabaseConfig | None = None
    dataset_path: Path = DEFAULT_DATASET_PATH
    kafka_bootstrap_servers: str = DEFAULT_BOOTSTRAP_SERVERS
    kafka_topic: str = DEFAULT_TOPIC
    metrics_token: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.host, str) or not self.host or any(ch.isspace() for ch in self.host):
            raise ApiConfigError("host must be a non-empty string without whitespace.")
        _validate_strict_int(self.port, "port", min_value=1, max_value=MAX_PORT)
        _validate_strict_int(self.max_body_bytes, "max_body_bytes", min_value=MIN_MAX_BODY_BYTES, max_value=MAX_MAX_BODY_BYTES)
        _validate_strict_int(
            self.max_concurrent_inference,
            "max_concurrent_inference",
            min_value=1,
            max_value=MAX_CONCURRENT_INFERENCE_LIMIT,
        )
        _validate_strict_int(self.pool_min_size, "pool_min_size", min_value=1, max_value=MAX_POOL_MIN_SIZE)
        _validate_strict_int(
            self.pool_max_size,
            "pool_max_size",
            min_value=self.pool_min_size,
            max_value=MAX_POOL_MAX_SIZE,
        )
        _validate_finite_pos_float(
            self.pool_timeout_seconds,
            "pool_timeout_seconds",
            max_value=MAX_POOL_TIMEOUT_SECONDS,
        )
        if not self.cors_origins:
            raise ApiConfigError("cors_origins must not be empty.")
        for origin in self.cors_origins:
            _validate_cors_origin(origin)

    def __repr__(self) -> str:
        return (
            f"ApiConfig(api_key={'***CONFIGURED***' if is_valid_api_key(self.api_key) else 'UNCONFIGURED'}, "
            f"metrics_token={'***CONFIGURED***' if is_valid_api_key(self.metrics_token) else 'UNCONFIGURED'}, "
            f"host={self.host!r}, port={self.port}, enable_docs={self.enable_docs}, "
            f"pool={self.pool_min_size}..{self.pool_max_size})"
        )

    @classmethod
    def from_env(
        cls,
        env: Mapping[str, str] | None = None,
        *,
        env_path: Path = DEFAULT_ENV_PATH,
        project_root: Path | None = None,
    ) -> "ApiConfig":
        if env is None:
            load_dotenv_file(env_path)
            source: Mapping[str, str] = os.environ
        else:
            source = env

        raw_key = source.get("DATASTACK_API_KEY")
        api_key = raw_key.strip() if isinstance(raw_key, str) and raw_key.strip() else None
        raw_metrics_token = source.get("DATASTACK_METRICS_TOKEN")
        metrics_token = (
            raw_metrics_token.strip()
            if isinstance(raw_metrics_token, str) and raw_metrics_token.strip()
            else None
        )

        host = (source.get("DATASTACK_API_HOST") or DEFAULT_API_HOST).strip()
        port = _parse_bounded_int(
            source.get("DATASTACK_API_PORT"),
            DEFAULT_API_PORT,
            "DATASTACK_API_PORT",
            min_value=1,
            max_value=MAX_PORT,
        )
        cors = parse_cors_origins(source.get("DATASTACK_CORS_ORIGINS"))
        max_body = _parse_bounded_int(
            source.get("DATASTACK_MAX_BODY_BYTES"),
            DEFAULT_MAX_BODY_BYTES,
            "DATASTACK_MAX_BODY_BYTES",
            min_value=MIN_MAX_BODY_BYTES,
            max_value=MAX_MAX_BODY_BYTES,
        )
        enable_docs = _parse_bool(source.get("DATASTACK_ENABLE_DOCS"), False)
        max_conc = _parse_bounded_int(
            source.get("DATASTACK_MAX_CONCURRENT_INFERENCE"),
            DEFAULT_MAX_CONCURRENT_INFERENCE,
            "DATASTACK_MAX_CONCURRENT_INFERENCE",
            min_value=1,
            max_value=MAX_CONCURRENT_INFERENCE_LIMIT,
        )
        pool_min = _parse_bounded_int(
            source.get("DATASTACK_POOL_MIN"),
            DEFAULT_POOL_MIN_SIZE,
            "DATASTACK_POOL_MIN",
            min_value=1,
            max_value=MAX_POOL_MIN_SIZE,
        )
        pool_max = _parse_bounded_int(
            source.get("DATASTACK_POOL_MAX"),
            DEFAULT_POOL_MAX_SIZE,
            "DATASTACK_POOL_MAX",
            min_value=pool_min,
            max_value=MAX_POOL_MAX_SIZE,
        )
        raw_timeout = source.get("DATASTACK_POOL_TIMEOUT_S")
        if raw_timeout is None or not raw_timeout.strip():
            pool_timeout = DEFAULT_POOL_TIMEOUT_SECONDS
        else:
            try:
                parsed_timeout = float(raw_timeout.strip())
            except (ValueError, OverflowError) as exc:
                raise ApiConfigError("DATASTACK_POOL_TIMEOUT_S must be a finite positive float.") from exc
            pool_timeout = _validate_finite_pos_float(
                parsed_timeout,
                "DATASTACK_POOL_TIMEOUT_S",
                max_value=MAX_POOL_TIMEOUT_SECONDS,
            )

        try:
            db_cfg = DatabaseConfig.from_env(env=source, env_path=env_path)
        except Exception:
            db_cfg = None

        ingest_db_cfg: DatabaseConfig | None = None
        ingest_user = (source.get("POSTGRES_INGEST_USER") or "").strip()
        ingest_password = (source.get("POSTGRES_INGEST_PASSWORD") or "").strip()
        if db_cfg is not None and ingest_user and ingest_password and not ingest_password.startswith("replace_with_"):
            try:
                ingest_db_cfg = DatabaseConfig(
                    host=db_cfg.host,
                    port=db_cfg.port,
                    dbname=db_cfg.dbname,
                    user=ingest_user,
                    password=ingest_password,
                    connect_timeout_seconds=db_cfg.connect_timeout_seconds,
                    statement_timeout_ms=db_cfg.statement_timeout_ms,
                    schema=db_cfg.schema,
                )
            except Exception:
                ingest_db_cfg = None

        raw_ds = (source.get("DATASTACK_DATASET_PATH") or "").strip()
        dataset_path = Path(raw_ds) if raw_ds else DEFAULT_DATASET_PATH
        kafka_bootstrap = (source.get("KAFKA_BOOTSTRAP_SERVERS") or DEFAULT_BOOTSTRAP_SERVERS).strip()
        kafka_topic = (source.get("KAFKA_TOPIC") or DEFAULT_TOPIC).strip()

        return cls(
            api_key=api_key,
            host=host,
            port=port,
            cors_origins=cors,
            max_body_bytes=max_body,
            enable_docs=enable_docs,
            max_concurrent_inference=max_conc,
            pool_min_size=pool_min,
            pool_max_size=pool_max,
            pool_timeout_seconds=pool_timeout,
            project_root=project_root if project_root is not None else DEFAULT_PROJECT_ROOT,
            tracking_uri=source.get("DATASTACK_MLFLOW_TRACKING_URI") or None,
            db_config=db_cfg,
            ingest_db_config=ingest_db_cfg,
            dataset_path=dataset_path,
            kafka_bootstrap_servers=kafka_bootstrap,
            kafka_topic=kafka_topic,
            metrics_token=metrics_token,
        )
