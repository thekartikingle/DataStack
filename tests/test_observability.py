"""Focused unit & configuration tests for DataStack M12 observability, monitoring, and recovery."""

from __future__ import annotations

import io
import json
import logging
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
import yaml
from fastapi.testclient import TestClient

from datastack.api.app import create_app
from datastack.api.config import ApiConfig
from datastack.api.inference import MonitoringService
from datastack.db import DatabaseConfig
from datastack.kafka_config import KafkaConfig
from datastack.logging_utils import JsonLogFormatter, get_structured_logger, log_operational_event, redact_sensitive_text
from datastack.metrics import DataStackMetrics, read_cli_metric_snapshots, write_cli_metric_snapshot
from datastack.monitoring_collector import collect_monitoring_state, probe_kafka_consumer_lag, probe_postgres_status
from datastack.recovery_verify import (
    main as recovery_main,
    simulate_compose_service_recovery,
    verify_invalid_transaction_rejection,
)
from tests.test_api import TEST_API_KEY, _FakeRepo, _make_lightweight_monitoring, _make_lightweight_serving, _sample_features


def test_metrics_isolated_registries_and_http_inference_instrumentation(tmp_path: Path):
    # Creating multiple DataStackMetrics instances must never raise duplicate collector errors.
    m1 = DataStackMetrics()
    m2 = DataStackMetrics()
    assert m1.registry is not m2.registry

    metrics_tok = "metrics_only_bearer_token_at_least_32_characters_01"
    cfg = ApiConfig(api_key=TEST_API_KEY, metrics_token=metrics_tok, project_root=tmp_path)
    app = create_app(
        cfg,
        serving_service=_make_lightweight_serving(prob=0.2, lower=0.1, upper=0.5),
        monitoring_service=_make_lightweight_monitoring(),
        tx_repository=_FakeRepo(healthy=True, rows=[]),
        metrics=m1,
        load_champion_on_startup=False,
        load_monitoring_on_startup=False,
        open_db_pool_on_startup=False,
    )
    client = TestClient(app, raise_server_exceptions=False)
    hdrs = {"X-API-Key": TEST_API_KEY}

    # /metrics must enforce auth (401 without credentials; allows X-API-Key or Bearer token)
    assert client.get("/metrics").status_code == 401
    assert client.get("/metrics", headers={"Authorization": "Bearer wrong"}).status_code == 401

    assert client.get("/health").status_code == 200
    assert client.get("/ready").status_code == 200
    tx_id = "a" * 64
    assert client.get(f"/api/v1/transactions/{tx_id}", headers=hdrs).status_code == 404
    assert client.post("/api/v1/predict", json=_sample_features(), headers=hdrs).status_code == 200
    assert client.get("/nonexistent-raw-path").status_code == 404

    # Trigger inference failure counter
    with patch("datastack.api.inference.explain_single_transaction", side_effect=RuntimeError("boom")):
        assert client.post("/api/v1/explain", json=_sample_features(), headers=hdrs).status_code == 500

    # Scrape /metrics using Bearer metrics_token
    scrape = client.get("/metrics", headers={"Authorization": f"Bearer {metrics_tok}"})
    assert scrape.status_code == 200
    text = scrape.text

    # Normalized route template used; raw 64-hex event_id and raw unknown URL must never appear.
    assert 'route="/api/v1/transactions/{event_id}"' in text
    assert 'route="unmatched"' in text
    assert tx_id not in text
    assert "nonexistent-raw-path" not in text
    assert "datastack_http_requests_total" in text
    assert "datastack_http_request_duration_seconds_bucket" in text
    assert "datastack_http_error_responses_total" in text
    assert "datastack_http_active_requests 0.0" in text or "datastack_http_active_requests 1.0" in text
    assert "datastack_inference_prediction_duration_seconds_count 1.0" in text
    assert 'datastack_inference_failures_total{error_type="RuntimeError",operation="explain"} 1.0' in text


def test_metrics_endpoint_fails_closed_when_unconfigured(tmp_path: Path):
    cfg = ApiConfig(api_key=None, metrics_token=None, project_root=tmp_path)
    app = create_app(
        cfg,
        serving_service=_make_lightweight_serving(),
        monitoring_service=MonitoringService(),
        tx_repository=_FakeRepo(healthy=True),
        load_champion_on_startup=False,
        load_monitoring_on_startup=False,
        open_db_pool_on_startup=False,
    )
    client = TestClient(app, raise_server_exceptions=False)
    assert client.get("/metrics").status_code == 503


