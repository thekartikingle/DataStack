"""Champion serving identity and historical model evaluation metrics endpoints (M10)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from datastack.api.dependencies import get_monitoring_service, get_serving_service, require_api_key
from datastack.api.inference import MonitoringService, ServingService
from datastack.api.schemas import ChampionResponse
from datastack.ml_data import MODEL_FEATURE_COLUMNS

router = APIRouter(prefix="/api/v1/models", tags=["models"], dependencies=[Depends(require_api_key)])


@router.get("/champion", response_model=ChampionResponse)
def get_serving_champion(
    serving: ServingService = Depends(get_serving_service),
) -> dict[str, Any]:
    """Return the actual model snapshot loaded in memory at startup."""
    snap = serving.require_snapshot()
    return {
        "serving_identity": snap.identity_dict(),
        "restart_required_for_updates": True,
        "feature_count": len(MODEL_FEATURE_COLUMNS),
        "feature_columns": list(MODEL_FEATURE_COLUMNS),
    }


@router.get("/metrics")
def get_historical_model_metrics(
    monitoring: MonitoringService = Depends(get_monitoring_service),
) -> dict[str, Any]:
    """Return the startup-verified M6/M7 historical offline evaluation snapshot (never live accuracy)."""
    return monitoring.get_metrics()
