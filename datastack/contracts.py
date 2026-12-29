"""Versioned standard-library data contracts, event identity, and quarantine models."""

from __future__ import annotations

import hashlib
import math
import re
from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping

from datastack.manifest import EXPECTED_ULB_COLUMNS, VALID_BINARY_LABELS

TRANSACTION_SCHEMA_VERSION = "1.0"
LABEL_SCHEMA_VERSION = "1.0"
V_FEATURE_COLUMNS: tuple[str, ...] = tuple(f"V{i}" for i in range(1, 29))
FEATURE_COLUMNS: tuple[str, ...] = ("Time", *V_FEATURE_COLUMNS, "Amount")
LABEL_COLUMN = "Class"
ALL_SOURCE_COLUMNS: tuple[str, ...] = EXPECTED_ULB_COLUMNS
ALLOWED_LABELS: frozenset[str] = VALID_BINARY_LABELS

_SHA256_RE = re.compile(r"\A[0-9a-fA-F]{64}\Z")


class ReasonCode:
    """Stable machine-readable reason codes for validation failures and quarantine."""

    INVALID_SCHEMA_VERSION = "INVALID_SCHEMA_VERSION"
    MISSING_REQUIRED_FIELD = "MISSING_REQUIRED_FIELD"
    UNEXPECTED_FIELD = "UNEXPECTED_FIELD"
    INVALID_ROW_WIDTH = "INVALID_ROW_WIDTH"
    INVALID_SOURCE_IDENTITY = "INVALID_SOURCE_IDENTITY"
    INVALID_NUMERIC_TYPE = "INVALID_NUMERIC_TYPE"
    MISSING_VALUE = "MISSING_VALUE"
    NON_FINITE_VALUE = "NON_FINITE_VALUE"
    NEGATIVE_TIME = "NEGATIVE_TIME"
    NEGATIVE_AMOUNT = "NEGATIVE_AMOUNT"
    INVALID_LABEL = "INVALID_LABEL"
    DUPLICATE_EVENT_ID = "DUPLICATE_EVENT_ID"


def validate_sha256(checksum: str) -> str:
    """Validate and normalize a 64-character hexadecimal SHA-256 checksum string."""
    if not isinstance(checksum, str) or not _SHA256_RE.fullmatch(checksum):
        raise ValueError("dataset_sha256 must be a 64-character hexadecimal SHA-256 string.")
    return checksum.lower()


def validate_source_row_id(source_row_id: int) -> int:
    """Validate a strict positive integer 1-based source row identifier (rejecting bool)."""
    if isinstance(source_row_id, bool) or not isinstance(source_row_id, int) or source_row_id < 1:
        raise ValueError("source_row_id must be a positive integer (>= 1) and not a bool.")
    return source_row_id


def derive_event_id(dataset_sha256: str, source_row_id: int) -> str:
    """Derive deterministic event_id from dataset SHA-256 and 1-based source row ID.

    Canonical representation: ``f"{dataset_sha256.lower()}:row:{source_row_id}"``
    encoded as UTF-8 and hashed with SHA-256 (64 lowercase hex characters).
    """
    normalized_sha = validate_sha256(dataset_sha256)
    validated_row_id = validate_source_row_id(source_row_id)
    canonical = f"{normalized_sha}:row:{validated_row_id}".encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _validate_optional_nonempty_str(value: str | None, field_name: str) -> None:
    if value is not None and (not isinstance(value, str) or not value.strip()):
        raise ValueError(f"{field_name} must be a non-empty string or None.")


def _validate_strict_finite_number(
    value: object,
    field_name: str,
    *,
    allow_negative: bool = True,
) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field_name} must be a finite numeric value (bool rejected).")
    try:
        numeric = float(value)
    except OverflowError as exc:
        raise ValueError(f"{field_name} overflows finite float range.") from exc
    if not math.isfinite(numeric):
        raise ValueError(f"{field_name} must be finite.")
    if not allow_negative and numeric < 0.0:
        raise ValueError(f"{field_name} must be non-negative.")
    return numeric


@dataclass(frozen=True)
class FieldError:
    """Redacted field-level validation failure (never stores raw transaction values)."""

    field: str
    reason_code: str
    message: str

    def to_dict(self) -> dict[str, str]:
        return {
            "field": self.field,
            "reason_code": self.reason_code,
            "message": self.message,
        }


