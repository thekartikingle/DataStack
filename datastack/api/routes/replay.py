"""Interactive Quick Replay / Full Evaluation, operational summary, and service status routes."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field

from datastack.api.dependencies import (
    get_replay_manager,
    get_serving_service,
    get_transaction_repository,
    require_api_key,
)
from datastack.api.inference import ServingService
from datastack.api.replay_manager import (
    DEFAULT_QUICK_WINDOW,
    MAX_QUICK_WINDOW,
    MIN_QUICK_WINDOW,
    ReplayConfigError,
    ReplayConflictError,
    ReplayManager,
)
from datastack.api.repositories import ReadOnlyTransactionRepository

router = APIRouter(prefix="/api/v1", tags=["operations"], dependencies=[Depends(require_api_key)])


class ReplayStartRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: Literal["quick", "full"] = "quick"
    window_size: int = Field(default=DEFAULT_QUICK_WINDOW, ge=MIN_QUICK_WINDOW, le=MAX_QUICK_WINDOW)
    seed: int | None = Field(default=None, ge=1, le=2_147_483_647)
    pace_ms: int = Field(default=0, ge=0, le=1000)


@router.get("/replay/status")
def get_replay_status(manager: ReplayManager = Depends(get_replay_manager)) -> dict[str, Any]:
    return manager.get_status()


@router.post("/replay/start")
def start_replay(
    payload: ReplayStartRequest,
    manager: ReplayManager = Depends(get_replay_manager),
) -> dict[str, Any]:
    try:
        return manager.start(
            mode=payload.mode,
            window_size=payload.window_size,
            seed=payload.seed,
            pace_ms=payload.pace_ms,
        )
    except ReplayConfigError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc
    except ReplayConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.post("/replay/pause")
def pause_replay(manager: ReplayManager = Depends(get_replay_manager)) -> dict[str, Any]:
    try:
        return manager.pause()
    except ReplayConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.post("/replay/resume")
def resume_replay(manager: ReplayManager = Depends(get_replay_manager)) -> dict[str, Any]:
    try:
        return manager.resume()
    except ReplayConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.post("/replay/stop")
def stop_replay(manager: ReplayManager = Depends(get_replay_manager)) -> dict[str, Any]:
    return manager.stop()


@router.get("/system/status")
def get_system_status(
    serving: ServingService = Depends(get_serving_service),
    repo: ReadOnlyTransactionRepository = Depends(get_transaction_repository),
    manager: ReplayManager = Depends(get_replay_manager),
) -> dict[str, Any]:
    serving_ok = serving.is_ready
    db_ok = repo.ping()
    kafka_ok = manager.probe_kafka_ready(timeout_seconds=2.0)
    tx_count = repo.count_transactions() if db_ok else None
    services_ready = sum((True, serving_ok, db_ok, kafka_ok))
    model_info = None
    if serving_ok:
        try:
            snap = serving.require_snapshot()
            model_info = {
                "model_family": snap.model_family,
                "registry_version": snap.registry_version,
                "policy_version": snap.policy_version,
            }
        except Exception:
            model_info = None
    return {
        "api_ready": True,
        "serving_ready": serving_ok,
        "database_ready": db_ok,
        "kafka_ready": kafka_ok,
        "services_ready": services_ready,
        "services_total": 4,
        "transactions_stored": tx_count,
        "replay_state": manager.get_status()["state"],
        "active_model": model_info,
        "checked_at_utc": datetime.now(timezone.utc).isoformat(),
    }


@router.get("/operations/summary")
def get_operations_summary(
    serving: ServingService = Depends(get_serving_service),
    repo: ReadOnlyTransactionRepository = Depends(get_transaction_repository),
    manager: ReplayManager = Depends(get_replay_manager),
) -> dict[str, Any]:
    activity = serving.get_activity_stats()
    replay = manager.get_status()
    db_ok = repo.ping()
    kafka_ok = manager.probe_kafka_ready(timeout_seconds=1.5)
    stored_count = repo.count_transactions() if db_ok else None
    serving_ok = serving.is_ready
    services_ready = sum((True, serving_ok, db_ok, kafka_ok))

    return {
        "transactions_analyzed": activity["predictions_count"],
        "suspicious_flagged": activity["suspicious_count"],
        "high_risk_count": activity["high_risk_count"],
        "risk_distribution": activity["tier_counts"],
        "stored_transactions": stored_count,
        "investigation_activity": {
            "predictions_run": activity["predictions_count"],
            "explanations_run": activity["explanations_count"],
        },
        "avg_latency_ms": activity["avg_latency_ms"],
        "latest_latency_ms": activity["last_latency_ms"],
        "replay": {
            "state": replay["state"],
            "mode": replay["mode"],
            "processed_count": replay["processed_count"],
            "target_events": replay["target_events"],
            "progress_ratio": replay["progress_ratio"],
            "current_rate_eps": replay["current_rate_eps"],
            "suspicious_count": replay["suspicious_count"],
            "high_risk_count": replay["high_risk_count"],
        },
        "service_availability": {
            "api_ready": True,
            "serving_ready": serving_ok,
            "database_ready": db_ok,
            "kafka_ready": kafka_ok,
            "services_ready": services_ready,
            "services_total": 4,
        },
        "active_model": replay["active_model"],
        "updated_at_utc": datetime.now(timezone.utc).isoformat(),
    }
