"""Pytest suite for DataStack M2 data contracts, identity, validation, and quarantine.

All fixtures are isolated, minimal synthetic schema/boundary inputs.
No financial transaction records are fabricated.
"""

from __future__ import annotations

import hashlib
import json
import math
from types import MappingProxyType

import pytest

from datastack.contracts import (
    ALL_SOURCE_COLUMNS,
    LABEL_COLUMN,
    LABEL_SCHEMA_VERSION,
    TRANSACTION_SCHEMA_VERSION,
    V_FEATURE_COLUMNS,
    GroundTruthLabel,
    ReasonCode,
    TransactionEvent,
    derive_event_id,
    validate_record,
    validate_sha256,
    validate_source_row_id,
)

TEST_SHA256 = "a" * 64


def _make_valid_raw_row(
    *,
    time_value: object = "0.0",
    amount_value: object = "1.0",
    label_value: object = "0",
    v_fill: object = "0.0",
) -> dict[str, object]:
    row: dict[str, object] = {
        "Time": time_value,
        "Amount": amount_value,
        "Class": label_value,
    }
    for col in V_FEATURE_COLUMNS:
        row[col] = v_fill
    return row


def test_derive_event_id_is_deterministic_and_row_sensitive() -> None:
    expected = hashlib.sha256(f"{TEST_SHA256}:row:1".encode("utf-8")).hexdigest()
    id_row_1_a = derive_event_id(TEST_SHA256.upper(), 1)
    id_row_1_b = derive_event_id(TEST_SHA256, 1)
    id_row_2 = derive_event_id(TEST_SHA256, 2)

    assert id_row_1_a == id_row_1_b == expected
    assert id_row_1_a != id_row_2


@pytest.mark.parametrize("bad_sha", ["", "xyz", "a" * 63, "a" * 65, "a" * 64 + "\n", "\n" + "a" * 64, 123])
def test_validate_sha256_rejects_invalid_checksums(bad_sha: object) -> None:
    with pytest.raises(ValueError):
        validate_sha256(bad_sha)  # type: ignore[arg-type]


@pytest.mark.parametrize("bad_row_id", [0, -1, True, False, 1.5, "1"])
def test_validate_source_row_id_rejects_non_positive_and_bool(bad_row_id: object) -> None:
    with pytest.raises(ValueError):
        validate_source_row_id(bad_row_id)  # type: ignore[arg-type]


def test_validate_record_valid_and_label_isolation() -> None:
    raw = _make_valid_raw_row(time_value="10.5", amount_value="2.5", label_value="1")

    result = validate_record(raw, dataset_sha256=TEST_SHA256, source_row_id=7)

    assert result.is_valid
    assert result.quarantine is None
    assert result.event is not None
    assert result.label is not None

    event = result.event
    label = result.label
    assert event.schema_version == TRANSACTION_SCHEMA_VERSION
    assert event.replay_run_id is None
    assert event.processing_timestamp_utc is None
    assert label.schema_version == LABEL_SCHEMA_VERSION
    assert label.event_id == event.event_id
    assert label.label == 1

    payload = event.to_inference_payload()
    assert LABEL_COLUMN not in payload
    assert payload["event_id"] == event.event_id
    assert payload["Time"] == 10.5
    assert payload["Amount"] == 2.5
    assert set(V_FEATURE_COLUMNS).issubset(payload.keys())


def test_identical_numeric_rows_with_different_source_row_ids_produce_distinct_event_ids() -> None:
    raw_a = _make_valid_raw_row()
    raw_b = _make_valid_raw_row()

    res_a = validate_record(raw_a, dataset_sha256=TEST_SHA256, source_row_id=1)
    res_b = validate_record(raw_b, dataset_sha256=TEST_SHA256, source_row_id=2)

    assert res_a.is_valid and res_b.is_valid
    assert res_a.event is not None and res_b.event is not None
    assert res_a.event.event_id != res_b.event.event_id
    assert res_a.event.v_features == res_b.event.v_features


def test_validate_record_quarantines_missing_and_unexpected_fields() -> None:
    raw = _make_valid_raw_row()
    del raw["V28"]
    raw["UnexpectedCol"] = "1.0"

    result = validate_record(raw, dataset_sha256=TEST_SHA256, source_row_id=3)

    assert not result.is_valid
    assert result.event is None
    assert result.label is None
    assert result.quarantine is not None
    assert ReasonCode.MISSING_REQUIRED_FIELD in result.quarantine.reason_codes
    assert ReasonCode.UNEXPECTED_FIELD in result.quarantine.reason_codes
    assert result.quarantine.event_id == derive_event_id(TEST_SHA256, 3)


def test_validate_record_rejects_invalid_schema_version() -> None:
    raw = _make_valid_raw_row()
    result = validate_record(raw, dataset_sha256=TEST_SHA256, source_row_id=1, schema_version="9.9")

    assert not result.is_valid
    assert result.quarantine is not None
    assert ReasonCode.INVALID_SCHEMA_VERSION in result.quarantine.reason_codes