@dataclass(frozen=True)
class QuarantineRecord:
    """Structured record describing a rejected source row without unrestricted payloads."""

    schema_version: str
    dataset_sha256: str
    source_row_id: int
    event_id: str | None
    reason_codes: tuple[str, ...]
    errors: tuple[FieldError, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "schema_version": self.schema_version,
            "dataset_sha256": self.dataset_sha256,
            "source_row_id": self.source_row_id,
            "event_id": self.event_id,
            "reason_codes": list(self.reason_codes),
            "errors": [err.to_dict() for err in self.errors],
        }


@dataclass(frozen=True)
class TransactionEvent:
    """Typed, versioned inference-safe transaction contract (excludes Class label).

    ``time_seconds`` preserves the original source-relative elapsed ``Time`` (not wall-clock).
    ``replay_run_id`` and ``processing_timestamp_utc`` are reserved for future M3+ replay
    and streaming execution and remain ``None`` during static M2 offline audits.
    """

    schema_version: str
    dataset_sha256: str
    source_row_id: int
    event_id: str
    time_seconds: float
    amount: float
    v_features: Mapping[str, float]
    replay_run_id: str | None = None
    processing_timestamp_utc: str | None = None

    def __post_init__(self) -> None:
        if self.schema_version != TRANSACTION_SCHEMA_VERSION:
            raise ValueError(
                f"Unsupported transaction schema_version {self.schema_version!r}; "
                f"expected {TRANSACTION_SCHEMA_VERSION!r}."
            )
        normalized_sha = validate_sha256(self.dataset_sha256)
        object.__setattr__(self, "dataset_sha256", normalized_sha)
        validated_row_id = validate_source_row_id(self.source_row_id)
        expected_event_id = derive_event_id(normalized_sha, validated_row_id)
        if self.event_id != expected_event_id:
            raise ValueError("event_id does not match canonical dataset_sha256 + source_row_id.")

        object.__setattr__(
            self,
            "time_seconds",
            _validate_strict_finite_number(self.time_seconds, "Time", allow_negative=False),
        )
        object.__setattr__(
            self,
            "amount",
            _validate_strict_finite_number(self.amount, "Amount", allow_negative=False),
        )

        if not isinstance(self.v_features, Mapping):
            raise ValueError("v_features must be a mapping containing V1 through V28.")
        actual_keys = set(self.v_features.keys())
        expected_keys = set(V_FEATURE_COLUMNS)
        if actual_keys != expected_keys:
            missing = sorted(expected_keys - actual_keys)
            extra = sorted(actual_keys - expected_keys)
            raise ValueError(
                f"v_features must contain exact keys V1-V28 (missing={missing}, extra={extra})."
            )
        validated_v = {
            col: _validate_strict_finite_number(self.v_features[col], col)
            for col in V_FEATURE_COLUMNS
        }
        object.__setattr__(self, "v_features", MappingProxyType(validated_v))

        _validate_optional_nonempty_str(self.replay_run_id, "replay_run_id")
        _validate_optional_nonempty_str(self.processing_timestamp_utc, "processing_timestamp_utc")

    def to_inference_payload(self) -> dict[str, object]:
        """Serialize event for inference; ground-truth Class is never included."""
        payload: dict[str, object] = {
            "schema_version": self.schema_version,
            "dataset_sha256": self.dataset_sha256,
            "source_row_id": self.source_row_id,
            "event_id": self.event_id,
            "replay_run_id": self.replay_run_id,
            "processing_timestamp_utc": self.processing_timestamp_utc,
            "Time": self.time_seconds,
            "Amount": self.amount,
        }
        for col in V_FEATURE_COLUMNS:
            payload[col] = self.v_features[col]
        return payload


@dataclass(frozen=True)
class GroundTruthLabel:
    """Separate ground-truth label contract linked to TransactionEvent by event_id."""

    schema_version: str
    event_id: str
    dataset_sha256: str
    source_row_id: int
    label: int

    def __post_init__(self) -> None:
        if self.schema_version != LABEL_SCHEMA_VERSION:
            raise ValueError(
                f"Unsupported label schema_version {self.schema_version!r}; "
                f"expected {LABEL_SCHEMA_VERSION!r}."
            )
        normalized_sha = validate_sha256(self.dataset_sha256)
        object.__setattr__(self, "dataset_sha256", normalized_sha)
        validated_row_id = validate_source_row_id(self.source_row_id)
        expected_event_id = derive_event_id(normalized_sha, validated_row_id)
        if self.event_id != expected_event_id:
            raise ValueError("event_id does not match canonical dataset_sha256 + source_row_id.")
        if isinstance(self.label, bool) or not isinstance(self.label, int) or self.label not in (0, 1):
            raise ValueError("label must be exact integer 0 or 1 (bool rejected).")

    def to_dict(self) -> dict[str, object]:
        return {
            "schema_version": self.schema_version,
            "event_id": self.event_id,
            "dataset_sha256": self.dataset_sha256,
            "source_row_id": self.source_row_id,
            "label": self.label,
        }


