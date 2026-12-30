"""FastAPI application factory, lifespan management, security, and error handlers (M10)."""

from __future__ import annotations

from contextlib import asynccontextmanager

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
from datastack.api.repositories import DatabaseUnavailableError, ReadOnlyTransactionRepository
from datastack.api.routes import health, models, monitoring, predictions, transactions
from datastack.api.security import MaxBodySizeMiddleware
from datastack.explainability import ExplainabilityError
from datastack.manifest import ManifestError
from datastack.model_registry import LifecycleError
from datastack.risk_policy import RiskPolicyError


def create_app(
    config: ApiConfig | None = None,
    *,
    serving_service: ServingService | None = None,
    monitoring_service: MonitoringService | None = None,
    tx_repository: ReadOnlyTransactionRepository | None = None,
    load_champion_on_startup: bool = True,
    load_monitoring_on_startup: bool = True,
    open_db_pool_on_startup: bool = True,
) -> FastAPI:
    """Create the configured DataStack FastAPI application without side effects on import."""
    resolved_config = config if config is not None else ApiConfig.from_env()
    resolved_serving = (
        serving_service
        if serving_service is not None
        else ServingService(max_concurrent_inference=resolved_config.max_concurrent_inference)
    )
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

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if load_champion_on_startup and not resolved_serving.is_ready:
            try:
                snap = load_verified_champion_snapshot(
                    project_root=resolved_config.project_root,
                    m8_artifacts_dir=resolved_config.m8_artifacts_dir,
                    tracking_uri=resolved_config.tracking_uri,
                )
                resolved_serving.set_snapshot(snap)
            except Exception as exc:
                resolved_serving.set_unavailable(exc)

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
            try:
                resolved_repo.open()
            except Exception:
                # Readiness endpoint reports database_ready=False cleanly (HTTP 503).
                pass
        try:
            yield
        finally:
            resolved_repo.close()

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
    return app
