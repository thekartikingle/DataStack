"""Streaming data quality audit and CLI for DataStack (Milestone 2).

Note on memory complexity: exact duplicate tracking for ``seen_event_ids`` and
``seen_numeric_fingerprints`` uses ``O(n)`` memory in the number of valid records.
This keeps audit semantics exact in M2 without introducing external databases.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import sys
import tempfile
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Sequence

from datastack.contracts import (
    ALL_SOURCE_COLUMNS,
    TRANSACTION_SCHEMA_VERSION,
    V_FEATURE_COLUMNS,
    FieldError,
    QuarantineRecord,
    ReasonCode,
    TransactionEvent,
    derive_event_id,
    validate_record,
    validate_sha256,
)
from datastack.manifest import (
    DEFAULT_DATASET_PATH,
    EXPECTED_ULB_COLUMNS,
    VERIFIED_ULB_SHA256,
    DatasetNotFoundError,
    InvalidHeaderError,
    MalformedDatasetError,
    ManifestError,
    UnsafeOutputPathError,
    _emit_error,
    _safe_write_stream,
    _validate_header,
    build_missing_report,
    compute_sha256,
    format_missing_human,
    validate_output_path,
)


class ChecksumMismatchError(ManifestError):
    """Raised when the dataset SHA-256 does not match the expected reference checksum."""


@dataclass(frozen=True)
class QualityAuditReport:
    """Measured streaming data quality audit report without hardcoded dataset results."""

    audit_schema_version: str
    transaction_schema_version: str
    generated_at_utc: str
    file_path: str
    dataset_sha256: str
    expected_sha256: str
    checksum_verified: bool
    total_inspected: int
    valid_records: int
    rejected_records: int
    reconciled: bool
    failure_counts_by_reason: dict[str, int]
    missing_value_count: int
    non_finite_value_count: int
    time_ordering_violations: int
    duplicate_event_ids: int
    duplicate_numeric_rows: int
    quarantine_output_path: str | None

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def _canonical_float_str(value: float) -> str:
    """Normalize -0.0 to 0.0 and return exact canonical float representation."""
    return repr(0.0 if value == 0.0 else value)


def _numeric_row_fingerprint(event: TransactionEvent) -> str:
    """Hash validated numeric values so equivalent representations match (informational only)."""
    parts = [
        _canonical_float_str(event.time_seconds),
        *(_canonical_float_str(event.v_features[col]) for col in V_FEATURE_COLUMNS),
        _canonical_float_str(event.amount),
    ]
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()


def _validate_distinct_output_paths(
    report_output: Path | None,
    quarantine_output: Path | None,
    input_path: Path,
) -> tuple[Path | None, Path | None]:
    """Validate and resolve output paths, rejecting raw/input targets and mutual aliases."""
    resolved_report = validate_output_path(report_output, input_path) if report_output is not None else None
    resolved_quarantine = (
        validate_output_path(quarantine_output, input_path) if quarantine_output is not None else None
    )

    if resolved_report is not None and resolved_quarantine is not None:
        if resolved_report == resolved_quarantine:
            raise UnsafeOutputPathError(
                "--output and --quarantine-output must target different paths."
            )
        if (
            resolved_report.exists()
            and resolved_quarantine.exists()
            and os.path.samefile(resolved_report, resolved_quarantine)
        ):
            raise UnsafeOutputPathError(
                "--output and --quarantine-output resolve to the same existing file alias."
            )

    return resolved_report, resolved_quarantine


def run_quality_audit(
    dataset_path: Path | str,
    *,
    expected_sha256: str = VERIFIED_ULB_SHA256,
    expected_columns: Sequence[str] = EXPECTED_ULB_COLUMNS,
    quarantine_output_path: Path | None = None,
) -> QualityAuditReport:
    """Stream-audit a local dataset CSV against M2 contracts and M1 reference checksum.

    Uses ``O(n)`` memory for exact duplicate tracking of ``event_id`` and validated
    numeric row fingerprints. Quarantine output is written atomically via a temporary
    file and replaced only after a successful reconciled audit.
    """
    path = Path(dataset_path)
    if not path.exists():
        raise DatasetNotFoundError(f"Dataset file not found: '{path}'.")
    if not path.is_file():
        raise DatasetNotFoundError(f"Dataset path is not a regular file: '{path}'.")

    normalized_expected_sha = validate_sha256(expected_sha256)
    resolved_quarantine = (
        validate_output_path(quarantine_output_path, path)
        if quarantine_output_path is not None
        else None
    )

    actual_sha256 = compute_sha256(path)
    if actual_sha256 != normalized_expected_sha:
        raise ChecksumMismatchError(
            f"Dataset SHA-256 mismatch for '{path.as_posix()}': "
            f"expected {normalized_expected_sha}, got {actual_sha256}."
        )

    total_inspected = 0
    valid_records = 0
    rejected_records = 0
    missing_value_count = 0
    non_finite_value_count = 0
    time_ordering_violations = 0
    duplicate_event_ids = 0
    duplicate_numeric_rows = 0
    failure_counts: Counter[str] = Counter()

    previous_valid_time: float | None = None
    seen_event_ids: set[str] = set()
    seen_numeric_fingerprints: set[str] = set()

    temp_quarantine_path: Path | None = None
    quarantine_handle = None
    audit_committed = False
    try:
        if resolved_quarantine is not None:
            resolved_quarantine.parent.mkdir(parents=True, exist_ok=True)
            quarantine_handle = tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                newline="\n",
                dir=resolved_quarantine.parent,
                prefix=".quarantine.",
                suffix=".tmp",
                delete=False,
            )
            temp_quarantine_path = Path(quarantine_handle.name)

        with path.open("r", encoding="utf-8", newline="") as handle:
            reader = csv.reader(handle, strict=True)
            try:
                raw_header = next(reader)
            except StopIteration as exc:
                raise InvalidHeaderError(
                    f"CSV file '{path}' is empty and has no header row."
                ) from exc

            schema = _validate_header(raw_header, expected_columns)
            expected_width = len(schema)

            for source_row_id, row in enumerate(reader, start=1):
                total_inspected += 1

                if len(row) != expected_width:
                    rejected_records += 1
                    q_record = QuarantineRecord(
                        schema_version=TRANSACTION_SCHEMA_VERSION,
                        dataset_sha256=actual_sha256,
                        source_row_id=source_row_id,
                        event_id=derive_event_id(actual_sha256, source_row_id),
                        reason_codes=(ReasonCode.INVALID_ROW_WIDTH,),
                        errors=(
                            FieldError(
                                field="row",
                                reason_code=ReasonCode.INVALID_ROW_WIDTH,
                                message=f"Expected {expected_width} fields, got {len(row)}.",
                            ),
                        ),
                    )
                    failure_counts[ReasonCode.INVALID_ROW_WIDTH] += 1
                    if quarantine_handle is not None:
                        quarantine_handle.write(json.dumps(q_record.to_dict(), ensure_ascii=True) + "\n")
                    continue

                raw_mapping = dict(zip(ALL_SOURCE_COLUMNS, row))
                result = validate_record(
                    raw_mapping,
                    dataset_sha256=actual_sha256,
                    source_row_id=source_row_id,
                )

                if not result.is_valid:
                    assert result.quarantine is not None
                    rejected_records += 1
                    for err in result.quarantine.errors:
                        if err.reason_code == ReasonCode.MISSING_VALUE:
                            missing_value_count += 1
                        elif err.reason_code == ReasonCode.NON_FINITE_VALUE:
                            non_finite_value_count += 1
                    for reason in result.quarantine.reason_codes:
                        failure_counts[reason] += 1
                    if quarantine_handle is not None:
                        quarantine_handle.write(
                            json.dumps(result.quarantine.to_dict(), ensure_ascii=True) + "\n"
                        )
                    continue

                assert result.event is not None
                if result.event.event_id in seen_event_ids:
                    duplicate_event_ids += 1
                    rejected_records += 1
                    failure_counts[ReasonCode.DUPLICATE_EVENT_ID] += 1
                    q_dup = QuarantineRecord(
                        schema_version=TRANSACTION_SCHEMA_VERSION,
                        dataset_sha256=actual_sha256,
                        source_row_id=source_row_id,
                        event_id=result.event.event_id,
                        reason_codes=(ReasonCode.DUPLICATE_EVENT_ID,),
                        errors=(
                            FieldError(
                                field="event_id",
                                reason_code=ReasonCode.DUPLICATE_EVENT_ID,
                                message="Duplicate event_id encountered in audit stream.",
                            ),
                        ),
                    )
                    if quarantine_handle is not None:
                        quarantine_handle.write(json.dumps(q_dup.to_dict(), ensure_ascii=True) + "\n")
                    continue

                seen_event_ids.add(result.event.event_id)
                valid_records += 1

                if previous_valid_time is not None and result.event.time_seconds < previous_valid_time:
                    time_ordering_violations += 1
                previous_valid_time = result.event.time_seconds

                # Track identical numeric rows purely for visibility; never deduplicate.
                fingerprint = _numeric_row_fingerprint(result.event)
                if fingerprint in seen_numeric_fingerprints:
                    duplicate_numeric_rows += 1
                else:
                    seen_numeric_fingerprints.add(fingerprint)

        reconciled = total_inspected == (valid_records + rejected_records)
        if quarantine_handle is not None:
            quarantine_handle.flush()
            quarantine_handle.close()
            quarantine_handle = None
            if reconciled and resolved_quarantine is not None and temp_quarantine_path is not None:
                os.replace(temp_quarantine_path, resolved_quarantine)
                audit_committed = True
    except UnicodeDecodeError as exc:
        raise MalformedDatasetError(
            f"Dataset file '{path}' is not valid UTF-8 text: {exc}"
        ) from exc
    except csv.Error as exc:
        raise MalformedDatasetError(
            f"Malformed CSV syntax in '{path}': {exc}"
        ) from exc
    finally:
        if quarantine_handle is not None:
            quarantine_handle.close()
        if not audit_committed and temp_quarantine_path is not None and temp_quarantine_path.exists():
            temp_quarantine_path.unlink(missing_ok=True)

    report = QualityAuditReport(
        audit_schema_version="1.0",
        transaction_schema_version=TRANSACTION_SCHEMA_VERSION,
        generated_at_utc=datetime.now(timezone.utc).isoformat(),
        file_path=path.as_posix(),
        dataset_sha256=actual_sha256,
        expected_sha256=normalized_expected_sha,
        checksum_verified=True,
        total_inspected=total_inspected,
        valid_records=valid_records,
        rejected_records=rejected_records,
        reconciled=reconciled,
        failure_counts_by_reason=dict(sorted(failure_counts.items())),
        missing_value_count=missing_value_count,
        non_finite_value_count=non_finite_value_count,
        time_ordering_violations=time_ordering_violations,
        duplicate_event_ids=duplicate_event_ids,
        duplicate_numeric_rows=duplicate_numeric_rows,
        quarantine_output_path=(
            quarantine_output_path.as_posix() if quarantine_output_path is not None else None
        ),
    )
    from datastack.metrics import write_cli_metric_snapshot

    write_cli_metric_snapshot(
        "audit",
        {
            "total_inspected": total_inspected,
            "valid_records": valid_records,
            "rejected_records": rejected_records,
            "reconciled": reconciled,
        },
    )
    return report


def format_audit_human(report: QualityAuditReport) -> str:
    """Format a QualityAuditReport for terminal display."""
    lines = [
        "DataStack Data Quality Audit",
        f"  File Path:               {report.file_path}",
        f"  Dataset SHA-256:         {report.dataset_sha256}",
        f"  Checksum Verified:       {report.checksum_verified}",
        f"  Schema Version:          {report.transaction_schema_version}",
        f"  Total Inspected:         {report.total_inspected}",
        f"  Valid Records:           {report.valid_records}",
        f"  Rejected Records:        {report.rejected_records}",
        f"  Reconciled:              {report.reconciled}",
        f"  Failure Counts:          {json.dumps(report.failure_counts_by_reason, ensure_ascii=True)}",
        f"  Missing Values:          {report.missing_value_count}",
        f"  Non-Finite Values:       {report.non_finite_value_count}",
        f"  Time Ordering Violations:{report.time_ordering_violations}",
        f"  Duplicate Event IDs:     {report.duplicate_event_ids}",
        f"  Duplicate Numeric Rows:  {report.duplicate_numeric_rows} (informational; not deduplicated)",
        f"  Quarantine Output:       {report.quarantine_output_path or 'none'}",
    ]
    return "\n".join(lines)


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments for the streaming data quality audit."""
    parser = argparse.ArgumentParser(
        prog="datastack.audit",
        description="Stream-audit a local dataset CSV against DataStack M2 contracts and reference checksum.",
    )
    parser.add_argument(
        "--path",
        type=Path,
        default=DEFAULT_DATASET_PATH,
        help=f"Path to dataset CSV (default: {DEFAULT_DATASET_PATH.as_posix()})",
    )
    parser.add_argument(
        "--expected-sha256",
        type=str,
        default=VERIFIED_ULB_SHA256,
        help="Expected lowercase/uppercase 64-hex SHA-256 reference checksum.",
    )
    parser.add_argument(
        "--format",
        choices=("human", "json"),
        default="human",
        help="Output format (default: human)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Optional path to write JSON audit report.",
    )
    parser.add_argument(
        "--quarantine-output",
        type=Path,
        default=None,
        help="Optional path to write redacted quarantine records as JSONL.",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint returning 0 on completed audit, 2 if missing, 1 on fatal error."""
    args = parse_args(argv)

    try:
        resolved_report, resolved_quarantine = _validate_distinct_output_paths(
            args.output,
            args.quarantine_output,
            args.path,
        )
        report = run_quality_audit(
            args.path,
            expected_sha256=args.expected_sha256,
            quarantine_output_path=resolved_quarantine,
        )
    except DatasetNotFoundError:
        missing_report = build_missing_report(args.path)
        if args.format == "json":
            _safe_write_stream(json.dumps(missing_report, indent=2, ensure_ascii=True), sys.stdout)
        else:
            _safe_write_stream(format_missing_human(missing_report), sys.stdout)
        return 2
    except (ManifestError, ValueError) as exc:
        err = exc if isinstance(exc, ManifestError) else ManifestError(str(exc))
        return _emit_error(err, args.format, args.path)

    payload = report.to_dict()
    if resolved_report is not None:
        resolved_report.parent.mkdir(parents=True, exist_ok=True)
        resolved_report.write_text(
            json.dumps(payload, indent=2, ensure_ascii=True) + "\n",
            encoding="utf-8",
        )

    if args.format == "json":
        _safe_write_stream(json.dumps(payload, indent=2, ensure_ascii=True), sys.stdout)
    else:
        _safe_write_stream(format_audit_human(report), sys.stdout)
    return 0 if report.reconciled else 1


if __name__ == "__main__":
    raise SystemExit(main())
