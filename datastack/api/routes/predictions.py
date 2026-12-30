"""Synchronous prediction and SHAP explanation endpoints (M10)."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from datastack.api.dependencies import get_serving_service, require_api_key
from datastack.api.inference import ServingService
from datastack.api.schemas import ExplainResponse, PredictionResponse, TransactionFeaturesRequest

router = APIRouter(prefix="/api/v1", tags=["inference"], dependencies=[Depends(require_api_key)])


@router.post("/predict", response_model=PredictionResponse)
def predict_transaction(
    payload: TransactionFeaturesRequest,
    serving: ServingService = Depends(get_serving_service),
) -> dict:
    """Score a 30-feature transaction synchronously using the verified champion & M8 risk policy."""
    return serving.predict(payload.model_dump())


@router.post("/explain", response_model=ExplainResponse)
def explain_transaction(
    payload: TransactionFeaturesRequest,
    serving: ServingService = Depends(get_serving_service),
) -> dict:
    """Compute verified local TreeSHAP contributions for the champion fraud-class score."""
    return serving.explain(payload.model_dump())
