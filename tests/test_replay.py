"""Pytest suite for DataStack M3 historical transaction replay engine and CLI.

All fixtures in this test module are isolated, explicitly synthetic unit-test
inputs with injectable clocks. They are completely distinct from genuine ULB /
Worldline historical financial dataset replay executed via ``datastack.replay``.
"""

from __future__ import annotations

import json
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from datastack.audit import ChecksumMismatchError
from datastack.manifest import EXPECTED_ULB_COLUMNS, MalformedDatasetError, ManifestError, UnsafeOutputPathError, compute_sha256
from datastack.replay import (
    ChronologicalOrderError,
    ReplayConfig,
    iter_replayed_events,
    main,
    run_replay,
    validate_replay_output_path,
)


def _write_csv(path: Path, rows: list[list[str]]) -> Path:
    lines = [",".join(EXPECTED_ULB_COLUMNS)]
    lines.extend(",".join(row) for row in rows)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="")
    return path


def _row(time_s: str = "0.0", amount: str = "1.0", label: str = "0", v_fill: str = "0.0") -> list[str]:
    return [time_s, *([v_fill] * 28), amount, label]


class _FakeClock:
    """Deterministic injectable monotonic, sleep, and UTC clock for replay tests."""

    def __init__(self, start_mono: float = 100.0) -> None:
        self.now_mono = start_mono
        self.sleeps: list[float] = []
        self.utc_tick = 0
        self.base_utc = datetime(2026, 12, 29, 10, 0, 0, tzinfo=timezone.utc)

    def monotonic(self) -> float:
        return self.now_mono

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now_mono += seconds

    def utc_now(self) -> datetime:
        ts = self.base_utc + timedelta(seconds=self.utc_tick)
        self.utc_tick += 1
        return ts


def test_identity_stability_across_runs_and_unique_replay_run_id(tmp_path: Path) -> None:
    csv_path = _write_csv(
        tmp_path / "isolated_replay_id.csv",
        rows=[_row("0.0", "1.0", "0"), _row("2.0", "3.0", "1")],
    )
    sha = compute_sha256(csv_path)
    cfg = ReplayConfig(expected_sha256=sha, unpaced=True, speed=None)

    events_a = list(iter_replayed_events(csv_path, cfg))
    events_b = list(iter_replayed_events(csv_path, cfg))

    assert [e.event_id for e in events_a] == [e.event_id for e in events_b]
    assert [e.source_row_id for e in events_a] == [1, 2]
    assert events_a[0].replay_run_id != events_b[0].replay_run_id
    assert all(e.processing_timestamp_utc is not None for e in events_a)


def test_monotonic_scheduling_minimizes_drift_and_handles_equal_timestamps(tmp_path: Path) -> None:
    csv_path = _write_csv(
        tmp_path / "isolated_paced.csv",
        rows=[
            _row("10.0"),
            _row("10.0"),  # equal timestamp: no sleep
            _row("12.0"),  # delta +2s -> at 2x speed: +1.0s from anchor
            _row("16.0"),  # delta +6s -> at 2x speed: +3.0s from anchor (sleep +2.0s)
        ],
    )
    sha = compute_sha256(csv_path)
    clock = _FakeClock(start_mono=50.0)
    cfg = ReplayConfig(expected_sha256=sha, speed=2.0, unpaced=False)

    events = list(
        iter_replayed_events(
            csv_path,
            cfg,
            monotonic_fn=clock.monotonic,
            sleep_fn=clock.sleep,
            utc_now_fn=clock.utc_now,
        )
    )

    assert len(events) == 4
    assert clock.sleeps == pytest.approx([1.0, 2.0])
    assert [e.time_seconds for e in events] == [10.0, 10.0, 12.0, 16.0]


def test_unpaced_mode_performs_zero_sleeps(tmp_path: Path) -> None:
    csv_path = _write_csv(
        tmp_path / "isolated_unpaced.csv",
        rows=[_row("0.0"), _row("100.0"), _row("500.0")],
    )
    sha = compute_sha256(csv_path)
    clock = _FakeClock()
    cfg = ReplayConfig(expected_sha256=sha, unpaced=True, speed=None)

    summary = run_replay(
        csv_path,
        cfg,
        monotonic_fn=clock.monotonic,
        sleep_fn=clock.sleep,
        utc_now_fn=clock.utc_now,
    )

    assert clock.sleeps == []
    assert summary.mode == "unpaced"
    assert summary.emitted_events == 3
    assert summary.reconciled is True


@pytest.mark.parametrize("unpaced", [False, True])
def test_chronological_violation_is_rejected(tmp_path: Path, unpaced: bool) -> None:
    csv_path = _write_csv(
        tmp_path / "isolated_chrono_violation.csv",
        rows=[_row("10.0"), _row("9.5")],
    )
    sha = compute_sha256(csv_path)
    cfg = ReplayConfig(expected_sha256=sha, unpaced=unpaced, speed=None if unpaced else 1.0)

    with pytest.raises(ChronologicalOrderError):
        run_replay(csv_path, cfg)


