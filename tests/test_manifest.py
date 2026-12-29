"""Pytest suite for DataStack dataset manifest CLI and validation.

All fixtures below are isolated, explicitly labeled minimal test inputs used to
verify schema validation, checksum determinism, error handling, and CLI behavior.
No financial transaction records are fabricated or evaluated.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import pytest

from datastack.manifest import (
    EXPECTED_ULB_COLUMNS,
    KNOWN_DATASETS,
    VERIFIED_ULB_SHA256,
    DatasetNotFoundError,
    InvalidHeaderError,
    InvalidLabelError,
    KnownDatasetMetadata,
    LicensingMetadata,
    MalformedDatasetError,
    ProvenanceMetadata,
    UnsafeOutputPathError,
    build_manifest,
    compute_sha256,
    main,
    resolve_checksum_metadata,
    validate_output_path,
)


def _write_isolated_test_csv(
    path: Path,
    header: tuple[str, ...] = EXPECTED_ULB_COLUMNS,
    rows: list[list[str]] | None = None,
) -> Path:
    """Create an isolated synthetic schema-test CSV inside pytest tmp_path."""
    lines = [",".join(header)]
    for row in rows or []:
        lines.append(",".join(row))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="")
    return path


def _make_minimal_schema_row(label: str, seed_index: int = 0) -> list[str]:
    """Build a minimal synthetic placeholder row matching the 31-column schema."""
    # Explicitly synthetic placeholder zeros/index for schema testing only.
    features = [str(float(seed_index))] + ["0.0"] * 28 + ["1.0"]
    return [*features, label]


def test_build_manifest_calculates_measured_stats_and_unverified_metadata(tmp_path: Path) -> None:
    csv_path = _write_isolated_test_csv(
        tmp_path / "isolated_fixture_valid.csv",
        rows=[
            _make_minimal_schema_row("0", seed_index=0),
            _make_minimal_schema_row("1", seed_index=1),
            _make_minimal_schema_row("0", seed_index=2),
            _make_minimal_schema_row("0", seed_index=3),
        ],
    )

    manifest = build_manifest(csv_path)

    expected_sha256 = hashlib.sha256(csv_path.read_bytes()).hexdigest()
    assert manifest.sha256 == expected_sha256
    assert manifest.file_size_bytes == csv_path.stat().st_size
    assert manifest.schema == EXPECTED_ULB_COLUMNS
    assert manifest.column_count == 31
    assert manifest.row_count == 4
    assert manifest.label_column == "Class"
    assert manifest.label_distribution == {"0": 3, "1": 1}
    assert manifest.fraud_prevalence == pytest.approx(0.25)

    # Unknown provenance and licensing metadata must remain explicitly unverified.
    assert manifest.provenance.acquisition_date == "unverified"
    assert manifest.provenance.dataset_version == "unverified"
    assert manifest.provenance.source_provenance_verified == "unverified"
    assert manifest.provenance.verification_evidence_date == "unverified"
    assert manifest.licensing.license_status == "unverified"
    assert manifest.licensing.license_name == "unverified"
    assert manifest.licensing.attribution_required == "unverified"
    assert manifest.licensing.redistribution_permitted is False


def test_build_manifest_header_only_csv_has_zero_rows_and_no_prevalence(tmp_path: Path) -> None:
    csv_path = _write_isolated_test_csv(tmp_path / "isolated_fixture_empty_rows.csv", rows=[])

    manifest = build_manifest(csv_path)

    assert manifest.row_count == 0
    assert manifest.label_distribution == {"0": 0, "1": 0}
    assert manifest.fraud_prevalence is None


def test_missing_file_raises_dataset_not_found(tmp_path: Path) -> None:
    missing = tmp_path / "nonexistent_dataset.csv"
    with pytest.raises(DatasetNotFoundError):
        build_manifest(missing)


def test_directory_path_raises_dataset_not_found(tmp_path: Path) -> None:
    with pytest.raises(DatasetNotFoundError):
        build_manifest(tmp_path)


def test_empty_zero_byte_file_raises_invalid_header(tmp_path: Path) -> None:
    empty_file = tmp_path / "isolated_fixture_zero_bytes.csv"
    empty_file.write_bytes(b"")
    with pytest.raises(InvalidHeaderError):
        build_manifest(empty_file)


@pytest.mark.parametrize(
    "bad_header",
    [
        EXPECTED_ULB_COLUMNS[:-1],  # missing Class
        (*EXPECTED_ULB_COLUMNS, "ExtraCol"),  # unexpected extra column
        ("Amount", *EXPECTED_ULB_COLUMNS[1:-2], "Time", "Class"),  # wrong column order
        ("Time", "V1", "V1", *EXPECTED_ULB_COLUMNS[3:]),  # duplicate column
    ],
)
def test_invalid_headers_raise_invalid_header_error(
    tmp_path: Path,
    bad_header: tuple[str, ...],
) -> None:
    csv_path = _write_isolated_test_csv(
        tmp_path / "isolated_fixture_bad_header.csv",
        header=bad_header,
        rows=[],
    )
    with pytest.raises(InvalidHeaderError):
        build_manifest(csv_path)


@pytest.mark.parametrize(
    "bad_row",
    [
        ["0.0", "1.0"],  # too few columns
        [*_make_minimal_schema_row("0"), "extra"],  # too many columns
        ["not_a_number", *(["0.0"] * 29), "0"],  # non-numeric feature
        ["NaN", *(["0.0"] * 29), "0"],  # NaN rejected
        ["inf", *(["0.0"] * 29), "0"],  # infinity rejected
        ["-inf", *(["0.0"] * 29), "0"],  # negative infinity rejected
        ["", *(["0.0"] * 29), "0"],  # empty numeric cell rejected
        ["1_000", *(["0.0"] * 29), "0"],  # Python underscore numeric literal rejected
    ],
)
def test_malformed_rows_raise_malformed_dataset_error(
    tmp_path: Path,
    bad_row: list[str],
) -> None:
    csv_path = _write_isolated_test_csv(
        tmp_path / "isolated_fixture_bad_row.csv",
        rows=[bad_row],
    )
    with pytest.raises(MalformedDatasetError):
        build_manifest(csv_path)


def test_invalid_utf8_and_csv_syntax_errors_raise_malformed_dataset_error(tmp_path: Path) -> None:
    bad_utf8 = tmp_path / "isolated_fixture_bad_utf8.csv"
    bad_utf8.write_bytes(b"\xff\xfe\x00\x00")
    with pytest.raises(MalformedDatasetError):
        build_manifest(bad_utf8)

    nul_csv = tmp_path / "isolated_fixture_nul.csv"
    nul_csv.write_bytes(",".join(EXPECTED_ULB_COLUMNS).encode("utf-8") + b"\n0.0,\x00\n")
    with pytest.raises(MalformedDatasetError):
        build_manifest(nul_csv)


@pytest.mark.parametrize("bad_label", ["2", "-1", "0.5", "fraud", "", " 1 "])
def test_invalid_labels_raise_invalid_label_error(tmp_path: Path, bad_label: str) -> None:
    csv_path = _write_isolated_test_csv(
        tmp_path / "isolated_fixture_bad_label.csv",
        rows=[_make_minimal_schema_row(bad_label)],
    )
    with pytest.raises(InvalidLabelError):
        build_manifest(csv_path)


def test_compute_sha256_is_deterministic_and_chunk_size_invariant(tmp_path: Path) -> None:
    file_a = _write_isolated_test_csv(
        tmp_path / "isolated_a.csv",
        rows=[_make_minimal_schema_row("0"), _make_minimal_schema_row("1")],
    )
    file_b = tmp_path / "isolated_b.csv"
    file_b.write_bytes(file_a.read_bytes())

    file_modified = _write_isolated_test_csv(
        tmp_path / "isolated_modified.csv",
        rows=[_make_minimal_schema_row("0"), _make_minimal_schema_row("0")],
    )

    digest_a_small_chunk = compute_sha256(file_a, chunk_size=16)
    digest_a_large_chunk = compute_sha256(file_a, chunk_size=65536)
    digest_b = compute_sha256(file_b)
    digest_modified = compute_sha256(file_modified)

    assert digest_a_small_chunk == digest_a_large_chunk == digest_b
    assert digest_a_small_chunk != digest_modified

    with pytest.raises(ValueError):
        compute_sha256(file_a, chunk_size=0)


def test_cli_outputs_json_and_writes_output_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    csv_path = _write_isolated_test_csv(
        tmp_path / "isolated_cli.csv",
        rows=[_make_minimal_schema_row("1"), _make_minimal_schema_row("0")],
    )
    out_file = tmp_path / "nested" / "manifest.json"

    exit_code = main(
        ["--path", str(csv_path), "--format", "json", "--output", str(out_file)]
    )

    captured = capsys.readouterr()
    assert exit_code == 0
    assert captured.err == ""
    parsed_stdout = json.loads(captured.out)
    parsed_file = json.loads(out_file.read_text(encoding="utf-8"))
    assert parsed_stdout == parsed_file
    assert parsed_stdout["row_count"] == 2
    assert parsed_stdout["label_distribution"] == {"0": 1, "1": 1}
    assert parsed_stdout["licensing"]["license_status"] == "unverified"


def test_cli_human_output_on_valid_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    csv_path = _write_isolated_test_csv(
        tmp_path / "isolated_human.csv",
        rows=[_make_minimal_schema_row("0")],
    )

    exit_code = main(["--path", str(csv_path), "--format", "human"])

    captured = capsys.readouterr()
    assert exit_code == 0
    assert "DataStack Dataset Manifest" in captured.out
    assert "Row Count:          1" in captured.out
    assert "License Status:     unverified" in captured.out


def test_cli_missing_file_reports_pending_and_exits_2(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    missing = tmp_path / "missing_creditcard.csv"

    exit_code = main(["--path", str(missing), "--format", "json"])

    captured = capsys.readouterr()
    assert exit_code == 2
    payload = json.loads(captured.out)
    assert payload["status"] == "missing"
    assert payload["provenance"]["acquisition_status"] == "pending"
    assert payload["licensing"]["license_status"] == "unverified"


def test_cli_invalid_dataset_reports_error_to_stderr_and_exits_1(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    bad_csv = _write_isolated_test_csv(
        tmp_path / "isolated_cli_bad_label.csv",
        rows=[_make_minimal_schema_row("9")],
    )

    exit_code = main(["--path", str(bad_csv), "--format", "json"])

    captured = capsys.readouterr()
    assert exit_code == 1
    assert captured.out == ""
    err_payload = json.loads(captured.err)
    assert err_payload["status"] == "error"
    assert err_payload["error_type"] == "InvalidLabelError"


def test_verified_ulb_checksum_metadata_preserves_unverified_unknowns() -> None:
    provenance, licensing = resolve_checksum_metadata(VERIFIED_ULB_SHA256.upper())

    assert provenance.source_provenance_verified == "local_reference_checksum_match"
    assert provenance.acquisition_status == "acquired_local_reference_checksum_matched"
    assert provenance.verification_evidence_date == "2026-12-29"
    # Unknown acquisition date and dataset version must never be invented.
    assert provenance.acquisition_date == "unverified"
    assert provenance.dataset_version == "unverified"

    assert licensing.license_status == "odbl_1_0_and_dbcl_1_0_reviewed_local_only_policy"
    assert licensing.license_name == "ODbL 1.0 (Database) & DbCL 1.0 (Contents)"
    assert "DbCL 1.0" in licensing.license_reference_note
    assert "ODbL 1.0" in licensing.license_reference_note
    assert "Sec. 2.3, 3.1, 4.3, 4.4-4.6" in licensing.license_reference_note
    assert "local-only project policy" in licensing.license_reference_note
    assert "local reference identity" in licensing.license_reference_note
    assert licensing.redistribution_permitted is False
    assert "ULB" in licensing.attribution_required


def test_checksum_mismatch_reverts_to_unverified_defaults() -> None:
    mismatched_sha256 = "0" * 64
    assert mismatched_sha256 != VERIFIED_ULB_SHA256

    provenance, licensing = resolve_checksum_metadata(mismatched_sha256)

    assert provenance.source_provenance_verified == "unverified"
    assert provenance.acquisition_status == "local_file_present_source_unverified"
    assert provenance.acquisition_date == "unverified"
    assert provenance.dataset_version == "unverified"
    assert provenance.verification_evidence_date == "unverified"
    assert licensing.license_status == "unverified"
    assert licensing.license_name == "unverified"
    assert licensing.attribution_required == "unverified"
    assert licensing.redistribution_permitted is False


def test_build_manifest_checksum_bound_metadata_and_mismatch_regression(tmp_path: Path) -> None:
    csv_path = _write_isolated_test_csv(
        tmp_path / "isolated_checksum_bound.csv",
        rows=[
            _make_minimal_schema_row("0", seed_index=0),
            _make_minimal_schema_row("1", seed_index=1),
        ],
    )
    matched_sha = compute_sha256(csv_path)
    test_registry = {
        matched_sha: KnownDatasetMetadata(
            provenance=ProvenanceMetadata(
                dataset_name="Test Verified Fixture",
                publisher="Test Publisher",
                primary_source_url="https://example.invalid/dataset",
                alternate_source_url="https://example.invalid/alt",
                acquisition_status="acquired_checksum_verified",
                acquisition_date="unverified",
                dataset_version="unverified",
                source_provenance_verified="verified_checksum_match",
                verification_evidence_date="2026-12-29",
            ),
            licensing=LicensingMetadata(
                license_status="publisher_declaration_verified_odbl_review_pending",
                license_name="Database: Open Database; Contents: Database Contents",
                license_reference_note="Test checksum-bound license note",
                redistribution_permitted=False,
                attribution_required="Test Publisher",
            ),
        )
    }

    matched_manifest = build_manifest(csv_path, known_datasets=test_registry)
    assert matched_manifest.row_count == 2
    assert matched_manifest.label_distribution == {"0": 1, "1": 1}
    assert matched_manifest.provenance.source_provenance_verified == "verified_checksum_match"
    assert matched_manifest.provenance.acquisition_date == "unverified"
    assert matched_manifest.licensing.license_status == "publisher_declaration_verified_odbl_review_pending"

    # Mutate file contents by adding one synthetic row: checksum changes -> metadata must revert to unverified,
    # while row count and label distribution recalculate dynamically.
    _write_isolated_test_csv(
        csv_path,
        rows=[
            _make_minimal_schema_row("0", seed_index=0),
            _make_minimal_schema_row("1", seed_index=1),
            _make_minimal_schema_row("1", seed_index=2),
        ],
    )
    changed_manifest = build_manifest(csv_path, known_datasets=test_registry)
    assert changed_manifest.sha256 != matched_sha
    assert changed_manifest.row_count == 3
    assert changed_manifest.label_distribution == {"0": 1, "1": 2}
    assert changed_manifest.provenance.source_provenance_verified == "unverified"
    assert changed_manifest.licensing.license_status == "unverified"


def test_known_datasets_registry_contains_verified_ulb_key_only() -> None:
    assert list(KNOWN_DATASETS.keys()) == [VERIFIED_ULB_SHA256]


@pytest.mark.parametrize(
    "malformed_line",
    [
        '0"1,' + ",".join(["0.0"] * 29) + ",0",  # unescaped quote inside unquoted field (requires strict=True)
        '"0.0,' + ",".join(["0.0"] * 29) + ",0",  # unterminated quote across EOF
    ],
)
def test_malformed_csv_quoting_is_rejected_with_strict_reader(
    tmp_path: Path,
    malformed_line: str,
) -> None:
    csv_path = tmp_path / "isolated_malformed_quoting.csv"
    csv_path.write_text(
        ",".join(EXPECTED_ULB_COLUMNS) + "\n" + malformed_line + "\n",
        encoding="utf-8",
        newline="",
    )
    with pytest.raises(MalformedDatasetError):
        build_manifest(csv_path)


def test_output_inside_data_raw_is_rejected_without_creating_files(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(tmp_path)
    raw_dir = tmp_path / "data" / "raw"
    raw_dir.mkdir(parents=True)
    input_csv = _write_isolated_test_csv(
        raw_dir / "isolated_input.csv",
        rows=[_make_minimal_schema_row("0")],
    )
    original_bytes = input_csv.read_bytes()

    for bad_output in (
        Path("data/raw/manifest.json"),
        Path("data/raw/nested/manifest.json"),
        raw_dir / ".." / "raw" / "manifest.json",
    ):
        exit_code = main(
            ["--path", str(input_csv), "--format", "json", "--output", str(bad_output)]
        )
        captured = capsys.readouterr()
        assert exit_code == 1
        err_payload = json.loads(captured.err)
        assert err_payload["error_type"] == "UnsafeOutputPathError"
        assert not bad_output.exists()

    assert input_csv.read_bytes() == original_bytes


def test_output_resolving_to_input_or_alias_preserves_original_bytes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(tmp_path)
    work_dir = tmp_path / "workspace"
    sub_dir = work_dir / "nested"
    sub_dir.mkdir(parents=True)

    input_csv = _write_isolated_test_csv(
        work_dir / "isolated_source.csv",
        rows=[_make_minimal_schema_row("0"), _make_minimal_schema_row("1")],
    )
    original_bytes = input_csv.read_bytes()

    relative_alias = sub_dir / ".." / "isolated_source.csv"
    case_alias = work_dir / "ISOLATED_SOURCE.CSV"
    unsafe_targets: list[Path] = [input_csv, relative_alias]
    if case_alias.exists() and os.path.samefile(case_alias, input_csv):
        unsafe_targets.append(case_alias)

    hardlink_alias = tmp_path / "hardlink_source.csv"
    try:
        os.link(input_csv, hardlink_alias)
        unsafe_targets.append(hardlink_alias)
    except OSError:
        # Restricted Windows sandboxes may disallow CreateHardLink in temp dirs.
        pass

    for unsafe_target in unsafe_targets:
        with pytest.raises(UnsafeOutputPathError):
            validate_output_path(unsafe_target, input_csv)

        exit_code = main(
            ["--path", str(input_csv), "--format", "json", "--output", str(unsafe_target)]
        )
        captured = capsys.readouterr()
        assert exit_code == 1
        err_payload = json.loads(captured.err)
        assert err_payload["error_type"] == "UnsafeOutputPathError"

    assert input_csv.read_bytes() == original_bytes


def test_output_samefile_alias_guard_preserves_original_bytes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    input_csv = _write_isolated_test_csv(
        tmp_path / "isolated_source.csv",
        rows=[_make_minimal_schema_row("0")],
    )
    alias_file = tmp_path / "distinct_alias_path.json"
    alias_file.write_text("existing-alias-sentinel\n", encoding="utf-8")
    original_input_bytes = input_csv.read_bytes()
    original_alias_bytes = alias_file.read_bytes()

    monkeypatch.setattr(os.path, "samefile", lambda a, b: True)

    with pytest.raises(UnsafeOutputPathError):
        validate_output_path(alias_file, input_csv)

    exit_code = main(
        ["--path", str(input_csv), "--format", "json", "--output", str(alias_file)]
    )
    captured = capsys.readouterr()
    assert exit_code == 1
    err_payload = json.loads(captured.err)
    assert err_payload["error_type"] == "UnsafeOutputPathError"
    assert input_csv.read_bytes() == original_input_bytes
    assert alias_file.read_bytes() == original_alias_bytes