@dataclass(frozen=True)
class ValidationResult:
    """Outcome of validating one source record: valid event+label OR quarantine record."""

    event: TransactionEvent | None
    label: GroundTruthLabel | None
    quarantine: QuarantineRecord | None

    @property
    def is_valid(self) -> bool:
        return self.event is not None and self.label is not None and self.quarantine is None


def _parse_numeric_field(
    raw_value: object,
    field_name: str,
    *,
    allow_negative: bool = True,
    negative_code: str | None = None,
) -> tuple[float | None, FieldError | None]:
    """Validate a raw CSV/object numeric field strictly without silent repair."""
    if raw_value is None:
        return None, FieldError(field_name, ReasonCode.MISSING_VALUE, f"Field '{field_name}' is missing.")
    if isinstance(raw_value, bool):
        return None, FieldError(
            field_name,
            ReasonCode.INVALID_NUMERIC_TYPE,
            f"Field '{field_name}' rejected boolean value where numeric value is required.",
        )

    if isinstance(raw_value, str):
        if raw_value == "" or not raw_value.strip():
            return None, FieldError(
                field_name,
                ReasonCode.MISSING_VALUE,
                f"Field '{field_name}' is empty.",
            )
        if "_" in raw_value:
            return None, FieldError(
                field_name,
                ReasonCode.INVALID_NUMERIC_TYPE,
                f"Field '{field_name}' contains disallowed underscore numeric formatting.",
            )
        try:
            numeric = float(raw_value)
        except ValueError:
            return None, FieldError(
                field_name,
                ReasonCode.INVALID_NUMERIC_TYPE,
                f"Field '{field_name}' is not a valid numeric value.",
            )
    elif isinstance(raw_value, (int, float)):
        try:
            numeric = float(raw_value)
        except OverflowError:
            return None, FieldError(
                field_name,
                ReasonCode.NON_FINITE_VALUE,
                f"Field '{field_name}' overflows finite float range.",
            )
    else:
        return None, FieldError(
            field_name,
            ReasonCode.INVALID_NUMERIC_TYPE,
            f"Field '{field_name}' has invalid type '{type(raw_value).__name__}'.",
        )

    if not math.isfinite(numeric):
        return None, FieldError(
            field_name,
            ReasonCode.NON_FINITE_VALUE,
            f"Field '{field_name}' must be finite (NaN/inf rejected).",
        )

    if not allow_negative and numeric < 0.0:
        assert negative_code is not None
        return None, FieldError(
            field_name,
            negative_code,
            f"Field '{field_name}' must be non-negative.",
        )

    return numeric, None


def _parse_binary_label(raw_value: object) -> tuple[int | None, FieldError | None]:
    """Validate Class strictly as exact binary 0/1 (rejects bool, float, whitespace, text)."""
    if raw_value is None or raw_value == "":
        return None, FieldError(
            LABEL_COLUMN,
            ReasonCode.MISSING_VALUE,
            f"Field '{LABEL_COLUMN}' is missing or empty.",
        )
    if isinstance(raw_value, bool):
        return None, FieldError(
            LABEL_COLUMN,
            ReasonCode.INVALID_LABEL,
            f"Field '{LABEL_COLUMN}' rejected boolean value; expected exact binary 0 or 1.",
        )
    if isinstance(raw_value, int):
        if raw_value in (0, 1):
            return raw_value, None
        return None, FieldError(
            LABEL_COLUMN,
            ReasonCode.INVALID_LABEL,
            f"Field '{LABEL_COLUMN}' must be exact binary 0 or 1.",
        )
    if isinstance(raw_value, str) and raw_value in ALLOWED_LABELS:
        return int(raw_value), None
    return None, FieldError(
        LABEL_COLUMN,
        ReasonCode.INVALID_LABEL,
        f"Field '{LABEL_COLUMN}' must be exact binary 0 or 1.",
    )


def _quarantine(
    *,
    schema_version: str,
    dataset_sha256: str,
    source_row_id: int,
    event_id: str | None,
    errors: list[FieldError],
) -> ValidationResult:
    unique_reasons = tuple(dict.fromkeys(err.reason_code for err in errors))
    return ValidationResult(
        event=None,
        label=None,
        quarantine=QuarantineRecord(
            schema_version=schema_version,
            dataset_sha256=dataset_sha256,
            source_row_id=source_row_id,
            event_id=event_id,
            reason_codes=unique_reasons,
            errors=tuple(errors),
        ),
    )


