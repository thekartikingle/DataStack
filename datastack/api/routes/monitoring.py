"""Verified M9 historical drift snapshot and loaded M8 risk policy endpoints (M10)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from datastack.api.dependencies import get_monitoring_service, get_serving_service, require_api_key
from datastack.api.inference import MonitoringService, ServingService

router = APIRouter(prefix="/api/v1", tags=["monitoring"], dependencies=[Depends(require_api_key)])


@router.get("/drift")
def get_historical_drift(
    monitoring: MonitoringService = Depends(get_monitoring_service),
) -> dict[str, Any]:
    """Return startup-verified M9 historical validation drift snapshot (not live monitoring)."""
    return monitoring.get_drift()


@router.get("/risk/policy")
def get_verified_risk_policy(
    serving: ServingService = Depends(get_serving_service),
) -> dict[str, Any]:
    """Return an immutable copy of the M8 risk policy actually loaded in the serving snapshot."""
    return serving.get_policy_response()
