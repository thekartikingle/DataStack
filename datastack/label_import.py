"""Offline ground-truth label import CLI for DataStack (Milestone 5).

Reads the checksum-verified genuine source CSV directly (never via Kafka inference
topics) and inserts labels into ``transaction_labels`` inside a top-level PostgreSQL
transaction. Unmatched source rows (not yet persisted in ``transactions``) are
explicitly skipped and counted. Conflicting labels roll back the entire batch and
report ``inserted_labels=0`` alongside ``attempted_inserts``.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Sequence

from datastack.audit import ChecksumMismatchError
from datastack.contracts import ALL_SOURCE_COLUMNS, validate_record, validate_sha256
from datastack.db import (
    DEFAULT_SCHEMA,
    ConflictingLabelError,
    DatabaseConfig,
    connect_db,
    ensure_connection_idle,
    import_ground_truth_label,
    sanitize_db_error,
)
from datastack.manifest import (
    DEFAULT_DATASET_PATH,
    EXPECTED_ULB_COLUMNS,
    VERIFIED_ULB_SHA256,
    DatasetNotFoundError,
    InvalidHeaderError,
    MalformedDatasetError,
    ManifestError,
    _safe_write_stream,
    _validate_header,
    compute_sha256,
)


@dataclass(frozen=True)
class LabelImportSummary:
    file_path: str
    dataset_sha256: str
    schema: str
    total_inspected: int
    attempted_inserts: int
    attempted_identical: int
    inserted_labels: int
    existing_identical_labels: int
    unmatched_skipped: int
    conflicting_labels: int
    invalid_rows: int
    rolled_back: bool
    completed: bool
    errors: tuple[str, ...]

    def to_dict(self) -> dict[str, object]:
        data = asdict(self)
        data["errors"] = list(self.errors)
        return data


def import_labels_from_csv(
    dataset_path: Path | str,
    conn: Any,
    *,
    expected_sha256: str = VERIFIED_ULB_SHA256,
    schema: str = DEFAULT_SCHEMA,
    max_rows: int | None = None,
) -> LabelImportSummary:
    """Import ground-truth labels offline with strict IDLE check, rollback, and accurate accounting."""
    ensure_connection_idle(conn)
    path = Path(dataset_path)
    if not path.exists() or not path.is_file():
        raise DatasetNotFoundError(f"Dataset file not found: '{path}'.")
    if max_rows is not None and (isinstance(max_rows, bool) or not isinstance(max_rows, int) or max_rows < 1):
        raise ValueError("max_rows must be a positive integer or None.")

    normalized_expected = validate_sha256(expected_sha256)
    actual_sha256 = compute_sha256(path)
    if actual_sha256 != normalized_expected:
        raise ChecksumMismatchError(
            f"Dataset SHA-256 mismatch for '{path.as_posix()}': "
            f"expected {normalized_expected}, got {actual_sha256}."
        )

    total_inspected = 0
    attempted_inserts = 0
    attempted_identical = 0
    unmatched = 0
    conflicts = 0
    invalid = 0
    rolled_back = False
    errors: list[str] = []

    try:
        with path.open("r", encoding="utf-8", newline="") as handle:
            reader = csv.reader(handle, strict=True)
            try:
                raw_header = next(reader)
            except StopIteration as exc:
                raise InvalidHeaderError(f"CSV file '{path}' is empty.") from exc

            _validate_header(raw_header, EXPECTED_ULB_COLUMNS)
            expected_width = len(EXPECTED_ULB_COLUMNS)

            with conn.transaction():
                for source_row_id, row in enumerate(reader, start=1):
                    total_inspected += 1
                    if len(row) != expected_width:
                        invalid += 1
                    else:
                        result = validate_record(
                            dict(zip(ALL_SOURCE_COLUMNS, row)),
                            dataset_sha256=actual_sha256,
                            source_row_id=source_row_id,
                        )
                        if not result.is_valid or result.label is None:
                            invalid += 1
                        else:
                            try:
                                status = import_ground_truth_label(conn, result.label)
                            except ConflictingLabelError as exc:
                                conflicts += 1
                                if len(errors) < 10:
                                    errors.append(str(exc))
                                raise
                            if status == "inserted":
                                attempted_inserts += 1
                            elif status == "existing_identical":
                                attempted_identical += 1
                            else:
                                unmatched += 1

                    if max_rows is not None and total_inspected >= max_rows:
                        break
    except ConflictingLabelError:
        rolled_back = True
    except UnicodeDecodeError as exc:
        raise MalformedDatasetError(f"Dataset file '{path}' is not valid UTF-8: {exc}") from exc
    except csv.Error as exc:
        raise MalformedDatasetError(f"Malformed CSV syntax in '{path}': {exc}") from exc

    committed_inserted = 0 if rolled_back else attempted_inserts
    committed_identical = 0 if rolled_back else attempted_identical
    completed = (not rolled_back) and (conflicts == 0) and (invalid == 0)
    return LabelImportSummary(
        file_path=path.as_posix(),
        dataset_sha256=actual_sha256,
        schema=schema,
        total_inspected=total_inspected,
        attempted_inserts=attempted_inserts,
        attempted_identical=attempted_identical,
        inserted_labels=committed_inserted,
        existing_identical_labels=committed_identical,
        unmatched_skipped=unmatched,
        conflicting_labels=conflicts,
        invalid_rows=invalid,
        rolled_back=rolled_back,
        completed=completed,
        errors=tuple(errors),
    )


def format_label_import_human(summary: LabelImportSummary) -> str:
    return "\n".join(
        [
            "DataStack Ground-Truth Label Import Summary",
            f"  File Path:           {summary.file_path}",
            f"  Dataset SHA-256:     {summary.dataset_sha256}",
            f"  Schema:              {summary.schema}",
            f"  Total Inspected:     {summary.total_inspected}",
            f"  Attempted Inserts:   {summary.attempted_inserts}",
            f"  Attempted Identical: {summary.attempted_identical}",
            f"  Committed Inserts:   {summary.inserted_labels}",
            f"  Committed Identical: {summary.existing_identical_labels}",
            f"  Unmatched Skipped:   {summary.unmatched_skipped}",
            f"  Conflicting Labels:  {summary.conflicting_labels}",
            f"  Invalid Rows:        {summary.invalid_rows}",
            f"  Rolled Back:         {summary.rolled_back}",
            f"  Completed:           {summary.completed}",
        ]
    )


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="datastack.label_import",
        description="Import ground-truth binary labels offline into PostgreSQL.",
    )
    parser.add_argument("--path", type=Path, default=DEFAULT_DATASET_PATH)
    parser.add_argument("--expected-sha256", default=VERIFIED_ULB_SHA256)
    parser.add_argument("--schema", default=DEFAULT_SCHEMA)
    parser.add_argument("--max-rows", type=int, default=None)
    parser.add_argument("--format", choices=("human", "json"), default="human")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    conn = None
    try:
        db_config = DatabaseConfig.from_env(schema=args.schema)
        conn = connect_db(db_config)
        summary = import_labels_from_csv(
            args.path,
            conn,
            expected_sha256=args.expected_sha256,
            schema=args.schema,
            max_rows=args.max_rows,
        )
    except Exception as exc:
        msg = str(exc) if isinstance(exc, ManifestError) else sanitize_db_error(exc)
        if args.format == "json":
            _safe_write_stream(
                json.dumps({"status": "error", "error_type": type(exc).__name__, "message": msg}, ensure_ascii=True),
                sys.stderr,
            )
        else:
            _safe_write_stream(f"Error ({type(exc).__name__}): {msg}", sys.stderr)
        return 1
    finally:
        if conn is not None:
            conn.close()

    if args.format == "json":
        _safe_write_stream(json.dumps(summary.to_dict(), indent=2, ensure_ascii=True), sys.stdout)
    else:
        _safe_write_stream(format_label_import_human(summary), sys.stdout)
    return 0 if summary.completed else 1


if __name__ == "__main__":
    raise SystemExit(main())
