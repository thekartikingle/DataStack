"""Strict Pydantic request and response schemas for DataStack M10 API."""

from __future__ import annotations

import math
from typing import Annotated, Any

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field


def _validate_strict_finite_float(value: Any) -> float:
    """Reject booleans, strings, NaN, Infinity, and overflowing ints strictly before float conversion."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("Feature value must be a finite real number (bool/string rejected).")
    try:
        val = float(value)
    except OverflowError as exc:
        raise ValueError("Feature value exceeds finite floating-point range.") from exc
    if not math.isfinite(val):
        raise ValueError("Feature value must be finite (NaN/Infinity rejected).")
    return val


StrictFiniteFloat = Annotated[float, BeforeValidator(_validate_strict_finite_float)]


class TransactionFeaturesRequest(BaseModel):
    """Exact 30-feature inference contract (Class and all metadata strictly forbidden)."""

    model_config = ConfigDict(extra="forbid")

    Time: StrictFiniteFloat = Field(..., ge=0.0, description="Elapsed seconds since dataset start.")
    Amount: StrictFiniteFloat = Field(..., ge=0.0, description="Transaction amount (currency unspecified).")
    V1: StrictFiniteFloat
    V2: StrictFiniteFloat
    V3: StrictFiniteFloat
    V4: StrictFiniteFloat
    V5: StrictFiniteFloat
    V6: StrictFiniteFloat
    V7: StrictFiniteFloat
    V8: StrictFiniteFloat
    V9: StrictFiniteFloat
    V10: StrictFiniteFloat
    V11: StrictFiniteFloat
    V12: StrictFiniteFloat
    V13: StrictFiniteFloat
    V14: StrictFiniteFloat
    V15: StrictFiniteFloat
    V16: StrictFiniteFloat
    V17: StrictFiniteFloat
    V18: StrictFiniteFloat
    V19: StrictFiniteFloat
    V20: StrictFiniteFloat
    V21: StrictFiniteFloat
    V22: StrictFiniteFloat
    V23: StrictFiniteFloat
    V24: StrictFiniteFloat
    V25: StrictFiniteFloat
    V26: StrictFiniteFloat
    V27: StrictFiniteFloat
    V28: StrictFiniteFloat


class ErrorResponse(BaseModel):
    detail: str
    error_code: str


class HealthResponse(BaseModel):
    status: str


class ReadyResponse(BaseModel):
    status: str
    serving_ready: bool
    database_ready: bool


class ServingIdentity(BaseModel):
    registered_model: str
    alias: str
    registry_version: str
    model_family: str
    model_sha256: str
    dataset_sha256: str
    policy_version: str
    policy_sha256: str
    score_semantics: str
    loaded_at_utc: str
    snapshot_semantics: str


class PredictionResponse(BaseModel):
    model_score: float
    score_type: str
    calibrated: bool
    risk_tier: str
    recommendation: str
    advisory_only: bool
    lower_threshold: float
    upper_threshold: float
    serving_identity: ServingIdentity
    disclaimer: str


class FeatureContributionOut(BaseModel):
    feature: str
    feature_value: float
    shap_value: float
    abs_shap_value: float
    direction: str


class ExplainResponse(BaseModel):
    model_score: float
    score_type: str
    calibrated: bool
    explained_class: int
    shap_base_value: float
    sum_shap_contributions: float
    reconstructed_score: float
    additivity_residual: float
    additivity_tolerance: float
    additivity_verified: bool
    explanation_method: str
    feature_perturbation: str
    model_output: str
    shap_version: str
    contributions: list[FeatureContributionOut]
    top_features: list[FeatureContributionOut]
    serving_identity: ServingIdentity
    interpretation_note: str


class TransactionRecordOut(BaseModel):
    event_id: str
    dataset_sha256: str
    source_row_id: int
    schema_version: str
    time_seconds: float
    amount: float
    V1: float
    V2: float
    V3: float
    V4: float
    V5: float
    V6: float
    V7: float
    V8: float
    V9: float
    V10: float
    V11: float
    V12: float
    V13: float
    V14: float
    V15: float
    V16: float
    V17: float
    V18: float
    V19: float
    V20: float
    V21: float
    V22: float
    V23: float
    V24: float
    V25: float
    V26: float
    V27: float
    V28: float
    first_seen_at_utc: str
    persisted_predictions_available: bool = False
    record_origin: str = "persisted_historical_transaction"


class TransactionListResponse(BaseModel):
    items: list[TransactionRecordOut]
    page: int
    page_size: int
    total_count: int
    has_more: bool
    persisted_predictions_available: bool = False
    record_origin: str = "persisted_historical_transaction"


class ChampionResponse(BaseModel):
    serving_identity: ServingIdentity
    restart_required_for_updates: bool = True
    feature_count: int
    feature_columns: list[str]
