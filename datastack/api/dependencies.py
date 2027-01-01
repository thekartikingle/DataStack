"""FastAPI dependency providers for DataStack M10."""

from __future__ import annotations

from fastapi import Depends, Request

from datastack.api.config import ApiConfig
from datastack.api.inference import MonitoringService, ServingService
from datastack.api.replay_manager import ReplayManager
from datastack.api.repositories import ReadOnlyTransactionRepository
from datastack.api.security import verify_api_key_header, verify_metrics_access
from datastack.metrics import DataStackMetrics


def get_api_config(request: Request) -> ApiConfig:
    return request.app.state.api_config


def require_api_key(
    request: Request,
    config: ApiConfig = Depends(get_api_config),
) -> None:
    verify_api_key_header(request, config)


def require_metrics_access(
    request: Request,
    config: ApiConfig = Depends(get_api_config),
) -> None:
    verify_metrics_access(request, config)


def get_serving_service(request: Request) -> ServingService:
    return request.app.state.serving_service


def get_monitoring_service(request: Request) -> MonitoringService:
    return request.app.state.monitoring_service


def get_transaction_repository(request: Request) -> ReadOnlyTransactionRepository:
    return request.app.state.tx_repository


def get_replay_manager(request: Request) -> ReplayManager:
    return request.app.state.replay_manager


def get_metrics(request: Request) -> DataStackMetrics:
    return request.app.state.metrics