def test_structured_logging_json_redaction_and_no_duplicate_handlers():
    logger1 = get_structured_logger("datastack.test.obs")
    logger2 = get_structured_logger("datastack.test.obs")
    assert len(logger1.handlers) == 1
    assert logger1 is logger2

    buf = io.StringIO()
    handler = logging.StreamHandler(buf)
    handler.setFormatter(JsonLogFormatter())
    test_logger = logging.getLogger("datastack.test.capture")
    test_logger.handlers.clear()
    test_logger.addHandler(handler)
    test_logger.setLevel(logging.INFO)
    test_logger.propagate = False

    secret = "super_secret_api_key_value_123456"
    log_operational_event(
        test_logger,
        logging.INFO,
        component="api",
        operation="startup",
        outcome="success",
        message=f"Connected postgresql://ds:dbpass123@127.0.0.1:5433/datastack token={secret}",
        duration_seconds=0.125,
        correlation_id="req-001",
        secrets=(secret,),
    )
    line = buf.getvalue().strip()
    parsed = json.loads(line)
    assert parsed["component"] == "api"
    assert parsed["operation"] == "startup"
    assert parsed["outcome"] == "success"
    assert parsed["duration_seconds"] == 0.125
    assert parsed["correlation_id"] == "req-001"
    assert secret not in line
    assert "dbpass123" not in line
    assert "***REDACTED***" in line
    assert "timestamp_utc" in parsed
    assert redact_sensitive_text("password=abc123") == "password=***REDACTED***"


def test_kafka_lag_calculation_missing_offsets_and_broker_down():
    cfg = KafkaConfig(bootstrap_servers="127.0.0.1:9092", topic="datastack.transactions.v1")

    # 1. Valid committed offsets vs high watermarks -> exact lag
    admin_ok = MagicMock()
    admin_ok.list_topics.return_value = SimpleNamespace(
        topics={"datastack.transactions.v1": SimpleNamespace(error=None, partitions={0: object(), 1: object()})}
    )
    cons_ok = MagicMock()
    cons_ok.committed.return_value = [
        SimpleNamespace(partition=0, offset=100),
        SimpleNamespace(partition=1, offset=45),
    ]
    cons_ok.get_watermark_offsets.side_effect = [(0, 100), (0, 60)]
    res_ok = probe_kafka_consumer_lag(cfg, consumer_group="g1", admin_client=admin_ok, offset_consumer=cons_ok)
    assert res_ok.broker_up is True
    assert res_ok.status == "ok"
    assert res_ok.partitions[0].lag == 0
    assert res_ok.partitions[1].lag == 15

    # 2. Uncommitted offsets (-1001) distinguished from genuine zero lag
    cons_missing = MagicMock()
    cons_missing.committed.return_value = [SimpleNamespace(partition=0, offset=-1001)]
    cons_missing.get_watermark_offsets.return_value = (0, 50)
    admin_one = MagicMock()
    admin_one.list_topics.return_value = SimpleNamespace(
        topics={"datastack.transactions.v1": SimpleNamespace(error=None, partitions={0: object()})}
    )
    res_missing = probe_kafka_consumer_lag(cfg, consumer_group="g2", admin_client=admin_one, offset_consumer=cons_missing)
    assert res_missing.broker_up is True
    assert res_missing.status == "unavailable_offsets"
    assert res_missing.partitions[0].lag is None
    assert res_missing.partitions[0].status == "no_committed_offset"

    # 3. Broker unreachable
    admin_down = MagicMock()
    admin_down.list_topics.side_effect = RuntimeError("broker down")
    res_down = probe_kafka_consumer_lag(cfg, consumer_group="g1", admin_client=admin_down, offset_consumer=cons_ok)
    assert res_down.broker_up is False
    assert res_down.status == "broker_unreachable"


