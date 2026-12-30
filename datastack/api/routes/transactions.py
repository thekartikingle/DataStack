"""Read-only persisted historical transaction endpoints (M10)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status

from datastack.api.dependencies import get_transaction_repository, require_api_key
from datastack.api.repositories import MAX_PAGE, MAX_PAGE_SIZE, ReadOnlyTransactionRepository
from datastack.api.schemas import TransactionListResponse, TransactionRecordOut
from datastack.contracts import validate_sha256

router = APIRouter(prefix="/api/v1", tags=["transactions"], dependencies=[Depends(require_api_key)])


@router.get("/transactions", response_model=TransactionListResponse)
def list_transactions(
    page: int = Query(1, ge=1, le=MAX_PAGE, description=f"1-based page number (max {MAX_PAGE})."),
    page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE, description=f"Page size (default 50, max {MAX_PAGE_SIZE})."),
    repo: ReadOnlyTransactionRepository = Depends(get_transaction_repository),
) -> dict:
    """List persisted M5 historical transactions with deterministic pagination (no Class)."""
    return repo.list_transactions(page=page, page_size=page_size)


@router.get("/transactions/{event_id}", response_model=TransactionRecordOut)
def get_transaction(
    event_id: str,
    repo: ReadOnlyTransactionRepository = Depends(get_transaction_repository),
) -> dict:
    """Retrieve one persisted M5 historical transaction by canonical 64-hex event_id."""
    try:
        normalized_id = validate_sha256(event_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Invalid event_id format: expected 64-character hexadecimal SHA-256.",
        ) from exc

    record = repo.get_transaction(normalized_id)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Transaction record not found.",
        )
    return record
