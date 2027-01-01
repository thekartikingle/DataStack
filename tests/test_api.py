"""Focused unit, security, registry, lifespan, and live PostgreSQL tests for M10 FastAPI backend."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
import pytest
from fastapi.testclient import TestClient

from datastack.api.app import create_app
from datastack.api.config import ApiConfig, ApiConfigError, parse_cors_origins
from datastack.api.inference import (
    SNAPSHOT_SEMANTICS,
    MonitoringService,
    ServingService,
    ServingSnapshot,
    ServingUnavailableError,
    load_verified_champion_snapshot,
)
from datastack.api.repositories import DatabaseUnavailableError, ReadOnlyTransactionRepository
from datastack.api.security import MaxBodySizeMiddleware
from datastack.contracts import V_FEATURE_COLUMNS
from datastack.db import DatabaseConfig
from datastack.explainability import ExplainabilityError
from datastack.ml_compare import M6_EXPECTED_MODEL_SHA256
from datastack.ml_data import MODEL_FEATURE_COLUMNS
from tests.test_ml_lifecycle import _seed_isolated_m6_m7_m8

TEST_API_KEY = "test_only_random_api_key_at_least_32_characters_long_01"
_FAKE_MODEL_SHA = "1" * 64
_FAKE_DATASET_SHA = "2" * 64
_FAKE_POLICY_SHA = "3" * 64


def _sample_features(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {"Time": 100.0, "Amount": 42.5}
    for idx, col in enumerate(V_FEATURE_COLUMNS):
        payload[col] = float((idx % 5) - 2) * 0.25
    payload.update(overrides)
    return payload


class _FakeModel:
    def __init__(self, prob: float = 0.2) -> None:
        self.prob = prob

    def predict_proba(self, _X) -> np.ndarray:
        return np.array([[1.0 - self.prob, self.prob]], dtype=np.float64)


class _FakeRepo:
    def __init__(self, *, healthy: bool = True, rows: list[dict] | None = None) -> None:
        self.healthy = healthy
        self.rows = rows or []
        self.opened = False
        self.closed = False

    def open(self) -> None:
        self.opened = True
        if not self.healthy:
            raise RuntimeError("db down")

    def close(self) -> None:
        self.closed = True

    def ping(self) -> bool:
        return self.healthy

    def list_transactions(self, *, page: int = 1, page_size: int = 50) -> dict:
        if not self.healthy:
            raise DatabaseUnavailableError("db unavailable")
        start = (page - 1) * page_size
        items = self.rows[start : start + page_size]
        return {
            "items": items,
            "page": page,
            "page_size": page_size,
            "total_count": len(self.rows),
            "has_more": (start + len(items)) < len(self.rows),
            "persisted_predictions_available": False,
            "record_origin": "persisted_historical_transaction",
        }

    def get_transaction(self, event_id: str) -> dict | None:
        if not self.healthy:
            raise DatabaseUnavailableError("db unavailable")
        for r in self.rows:
            if r["event_id"] == event_id:
                return r
        return None


def _make_lightweight_serving(*, prob: float = 0.2, lower: float = 0.1, upper: float = 0.5) -> ServingService:
    policy = {
        "policy_schema_version": "1.0",
        "policy_version": "m8-v1.0",
        "model_family": "random_forest",
        "model_sha256": _FAKE_MODEL_SHA,
        "dataset_sha256": _FAKE_DATASET_SHA,
        "lower_threshold": lower,
        "upper_threshold": upper,
        "operational_targets": {"min_high_precision": 0.8, "max_combined_alert_rate": 0.005},
    }
    snap = ServingSnapshot(
        registered_model="datastack-fraud-classifier",
        alias="champion",
        registry_version="2",
        model_family="random_forest",
        model_sha256=_FAKE_MODEL_SHA,
        dataset_sha256=_FAKE_DATASET_SHA,
        policy_version="m8-v1.0",
        policy_sha256=_FAKE_POLICY_SHA,
        score_semantics="uncalibrated_supervised_probability",
        loaded_at_utc="2026-12-30T00:00:00+00:00",
        model=_FakeModel(prob=prob),
        explainer=object(),
        fraud_class_index=1,
        lower_threshold=lower,
        upper_threshold=upper,
        _policy_json=json.dumps(policy, sort_keys=True, ensure_ascii=True),
    )
    svc = ServingService(max_concurrent_inference=2)
    svc.set_snapshot(snap)
    return svc


def _make_lightweight_monitoring() -> MonitoringService:
    mon = MonitoringService()
    mon.set_metrics_payload(
        {
            "evaluation_origin": "verified_historical_offline_evaluation_not_live_metrics",
            "snapshot_semantics": SNAPSHOT_SEMANTICS,
            "verified_at_utc": "2026-12-30T00:00:00+00:00",
            "dataset_sha256": _FAKE_DATASET_SHA,
            "recommended_model_family": "random_forest",
            "splits": {},
            "models": {"random_forest": {"artifact_sha256": _FAKE_MODEL_SHA}},
            "curves_filename": "comparison_curves.json",
            "curves_sha256": "4" * 64,
        }
    )
    mon.set_drift_payload(
        {
            "schema_version": "1.1",
            "report_type": "historical_validation_replay_not_live_production_monitoring",
            "dataset_sha256": _FAKE_DATASET_SHA,
            "model_sha256": _FAKE_MODEL_SHA,
            "policy_version": "m8-v1.0",
            "policy_sha256": _FAKE_POLICY_SHA,
            "report_sha256": "5" * 64,
            "snapshot_semantics": SNAPSHOT_SEMANTICS,
            "verified_at_utc": "2026-12-30T00:00:00+00:00",
            "windows": [],
        }
    )
    return mon


def _build_light_client(
    tmp_path: Path,
    *,
    api_key: str | None = TEST_API_KEY,
    serving: ServingService | None = None,
    monitoring: MonitoringService | None = None,
    repo: _FakeRepo | None = None,
    max_body_bytes: int = 65536,
    cors_origins: tuple[str, ...] = ("http://localhost:5173",),
) -> TestClient:
    cfg = ApiConfig(
        api_key=api_key,
        cors_origins=cors_origins,
        max_body_bytes=max_body_bytes,
        enable_docs=False,
        project_root=tmp_path,
        expected_m6_model_sha256=M6_EXPECTED_MODEL_SHA256,
    )
    app = create_app(
        cfg,
        serving_service=serving if serving is not None else _make_lightweight_serving(),
        monitoring_service=monitoring if monitoring is not None else _make_lightweight_monitoring(),
        tx_repository=repo if repo is not None else _FakeRepo(),
        load_champion_on_startup=False,
        load_monitoring_on_startup=False,
        open_db_pool_on_startup=False,
    )
    return TestClient(app, raise_server_exceptions=False)


def _make_isolated_serving(tmp_path: Path) -> tuple[dict, ServingService, MonitoringService]:
    from datastack.ml_tracking import import_historical_runs
    from datastack.model_registry import register_verified_models

    env = _seed_isolated_m6_m7_m8(tmp_path)
    root, uri, art_loc = env["root"], env["uri"], env["art_loc"]
    import_historical_runs(
        tracking_uri=uri,
        artifact_location=art_loc,
        expected_m6_model_sha256=env["lr_sha"],
        project_root=root,
        import_git_commit="testm10",
    )
    register_verified_models(
        X_val_sample=env["splits"].validation.iloc[:8],
        tracking_uri=uri,
        artifact_location=art_loc,
        expected_m6_model_sha256=env["lr_sha"],
        project_root=root,
        operator="tester",
    )
    snap = load_verified_champion_snapshot(
        project_root=root,
        m8_artifacts_dir=Path("artifacts/m8"),
        tracking_uri=uri,
    )
    svc = ServingService(max_concurrent_inference=2)
    svc.set_snapshot(snap)
    mon = MonitoringService()
    mon.load_from_disk(
        project_root=root,
        m7_artifacts_dir=Path("artifacts/m7"),
        m8_artifacts_dir=Path("artifacts/m8"),
        m9_artifacts_dir=Path("artifacts/m9"),
        expected_m6_model_sha256=env["lr_sha"],
    )
    return env, svc, mon


@pytest.fixture(scope="module")
def shared_isolated_env(tmp_path_factory: pytest.TempPathFactory) -> tuple[dict, ServingService, MonitoringService]:
    return _make_isolated_serving(tmp_path_factory.mktemp("m10_shared"))


# ---------------------------------------------------------------------------
# 1. Authentication, CORS & Config Bounds (Lightweight)
# ---------------------------------------------------------------------------


def test_api_key_authentication_and_no_secret_exposure(tmp_path: Path):
    client = _build_light_client(tmp_path)
    payload = _sample_features()

    assert client.get("/health").status_code == 200
    assert client.get("/ready").status_code == 200
    assert client.get("/docs").status_code == 404
    assert client.get("/openapi.json").status_code == 404

    for method, url, body in (
        ("POST", "/api/v1/predict", payload),
        ("POST", "/api/v1/explain", payload),
        ("GET", "/api/v1/transactions", None),
        ("GET", f"/api/v1/transactions/{'a' * 64}", None),
        ("GET", "/api/v1/models/champion", None),
        ("GET", "/api/v1/models/metrics", None),
        ("GET", "/api/v1/drift", None),
        ("GET", "/api/v1/risk/policy", None),
    ):
        r_missing = client.request(method, url, json=body)
        assert r_missing.status_code == 401
        assert TEST_API_KEY not in r_missing.text
        r_wrong = client.request(method, url, json=body, headers={"X-API-Key": "wrong_key"})
        assert r_wrong.status_code == 401
        assert TEST_API_KEY not in r_wrong.text


def test_missing_or_weak_server_api_key_fails_closed(tmp_path: Path):
    for bad_key in (None, "short", "replace_with_random_32_plus_char_api_key"):
        client = _build_light_client(tmp_path, api_key=bad_key, serving=ServingService())
        resp = client.get("/api/v1/models/champion", headers={"X-API-Key": "anything"})
        assert resp.status_code == 503
        assert "not properly configured" in resp.json()["detail"]


def test_cors_responses_and_config_bounds():
    for bad_origin in (
        "*",
        "https://*.example.com",
        "ftp://example.com",
        "http://example.com/path",
        "http://example.com?q=1",
        "http://user:pass@example.com",
        "http://example.com:99999",
    ):
        with pytest.raises(ApiConfigError):
            parse_cors_origins(bad_origin)

    for kwargs in (
        {"host": "bad host"},
        {"port": 0},
        {"port": 65536},
        {"max_body_bytes": 512},
        {"max_body_bytes": 11 * 1024 * 1024},
        {"max_concurrent_inference": 0},
        {"max_concurrent_inference": 65},
        {"pool_min_size": 5, "pool_max_size": 2},
        {"pool_timeout_seconds": float("nan")},
        {"pool_timeout_seconds": float("inf")},
        {"pool_timeout_seconds": -1.0},
        {"pool_timeout_seconds": 0.0},
        {"pool_timeout_seconds": 61.0},
        {"pool_timeout_seconds": True},
    ):
        with pytest.raises(ApiConfigError):
            ApiConfig(api_key=TEST_API_KEY, **kwargs)

    with pytest.raises(ApiConfigError):
        ApiConfig.from_env(env={"DATASTACK_POOL_TIMEOUT_S": "nan"})
    with pytest.raises(ApiConfigError):
        ApiConfig.from_env(env={"DATASTACK_POOL_TIMEOUT_S": "inf"})

    cfg = ApiConfig(api_key=TEST_API_KEY)
    assert TEST_API_KEY not in repr(cfg)

    client = _build_light_client(Path("."), cors_origins=("http://localhost:5173",))
    ok = client.options(
        "/api/v1/models/champion",
        headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"},
    )
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:5173"
    denied = client.options(
        "/api/v1/models/champion",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"},
    )
    assert "access-control-allow-origin" not in denied.headers


# ---------------------------------------------------------------------------
# 2. Request Security: Chunked 413, Content-Length & Numeric Overflow
# ---------------------------------------------------------------------------


def test_input_validation_overflow_and_content_length_guards(tmp_path: Path):
    client = _build_light_client(tmp_path, max_body_bytes=2048)
    hdrs = {"X-API-Key": TEST_API_KEY}

    missing = _sample_features()
    missing.pop("V14")
    assert client.post("/api/v1/predict", json=missing, headers=hdrs).status_code == 422
    assert client.post("/api/v1/predict", json=_sample_features(Class=1), headers=hdrs).status_code == 422
    assert client.post("/api/v1/predict", json=_sample_features(extra=9.0), headers=hdrs).status_code == 422
    assert client.post("/api/v1/predict", json=_sample_features(V1=True), headers=hdrs).status_code == 422
    assert client.post("/api/v1/predict", json=_sample_features(V2="1.5"), headers=hdrs).status_code == 422
    assert client.post("/api/v1/predict", json=_sample_features(Time=-1.0), headers=hdrs).status_code == 422
    assert client.post("/api/v1/predict", json=_sample_features(Amount=-0.01), headers=hdrs).status_code == 422

    # NaN / Infinity / overflowing int (10**400) -> sanitized 422 (never 500)
    nan_body = json.dumps(_sample_features()).replace("100.0", "NaN")
    assert client.post("/api/v1/predict", content=nan_body, headers={**hdrs, "Content-Type": "application/json"}).status_code == 422
    huge_int_body = json.dumps(_sample_features()).replace("100.0", "9" * 400)
    r_huge = client.post("/api/v1/predict", content=huge_int_body, headers={**hdrs, "Content-Type": "application/json"})
    assert r_huge.status_code == 422
    assert r_huge.json()["error_code"] == "VALIDATION_ERROR"
    exp_overflow_body = json.dumps(_sample_features()).replace("100.0", "1e500")
    assert client.post("/api/v1/predict", content=exp_overflow_body, headers={**hdrs, "Content-Type": "application/json"}).status_code == 422

    # Oversized known Content-Length -> 413
    big_body = b'{"Time": 0, ' + (b'"x": "' + b"a" * 3000 + b'"}')
    r_big = client.post("/api/v1/predict", content=big_body, headers={**hdrs, "Content-Type": "application/json"})
    assert r_big.status_code == 413
    assert r_big.json()["error_code"] == "PAYLOAD_TOO_LARGE"


def test_chunked_oversized_body_single_413_and_bad_content_length_asgi():
    async def _downstream_should_not_run(_scope, _receive, _send):
        raise AssertionError("Downstream app must not run for rejected bodies")

    mw = MaxBodySizeMiddleware(_downstream_should_not_run, max_body_bytes=1024)

    async def _run(headers: list[tuple[bytes, bytes]], chunks: list[bytes]) -> list[dict]:
        idx = 0
        sent: list[dict] = []

        async def _recv():
            nonlocal idx
            if idx < len(chunks):
                chunk = chunks[idx]
                idx += 1
                return {"type": "http.request", "body": chunk, "more_body": idx < len(chunks)}
            return {"type": "http.request", "body": b"", "more_body": False}

        async def _send(msg):
            sent.append(msg)

        await mw({"type": "http", "method": "POST", "headers": headers}, _recv, _send)
        return sent

    # Chunked oversized body (no Content-Length) -> exactly one 413 response start
    sent_chunked = asyncio.run(_run([], [b"a" * 600, b"b" * 600]))
    starts = [m for m in sent_chunked if m.get("type") == "http.response.start"]
    assert len(starts) == 1
    assert starts[0]["status"] == 413

    # Negative, signed, malformed, and duplicate Content-Length -> 400
    for bad_hdrs in (
        [(b"content-length", b"-5")],
        [(b"content-length", b"+10")],
        [(b"content-length", b"abc")],
        [(b"content-length", b" 10 ")],
        [(b"content-length", b"10"), (b"content-length", b"10")],
    ):
        sent_bad = asyncio.run(_run(bad_hdrs, [b"{}"]))
        bad_starts = [m for m in sent_bad if m.get("type") == "http.response.start"]
        assert len(bad_starts) == 1
        assert bad_starts[0]["status"] == 400


# ---------------------------------------------------------------------------
# 3. Policy Consistency, Threshold Boundaries, SHAP Failure & Monitoring Reuse
# ---------------------------------------------------------------------------


def test_threshold_boundaries_policy_immutability_and_shap_failure(tmp_path: Path):
    hdrs = {"X-API-Key": TEST_API_KEY}
    for score, expected_tier in (
        (0.0999, "LOW"),
        (0.1, "MEDIUM"),
        (0.3, "MEDIUM"),
        (0.5, "HIGH"),
        (0.95, "HIGH"),
    ):
        svc = _make_lightweight_serving(prob=score, lower=0.1, upper=0.5)
        client = _build_light_client(tmp_path, serving=svc)
        pred = client.post("/api/v1/predict", json=_sample_features(), headers=hdrs)
        assert pred.status_code == 200
        assert pred.json()["risk_tier"] == expected_tier

    # Mutating returned snapshot policy must not mutate serving state.
    svc = _make_lightweight_serving(prob=0.2, lower=0.1, upper=0.5)
    snap = svc.require_snapshot()
    pol_copy = snap.policy
    pol_copy["lower_threshold"] = 0.99
    assert snap.lower_threshold == 0.1
    assert snap.policy["lower_threshold"] == 0.1

    client = _build_light_client(tmp_path, serving=svc)
    pol_resp = client.get("/api/v1/risk/policy", headers=hdrs)
    assert pol_resp.status_code == 200
    pj = pol_resp.json()
    assert pj["policy_sha256"] == _FAKE_POLICY_SHA
    assert pj["serving_identity"]["model_sha256"] == _FAKE_MODEL_SHA
    assert pj["snapshot_semantics"] == SNAPSHOT_SEMANTICS

    # SHAP failure returns sanitized 500 EXPLAINABILITY_ERROR without leaking internal paths.
    with patch("datastack.api.inference.explain_single_transaction", side_effect=ExplainabilityError("C:/secret/shap_fail")):
        r_err = client.post("/api/v1/explain", json=_sample_features(), headers=hdrs)
    assert r_err.status_code == 500
    assert r_err.json()["error_code"] == "EXPLAINABILITY_ERROR"
    assert "C:/secret" not in r_err.text


def test_monitoring_startup_cache_reused_and_missing_returns_503(tmp_path: Path):
    hdrs = {"X-API-Key": TEST_API_KEY}
    mon = _make_lightweight_monitoring()
    client = _build_light_client(tmp_path, monitoring=mon)

    with (
        patch("datastack.api.inference.verify_m7_artifacts", side_effect=AssertionError("must not re-verify per request")),
        patch("datastack.api.inference.verify_m9_artifacts", side_effect=AssertionError("must not re-verify per request")),
    ):
        assert client.get("/api/v1/models/metrics", headers=hdrs).status_code == 200
        assert client.get("/api/v1/models/metrics", headers=hdrs).status_code == 200
        r_drift = client.get("/api/v1/drift", headers=hdrs)
        assert r_drift.status_code == 200
        assert r_drift.json()["report_sha256"] == "5" * 64
        assert "artifact_path" not in r_drift.text

    # Unverified/missing monitoring artifacts return sanitized 503.
    empty_mon = MonitoringService()
    empty_mon.set_metrics_unavailable("C:/secret/missing_m7")
    empty_mon.set_drift_unavailable("C:/secret/missing_m9")
    c_unavail = _build_light_client(tmp_path, monitoring=empty_mon)
    r_m = c_unavail.get("/api/v1/models/metrics", headers=hdrs)
    r_d = c_unavail.get("/api/v1/drift", headers=hdrs)
    assert r_m.status_code == 503 and r_m.json()["error_code"] == "ARTIFACT_UNAVAILABLE"
    assert r_d.status_code == 503 and r_d.json()["error_code"] == "ARTIFACT_UNAVAILABLE"
    assert "C:/secret" not in r_m.text and "C:/secret" not in r_d.text


def test_serving_unavailable_and_db_pool_cleanup_and_lifespan(tmp_path: Path):
    svc = ServingService()
    svc.set_unavailable("secret_path_C:/secret/file")
    client = _build_light_client(tmp_path, serving=svc)
    hdrs = {"X-API-Key": TEST_API_KEY}

    assert client.get("/health").status_code == 200
    r_ready = client.get("/ready")
    assert r_ready.status_code == 503
    assert r_ready.json()["serving_ready"] is False
    assert "secret_path" not in r_ready.text
    assert client.post("/api/v1/predict", json=_sample_features(), headers=hdrs).status_code == 503
    assert client.get("/api/v1/risk/policy", headers=hdrs).status_code == 503

    # Failed pool open closes partially initialized pool and sanitizes password.
    fake_pool = MagicMock()
    fake_pool.open.side_effect = RuntimeError("auth failed for secret_pw_123")
    db_cfg = DatabaseConfig(host="127.0.0.1", port=5433, dbname="datastack", user="ds", password="secret_pw_123")
    repo = ReadOnlyTransactionRepository(db_cfg, min_size=1, max_size=2, pool_timeout_seconds=2.0)
    with patch("psycopg_pool.ConnectionPool", return_value=fake_pool):
        with pytest.raises(DatabaseUnavailableError) as exc_info:
            repo.open()
    fake_pool.close.assert_called_once()
    assert repo._pool is None
    assert "secret_pw_123" not in str(exc_info.value)

    # Deterministic SQL ordering & page bounds.
    mock_cur = MagicMock()
    mock_cur.fetchone.return_value = (0,)
    mock_cur.fetchall.return_value = []
    mock_conn = MagicMock()
    mock_conn.cursor.return_value.__enter__.return_value = mock_cur
    ok_pool = MagicMock()
    ok_pool.closed = False
    ok_pool.connection.return_value.__enter__.return_value = mock_conn
    repo._pool = ok_pool
    repo.list_transactions(page=1, page_size=10)
    sql_calls = [c.args[0] for c in mock_cur.execute.call_args_list]
    assert "SET TRANSACTION READ ONLY" in sql_calls
    assert any("ORDER BY dataset_sha256 ASC, source_row_id ASC, event_id ASC" in s for s in sql_calls)
    with pytest.raises(ValueError):
        repo.list_transactions(page=10001, page_size=10)
    assert client.get("/api/v1/transactions?page=10001", headers=hdrs).status_code == 422

    # Actual FastAPI lifespan startup & shutdown invocation.
    fake_repo = _FakeRepo(healthy=True)
    snap_svc = ServingService()
    fake_snap = _make_lightweight_serving().require_snapshot()
    cfg = ApiConfig(api_key=TEST_API_KEY, project_root=tmp_path)
    app = create_app(
        cfg,
        serving_service=snap_svc,
        monitoring_service=MonitoringService(),
        tx_repository=fake_repo,
        load_champion_on_startup=True,
        load_monitoring_on_startup=True,
        open_db_pool_on_startup=True,
    )
    with patch("datastack.api.app.load_verified_champion_snapshot", return_value=fake_snap):
        with TestClient(app) as tc:
            assert tc.get("/ready").status_code == 200
            assert fake_repo.opened is True
            assert fake_repo.closed is False
    assert fake_repo.closed is True


# ---------------------------------------------------------------------------
# 4. Isolated Real MLflow Registry Integration Tests (Single Shared Fixture)
# ---------------------------------------------------------------------------


def test_registry_serving_predict_explain_consistency_and_concurrency(tmp_path: Path, shared_isolated_env):
    env, svc, mon = shared_isolated_env
    root = env["root"]
    fake_tx = {
        "event_id": "a" * 64,
        "dataset_sha256": "b" * 64,
        "source_row_id": 1,
        "schema_version": "1.0",
        "time_seconds": 0.0,
        "amount": 10.0,
        **{col: 0.0 for col in V_FEATURE_COLUMNS},
        "first_seen_at_utc": "2026-12-30T00:00:00+00:00",
        "persisted_predictions_available": False,
        "record_origin": "persisted_historical_transaction",
    }
    cfg = ApiConfig(
        api_key=TEST_API_KEY,
        project_root=root,
        tracking_uri=env["uri"],
        expected_m6_model_sha256=env["lr_sha"],
    )
    app = create_app(
        cfg,
        serving_service=svc,
        monitoring_service=mon,
        tx_repository=_FakeRepo(healthy=True, rows=[fake_tx]),
        load_champion_on_startup=False,
        load_monitoring_on_startup=False,
        open_db_pool_on_startup=False,
    )
    client = TestClient(app, raise_server_exceptions=False)
    hdrs = {"X-API-Key": TEST_API_KEY}
    feat = _sample_features()

    champ = client.get("/api/v1/models/champion", headers=hdrs).json()
    pred = client.post("/api/v1/predict", json=feat, headers=hdrs).json()
    exp = client.post("/api/v1/explain", json=feat, headers=hdrs).json()
    pol = client.get("/api/v1/risk/policy", headers=hdrs).json()

    # Cross-endpoint serving identity agreement
    for body in (champ, pred, exp, pol):
        ident = body["serving_identity"]
        assert ident["model_sha256"] == env["rf_sha"]
        assert ident["policy_sha256"] == env["policy_sha"]
        assert ident["policy_version"] == "m8-v1.0"

    assert pred["calibrated"] is False and pred["advisory_only"] is True
    assert exp["additivity_verified"] is True
    assert exp["model_score"] == pytest.approx(pred["model_score"], rel=1e-12, abs=1e-12)
    assert len(exp["contributions"]) == 30
    assert [c["feature"] for c in exp["contributions"]] == list(MODEL_FEATURE_COLUMNS)

    # Metrics route exposes no internal filesystem paths
    r_met = client.get("/api/v1/models/metrics", headers=hdrs)
    assert r_met.status_code == 200
    assert "artifact_path" not in r_met.text
    assert str(root) not in r_met.text

    # Transactions route
    assert client.get("/api/v1/transactions?page=1&page_size=50", headers=hdrs).status_code == 200
    assert client.get("/api/v1/transactions?page_size=101", headers=hdrs).status_code == 422
    assert client.get("/api/v1/transactions/not_a_sha", headers=hdrs).status_code == 422
    assert client.get(f"/api/v1/transactions/{'c' * 64}", headers=hdrs).status_code == 404
    assert client.get(f"/api/v1/transactions/{'a' * 64}", headers=hdrs).status_code == 200

    # Bounded concurrency overload (503)
    assert svc._semaphore.acquire(blocking=False)
    assert svc._semaphore.acquire(blocking=False)
    try:
        r_ov = client.post("/api/v1/predict", json=feat, headers=hdrs)
        assert r_ov.status_code == 503
        assert r_ov.json()["error_code"] == "SERVICE_OVERLOADED"
    finally:
        svc._semaphore.release()
        svc._semaphore.release()


def test_startup_rejects_tampered_policy_bundle_unreconciled_and_incompatible(shared_isolated_env):
    env, _, _ = shared_isolated_env
    root, uri = env["root"], env["uri"]

    # 1. Tampered M8 policy
    p_path = root / "artifacts" / "m8" / "risk_policy.json"
    orig_p = p_path.read_bytes()
    try:
        p_path.write_bytes(orig_p + b" ")
        with pytest.raises(Exception):
            load_verified_champion_snapshot(project_root=root, m8_artifacts_dir=Path("artifacts/m8"), tracking_uri=uri)
    finally:
        p_path.write_bytes(orig_p)

    # 2. Unreconciled audit log
    audit = root / "artifacts" / "m9" / "lifecycle_audit.jsonl"
    orig_audit = audit.read_text(encoding="utf-8")
    try:
        audit.write_text(
            orig_audit + json.dumps({"operation_id": "pending-x", "outcome": "PENDING"}) + "\n",
            encoding="utf-8",
        )
        with pytest.raises(Exception, match="not reconciled"):
            load_verified_champion_snapshot(project_root=root, m8_artifacts_dir=Path("artifacts/m8"), tracking_uri=uri)
    finally:
        audit.write_text(orig_audit, encoding="utf-8")

    # 3. Incompatible champion model_family
    with patch(
        "datastack.api.inference.verify_registered_version_integrity",
        return_value={
            "model_family": "xgboost",
            "feature_schema": ",".join(MODEL_FEATURE_COLUMNS),
            "score_semantics": "uncalibrated_supervised_probability",
            "source_artifact_sha256": env["rf_sha"],
            "dataset_sha256": env["ds_sha"],
            "registered_bundle_files": {},
        },
    ):
        with pytest.raises(ServingUnavailableError, match="Unsupported champion model_family"):
            load_verified_champion_snapshot(project_root=root, m8_artifacts_dir=Path("artifacts/m8"), tracking_uri=uri)

    # 4. Tampered registered bundle checksum mismatch detected post-download
    with patch(
        "datastack.api.inference._download_and_hash_bundle",
        return_value=(str(root / "tmp_unused"), {"MLmodel": "0" * 64}),
    ):
        with pytest.raises(ServingUnavailableError, match="checksum verification"):
            load_verified_champion_snapshot(project_root=root, m8_artifacts_dir=Path("artifacts/m8"), tracking_uri=uri)


# ---------------------------------------------------------------------------
# 5. Live PostgreSQL Integration Test (M5 persisted rows)
# ---------------------------------------------------------------------------


@pytest.mark.integration
def test_live_postgres_pool_read_transactions():
    db_cfg = DatabaseConfig.from_env()
    repo = ReadOnlyTransactionRepository(db_cfg, min_size=1, max_size=2, pool_timeout_seconds=5.0)
    repo.open()
    try:
        assert repo.ping() is True
        page = repo.list_transactions(page=1, page_size=10)
        assert page["total_count"] >= 100
        assert len(page["items"]) == 10
        assert page["items"][0]["source_row_id"] == 1
        assert "Class" not in page["items"][0]

        first_id = page["items"][0]["event_id"]
        one = repo.get_transaction(first_id)
        assert one is not None
        assert one["event_id"] == first_id
        assert repo.get_transaction("0" * 64) is None
    finally:
        repo.close()


def test_database_readiness_recovery_without_api_restart(tmp_path: Path):
    """Healthy -> unavailable -> recovered DB readiness and tx retrieval within one app lifecycle."""
    from psycopg_pool import ConnectionPool

    db_cfg = DatabaseConfig(host="127.0.0.1", port=5433, dbname="datastack", user="ds", password="secret")
    repo = ReadOnlyTransactionRepository(db_cfg, min_size=1, max_size=2, pool_timeout_seconds=1.0)
    svc = _make_lightweight_serving(prob=0.25, lower=0.1, upper=0.5)
    cfg = ApiConfig(api_key=TEST_API_KEY, project_root=tmp_path)
    app = create_app(
        cfg,
        serving_service=svc,
        monitoring_service=_make_lightweight_monitoring(),
        tx_repository=repo,
        load_champion_on_startup=False,
        load_monitoring_on_startup=False,
        open_db_pool_on_startup=False,
    )
    client = TestClient(app, raise_server_exceptions=False)
    hdrs = {"X-API-Key": TEST_API_KEY}

    # Build a fake ConnectionPool that records kwargs (verifying check=ConnectionPool.check_connection)
    created_kwargs: list[dict] = []
    state = {"db_up": False}
    fake_row = (
        "a" * 64,
        "b" * 64,
        1,
        "1.0",
        0.0,
        12.5,
        *[0.0 for _ in V_FEATURE_COLUMNS],
        "2026-12-30T00:00:00+00:00",
    )

    class _FakePool:
        def __init__(self, **kwargs):
            created_kwargs.append(kwargs)
            self.closed = False

        def open(self, wait=True, timeout=None):
            if not state["db_up"]:
                raise RuntimeError("db still down")

        def close(self, timeout=None):
            self.closed = True

        def connection(self, timeout=None):
            if not state["db_up"]:
                raise RuntimeError("connection lost")
            mock_cur = MagicMock()
            mock_cur.fetchone.return_value = (1,)
            mock_cur.fetchall.return_value = [fake_row]
            mock_conn = MagicMock()
            mock_conn.cursor.return_value.__enter__.return_value = mock_cur
            cm = MagicMock()
            cm.__enter__.return_value = mock_conn
            cm.__exit__.return_value = False
            return cm

    with patch("psycopg_pool.ConnectionPool", side_effect=lambda **kw: _FakePool(**kw)) as mock_cp:
        mock_cp.check_connection = ConnectionPool.check_connection
        # 1. Startup with DB down -> pool stays None, /ready returns 503 with serving_ready=True
        r_down = client.get("/ready")
        assert r_down.status_code == 503
        assert r_down.json() == {"status": "not_ready", "serving_ready": True, "database_ready": False}
        # Model serving remains intact during DB outage
        assert client.post("/api/v1/predict", json=_sample_features(), headers=hdrs).status_code == 200
        assert client.get("/api/v1/transactions", headers=hdrs).status_code == 503

        # 2. DB comes up -> /ready automatically re-opens pool and returns 200 without API restart
        state["db_up"] = True
        r_up = client.get("/ready")
        assert r_up.status_code == 200
        assert r_up.json() == {"status": "ready", "serving_ready": True, "database_ready": True}
        assert created_kwargs[0]["check"] is ConnectionPool.check_connection

        # 3. Transaction retrieval resumes cleanly
        r_tx = client.get("/api/v1/transactions?page=1&page_size=5", headers=hdrs)
        assert r_tx.status_code == 200
        assert r_tx.json()["total_count"] == 1

        # 4. Transient DB drop -> /ready returns 503, serving stays ready
        state["db_up"] = False
        r_drop = client.get("/ready")
        assert r_drop.status_code == 503
        assert r_drop.json() == {"status": "not_ready", "serving_ready": True, "database_ready": False}
        assert client.post("/api/v1/predict", json=_sample_features(), headers=hdrs).status_code == 200

        # 5. DB recovers again -> /ready returns 200 and transactions resume
        state["db_up"] = True
        assert client.get("/ready").status_code == 200
        assert client.get("/api/v1/transactions?page=1&page_size=5", headers=hdrs).status_code == 200
        repo.close()


def test_replay_controls_operations_summary_and_system_status(tmp_path: Path):
    from datastack.api.replay_manager import (
        ReplayConflictError,
        choose_quick_window,
        compute_evaluation_metrics,
    )

    # Honest zero-denominator evaluation metrics
    assert compute_evaluation_metrics(tp=0, fp=0, fn=0, tn=100) == {
        "accuracy": 1.0,
        "recall": None,
        "precision": None,
        "f1": None,
    }
    assert compute_evaluation_metrics(tp=39, fp=8, fn=13, tn=42661) == {
        "accuracy": 0.999508,
        "recall": 0.75,
        "precision": 0.829787,
        "f1": 0.787879,
    }

    # Quick Replay chooses distinct bounded chronological windows within test split
    s1, a1, b1 = choose_quick_window(
        test_start_row=242087, test_end_row=284807, window_size=2000, seed=None, previous_start_row=None
    )
    assert 242087 <= a1 <= b1 <= 284807 and (b1 - a1 + 1) == 2000
    _, a2, b2 = choose_quick_window(
        test_start_row=242087, test_end_row=284807, window_size=2000, seed=None, previous_start_row=a1
    )
    assert a2 != a1 and (b2 - a2 + 1) == 2000
    # Reproducible with explicit seed
    _, ar, br = choose_quick_window(
        test_start_row=242087, test_end_row=284807, window_size=2000, seed=s1, previous_start_row=None
    )
    assert (ar, br) == (a1, b1)

    class _FakeReplayManager:
        def __init__(self) -> None:
            self.state = "idle"
            self.mode = "quick"
            self.stopped = False

        def probe_kafka_ready(self, timeout_seconds: float = 2.0) -> bool:
            return True

        def start(self, *, mode: str = "quick", window_size: int = 2000, seed: int | None = None, pace_ms: int = 0):
            if self.state == "running":
                raise ReplayConflictError("Replay is already running.")
            self.state = "running"
            self.mode = mode
            return self.get_status(target=42721 if mode == "full" else window_size)

        def pause(self):
            if self.state != "running":
                raise ReplayConflictError("Cannot pause.")
            self.state = "paused"
            return self.get_status()

        def resume(self):
            if self.state != "paused":
                raise ReplayConflictError("Cannot resume.")
            self.state = "running"
            return self.get_status()

        def stop(self, timeout_seconds: float = 5.0):
            self.state = "stopped"
            self.stopped = True
            return self.get_status()

        def shutdown(self) -> None:
            self.stopped = True

        def get_status(self, *, target: int = 0):
            return {
                "state": self.state,
                "mode": self.mode,
                "replay_run_id": "replay-test",
                "seed": 42 if self.mode == "quick" else None,
                "source_dataset": "ULB / Worldline Credit Card Fraud Detection (held-out test split)",
                "dataset_sha256_verified": True,
                "window_start_row": 242087,
                "window_end_row": 284807,
                "target_events": target,
                "processed_count": 0,
                "duplicate_skipped_count": 0,
                "progress_ratio": 0.0,
                "current_rate_eps": 0.0,
                "elapsed_seconds": 0.0,
                "avg_latency_ms": None,
                "latest_batch_ms": None,
                "avg_batch_ms": None,
                "binary_threshold": 0.225616,
                "actual_fraud_count": 0,
                "actual_legit_count": 0,
                "confusion_matrix": {"tp": 0, "fp": 0, "fn": 0, "tn": 0},
                "evaluation_metrics": {"accuracy": None, "recall": None, "precision": None, "f1": None},
                "risk_counts": {"LOW": 0, "MEDIUM": 0, "HIGH": 0},
                "suspicious_count": 0,
                "high_risk_count": 0,
                "reconciled": True,
                "error_message": None,
                "started_at_utc": None,
                "updated_at_utc": None,
                "active_model": {"model_family": "random_forest", "registry_version": "2", "policy_version": "m8-v1.0"},
                "recent_events": [],
                "notable_events": [],
            }

    svc = _make_lightweight_serving(prob=0.90)
    # Batch inference strictly rejects Class column and updates real activity stats
    batch_preds, elapsed_ms = svc.predict_batch([_sample_features()])
    assert len(batch_preds) == 1 and elapsed_ms >= 0.0
    with pytest.raises(ValueError, match="Forbidden ground-truth"):
        svc.predict_batch([{**_sample_features(), "Class": 1}])

    fake_mgr = _FakeReplayManager()
    repo = _FakeRepo(healthy=True)
    repo.count_transactions = lambda: 100  # type: ignore[attr-defined]
    app = create_app(
        ApiConfig(api_key=TEST_API_KEY, project_root=tmp_path),
        serving_service=svc,
        monitoring_service=_make_lightweight_monitoring(),
        tx_repository=repo,
        replay_manager=fake_mgr,  # type: ignore[arg-type]
        load_champion_on_startup=False,
        load_monitoring_on_startup=False,
        open_db_pool_on_startup=False,
    )
    client = TestClient(app, raise_server_exceptions=False)
    hdrs = {"X-API-Key": TEST_API_KEY}

    # Unauthenticated calls rejected
    assert client.get("/api/v1/operations/summary").status_code == 401
    assert client.get("/api/v1/system/status").status_code == 401
    assert client.post("/api/v1/replay/start", json={"mode": "quick"}).status_code == 401

    # Predict updates real operational activity stats
    assert client.post("/api/v1/predict", json=_sample_features(), headers=hdrs).status_code == 200
    summary = client.get("/api/v1/operations/summary", headers=hdrs)
    assert summary.status_code == 200
    body = summary.json()
    assert body["transactions_analyzed"] == 2
    assert body["suspicious_flagged"] == 2
    assert body["high_risk_count"] == 2
    assert body["stored_transactions"] == 100
    assert body["service_availability"]["services_ready"] == 4

    sys_status = client.get("/api/v1/system/status", headers=hdrs)
    assert sys_status.status_code == 200
    assert sys_status.json()["kafka_ready"] is True
    assert sys_status.json()["transactions_stored"] == 100

    # Replay lifecycle start (quick & full) -> conflict -> pause -> resume -> stop
    assert client.post("/api/v1/replay/start", json={"mode": "quick", "window_size": 2000}, headers=hdrs).status_code == 200
    assert client.post("/api/v1/replay/start", json={"mode": "full"}, headers=hdrs).status_code == 409
    assert client.post("/api/v1/replay/pause", headers=hdrs).json()["state"] == "paused"
    assert client.post("/api/v1/replay/resume", headers=hdrs).json()["state"] == "running"
    assert client.post("/api/v1/replay/stop", headers=hdrs).json()["state"] == "stopped"

    # Extra/forbidden fields rejected strictly
    assert client.post("/api/v1/replay/start", json={"mode": "quick", "Class": 1}, headers=hdrs).status_code == 422
