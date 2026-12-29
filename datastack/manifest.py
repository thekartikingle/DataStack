"""Standard-library dataset manifest calculator and CLI for DataStack."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import sys
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Mapping, Sequence

DEFAULT_DATASET_PATH = Path("data/raw/creditcard.csv")
DEFAULT_RAW_DATA_DIR = Path("data/raw")
EXPECTED_ULB_COLUMNS: tuple[str, ...] = (
    "Time",
    *(f"V{i}" for i in range(1, 29)),
    "Amount",
    "Class",
)
VALID_BINARY_LABELS: frozenset[str] = frozenset({"0", "1"})
DEFAULT_CHUNK_SIZE = 65536
VERIFIED_ULB_SHA256 = "76274b691b16a6c49d3f159c883398e03ccd6d1ee12d9d8ee38f4b4b98551a89"


class ManifestError(Exception):
    """Base error for dataset manifest inspection and validation."""


class DatasetNotFoundError(ManifestError):
    """Raised when the target dataset file does not exist or is not a regular file."""


class MalformedDatasetError(ManifestError):
    """Raised when the CSV file cannot be decoded or contains malformed rows/values."""


class InvalidHeaderError(ManifestError):
    """Raised when the CSV header is missing, duplicated, or mismatches expected schema."""


class InvalidLabelError(ManifestError):
    """Raised when a target label value outside the allowed binary set is observed."""


class UnsafeOutputPathError(ManifestError):
    """Raised when --output targets raw data directories or resolves to the input file."""


@dataclass(frozen=True)
class ProvenanceMetadata:
    """Dataset origin metadata; unverified fields remain explicitly marked."""

    dataset_name: str
    publisher: str
    primary_source_url: str
    alternate_source_url: str
    acquisition_status: str
    acquisition_date: str
    dataset_version: str
    source_provenance_verified: str
    verification_evidence_date: str


@dataclass(frozen=True)
class LicensingMetadata:
    """Dataset license and redistribution posture."""

    license_status: str
    license_name: str
    license_reference_note: str
    redistribution_permitted: bool
    attribution_required: str


@dataclass(frozen=True)
class KnownDatasetMetadata:
    """Checksum-bound provenance and licensing metadata for a local reference artifact."""

    provenance: ProvenanceMetadata
    licensing: LicensingMetadata


@dataclass(frozen=True)
class DatasetManifest:
    """Measured file statistics combined with provenance and licensing metadata."""

    manifest_schema_version: str
    generated_at_utc: str
    file_path: str
    file_size_bytes: int
    sha256: str
    schema: tuple[str, ...]
    column_count: int
    row_count: int
    label_column: str
    label_distribution: dict[str, int]
    fraud_prevalence: float | None
    provenance: ProvenanceMetadata
    licensing: LicensingMetadata

    def to_dict(self) -> dict[str, object]:
        """Serialize manifest to a JSON-compatible dictionary."""
        data = asdict(self)
        data["schema"] = list(self.schema)
        return data


KNOWN_DATASETS: dict[str, KnownDatasetMetadata] = {
    VERIFIED_ULB_SHA256: KnownDatasetMetadata(
        provenance=ProvenanceMetadata(
            dataset_name="ULB / Worldline Credit Card Fraud Detection",
            publisher="Machine Learning Group, Université Libre de Bruxelles (ULB) & Worldline",
            primary_source_url="https://www.kaggle.com/datasets/mlg-ulb/creditcardfraud",
            alternate_source_url="https://www.openml.org/search?id=1597&type=data",
            acquisition_status="acquired_local_reference_checksum_matched",
            acquisition_date="unverified",
            dataset_version="unverified",
            source_provenance_verified="local_reference_checksum_match",
            verification_evidence_date="2026-12-29",
        ),
        licensing=LicensingMetadata(
            license_status="odbl_1_0_and_dbcl_1_0_reviewed_local_only_policy",
            license_name="ODbL 1.0 (Database) & DbCL 1.0 (Contents)",
            license_reference_note=(
                "Publisher declaration verified on Kaggle (2026-12-29): "
                "'Database: Open Database, Contents: Database Contents'. "
                "Full ODbL 1.0 (https://opendatacommons.org/licenses/odbl/1-0/; "
                "Sec. 2.3, 3.1, 4.3, 4.4-4.6) and DbCL 1.0 "
                "(https://opendatacommons.org/licenses/dbcl/1-0/) reviewed. "
                "redistribution_permitted=False reflects DataStack local-only project policy "
                "rather than a blanket ODbL prohibition; public outputs require separate "
                "publication review. Checksum matching verifies local reference identity, "
                "not independent publisher authentication."
            ),
            redistribution_permitted=False,
            attribution_required="Machine Learning Group, Université Libre de Bruxelles (ULB) & Worldline",
        ),
    ),
}


def default_provenance(acquisition_status: str) -> ProvenanceMetadata:
    """Return baseline ULB/Worldline provenance with unknown fields unverified."""
    return ProvenanceMetadata(
        dataset_name="ULB / Worldline Credit Card Fraud Detection",
        publisher="Machine Learning Group, Université Libre de Bruxelles (ULB) & Worldline",
        primary_source_url="https://www.kaggle.com/datasets/mlg-ulb/creditcardfraud",
        alternate_source_url="https://www.openml.org/search?id=1597&type=data",
        acquisition_status=acquisition_status,
        acquisition_date="unverified",
        dataset_version="unverified",
        source_provenance_verified="unverified",
        verification_evidence_date="unverified",
    )


def default_licensing() -> LicensingMetadata:
    """Return conservative licensing metadata with unverified confirmation."""
    return LicensingMetadata(
        license_status="unverified",
        license_name="unverified",
        license_reference_note=(
            "Checksum did not match a verified local reference dataset record; "
            "source provenance and license confirmation remain unverified."
        ),
        redistribution_permitted=False,
        attribution_required="unverified",
    )


def resolve_checksum_metadata(
    sha256: str,
    known_datasets: Mapping[str, KnownDatasetMetadata] | None = None,
) -> tuple[ProvenanceMetadata, LicensingMetadata]:
    """Return checksum-bound metadata only when SHA-256 matches a local reference record."""
    registry = KNOWN_DATASETS if known_datasets is None else known_datasets
    match = registry.get(sha256.lower())
    if match is not None:
        return match.provenance, match.licensing
    return (
        default_provenance(acquisition_status="local_file_present_source_unverified"),
        default_licensing(),
    )


def compute_sha256(file_path: Path, chunk_size: int = DEFAULT_CHUNK_SIZE) -> str:
    """Compute lowercase hexadecimal SHA-256 checksum using bounded streaming reads."""
    if chunk_size <= 0:
        raise ValueError("chunk_size must be positive")
    digest = hashlib.sha256()
    with file_path.open("rb") as handle:
        while chunk := handle.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


def validate_output_path(
    output_path: Path,
    input_path: Path,
    *,
    raw_data_dir: Path = DEFAULT_RAW_DATA_DIR,
) -> Path:
    """Ensure --output cannot overwrite raw data, the input dataset, or file aliases."""
    resolved_output = output_path.resolve(strict=False)
    resolved_raw_dir = raw_data_dir.resolve(strict=False)
    resolved_input = input_path.resolve(strict=False)

    if resolved_output == resolved_raw_dir or resolved_output.is_relative_to(resolved_raw_dir):
        raise UnsafeOutputPathError(
            f"Refusing to write manifest inside immutable raw data directory '{raw_data_dir.as_posix()}': "
            f"'{output_path.as_posix()}'."
        )

    if resolved_output == resolved_input:
        raise UnsafeOutputPathError(
            f"Refusing to overwrite input dataset path '{input_path.as_posix()}' "
            f"via --output '{output_path.as_posix()}'."
        )

    if output_path.exists():
        if output_path.is_dir():
            raise UnsafeOutputPathError(
                f"Output path '{output_path.as_posix()}' points to a directory, not a file."
            )
        if input_path.exists() and os.path.samefile(output_path, input_path):
            raise UnsafeOutputPathError(
                f"Refusing to write manifest to alias '{output_path.as_posix()}' "
                f"referencing the same file as '{input_path.as_posix()}'."
            )

    return resolved_output


def _validate_header(
    header: Sequence[str],
    expected_columns: Sequence[str],
) -> tuple[str, ...]:
    """Validate non-empty, duplicate-free header matching expected schema order."""
    if not header:
        raise InvalidHeaderError("CSV header row is empty.")

    if len(set(header)) != len(header):
        raise InvalidHeaderError("CSV header contains duplicate column names.")

    actual = tuple(header)
    expected = tuple(expected_columns)
    if actual != expected:
        missing = [col for col in expected if col not in actual]
        extra = [col for col in actual if col not in expected]
        raise InvalidHeaderError(
            f"Invalid CSV header: expected {len(expected)} columns {list(expected)}, "
            f"got {len(actual)} columns {list(actual)} "
            f"(missing={missing}, extra={extra})."
        )
    return actual


def _parse_finite_float(raw_value: str, column_name: str, row_number: int) -> float:
    """Parse a CSV numeric cell and reject empty, underscore, or non-finite values."""
    if raw_value == "" or "_" in raw_value:
        raise MalformedDatasetError(
            f"Row {row_number}, column '{column_name}': invalid numeric value {raw_value!r}."
        )
    try:
        parsed = float(raw_value)
    except ValueError as exc:
        raise MalformedDatasetError(
            f"Row {row_number}, column '{column_name}': non-numeric value {raw_value!r}."
        ) from exc
    if not math.isfinite(parsed):
        raise MalformedDatasetError(
            f"Row {row_number}, column '{column_name}': non-finite value {raw_value!r}."
        )
    return parsed


def _inspect_csv_contents(
    file_path: Path,
    expected_columns: Sequence[str],
    label_column: str,
    valid_labels: frozenset[str],
) -> tuple[tuple[str, ...], int, dict[str, int]]:
    """Stream-validate CSV schema, numeric fields, row widths, and label counts."""
    label_counts: dict[str, int] = {label: 0 for label in sorted(valid_labels)}
    row_count = 0

    try:
        with file_path.open("r", encoding="utf-8", newline="") as handle:
            reader = csv.reader(handle, strict=True)
            try:
                raw_header = next(reader)
            except StopIteration as exc:
                raise InvalidHeaderError(
                    f"CSV file '{file_path}' is empty and has no header row."
                ) from exc

            schema = _validate_header(raw_header, expected_columns)
            label_index = schema.index(label_column)
            expected_width = len(schema)

            for data_row_index, row in enumerate(reader, start=1):
                if len(row) != expected_width:
                    raise MalformedDatasetError(
                        f"Row {data_row_index}: expected {expected_width} fields, "
                        f"got {len(row)}."
                    )

                for col_idx, (col_name, cell_value) in enumerate(zip(schema, row)):
                    if col_idx == label_index:
                        if cell_value not in valid_labels:
                            raise InvalidLabelError(
                                f"Row {data_row_index}, column '{label_column}': "
                                f"invalid label {cell_value!r}; expected one of {sorted(valid_labels)}."
                            )
                        label_counts[cell_value] += 1
                    else:
                        _parse_finite_float(cell_value, col_name, data_row_index)

                row_count += 1
    except UnicodeDecodeError as exc:
        raise MalformedDatasetError(
            f"Dataset file '{file_path}' is not valid UTF-8 text: {exc}"
        ) from exc
    except csv.Error as exc:
        raise MalformedDatasetError(
            f"Malformed CSV syntax in '{file_path}': {exc}"
        ) from exc

    return schema, row_count, label_counts


def build_manifest(
    dataset_path: Path | str,
    *,
    expected_columns: Sequence[str] = EXPECTED_ULB_COLUMNS,
    label_column: str = "Class",
    valid_labels: frozenset[str] = VALID_BINARY_LABELS,
    known_datasets: Mapping[str, KnownDatasetMetadata] | None = None,
) -> DatasetManifest:
    """Inspect a local CSV dataset and build a verified manifest without hardcoding stats."""
    path = Path(dataset_path)
    if not path.exists():
        raise DatasetNotFoundError(f"Dataset file not found: '{path}'.")
    if not path.is_file():
        raise DatasetNotFoundError(f"Dataset path is not a regular file: '{path}'.")

    if label_column not in expected_columns:
        raise ValueError(f"label_column '{label_column}' must be in expected_columns")

    file_size_bytes = path.stat().st_size
    sha256 = compute_sha256(path)
    schema, row_count, label_counts = _inspect_csv_contents(
        path,
        expected_columns=expected_columns,
        label_column=label_column,
        valid_labels=valid_labels,
    )

    fraud_count = label_counts.get("1", 0)
    fraud_prevalence = (fraud_count / row_count) if row_count > 0 else None
    provenance, licensing = resolve_checksum_metadata(sha256, known_datasets=known_datasets)

    return DatasetManifest(
        manifest_schema_version="1.0",
        generated_at_utc=datetime.now(timezone.utc).isoformat(),
        file_path=path.as_posix(),
        file_size_bytes=file_size_bytes,
        sha256=sha256,
        schema=schema,
        column_count=len(schema),
        row_count=row_count,
        label_column=label_column,
        label_distribution=label_counts,
        fraud_prevalence=fraud_prevalence,
        provenance=provenance,
        licensing=licensing,
    )


def build_missing_report(dataset_path: Path | str) -> dict[str, object]:
    """Return a structured pending-acquisition report when the dataset is absent."""
    path = Path(dataset_path)
    return {
        "status": "missing",
        "file_path": path.as_posix(),
        "message": (
            f"Dataset file '{path.as_posix()}' is not present locally. "
            "Acquisition is pending; no dataset statistics are reported."
        ),
        "provenance": asdict(default_provenance(acquisition_status="pending")),
        "licensing": asdict(default_licensing()),
    }


def format_manifest_human(manifest: DatasetManifest) -> str:
    """Format a validated DatasetManifest for terminal display."""
    prevalence_str = (
        f"{manifest.fraud_prevalence:.6%}"
        if manifest.fraud_prevalence is not None
        else "n/a (0 rows)"
    )
    redistribution_str = (
        "permitted"
        if manifest.licensing.redistribution_permitted
        else "disabled (local-only project policy)"
    )
    lines = [
        "DataStack Dataset Manifest",
        f"  File Path:          {manifest.file_path}",
        f"  File Size (bytes):  {manifest.file_size_bytes}",
        f"  SHA-256:            {manifest.sha256}",
        f"  Columns ({manifest.column_count}):       {', '.join(manifest.schema)}",
        f"  Row Count:          {manifest.row_count}",
        f"  Label Distribution: {json.dumps(manifest.label_distribution, ensure_ascii=True)}",
        f"  Fraud Prevalence:   {prevalence_str}",
        f"  Dataset Name:       {manifest.provenance.dataset_name}",
        f"  Publisher:          {manifest.provenance.publisher}",
        f"  Source URL:         {manifest.provenance.primary_source_url}",
        f"  Provenance Status:  {manifest.provenance.source_provenance_verified}",
        f"  Acquisition Status: {manifest.provenance.acquisition_status}",
        f"  Acquisition Date:   {manifest.provenance.acquisition_date}",
        f"  Dataset Version:    {manifest.provenance.dataset_version}",
        f"  Evidence Date:      {manifest.provenance.verification_evidence_date}",
        f"  License Status:     {manifest.licensing.license_status}",
        f"  License Name:       {manifest.licensing.license_name}",
        f"  Attribution:        {manifest.licensing.attribution_required}",
        f"  Redistribution:     {redistribution_str}",
    ]
    return "\n".join(lines)


def format_missing_human(report: dict[str, object]) -> str:
    """Format a pending-acquisition report for terminal display."""
    provenance = report["provenance"]
    licensing = report["licensing"]
    assert isinstance(provenance, dict)
    assert isinstance(licensing, dict)
    lines = [
        "DataStack Dataset Manifest — Acquisition Pending",
        f"  Expected Path:      {report['file_path']}",
        f"  Status:             {report['status']}",
        f"  Acquisition Status: {provenance['acquisition_status']}",
        f"  Dataset Name:       {provenance['dataset_name']}",
        f"  Source URL:         {provenance['primary_source_url']}",
        f"  License Status:     {licensing['license_status']}",
        f"  Detail:             {report['message']}",
    ]
    return "\n".join(lines)


def _safe_write_stream(text: str, stream: object) -> None:
    """Write text safely even on Windows consoles with restricted encodings."""
    write_fn = getattr(stream, "write")
    try:
        write_fn(text + "\n")
    except UnicodeEncodeError:
        encoding = getattr(stream, "encoding", None) or "ascii"
        safe_text = text.encode(encoding, errors="backslashreplace").decode(encoding)
        write_fn(safe_text + "\n")


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments for dataset manifest inspection."""
    parser = argparse.ArgumentParser(
        prog="datastack.manifest",
        description="Inspect a local dataset CSV and compute its SHA-256, schema, row count, and label distribution.",
    )
    parser.add_argument(
        "--path",
        type=Path,
        default=DEFAULT_DATASET_PATH,
        help=f"Path to dataset CSV (default: {DEFAULT_DATASET_PATH.as_posix()})",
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
        help="Optional path to write JSON manifest when dataset inspection succeeds.",
    )
    return parser.parse_args(argv)


