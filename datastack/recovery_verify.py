"""Controlled failure and recovery verification CLI for DataStack (Milestone 12).

Non-disruptive checks (baseline health + synthetic malformed input rejection) run by default.
Disruptive service stop/start simulations require explicit ``--confirm-disruptive`` opt-in
and always restore affected Compose services inside ``finally:`` blocks without deleting
existing topics, database records, volumes, or model artifacts.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable, Sequence

from datastack.contracts import V_FEATURE_COLUMNS, validate_record
from datastack.db import DatabaseConfig, connect_db
from datastack.kafka_config import DEFAULT_BOOTSTRAP_SERVERS, DEFAULT_TOPIC, KafkaConfig
from datastack.kafka_persistence import persist_kafka_events
from datastack.kafka_producer import publish_replay_events
from datastack.logging_utils import get_structured_logger, log_operational_event
from datastack.manifest import DEFAULT_DATASET_PATH, VERIFIED_ULB_SHA256, _safe_write_stream
from datastack.monitoring_collector import probe_kafka_consumer_lag, probe_postgres_status
from datastack.replay import ReplayConfig, generate_replay_run_id

_LOGGER = get_structured_logger("datastack.recovery")
RECOVERY_VERIFY_GROUP = "datastack-verify-m12-recovery"


def verify_invalid_transaction_rejection() -> dict[str, Any]:
    """Verify invalid/poison inputs (clearly labeled synthetic fixture) fail closed."""
    synthetic_bad = {
        "Time": "10.0",
        "Amount": "NaN",
        **{col: "0.0" for col in V_FEATURE_COLUMNS},
        "Class": "1",
    }
    res = validate_record(
        synthetic_bad,
        dataset_sha256=VERIFIED_ULB_SHA256,
        source_row_id=1,
    )
    return {
        "synthetic_negative_fixture": True,
        "rejected": not res.is_valid,
        "reason_codes": list(res.quarantine.reason_codes) if res.quarantine else [],
    }


_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Block HTTP redirects so X-API-Key is never forwarded to another destination."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code, f"Redirect blocked ({msg})", headers, fp)


def _validate_loopback_api_url(api_base_url: str) -> str:
    parsed = urllib.parse.urlsplit(api_base_url.strip())
    if parsed.scheme not in ("http", "https"):
        raise ValueError(f"Unsupported API URL scheme: {parsed.scheme!r}. Expected http or https.")
    if parsed.hostname is None or parsed.hostname.lower() not in _LOOPBACK_HOSTS:
        raise ValueError("API verification URL must target a loopback host (127.0.0.1, localhost, or ::1).")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("API verification URL must not embed credentials.")
    if parsed.query or parsed.fragment:
        raise ValueError("API verification URL must not contain query or fragment components.")
    return api_base_url.strip().rstrip("/")


def probe_api_readiness_and_transactions(
    api_base_url: str,
    *,
    api_key: str | None = None,
    timeout_seconds: float = 5.0,
) -> dict[str, Any]:
    """Verify FastAPI /ready and authenticated /api/v1/transactions access on loopback only."""
    base = _validate_loopback_api_url(api_base_url)
    # Explicitly disable inherited system HTTP(S)_PROXY settings and block redirects.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirectHandler())
    ready_ok = False
    ready_status: int | None = None
    ready_body: dict[str, Any] = {}
    tx_ok: bool | None = None
    tx_status: int | None = None
    tx_error: str | None = None

    try:
        with opener.open(f"{base}/ready", timeout=timeout_seconds) as resp:
            ready_status = int(resp.status)
            ready_body = json.loads(resp.read().decode("utf-8"))
            ready_ok = ready_status == 200 and bool(ready_body.get("database_ready")) and bool(ready_body.get("serving_ready"))
    except urllib.error.HTTPError as exc:
        ready_status = int(exc.code)
        try:
            ready_body = json.loads(exc.read().decode("utf-8"))
        except Exception:
            ready_body = {}
    except Exception:
        ready_status = None

    if not api_key or not api_key.strip():
        tx_ok = False
        tx_error = "Missing DATASTACK_API_KEY; authenticated transaction check required."
    elif ready_ok:
        req = urllib.request.Request(
            f"{base}/api/v1/transactions?page=1&page_size=1",
            headers={"X-API-Key": api_key.strip(), "Accept": "application/json"},
        )
        try:
            with opener.open(req, timeout=timeout_seconds) as resp:
                tx_status = int(resp.status)
                tx_body = json.loads(resp.read().decode("utf-8"))
                tx_ok = tx_status == 200 and isinstance(tx_body.get("items"), list)
        except urllib.error.HTTPError as exc:
            tx_status = int(exc.code)
            tx_ok = False
            tx_error = f"HTTP {tx_status}"
        except Exception:
            tx_ok = False
            tx_error = "request_failed"

    verified = bool(ready_ok) and (tx_ok is True)
    return {
        "api_base_url": base,
        "ready_http_status": ready_status,
        "serving_ready": ready_body.get("serving_ready"),
        "database_ready": ready_body.get("database_ready"),
        "ready_ok": ready_ok,
        "transactions_http_status": tx_status,
        "transactions_ok": tx_ok,
        "transactions_error": tx_error,
        "verified": verified,
    }


def verify_duplicate_safe_replay_persistence(
    *,
    dataset_path: Path = DEFAULT_DATASET_PATH,
    kafka_config: KafkaConfig,
    db_config: DatabaseConfig,
    max_events: int = 5,
    group_id: str = RECOVERY_VERIFY_GROUP,
) -> dict[str, Any]:
    """Replay genuine historical records twice and verify idempotent PostgreSQL persistence."""
    start = time.monotonic()
    run_id = generate_replay_run_id()
    replay_cfg = ReplayConfig(
        expected_sha256=VERIFIED_ULB_SHA256,
        speed=None,
        unpaced=True,
        max_events=max_events,
    )
    pub = publish_replay_events(dataset_path, replay_cfg, kafka_config, replay_run_id=run_id)
    conn = connect_db(db_config)
    try:
        persist = persist_kafka_events(
            kafka_config,
            conn,
            max_events=max_events,
            idle_timeout_seconds=10.0,
            group_id=group_id,
            filter_run_id=run_id,
        )
    finally:
        conn.close()

    reconciled = (
        pub.reconciled
        and persist.completed_target
        and set(pub.acknowledged_event_ids) == set(persist.persisted_event_ids)
    )
    duplicate_safe_verified = (
        reconciled
        and persist.inserted_transactions == 0
        and persist.existing_identical_transactions == max_events
    )
    return {
        "replay_run_id": run_id,
        "group_id": group_id,
        "published_acknowledged": pub.acknowledged,
        "persisted_validated": persist.validated_events,
        "inserted_transactions": persist.inserted_transactions,
        "existing_identical_transactions": persist.existing_identical_transactions,
        "reconciled": reconciled,
        "duplicate_safe_verified": duplicate_safe_verified,
        "duration_seconds": round(time.monotonic() - start, 4),
    }


def simulate_compose_service_recovery(
    service_name: str,
    probe_fn: Callable[[], bool],
    *,
    compose_runner: Callable[[list[str]], subprocess.CompletedProcess[str]] | None = None,
    poll_interval_seconds: float = 0.5,
    restore_timeout_seconds: float = 30.0,
    monotonic_fn: Callable[[], float] = time.monotonic,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Stop one Compose service, confirm failure detection, restore it, and time recovery."""
    if service_name not in ("kafka", "postgres"):
        raise ValueError(f"Unsupported Compose service for controlled recovery test: {service_name!r}")

    def _default_runner(cmd: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(cmd, capture_output=True, text=True, check=True)

    run_cmd = compose_runner or _default_runner
    t0 = monotonic_fn()
    failure_detected = False
    restored = False
    detection_duration = 0.0
    recovery_duration = 0.0

    try:
        run_cmd(["docker", "compose", "stop", service_name])
        failure_detected = not probe_fn()
        detection_duration = monotonic_fn() - t0
        log_operational_event(
            _LOGGER,
            logging.WARNING,
            component="recovery_verify",
            operation=f"stop_{service_name}",
            outcome="failure_detected" if failure_detected else "probe_still_up",
            message=f"Stopped {service_name} for controlled recovery check.",
            duration_seconds=detection_duration,
        )
    finally:
        t_restore = monotonic_fn()
        run_cmd(["docker", "compose", "start", service_name])
        deadline = t_restore + restore_timeout_seconds
        while monotonic_fn() < deadline:
            if probe_fn():
                restored = True
                break
            sleep_fn(poll_interval_seconds)
        recovery_duration = monotonic_fn() - t_restore
        log_operational_event(
            _LOGGER,
            logging.INFO,
            component="recovery_verify",
            operation=f"restore_{service_name}",
            outcome="restored" if restored else "timeout",
            message=f"Restored {service_name} after controlled stop.",
            duration_seconds=recovery_duration,
        )

    return {
        "service": service_name,
        "failure_detected": failure_detected,
        "restored": restored,
        "detection_duration_seconds": round(detection_duration, 4),
        "recovery_duration_seconds": round(recovery_duration, 4),
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="datastack.recovery_verify",
        description="M12 controlled failure and recovery verification CLI.",
    )
    parser.add_argument("mode", choices=("baseline", "replay-check", "full-disruptive"))
    parser.add_argument("--confirm-disruptive", action="store_true")
    parser.add_argument("--bootstrap-servers", default=DEFAULT_BOOTSTRAP_SERVERS)
    parser.add_argument("--topic", default=DEFAULT_TOPIC)
    parser.add_argument("--max-events", type=int, default=5)
    parser.add_argument("--api-url", default=None, help="Optional FastAPI base URL (e.g. http://127.0.0.1:8000) to verify /ready and transactions.")
    args = parser.parse_args(argv)

    if args.mode == "full-disruptive" and not args.confirm_disruptive:
        _safe_write_stream(
            json.dumps(
                {
                    "error": "full-disruptive requires explicit --confirm-disruptive flag.",
                    "status": "aborted",
                },
                indent=2,
            ),
            sys.stderr,
        )
        return 2

    kafka_cfg = KafkaConfig(bootstrap_servers=args.bootstrap_servers, topic=args.topic)
    db_cfg = DatabaseConfig.from_env()

    if args.mode == "baseline":
        lag = probe_kafka_consumer_lag(kafka_cfg, consumer_group=RECOVERY_VERIFY_GROUP)
        pg = probe_postgres_status(db_cfg)
        invalid_chk = verify_invalid_transaction_rejection()
        out: dict[str, Any] = {
            "mode": "baseline",
            "kafka_broker_up": lag.broker_up,
            "postgres_up": pg["up"],
            "postgres_counts": pg["counts"],
            "invalid_transaction_rejection": invalid_chk,
        }
        api_ok = True
        if args.api_url:
            api_chk = probe_api_readiness_and_transactions(
                args.api_url,
                api_key=os.environ.get("DATASTACK_API_KEY"),
            )
            out["api_check"] = api_chk
            api_ok = bool(api_chk["verified"])
        _safe_write_stream(json.dumps(out, indent=2, ensure_ascii=True), sys.stdout)
        return 0 if (lag.broker_up and pg["up"] and invalid_chk["rejected"] and api_ok) else 1

    if args.mode == "replay-check":
        res = verify_duplicate_safe_replay_persistence(
            kafka_config=kafka_cfg,
            db_config=db_cfg,
            max_events=args.max_events,
        )
        _safe_write_stream(json.dumps(res, indent=2, ensure_ascii=True), sys.stdout)
        return 0 if res["duplicate_safe_verified"] else 1

    kafka_rec = simulate_compose_service_recovery(
        "kafka",
        lambda: probe_kafka_consumer_lag(kafka_cfg, consumer_group=RECOVERY_VERIFY_GROUP).broker_up,
    )
    pg_rec = simulate_compose_service_recovery(
        "postgres",
        lambda: bool(probe_postgres_status(db_cfg)["up"]),
    )
    replay_rec = verify_duplicate_safe_replay_persistence(
        kafka_config=kafka_cfg,
        db_config=db_cfg,
        max_events=args.max_events,
    )
    invalid_chk = verify_invalid_transaction_rejection()
    report: dict[str, Any] = {
        "mode": "full-disruptive",
        "kafka_recovery": kafka_rec,
        "postgres_recovery": pg_rec,
        "duplicate_safe_replay": replay_rec,
        "invalid_transaction_rejection": invalid_chk,
    }
    api_ok = True
    if args.api_url:
        api_chk = probe_api_readiness_and_transactions(
            args.api_url,
            api_key=os.environ.get("DATASTACK_API_KEY"),
        )
        report["api_recovery_check"] = api_chk
        api_ok = bool(api_chk["verified"])
    _safe_write_stream(json.dumps(report, indent=2, ensure_ascii=True), sys.stdout)
    ok = (
        kafka_rec["failure_detected"]
        and kafka_rec["restored"]
        and pg_rec["failure_detected"]
        and pg_rec["restored"]
        and replay_rec["duplicate_safe_verified"]
        and invalid_chk["rejected"]
        and api_ok
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
