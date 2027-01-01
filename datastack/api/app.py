"""FastAPI application factory, lifespan management, security, and error handlers (M10)."""

from __future__ import annotations

from contextlib import asynccontextmanager
import logging
import time

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from datastack.api.config import ApiConfig
from datastack.api.inference import (
    ArtifactUnavailableError,
    MonitoringService,
    ServiceOverloadedError,
    ServingService,
    ServingUnavailableError,
    load_verified_champion_snapshot,
)
from datastack.api.replay_manager import ReplayManager
from datastack.api.repositories import DatabaseUnavailableError, ReadOnlyTransactionRepository
from datastack.api.routes import health, models, monitoring, predictions, replay, transactions
from datastack.api.security import MaxBodySizeMiddleware
from datastack.explainability import ExplainabilityError
from datastack.logging_utils import get_structured_logger, log_operational_event
from datastack.manifest import ManifestError
from datastack.metrics import DataStackMetrics
from datastack.model_registry import LifecycleError
from datastack.risk_policy import RiskPolicyError


def create_app(
    config: ApiConfig | None = None,
    *,
    serving_service: ServingService | None = None,
    monitoring_service: MonitoringService | None = None,
    tx_repository: ReadOnlyTransactionRepository | None = None,
    replay_manager: ReplayManager | None = None,
    metrics: DataStackMetrics | None = None,
    load_champion_on_startup: bool = True,
    load_monitoring_on_startup: bool = True,
    open_db_pool_on_startup: bool = True,
) -> FastAPI:
    """Create the configured DataStack FastAPI application without side effects on import."""
    resolved_config = config if config is not None else ApiConfig.from_env()
    resolved_metrics = metrics if metrics is not None else DataStackMetrics()
    logger = get_structured_logger("datastack.api")
    resolved_serving = (
        serving_service
        if serving_service is not None
        else ServingService(
            max_concurrent_inference=resolved_config.max_concurrent_inference,
            metrics=resolved_metrics,
        )
    )
    if serving_service is not None and resolved_serving._metrics is None:
        resolved_serving.set_metrics(resolved_metrics)
    resolved_monitoring = monitoring_service if monitoring_service is not None else MonitoringService()
    resolved_repo = (
        tx_repository
        if tx_repository is not None
        else ReadOnlyTransactionRepository(
            resolved_config.db_config,
            min_size=resolved_config.pool_min_size,
            max_size=resolved_config.pool_max_size,
            pool_timeout_seconds=resolved_config.pool_timeout_seconds,
        )
    )
    resolved_replay = (
        replay_manager
        if replay_manager is not None
        else ReplayManager(resolved_config, resolved_serving, resolved_monitoring)
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if load_champion_on_startup and not resolved_serving.is_ready:
            t0 = time.monotonic()
            try:
                snap = load_verified_champion_snapshot(
                    project_root=resolved_config.project_root,
                    m8_artifacts_dir=resolved_config.m8_artifacts_dir,
                    tracking_uri=resolved_config.tracking_uri,
                )
                resolved_serving.set_snapshot(snap)
                log_operational_event(
                    logger,
                    logging.INFO,
                    component="api.lifespan",
                    operation="load_champion",
                    outcome="success",
                    message=f"Loaded champion {snap.model_family} v{snap.registry_version}.",
                    duration_seconds=time.monotonic() - t0,
                )
            except Exception as exc:
                resolved_serving.set_unavailable(exc)
                log_operational_event(
                    logger,
                    logging.ERROR,
                    component="api.lifespan",
                    operation="load_champion",
                    outcome="failure",
                    message=f"Champion startup verification failed: {type(exc).__name__}.",
                    duration_seconds=time.monotonic() - t0,
                )

        if load_monitoring_on_startup and not (
            resolved_monitoring.metrics_ready and resolved_monitoring.drift_ready
        ):
            resolved_monitoring.load_from_disk(
                project_root=resolved_config.project_root,
                m7_artifacts_dir=resolved_config.m7_artifacts_dir,
                m8_artifacts_dir=resolved_config.m8_artifacts_dir,
                m9_artifacts_dir=resolved_config.m9_artifacts_dir,
                expected_m6_model_sha256=resolved_config.expected_m6_model_sha256,
            )

        if open_db_pool_on_startup:
            t_db = time.monotonic()
            try:
                resolved_repo.open()
                resolved_metrics.pg_connectivity_up.set(1.0)
                log_operational_event(
                    logger,
                    logging.INFO,
                    component="api.lifespan",
                    operation="open_db_pool",
                    outcome="success",
                    message="PostgreSQL connection pool opened.",
                    duration_seconds=time.monotonic() - t_db,
                )
            except Exception as exc:
                resolved_metrics.pg_connectivity_up.set(0.0)
                log_operational_event(
                    logger,
                    logging.WARNING,
                    component="api.lifespan",
                    operation="open_db_pool",
                    outcome="failure",
                    message=f"PostgreSQL pool unavailable at startup: {type(exc).__name__}.",
                    duration_seconds=time.monotonic() - t_db,
                )
        try:
            yield
        finally:
            resolved_replay.shutdown()
            resolved_repo.close()
            log_operational_event(
                logger,
                logging.INFO,
                component="api.lifespan",
                operation="shutdown",
                outcome="success",
                message="API shutdown completed and DB pool closed.",
            )

    docs_url = "/docs" if resolved_config.enable_docs else None
    redoc_url = "/redoc" if resolved_config.enable_docs else None
    openapi_url = "/openapi.json" if resolved_config.enable_docs else None

    app = FastAPI(
        title="DataStack Fraud & Risk Intelligence API",
        version="0.10.0",
        description="Advisory fraud risk scoring, TreeSHAP explainability, and historical lineage API.",
        docs_url=docs_url,
        redoc_url=redoc_url,
        openapi_url=openapi_url,
        lifespan=lifespan,
    )
    app.state.api_config = resolved_config
    app.state.serving_service = resolved_serving
    app.state.monitoring_service = resolved_monitoring
    app.state.tx_repository = resolved_repo
    app.state.replay_manager = resolved_replay
    app.state.metrics = resolved_metrics

    @app.middleware("http")
    async def _prometheus_http_middleware(request: Request, call_next):
        resolved_metrics.http_active_requests.inc()
        start = time.monotonic()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = int(response.status_code)
            return response
        finally:
            duration = time.monotonic() - start
            resolved_metrics.http_active_requests.dec()
            route_obj = request.scope.get("route")
            route_label = str(getattr(route_obj, "path", "unmatched"))
            method_label = request.method.upper()
            status_label = str(status_code)
            resolved_metrics.http_requests_total.labels(
                method=method_label,
                route=route_label,
                status_code=status_label,
            ).inc()
            resolved_metrics.http_request_duration_seconds.labels(
                method=method_label,
                route=route_label,
            ).observe(duration)
            if status_code >= 400:
                resolved_metrics.http_error_responses_total.labels(
                    method=method_label,
                    route=route_label,
                    status_code=status_label,
                ).inc()

    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(resolved_config.cors_origins),
        allow_credentials=False,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type", "X-API-Key"],
    )
    app.add_middleware(MaxBodySizeMiddleware, max_body_bytes=resolved_config.max_body_bytes)

    @app.exception_handler(HTTPException)
    async def _http_exc_handler(_request: Request, exc: HTTPException) -> JSONResponse:
        code_map = {
            401: "UNAUTHORIZED",
            404: "NOT_FOUND",
            409: "CONFLICT",
            413: "PAYLOAD_TOO_LARGE",
            422: "VALIDATION_ERROR",
            503: "SERVICE_UNAVAILABLE",
        }
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": str(exc.detail), "error_code": code_map.get(exc.status_code, "HTTP_ERROR")},
        )

    @app.exception_handler(RequestValidationError)
    async def _validation_exc_handler(_request: Request, _exc: RequestValidationError) -> JSONResponse:
        # Sanitized validation error without echoing raw payload values or internal paths.
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content={"detail": "Request validation failed against the approved schema.", "error_code": "VALIDATION_ERROR"},
        )

    @app.exception_handler(ServingUnavailableError)
    async def _serving_unavail_handler(_request: Request, _exc: ServingUnavailableError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"detail": "Verified champion serving snapshot is unavailable.", "error_code": "SERVING_UNAVAILABLE"},
        )

    @app.exception_handler(ArtifactUnavailableError)
    async def _artifact_unavail_handler(_request: Request, _exc: ArtifactUnavailableError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"detail": "Verified historical artifact snapshot is unavailable.", "error_code": "ARTIFACT_UNAVAILABLE"},
        )

    @app.exception_handler(ServiceOverloadedError)
    async def _overload_handler(_request: Request, _exc: ServiceOverloadedError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"detail": "Inference service is temporarily at concurrency capacity.", "error_code": "SERVICE_OVERLOADED"},
        )

    @app.exception_handler(DatabaseUnavailableError)
    async def _db_unavail_handler(_request: Request, _exc: DatabaseUnavailableError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"detail": "PostgreSQL read repository is unavailable.", "error_code": "DATABASE_UNAVAILABLE"},
        )

    @app.exception_handler(ExplainabilityError)
    async def _explain_handler(_request: Request, _exc: ExplainabilityError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"detail": "Explanation generation failed safety or additivity verification.", "error_code": "EXPLAINABILITY_ERROR"},
        )

    @app.exception_handler(RiskPolicyError)
    @app.exception_handler(LifecycleError)
    @app.exception_handler(ManifestError)
    async def _artifact_err_handler(_request: Request, _exc: Exception) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"detail": "Artifact or policy integrity verification failed.", "error_code": "ARTIFACT_INTEGRITY_ERROR"},
        )

    @app.exception_handler(Exception)
    async def _unhandled_handler(_request: Request, _exc: Exception) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"detail": "Internal server error.", "error_code": "INTERNAL_ERROR"},
        )

    app.include_router(health.router)
    app.include_router(predictions.router)
    app.include_router(transactions.router)
    app.include_router(models.router)
    app.include_router(monitoring.router)
    app.include_router(replay.router)
    return app