def _emit_error(exc: ManifestError, output_format: str, file_path: Path) -> int:
    """Emit structured or human-readable manifest error to stderr and return exit code 1."""
    if output_format == "json":
        err_payload = {
            "status": "error",
            "error_type": type(exc).__name__,
            "message": str(exc),
            "file_path": file_path.as_posix(),
        }
        _safe_write_stream(
            json.dumps(err_payload, indent=2, ensure_ascii=True),
            sys.stderr,
        )
    else:
        _safe_write_stream(f"Error ({type(exc).__name__}): {exc}", sys.stderr)
    return 1


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint returning 0 on valid manifest, 2 if missing, 1 on invalid input."""
    args = parse_args(argv)

    try:
        if args.output is not None:
            validate_output_path(args.output, args.path)
        manifest = build_manifest(args.path)
    except DatasetNotFoundError:
        report = build_missing_report(args.path)
        if args.format == "json":
            _safe_write_stream(
                json.dumps(report, indent=2, ensure_ascii=True),
                sys.stdout,
            )
        else:
            _safe_write_stream(format_missing_human(report), sys.stdout)
        return 2
    except ManifestError as exc:
        return _emit_error(exc, args.format, args.path)

    payload = manifest.to_dict()
    if args.output is not None:
        try:
            validated_output = validate_output_path(args.output, args.path)
        except ManifestError as exc:
            return _emit_error(exc, args.format, args.path)
        validated_output.parent.mkdir(parents=True, exist_ok=True)
        validated_output.write_text(
            json.dumps(payload, indent=2, ensure_ascii=True) + "\n",
            encoding="utf-8",
        )

    if args.format == "json":
        _safe_write_stream(json.dumps(payload, indent=2, ensure_ascii=True), sys.stdout)
    else:
        _safe_write_stream(format_manifest_human(manifest), sys.stdout)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