@pytest.mark.parametrize(
    ("field", "value", "expected_reason"),
    [
        ("Time", "NaN", ReasonCode.NON_FINITE_VALUE),
        ("V1", math.inf, ReasonCode.NON_FINITE_VALUE),
        ("V2", "-inf", ReasonCode.NON_FINITE_VALUE),
        ("Amount", "", ReasonCode.MISSING_VALUE),
        ("V3", None, ReasonCode.MISSING_VALUE),
        ("Amount", True, ReasonCode.INVALID_NUMERIC_TYPE),
        ("V4", False, ReasonCode.INVALID_NUMERIC_TYPE),
        ("V5", "1_000", ReasonCode.INVALID_NUMERIC_TYPE),
        ("V6", "abc", ReasonCode.INVALID_NUMERIC_TYPE),
        ("Time", "-0.1", ReasonCode.NEGATIVE_TIME),
        ("Amount", "-1.0", ReasonCode.NEGATIVE_AMOUNT),
        ("Class", True, ReasonCode.INVALID_LABEL),
        ("Class", 0.0, ReasonCode.INVALID_LABEL),
        ("Class", "2", ReasonCode.INVALID_LABEL),
        ("Class", " 1 ", ReasonCode.INVALID_LABEL),
        ("Class", "", ReasonCode.MISSING_VALUE),
    ],
)
def test_validate_record_rejects_invalid_values_and_redacts_payload(
    field: str,
    value: object,
    expected_reason: str,
) -> None:
    raw = _make_valid_raw_row()
    raw[field] = value

    result = validate_record(raw, dataset_sha256=TEST_SHA256, source_row_id=5)

    assert not result.is_valid
    assert result.event is None
    assert result.label is None
    assert result.quarantine is not None
    assert expected_reason in result.quarantine.reason_codes
    # Ensure raw transaction fields are not embedded inside quarantine JSON.
    q_dict = result.quarantine.to_dict()
    assert "V1" not in q_dict
    assert "Amount" not in q_dict


def test_transaction_event_and_label_direct_construction_validation() -> None:
    valid_v = {col: 0.0 for col in V_FEATURE_COLUMNS}
    eid = derive_event_id(TEST_SHA256, 1)

    with pytest.raises(ValueError):
        TransactionEvent(
            schema_version=TRANSACTION_SCHEMA_VERSION,
            dataset_sha256=TEST_SHA256,
            source_row_id=1,
            event_id="b" * 64,
            time_seconds=0.0,
            amount=1.0,
            v_features=valid_v,
        )

    with pytest.raises(ValueError):
        TransactionEvent(
            schema_version=TRANSACTION_SCHEMA_VERSION,
            dataset_sha256=TEST_SHA256,
            source_row_id=1,
            event_id=eid,
            time_seconds=True,  # type: ignore[arg-type]
            amount=1.0,
            v_features=valid_v,
        )

    with pytest.raises(ValueError):
        GroundTruthLabel(
            schema_version=LABEL_SCHEMA_VERSION,
            event_id=eid,
            dataset_sha256=TEST_SHA256,
            source_row_id=1,
            label=True,  # type: ignore[arg-type]
        )

    assert len(ALL_SOURCE_COLUMNS) == 31


def test_transaction_event_v_features_is_immutable_and_defensively_copied() -> None:
    caller_v = {col: 1.0 for col in V_FEATURE_COLUMNS}
    eid = derive_event_id(TEST_SHA256, 1)

    event = TransactionEvent(
        schema_version=TRANSACTION_SCHEMA_VERSION,
        dataset_sha256=TEST_SHA256,
        source_row_id=1,
        event_id=eid,
        time_seconds=0.0,
        amount=1.0,
        v_features=caller_v,
    )

    caller_v["V1"] = 999.0
    assert isinstance(event.v_features, MappingProxyType)
    assert event.v_features["V1"] == 1.0
    with pytest.raises(TypeError):
        event.v_features["V1"] = 5.0  # type: ignore[index]

    payload = event.to_inference_payload()
    assert isinstance(payload, dict)
    assert payload["V1"] == 1.0
    assert LABEL_COLUMN not in payload
    assert json.loads(json.dumps(payload))["V1"] == 1.0


def test_numeric_overflow_is_handled_gracefully_in_contract_and_validation() -> None:
    huge_int = 10**400
    valid_v = {col: 0.0 for col in V_FEATURE_COLUMNS}
    eid = derive_event_id(TEST_SHA256, 1)

    with pytest.raises(ValueError, match="overflows"):
        TransactionEvent(
            schema_version=TRANSACTION_SCHEMA_VERSION,
            dataset_sha256=TEST_SHA256,
            source_row_id=1,
            event_id=eid,
            time_seconds=huge_int,
            amount=1.0,
            v_features=valid_v,
        )

    raw = _make_valid_raw_row(v_fill=huge_int)
    result = validate_record(raw, dataset_sha256=TEST_SHA256, source_row_id=2)
    assert not result.is_valid
    assert result.quarantine is not None
    assert ReasonCode.NON_FINITE_VALUE in result.quarantine.reason_codes
