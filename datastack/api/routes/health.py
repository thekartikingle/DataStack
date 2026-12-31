"""Liveness, readiness, and protected Prometheus metrics endpoints (M10/M12)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Response, status
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST

from datastack.api.dependencies import (
    get_metrics,
    get_serving_service,
    get_transaction_repository,
    require_metrics_access,
)
from datastack.api.inference import ServingService
from datastack.api.repositories import ReadOnlyTransactionRepository
from datastack.api.schemas import HealthResponse, ReadyResponse
from datastack.metrics import DataStackMetrics

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse)
def health_check() -> HealthResponse:
    """Liveness check independent of external services."""
    return HealthResponse(status="ok")


@router.get(
    "/ready",
    response_model=ReadyResponse,
    responses={503: {"model": ReadyResponse}},
)
def readiness_check(
    serving: ServingService = Depends(get_serving_service),
    repo: ReadOnlyTransactionRepository = Depends(get_transaction_repository),
    metrics: DataStackMetrics = Depends(get_metrics),
):
    """Readiness check verifying loaded champion snapshot and PostgreSQL pool."""
    serving_ok = serving.is_ready
    db_ok = repo.ping()
    metrics.pg_connectivity_up.set(1.0 if db_ok else 0.0)
    get_stats = getattr(repo, "get_pool_stats", None)
    if callable(get_stats):
        for k, v in get_stats().items():
            metrics.pg_pool_connections.labels(stat=k).set(float(v))
    if serving_ok and db_ok:
        return ReadyResponse(status="ready", serving_ready=True, database_ready=True)
    return JSONResponse(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        content=ReadyResponse(
            status="not_ready",
            serving_ready=serving_ok,
            database_ready=db_ok,
        ).model_dump(),
    )


@router.get("/metrics", dependencies=[Depends(require_metrics_access)])
def prometheus_metrics(metrics: DataStackMetrics = Depends(get_metrics)) -> Response:
    """Expose Prometheus text metrics behind X-API-Key or Bearer DATASTACK_METRICS_TOKEN."""
    return Response(content=metrics.render_prometheus_text(), media_type=CONTENT_TYPE_LATEST)