def validate_record(
    raw: Mapping[str, object],
    *,
    dataset_sha256: str,
    source_row_id: int,
    schema_version: str = TRANSACTION_SCHEMA_VERSION,
    replay_run_id: str | None = None,
    processing_timestamp_utc: str | None = None,
) -> ValidationResult:
    """Validate one raw source mapping into TransactionEvent + GroundTruthLabel or QuarantineRecord."""
    errors: list[FieldError] = []

    try:
        normalized_sha = validate_sha256(dataset_sha256)
        validated_row_id = validate_source_row_id(source_row_id)
        event_id: str | None = derive_event_id(normalized_sha, validated_row_id)
    except ValueError as exc:
        normalized_sha = dataset_sha256 if isinstance(dataset_sha256, str) else ""
        validated_row_id = source_row_id if isinstance(source_row_id, int) and not isinstance(source_row_id, bool) else 0
        errors.append(FieldError("source_identity", ReasonCode.INVALID_SOURCE_IDENTITY, str(exc)))
        return _quarantine(
            schema_version=schema_version,
            dataset_sha256=normalized_sha,
            source_row_id=validated_row_id,
            event_id=None,
            errors=errors,
        )

    if schema_version != TRANSACTION_SCHEMA_VERSION:
        errors.append(
            FieldError(
                "schema_version",
                ReasonCode.INVALID_SCHEMA_VERSION,
                f"Unsupported schema_version; expected {TRANSACTION_SCHEMA_VERSION!r}.",
            )
        )

    raw_keys = set(raw.keys())
    expected_keys = set(ALL_SOURCE_COLUMNS)
    for missing_col in ALL_SOURCE_COLUMNS:
        if missing_col not in raw_keys:
            errors.append(
                FieldError(
                    missing_col,
                    ReasonCode.MISSING_REQUIRED_FIELD,
                    f"Required field '{missing_col}' is missing.",
                )
            )
    for unexpected_col in sorted(raw_keys - expected_keys):
        errors.append(
            FieldError(
                unexpected_col,
                ReasonCode.UNEXPECTED_FIELD,
                f"Unexpected field '{unexpected_col}' is not permitted by schema v{TRANSACTION_SCHEMA_VERSION}.",
            )
        )

    time_val: float | None = None
    if "Time" in raw_keys:
        time_val, err = _parse_numeric_field(
            raw["Time"],
            "Time",
            allow_negative=False,
            negative_code=ReasonCode.NEGATIVE_TIME,
        )
        if err is not None:
            errors.append(err)

    amount_val: float | None = None
    if "Amount" in raw_keys:
        amount_val, err = _parse_numeric_field(
            raw["Amount"],
            "Amount",
            allow_negative=False,
            negative_code=ReasonCode.NEGATIVE_AMOUNT,
        )
        if err is not None:
            errors.append(err)

    v_features: dict[str, float] = {}
    for col in V_FEATURE_COLUMNS:
        if col in raw_keys:
            parsed_v, err = _parse_numeric_field(raw[col], col)
            if err is not None:
                errors.append(err)
            else:
                assert parsed_v is not None
                v_features[col] = parsed_v

    label_val: int | None = None
    if LABEL_COLUMN in raw_keys:
        label_val, err = _parse_binary_label(raw[LABEL_COLUMN])
        if err is not None:
            errors.append(err)

    if errors:
        return _quarantine(
            schema_version=schema_version,
            dataset_sha256=normalized_sha,
            source_row_id=validated_row_id,
            event_id=event_id,
            errors=errors,
        )

    assert time_val is not None and amount_val is not None and label_val is not None
    event = TransactionEvent(
        schema_version=schema_version,
        dataset_sha256=normalized_sha,
        source_row_id=validated_row_id,
        event_id=event_id,
        time_seconds=time_val,
        amount=amount_val,
        v_features=v_features,
        replay_run_id=replay_run_id,
        processing_timestamp_utc=processing_timestamp_utc,
    )
    gt_label = GroundTruthLabel(
        schema_version=LABEL_SCHEMA_VERSION,
        event_id=event_id,
        dataset_sha256=normalized_sha,
        source_row_id=validated_row_id,
        label=label_val,
    )
    return ValidationResult(event=event, label=gt_label, quarantine=None)