def test_bounded_replay_and_reconciliation_with_rejected_row(tmp_path: Path) -> None:
    csv_path = _write_csv(
        tmp_path / "isolated_bounded.csv",
        rows=[
            _row("0.0", "1.0", "0"),
            _row("1.0", "", "0"),    # rejected: missing amount
            _row("2.0", "2.0", "1"), # emitted (#2 -> hits max_events)
            _row("3.0", "3.0", "0"), # not inspected
        ],
    )
    sha = compute_sha256(csv_path)
    out_file = tmp_path / "outputs" / "replay.jsonl"
    cfg = ReplayConfig(expected_sha256=sha, unpaced=True, speed=None, max_events=2)

    summary = run_replay(csv_path, cfg, output_path=out_file, project_root=tmp_path)

    assert summary.total_inspected == 3
    assert summary.emitted_events == 2
    assert summary.rejected_records == 1
    assert summary.reconciled is True
    assert summary.reached_max_events is True
    assert summary.stopped_early_by_max_events is True

    lines = out_file.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 2
    for line in lines:
        payload = json.loads(line)
        assert "Class" not in payload
        assert payload["replay_run_id"] == summary.replay_run_id
        assert payload["processing_timestamp_utc"] is not None


@pytest.mark.parametrize(
    "kwargs",
    [
        {"speed": 0.0, "unpaced": False},
        {"speed": -2.0, "unpaced": False},
        {"speed": math.inf, "unpaced": False},
        {"speed": math.nan, "unpaced": False},
        {"speed": 10**400, "unpaced": False},
        {"speed": True, "unpaced": False},
        {"speed": 2.0, "unpaced": True},
        {"speed": None, "unpaced": False},
        {"speed": None, "unpaced": True, "max_events": 0},
        {"speed": None, "unpaced": True, "max_events": -1},
        {"speed": None, "unpaced": True, "max_events": True},
    ],
)
def test_replay_config_validation_rejects_invalid_values(kwargs: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        ReplayConfig(expected_sha256="a" * 64, **kwargs)  # type: ignore[arg-type]


def test_checksum_mismatch_raises_before_replay(tmp_path: Path) -> None:
    csv_path = _write_csv(tmp_path / "isolated_mismatch.csv", rows=[_row()])
    cfg = ReplayConfig(expected_sha256="0" * 64, unpaced=True, speed=None)
    with pytest.raises(ChecksumMismatchError):
        run_replay(csv_path, cfg)


def test_atomic_output_preserved_on_fatal_error(tmp_path: Path) -> None:
    csv_path = tmp_path / "isolated_midstream_fail.csv"
    csv_path.write_text(
        ",".join(EXPECTED_ULB_COLUMNS)
        + "\n"
        + ",".join(_row("0.0"))
        + '\n"0"1,' + ",".join(["0.0"] * 29) + ",0\n",
        encoding="utf-8",
        newline="",
    )
    sha = compute_sha256(csv_path)
    out_file = tmp_path / "outputs" / "replay.jsonl"
    out_file.parent.mkdir(parents=True)
    sentinel = '{"sentinel": "keep"}\n'
    out_file.write_text(sentinel, encoding="utf-8")

    with pytest.raises(MalformedDatasetError):
        run_replay(
            csv_path,
            ReplayConfig(expected_sha256=sha, unpaced=True, speed=None),
            output_path=out_file,
            project_root=tmp_path,
        )

    assert out_file.read_text(encoding="utf-8") == sentinel
    assert list(out_file.parent.glob(".replay.*.tmp")) == []


def test_output_safety_rejects_data_raw_and_input_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    raw_dir = tmp_path / "data" / "raw"
    raw_dir.mkdir(parents=True)
    csv_path = _write_csv(raw_dir / "isolated_raw.csv", rows=[_row()])
    sha = compute_sha256(csv_path)
    original_bytes = csv_path.read_bytes()
    cfg = ReplayConfig(expected_sha256=sha, unpaced=True, speed=None)

    with pytest.raises(UnsafeOutputPathError):
        run_replay(csv_path, cfg, output_path=Path("data/raw/events.jsonl"), project_root=tmp_path)
    with pytest.raises(UnsafeOutputPathError):
        run_replay(csv_path, cfg, output_path=csv_path, project_root=tmp_path)

    assert csv_path.read_bytes() == original_bytes


def test_replay_cli_human_json_and_missing_exit_codes(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    csv_path = _write_csv(tmp_path / "isolated_cli.csv", rows=[_row("0.0"), _row("1.0")])
    sha = compute_sha256(csv_path)

    rc_json = main(
        ["--path", str(csv_path), "--expected-sha256", sha, "--unpaced", "--format", "json"]
    )
    out_json = capsys.readouterr()
    assert rc_json == 0
    payload = json.loads(out_json.out)
    assert payload["emitted_events"] == 2
    assert payload["reconciled"] is True

    rc_human = main(
        ["--path", str(csv_path), "--expected-sha256", sha, "--unpaced", "--format", "human"]
    )
    out_human = capsys.readouterr()
    assert rc_human == 0
    assert "DataStack Historical Transaction Replay" in out_human.out

    rc_missing = main(["--path", str(tmp_path / "absent.csv"), "--unpaced", "--format", "json"])
    out_missing = capsys.readouterr()
    assert rc_missing == 2
    assert json.loads(out_missing.out)["status"] == "missing"


def test_non_finite_scheduling_overflow_fails_before_calling_sleep(tmp_path: Path) -> None:
    csv_path = _write_csv(tmp_path / "isolated_overflow_sched.csv", rows=[_row("0.0"), _row("10.0")])
    sha = compute_sha256(csv_path)
    clock = _FakeClock(start_mono=1.0)
    cfg = ReplayConfig(expected_sha256=sha, speed=1e-308, unpaced=False)

    with pytest.raises(ManifestError, match="Non-finite|overflow"):
        run_replay(
            csv_path,
            cfg,
            monotonic_fn=clock.monotonic,
            sleep_fn=clock.sleep,
            utc_now_fn=clock.utc_now,
        )

    assert clock.sleeps == []


def test_max_events_at_exact_eof_sets_reached_true_and_stopped_early_false(tmp_path: Path) -> None:
    csv_path = _write_csv(tmp_path / "isolated_exact_eof.csv", rows=[_row("0.0"), _row("1.0")])
    sha = compute_sha256(csv_path)
    cfg = ReplayConfig(expected_sha256=sha, unpaced=True, speed=None, max_events=2)

    summary = run_replay(csv_path, cfg)

    assert summary.emitted_events == 2
    assert summary.reached_max_events is True
    assert summary.stopped_early_by_max_events is False
    assert summary.reconciled is True


def test_replay_output_restricted_to_project_outputs_directory(tmp_path: Path) -> None:
    raw_dir = tmp_path / "data" / "raw"
    raw_dir.mkdir(parents=True)
    csv_path = _write_csv(raw_dir / "isolated_source.csv", rows=[_row()])

    # Valid path inside outputs/ under isolated temporary project root.
    allowed = validate_replay_output_path(
        tmp_path / "outputs" / "sub" / "events.jsonl",
        csv_path,
        project_root=tmp_path,
    )
    assert allowed.is_relative_to((tmp_path / "outputs").resolve())

    for forbidden in (
        tmp_path / "outputs",
        tmp_path / "outputs" / ".." / "escape.jsonl",
        tmp_path / "datastack" / "replay.py",
        tmp_path / "data" / "raw" / "events.jsonl",
        tmp_path / "other" / "events.jsonl",
    ):
        with pytest.raises((ManifestError, UnsafeOutputPathError)):
            validate_replay_output_path(forbidden, csv_path, project_root=tmp_path)


def test_cli_handles_oserror_with_nonzero_exit_and_cleans_temp_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    csv_path = _write_csv(tmp_path / "isolated_oserr.csv", rows=[_row()])
    sha = compute_sha256(csv_path)
    out_file = tmp_path / "outputs" / "replay.jsonl"
    out_file.parent.mkdir(parents=True)
    sentinel = '{"sentinel": "intact"}\n'
    out_file.write_text(sentinel, encoding="utf-8")

    import os as _os

    def _boom_replace(src: object, dst: object) -> None:
        raise OSError("Simulated replace failure")

    monkeypatch.setattr(_os, "replace", _boom_replace)
    monkeypatch.setattr("datastack.replay.DEFAULT_PROJECT_ROOT", tmp_path)

    rc = main(
        [
            "--path",
            str(csv_path),
            "--expected-sha256",
            sha,
            "--unpaced",
            "--output",
            str(out_file),
            "--format",
            "json",
        ]
    )
    captured = capsys.readouterr()
    assert rc == 1
    assert "Simulated replace failure" in captured.err
    assert out_file.read_text(encoding="utf-8") == sentinel
    assert list(out_file.parent.glob(".replay.*.tmp")) == []

def test_replay_rejects_redirected_outputs_directory(
    tmp_path: Path,
) -> None:
    from datastack.replay import validate_replay_output_path

    project_root = tmp_path / "project"
    project_root.mkdir()

    outside = tmp_path / "outside"
    outside.mkdir()

    dataset = project_root / "input.csv"
    dataset.touch()

    outputs = project_root / "outputs"

    try:
        outputs.symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Directory symlinks unavailable")

    with pytest.raises(UnsafeOutputPathError):
        validate_replay_output_path(
            outputs / "events.jsonl",
            dataset,
            project_root=project_root,
        )