def test_postgres_probe_failure_redacts_password_and_cli_snapshots(tmp_path: Path):
    db_cfg = DatabaseConfig(host="127.0.0.1", port=5433, dbname="datastack", user="ds", password="pg_secret_pw_99")
    with patch("datastack.monitoring_collector.connect_db", side_effect=RuntimeError("failed for pg_secret_pw_99")):
        pg = probe_postgres_status(db_cfg)
    assert pg["up"] is False
    assert "pg_secret_pw_99" not in str(pg["error"])

    write_cli_metric_snapshot("audit", {"valid_records": 10, "rejected_records": 1, "reconciled": True}, project_root=tmp_path)
    write_cli_metric_snapshot("replay", {"emitted_events": 5, "rejected_records": 0, "reconciled": True}, project_root=tmp_path)
    snaps = read_cli_metric_snapshots(project_root=tmp_path)
    assert set(snaps.keys()) == {"audit", "replay"}

    metrics = DataStackMetrics()
    with (
        patch("datastack.monitoring_collector.probe_kafka_consumer_lag") as mock_lag,
        patch("datastack.monitoring_collector.probe_postgres_status", return_value={"up": True, "duration_seconds": 0.01, "counts": {"transactions": 100}, "error": None}),
    ):
        mock_lag.return_value = SimpleNamespace(
            broker_up=True,
            topic="datastack.transactions.v1",
            consumer_group="g1",
            status="ok",
            partitions=(),
            to_dict=lambda: {"broker_up": True, "status": "ok"},
        )
        collect_monitoring_state(metrics, kafka_config=KafkaConfig(), db_config=db_cfg, project_root=tmp_path)

    rendered = metrics.render_prometheus_text().decode("utf-8")
    assert 'datastack_reliability_audit_last_run_records{outcome="valid"} 10.0' in rendered
    assert 'datastack_postgres_canonical_table_rows{table="transactions"} 100.0' in rendered


def test_recovery_verification_and_monitoring_configs(monkeypatch, tmp_path):
    invalid_res = verify_invalid_transaction_rejection()
    assert invalid_res["synthetic_negative_fixture"] is True
    assert invalid_res["rejected"] is True

    # Requires --confirm-disruptive before loading DB config or touching services
    import os

    for key in list(os.environ):
        if key.startswith("POSTGRES_"):
            monkeypatch.delenv(key, raising=False)
    repo_root = Path.cwd()
    monkeypatch.chdir(tmp_path)
    try:
        with patch("datastack.recovery_verify.DatabaseConfig.from_env", side_effect=AssertionError("must not load DB config")):
            assert recovery_main(["full-disruptive"]) == 2
    finally:
        monkeypatch.chdir(repo_root)

    # Simulated Compose stop/start always runs start even if probe raises
    calls: list[list[str]] = []
    probe_states = iter([False, False, True])

    def _runner(cmd: list[str]):
        calls.append(cmd)
        return SimpleNamespace(returncode=0)

    rec = simulate_compose_service_recovery(
        "postgres",
        lambda: next(probe_states),
        compose_runner=_runner,
        poll_interval_seconds=0.0,
        restore_timeout_seconds=5.0,
        sleep_fn=lambda _s: None,
    )
    assert calls == [["docker", "compose", "stop", "postgres"], ["docker", "compose", "start", "postgres"]]
    assert rec["failure_detected"] is True
    assert rec["restored"] is True

    # Validate Prometheus, alert rules, and Grafana dashboard configs
    prom_cfg = yaml.safe_load(Path("monitoring/prometheus/prometheus.yml").read_text(encoding="utf-8"))
    assert prom_cfg["rule_files"] == ["/etc/prometheus/alerts.yml"]
    api_job = next(j for j in prom_cfg["scrape_configs"] if j["job_name"] == "datastack-api")
    assert api_job["metrics_path"] == "/metrics"
    assert api_job["authorization"] == {
        "type": "Bearer",
        "credentials_file": "/etc/prometheus/secrets/metrics_token",
    }
    alerts_cfg = yaml.safe_load(Path("monitoring/prometheus/alerts.yml").read_text(encoding="utf-8"))
    rule_names = {r["alert"] for r in alerts_cfg["groups"][0]["rules"]}
    assert {
        "DataStackTargetDown",
        "DataStackApiHighErrorRate",
        "DataStackApiHighLatencyP95",
        "DataStackKafkaConsumerLagHigh",
        "DataStackPostgresConnectivityDown",
    }.issubset(rule_names)

    dash = json.loads(Path("monitoring/grafana/dashboards/datastack_operations.json").read_text(encoding="utf-8"))
    assert len(dash["panels"]) == 8

    # Panel 1: single authoritative job per availability indicator, 1=UP/green, 0=DOWN/red, missing=UNKNOWN
    avail_panel = next(p for p in dash["panels"] if p["id"] == 1)
    avail_exprs = [t["expr"] for t in avail_panel["targets"]]
    assert 'datastack_postgres_connectivity_up{job="datastack-exporter"}' in avail_exprs
    assert 'datastack_kafka_broker_up{job="datastack-exporter"}' in avail_exprs
    assert 'up{job="datastack-api"}' in avail_exprs
    assert avail_panel["fieldConfig"]["defaults"]["noValue"] == "UNKNOWN"

    # Panels 2-4 and application alert rules exclude GET /metrics scrape traffic
    for pid in (2, 3, 4):
        panel = next(p for p in dash["panels"] if p["id"] == pid)
        assert all('route!="/metrics"' in t["expr"] for t in panel["targets"])
    for alert_name in ("DataStackApiHighErrorRate", "DataStackApiHighLatencyP95"):
        rule = next(r for r in alerts_cfg["groups"][0]["rules"] if r["alert"] == alert_name)
        assert 'route!="/metrics"' in rule["expr"]
    pg_rule = next(r for r in alerts_cfg["groups"][0]["rules"] if r["alert"] == "DataStackPostgresConnectivityDown")
    assert 'job="datastack-exporter"' in pg_rule["expr"]

    # Panel 7: canonical record counts use neutral fixed text color, not threshold red
    pg_panel = next(p for p in dash["panels"] if p["id"] == 7)
    assert pg_panel["fieldConfig"]["defaults"]["color"] == {"mode": "fixed", "fixedColor": "text"}


