"""Liveness and readiness endpoints (M10)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse

from datastack.api.dependencies import get_serving_service, get_transaction_repository
from datastack.api.inference import ServingService
from datastack.api.repositories import ReadOnlyTransactionRepository
from datastack.api.schemas import HealthResponse, ReadyResponse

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
):
    """Readiness check verifying loaded champion snapshot and PostgreSQL pool."""
    serving_ok = serving.is_ready
    db_ok = repo.ping()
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
