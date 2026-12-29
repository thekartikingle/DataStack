"""Pytest suite for DataStack M2 streaming data quality audit and CLI.

Uses isolated minimal synthetic boundary fixtures only; no financial transactions
are fabricated.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from datastack.audit import ChecksumMismatchError, main, run_quality_audit
from datastack.contracts import ReasonCode
from datastack.manifest import EXPECTED_ULB_COLUMNS, MalformedDatasetError, compute_sha256


def _write_csv(path: Path, rows: list[list[str]]) -> Path:
    lines = [",".join(EXPECTED_ULB_COLUMNS)]
    lines.extend(",".join(row) for row in rows)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="")
    return path


def _row(time_s: str = "0.0", amount: str = "1.0", label: str = "0", v_fill: str = "0.0") -> list[str]:
    return [time_s, *([v_fill] * 28), amount, label]


def test_quality_audit_reconciles_valid_rejected_time_order_and_numeric_duplicates(
    tmp_path: Path,
) -> None:
    csv_path = _write_csv(
        tmp_path / "isolated_audit.csv",
        rows=[
            _row(time_s="10.0", amount="1.0", label="0"),  # valid
            _row(time_s="10.0", amount="1.0", label="0"),  # valid, duplicate numeric row
            _row(time_s="5.0", amount="2.0", label="1"),   # valid, time ordering violation
            _row(time_s="12.0", amount="", label="0"),     # rejected: missing value
            _row(time_s="13.0", amount="NaN", label="0"),  # rejected: non-finite value
            _row(time_s="14.0", amount="1.0", label="9"),  # rejected: invalid label
            ["15.0", "0.0"],                               # rejected: wrong row width
        ],
    )
    expected_sha = compute_sha256(csv_path)
    quarantine_path = tmp_path / "outputs" / "quarantine.jsonl"

    report = run_quality_audit(
        csv_path,
        expected_sha256=expected_sha,
        quarantine_output_path=quarantine_path,
    )

    assert report.checksum_verified is True
    assert report.total_inspected == 7
    assert report.valid_records == 3
    assert report.rejected_records == 4
    assert report.reconciled is True
    assert report.missing_value_count == 1
    assert report.non_finite_value_count == 1
    assert report.time_ordering_violations == 1
    assert report.duplicate_event_ids == 0
    assert report.duplicate_numeric_rows == 1
    assert report.failure_counts_by_reason[ReasonCode.MISSING_VALUE] == 1
    assert report.failure_counts_by_reason[ReasonCode.NON_FINITE_VALUE] == 1
    assert report.failure_counts_by_reason[ReasonCode.INVALID_LABEL] == 1
    assert report.failure_counts_by_reason[ReasonCode.INVALID_ROW_WIDTH] == 1

    lines = quarantine_path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 4
    parsed = [json.loads(line) for line in lines]
    assert [item["source_row_id"] for item in parsed] == [4, 5, 6, 7]
    for item in parsed:
        assert "Amount" not in item
        assert "V1" not in item


def test_quality_audit_checksum_mismatch_is_fatal(tmp_path: Path) -> None:
    csv_path = _write_csv(tmp_path / "isolated_mismatch.csv", rows=[_row()])
    with pytest.raises(ChecksumMismatchError):
        run_quality_audit(csv_path, expected_sha256="0" * 64)


def test_quality_audit_malformed_csv_quoting_is_fatal(tmp_path: Path) -> None:
    csv_path = tmp_path / "isolated_bad_quote.csv"
    csv_path.write_text(
        ",".join(EXPECTED_ULB_COLUMNS) + '\n"0"1,' + ",".join(["0.0"] * 29) + ",0\n",
        encoding="utf-8",
        newline="",
    )
    expected_sha = compute_sha256(csv_path)
    with pytest.raises(MalformedDatasetError):
        run_quality_audit(csv_path, expected_sha256=expected_sha)


def test_audit_cli_json_and_human_outputs(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    csv_path = _write_csv(tmp_path / "isolated_cli_audit.csv", rows=[_row(), _row(time_s="2.0")])
    expected_sha = compute_sha256(csv_path)
    out_report = tmp_path / "outputs" / "audit.json"
    out_q = tmp_path / "outputs" / "q.jsonl"

    exit_json = main(
        [
            "--path",
            str(csv_path),
            "--expected-sha256",
            expected_sha,
            "--format",
            "json",
            "--output",
            str(out_report),
            "--quarantine-output",
            str(out_q),
        ]
    )
    captured_json = capsys.readouterr()
    assert exit_json == 0
    payload = json.loads(captured_json.out)
    assert payload == json.loads(out_report.read_text(encoding="utf-8"))
    assert payload["reconciled"] is True
    assert payload["total_inspected"] == 2

    exit_human = main(
        ["--path", str(csv_path), "--expected-sha256", expected_sha, "--format", "human"]
    )
    captured_human = capsys.readouterr()
    assert exit_human == 0
    assert "DataStack Data Quality Audit" in captured_human.out
    assert "Reconciled:              True" in captured_human.out


def test_audit_cli_rejects_unsafe_output_paths_and_missing_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(tmp_path)
    raw_dir = tmp_path / "data" / "raw"
    raw_dir.mkdir(parents=True)
    csv_path = _write_csv(raw_dir / "isolated_raw.csv", rows=[_row()])
    original_bytes = csv_path.read_bytes()
    expected_sha = compute_sha256(csv_path)

    exit_unsafe = main(
        [
            "--path",
            str(csv_path),
            "--expected-sha256",
            expected_sha,
            "--format",
            "json",
            "--quarantine-output",
            "data/raw/quarantine.jsonl",
        ]
    )
    captured_unsafe = capsys.readouterr()
    assert exit_unsafe == 1
    assert json.loads(captured_unsafe.err)["error_type"] == "UnsafeOutputPathError"
    assert not (raw_dir / "quarantine.jsonl").exists()
    assert csv_path.read_bytes() == original_bytes

    exit_same = main(
        [
            "--path",
            str(csv_path),
            "--expected-sha256",
            expected_sha,
            "--format",
            "json",
            "--output",
            str(tmp_path / "same.out"),
            "--quarantine-output",
            str(tmp_path / "same.out"),
        ]
    )
    captured_same = capsys.readouterr()
    assert exit_same == 1
    assert json.loads(captured_same.err)["error_type"] == "UnsafeOutputPathError"

    exit_missing = main(["--path", str(tmp_path / "absent.csv"), "--format", "json"])
    captured_missing = capsys.readouterr()
    assert exit_missing == 2
    assert json.loads(captured_missing.out)["status"] == "missing"


def test_equivalent_numeric_representations_count_as_duplicate_numeric_rows(tmp_path: Path) -> None:
    csv_path = _write_csv(
        tmp_path / "isolated_equiv_nums.csv",
        rows=[
            _row(time_s="0.0", amount="1.0", label="0", v_fill="0.0"),
            _row(time_s="-0.0", amount="1", label="0", v_fill="+0.00"),
            _row(time_s="0", amount="1.00", label="1", v_fill="-0.0"),
        ],
    )
    expected_sha = compute_sha256(csv_path)

    report = run_quality_audit(csv_path, expected_sha256=expected_sha)

    assert report.total_inspected == 3
    assert report.valid_records == 3
    assert report.rejected_records == 0
    assert report.reconciled is True
    assert report.duplicate_event_ids == 0
    assert report.duplicate_numeric_rows == 2


def test_atomic_quarantine_output_preserves_existing_file_on_fatal_error(tmp_path: Path) -> None:
    csv_path = tmp_path / "isolated_fatal_midstream.csv"
    csv_path.write_text(
        ",".join(EXPECTED_ULB_COLUMNS)
        + "\n"
        + ",".join(_row(time_s="1.0", amount="", label="0"))  # invalid row queued in temp file
        + '\n"0"1,' + ",".join(["0.0"] * 29) + ",0\n",  # fatal strict CSV quoting error
        encoding="utf-8",
        newline="",
    )
    expected_sha = compute_sha256(csv_path)
    quarantine_path = tmp_path / "outputs" / "quarantine.jsonl"
    quarantine_path.parent.mkdir(parents=True)
    sentinel = '{"sentinel": "previously-successful"}\n'
    quarantine_path.write_text(sentinel, encoding="utf-8")

    with pytest.raises(MalformedDatasetError):
        run_quality_audit(
            csv_path,
            expected_sha256=expected_sha,
            quarantine_output_path=quarantine_path,
        )

    assert quarantine_path.read_text(encoding="utf-8") == sentinel
    leftover_tmps = list(quarantine_path.parent.glob(".quarantine.*.tmp"))
    assert leftover_tmps == []


def test_audit_cli_rejects_report_and_quarantine_samefile_alias(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    csv_path = _write_csv(tmp_path / "isolated_alias_check.csv", rows=[_row()])
    expected_sha = compute_sha256(csv_path)
    report_path = tmp_path / "outputs" / "report.json"
    quarantine_alias = tmp_path / "outputs" / "quarantine_alias.jsonl"
    report_path.parent.mkdir(parents=True)
    report_path.write_text("report-sentinel\n", encoding="utf-8")
    quarantine_alias.write_text("alias-sentinel\n", encoding="utf-8")

    monkeypatch.setattr(os.path, "samefile", lambda a, b: True)

    exit_code = main(
        [
            "--path",
            str(csv_path),
            "--expected-sha256",
            expected_sha,
            "--format",
            "json",
            "--output",
            str(report_path),
            "--quarantine-output",
            str(quarantine_alias),
        ]
    )
    captured = capsys.readouterr()
    assert exit_code == 1
    assert json.loads(captured.err)["error_type"] == "UnsafeOutputPathError"
    assert report_path.read_text(encoding="utf-8") == "report-sentinel\n"
    assert quarantine_alias.read_text(encoding="utf-8") == "alias-sentinel\n"