def test_recovery_replay_config_valid_without_mocking_validation():
    """Regression test: verify_duplicate_safe_replay_persistence constructs valid unpaced ReplayConfig."""
    from datastack.recovery_verify import verify_duplicate_safe_replay_persistence

    fake_pub = SimpleNamespace(
        reconciled=True,
        acknowledged=5,
        acknowledged_event_ids=("a" * 64,),
    )
    fake_persist = SimpleNamespace(
        completed_target=True,
        validated_events=5,
        inserted_transactions=5,
        existing_identical_transactions=0,
        persisted_event_ids=("a" * 64,),
    )
    db_cfg = DatabaseConfig(host="127.0.0.1", port=5433, dbname="datastack", user="ds", password="pw")
    with (
        patch("datastack.recovery_verify.publish_replay_events", return_value=fake_pub) as mock_pub,
        patch("datastack.recovery_verify.connect_db", return_value=MagicMock()),
        patch("datastack.recovery_verify.persist_kafka_events", return_value=fake_persist),
    ):
        res = verify_duplicate_safe_replay_persistence(
            kafka_config=KafkaConfig(),
            db_config=db_cfg,
            max_events=5,
        )
    passed_cfg = mock_pub.call_args.args[1]
    assert passed_cfg.unpaced is True
    assert passed_cfg.speed is None
    assert passed_cfg.max_events == 5
    # New inserts on an already-seeded recovery scenario are reconciled, NOT duplicate_safe_verified.
    assert res["reconciled"] is True
    assert res["duplicate_safe_verified"] is False


def test_recovery_api_url_loopback_auth_and_no_redirect():
    import urllib.error
    import urllib.request
    from datastack.recovery_verify import _NoRedirectHandler, _validate_loopback_api_url, probe_api_readiness_and_transactions

    # Loopback enforcement
    assert _validate_loopback_api_url("http://127.0.0.1:8000/") == "http://127.0.0.1:8000"
    assert _validate_loopback_api_url("http://localhost:8000") == "http://localhost:8000"
    for bad_url in (
        "http://example.com:8000",
        "http://user:pass@127.0.0.1:8000",
        "ftp://127.0.0.1:8000",
        "http://127.0.0.1:8000?foo=bar",
    ):
        with pytest.raises(ValueError):
            _validate_loopback_api_url(bad_url)

    # Redirect handler must refuse to forward requests/credentials
    handler = _NoRedirectHandler()
    req = urllib.request.Request("http://127.0.0.1:8000/api/v1/transactions", headers={"X-API-Key": "secret"})
    with pytest.raises(urllib.error.HTTPError, match="Redirect blocked"):
        handler.redirect_request(req, None, 302, "Found", {}, "http://evil.example/")

    # Missing API key must fail verification (verified=False, transactions_ok=False)
    fake_ready = MagicMock()
    fake_ready.status = 200
    fake_ready.read.return_value = b'{"status":"ready","serving_ready":true,"database_ready":true}'
    fake_ready.__enter__.return_value = fake_ready
    fake_ready.__exit__.return_value = False
    fake_opener = MagicMock()
    fake_opener.open.return_value = fake_ready
    with patch("datastack.recovery_verify.urllib.request.build_opener", return_value=fake_opener):
        res = probe_api_readiness_and_transactions("http://127.0.0.1:8000", api_key=None)
    assert res["ready_ok"] is True
    assert res["transactions_ok"] is False
    assert res["verified"] is False
