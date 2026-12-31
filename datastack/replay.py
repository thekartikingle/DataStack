"""Standard-library streaming historical transaction replay engine and CLI (Milestone 3)."""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
import sys
import tempfile
import time
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterator, Sequence

from datastack.audit import ChecksumMismatchError
from datastack.contracts import (
    ALL_SOURCE_COLUMNS,
    TRANSACTION_SCHEMA_VERSION,
    TransactionEvent,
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


DEFAULT_PROJECT_ROOT = Path(__file__).resolve().parent.parent


class ChronologicalOrderError(ManifestError):
    """Raised when source relative Time decreases relative to a prior valid event."""


def generate_replay_run_id() -> str:
    """Return a unique identifier for a single replay execution."""
    return f"replay-{uuid.uuid4().hex}"


def _default_utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _format_utc(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat()


@dataclass(frozen=True)
class ReplayConfig:
    """Validated replay configuration supporting paced speed, unpaced mode, and bounds."""

    expected_sha256: str = VERIFIED_ULB_SHA256
    speed: float | None = 1.0
    unpaced: bool = False
    max_events: int | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "expected_sha256", validate_sha256(self.expected_sha256))

        if not isinstance(self.unpaced, bool):
            raise ValueError("unpaced must be a boolean.")

        if self.unpaced:
            if self.speed is not None:
                raise ValueError("Cannot specify replay speed when unpaced mode is enabled.")
        else:
            if self.speed is None:
                raise ValueError("speed must be provided when unpaced mode is disabled.")
            if isinstance(self.speed, bool) or not isinstance(self.speed, (int, float)):
                raise ValueError("speed must be a positive finite numeric value (bool rejected).")
            try:
                speed_float = float(self.speed)
            except OverflowError as exc:
                raise ValueError("speed overflows finite float range.") from exc
            if not math.isfinite(speed_float) or speed_float <= 0.0:
                raise ValueError("speed must be a positive finite number (> 0).")
            object.__setattr__(self, "speed", speed_float)

        if self.max_events is not None:
            if isinstance(self.max_events, bool) or not isinstance(self.max_events, int) or self.max_events < 1:
                raise ValueError("max_events must be a positive integer (>= 1) or None.")


@dataclass
class _ReplayCounters:
    total_inspected: int = 0
    emitted_events: int = 0
    rejected_records: int = 0
    reached_max_events: bool = False
    stopped_early_by_max_events: bool = False
    first_source_time: float | None = None
    last_source_time: float | None = None
    first_event_id: str | None = None
    last_event_id: str | None = None


@dataclass(frozen=True)
class ReplaySummary:
    """Concise summary of an executed historical replay run (no fabricated metrics).

    ``reached_max_events`` is ``True`` when the configured ``max_events`` limit was hit.
    ``stopped_early_by_max_events`` is ``True`` only when ``max_events`` was hit *and*
    at least one additional source row remained unread in the CSV.
    """

    replay_schema_version: str
    transaction_schema_version: str
    replay_run_id: str
    file_path: str
    dataset_sha256: str
    expected_sha256: str
    checksum_verified: bool
    mode: str
    speed: float | None
    max_events: int | None
    total_inspected: int
    emitted_events: int
    rejected_records: int
    reconciled: bool
    reached_max_events: bool
    stopped_early_by_max_events: bool
    first_source_time: float | None
    last_source_time: float | None
    first_event_id: str | None
    last_event_id: str | None
    started_at_utc: str
    completed_at_utc: str
    output_path: str | None

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def validate_replay_output_path(
    output_path: Path,
    input_path: Path,
    *,
    project_root: Path | None = None,
) -> Path:
    """Restrict replay exports to the gitignored outputs directory."""

    resolved_root = (
        project_root if project_root is not None
        else DEFAULT_PROJECT_ROOT
    ).resolve(strict=False)

    resolved_output = validate_output_path(
        output_path,
        input_path,
        raw_data_dir=resolved_root / "data" / "raw",
    )

    allowed_dir = resolved_root / "outputs"

    if allowed_dir.resolve(strict=False) != allowed_dir:
        raise UnsafeOutputPathError(
            "Replay outputs directory must not redirect "
            "through a symbolic link or junction."
        )

    if (
        resolved_output == allowed_dir
        or not resolved_output.is_relative_to(allowed_dir)
    ):
        raise UnsafeOutputPathError(
            f"Replay output path '{output_path.as_posix()}' "
            f"must reside inside gitignored outputs directory "
            f"'{allowed_dir.as_posix()}'."
        )

    return resolved_output

def _verify_source_file(dataset_path: Path | str, expected_sha256: str) -> tuple[Path, str]:
    path = Path(dataset_path)
    if not path.exists():
        raise DatasetNotFoundError(f"Dataset file not found: '{path}'.")
    if not path.is_file():
        raise DatasetNotFoundError(f"Dataset path is not a regular file: '{path}'.")
    actual_sha256 = compute_sha256(path)
    if actual_sha256 != expected_sha256:
        raise ChecksumMismatchError(
            f"Dataset SHA-256 mismatch for '{path.as_posix()}': "
            f"expected {expected_sha256}, got {actual_sha256}."
        )
    return path, actual_sha256


def _iter_verified_events(
    path: Path,
    actual_sha256: str,
    config: ReplayConfig,
    replay_run_id: str,
    counters: _ReplayCounters,
    *,
    expected_columns: Sequence[str] = EXPECTED_ULB_COLUMNS,
    monotonic_fn: Callable[[], float] = time.monotonic,
    sleep_fn: Callable[[float], None] = time.sleep,
    utc_now_fn: Callable[[], datetime] = _default_utc_now,
) -> Iterator[TransactionEvent]:
    """Stream validated TransactionEvent objects with drift-minimizing monotonic pacing."""
    base_source_time: float | None = None
    base_monotonic: float | None = None
    previous_source_time: float | None = None

    try:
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
                counters.total_inspected += 1

                if len(row) != expected_width:
                    counters.rejected_records += 1
                    continue

                raw_mapping = dict(zip(ALL_SOURCE_COLUMNS, row))
                result = validate_record(
                    raw_mapping,
                    dataset_sha256=actual_sha256,
                    source_row_id=source_row_id,
                    replay_run_id=replay_run_id,
                )
                if not result.is_valid:
                    counters.rejected_records += 1
                    continue

                assert result.event is not None
                source_time = result.event.time_seconds

                if previous_source_time is not None and source_time < previous_source_time:
                    raise ChronologicalOrderError(
                        f"Chronological Time violation at source_row_id={source_row_id}: "
                        f"{source_time} < previous {previous_source_time}."
                    )

                if base_source_time is None:
                    base_source_time = source_time
                    base_monotonic = monotonic_fn()
                elif not config.unpaced:
                    assert config.speed is not None and base_monotonic is not None
                    elapsed_source = source_time - base_source_time
                    if not math.isfinite(elapsed_source) or elapsed_source < 0.0:
                        raise ManifestError(
                            f"Invalid elapsed source time at source_row_id={source_row_id}."
                        )
                    try:
                        scaled_elapsed = elapsed_source / config.speed
                        target_monotonic = base_monotonic + scaled_elapsed
                        delay = target_monotonic - monotonic_fn()
                    except (OverflowError, ZeroDivisionError) as exc:
                        raise ManifestError(
                            f"Scheduling calculation overflowed at source_row_id={source_row_id}."
                        ) from exc
                    if not math.isfinite(target_monotonic) or not math.isfinite(delay):
                        raise ManifestError(
                            f"Non-finite scheduling target or delay at source_row_id={source_row_id}."
                        )
                    if delay > 0.0:
                        sleep_fn(delay)

                previous_source_time = source_time
                emitted_at_utc = _format_utc(utc_now_fn())
                event = TransactionEvent(
                    schema_version=result.event.schema_version,
                    dataset_sha256=result.event.dataset_sha256,
                    source_row_id=result.event.source_row_id,
                    event_id=result.event.event_id,
                    time_seconds=source_time,
                    amount=result.event.amount,
                    v_features=result.event.v_features,
                    replay_run_id=replay_run_id,
                    processing_timestamp_utc=emitted_at_utc,
                )

                counters.emitted_events += 1
                if counters.first_source_time is None:
                    counters.first_source_time = source_time
                    counters.first_event_id = event.event_id
                counters.last_source_time = source_time
                counters.last_event_id = event.event_id

                if config.max_events is not None and counters.emitted_events >= config.max_events:
                    counters.reached_max_events = True
                    yield event
                    # Peek without incrementing total_inspected to distinguish exact EOF from early stop.
                    next_row = next(reader, None)
                    counters.stopped_early_by_max_events = next_row is not None
                    return

                yield event
    except UnicodeDecodeError as exc:
        raise MalformedDatasetError(
            f"Dataset file '{path}' is not valid UTF-8 text: {exc}"
        ) from exc
    except csv.Error as exc:
        raise MalformedDatasetError(
            f"Malformed CSV syntax in '{path}': {exc}"
        ) from exc


def iter_replayed_events(
    dataset_path: Path | str,
    config: ReplayConfig | None = None,
    *,
    replay_run_id: str | None = None,
    expected_columns: Sequence[str] = EXPECTED_ULB_COLUMNS,
    monotonic_fn: Callable[[], float] = time.monotonic,
    sleep_fn: Callable[[float], None] = time.sleep,
    utc_now_fn: Callable[[], datetime] = _default_utc_now,
) -> Iterator[TransactionEvent]:
    """Verify checksum and lazily yield replayed TransactionEvent records."""
    resolved_config = config if config is not None else ReplayConfig()
    run_id = replay_run_id if replay_run_id is not None else generate_replay_run_id()
    if not isinstance(run_id, str) or not run_id.strip():
        raise ValueError("replay_run_id must be a non-empty string.")
    path, actual_sha256 = _verify_source_file(dataset_path, resolved_config.expected_sha256)
    counters = _ReplayCounters()
    yield from _iter_verified_events(
        path,
        actual_sha256,
        resolved_config,
        run_id,
        counters,
        expected_columns=expected_columns,
        monotonic_fn=monotonic_fn,
        sleep_fn=sleep_fn,
        utc_now_fn=utc_now_fn,
    )


def run_replay(
    dataset_path: Path | str,
    config: ReplayConfig | None = None,
    *,
    output_path: Path | None = None,
    project_root: Path | None = None,
    replay_run_id: str | None = None,
    expected_columns: Sequence[str] = EXPECTED_ULB_COLUMNS,
    monotonic_fn: Callable[[], float] = time.monotonic,
    sleep_fn: Callable[[float], None] = time.sleep,
    utc_now_fn: Callable[[], datetime] = _default_utc_now,
) -> ReplaySummary:
    """Execute a verified historical replay and optionally write atomic JSONL output."""
    resolved_config = config if config is not None else ReplayConfig()
    run_id = replay_run_id if replay_run_id is not None else generate_replay_run_id()
    if not isinstance(run_id, str) or not run_id.strip():
        raise ValueError("replay_run_id must be a non-empty string.")

    raw_path = Path(dataset_path)
    resolved_output = (
        validate_replay_output_path(output_path, raw_path, project_root=project_root)
        if output_path is not None
        else None
    )
    path, actual_sha256 = _verify_source_file(raw_path, resolved_config.expected_sha256)

    started_at_utc = _format_utc(utc_now_fn())
    counters = _ReplayCounters()

    temp_output_path: Path | None = None
    output_handle = None
    committed = False
    try:
        if resolved_output is not None:
            resolved_output.parent.mkdir(parents=True, exist_ok=True)
            output_handle = tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                newline="\n",
                dir=resolved_output.parent,
                prefix=".replay.",
                suffix=".tmp",
                delete=False,
            )
            temp_output_path = Path(output_handle.name)

        for event in _iter_verified_events(
            path,
            actual_sha256,
            resolved_config,
            run_id,
            counters,
            expected_columns=expected_columns,
            monotonic_fn=monotonic_fn,
            sleep_fn=sleep_fn,
            utc_now_fn=utc_now_fn,
        ):
            if output_handle is not None:
                output_handle.write(
                    json.dumps(event.to_inference_payload(), ensure_ascii=True) + "\n"
                )

        reconciled = counters.total_inspected == (counters.emitted_events + counters.rejected_records)
        if not reconciled:
            raise ManifestError(
                f"Replay reconciliation failed: inspected={counters.total_inspected}, "
                f"emitted={counters.emitted_events}, rejected={counters.rejected_records}."
            )

        if output_handle is not None:
            output_handle.flush()
            output_handle.close()
            output_handle = None
            assert resolved_output is not None and temp_output_path is not None
            os.replace(temp_output_path, resolved_output)
            committed = True
    finally:
        if output_handle is not None:
            output_handle.close()
        if not committed and temp_output_path is not None and temp_output_path.exists():
            temp_output_path.unlink(missing_ok=True)

    completed_at_utc = _format_utc(utc_now_fn())
    summary = ReplaySummary(
        replay_schema_version="1.0",
        transaction_schema_version=TRANSACTION_SCHEMA_VERSION,
        replay_run_id=run_id,
        file_path=path.as_posix(),
        dataset_sha256=actual_sha256,
        expected_sha256=resolved_config.expected_sha256,
        checksum_verified=True,
        mode="unpaced" if resolved_config.unpaced else "paced",
        speed=resolved_config.speed,
        max_events=resolved_config.max_events,
        total_inspected=counters.total_inspected,
        emitted_events=counters.emitted_events,
        rejected_records=counters.rejected_records,
        reconciled=reconciled,
        reached_max_events=counters.reached_max_events,
        stopped_early_by_max_events=counters.stopped_early_by_max_events,
        first_source_time=counters.first_source_time,
        last_source_time=counters.last_source_time,
        first_event_id=counters.first_event_id,
        last_event_id=counters.last_event_id,
        started_at_utc=started_at_utc,
        completed_at_utc=completed_at_utc,
        output_path=output_path.as_posix() if output_path is not None else None,
    )

    from datastack.metrics import write_cli_metric_snapshot

    write_cli_metric_snapshot(
        "replay",
        {
            "replay_run_id": run_id,
            "total_inspected": counters.total_inspected,
            "emitted_events": counters.emitted_events,
            "rejected_records": counters.rejected_records,
            "reconciled": reconciled,
        },
    )
    return summary


def format_replay_human(summary: ReplaySummary) -> str:
    """Format a ReplaySummary for terminal display."""
    speed_str = "unpaced" if summary.mode == "unpaced" else f"{summary.speed}x"
    lines = [
        "DataStack Historical Transaction Replay",
        f"  Replay Run ID:       {summary.replay_run_id}",
        f"  File Path:           {summary.file_path}",
        f"  Dataset SHA-256:     {summary.dataset_sha256}",
        f"  Checksum Verified:   {summary.checksum_verified}",
        f"  Mode / Speed:        {summary.mode} ({speed_str})",
        f"  Max Events Bound:    {summary.max_events if summary.max_events is not None else 'none'}",
        f"  Total Inspected:     {summary.total_inspected}",
        f"  Emitted Events:      {summary.emitted_events}",
        f"  Rejected Records:    {summary.rejected_records}",
        f"  Reconciled:          {summary.reconciled}",
        f"  Reached Max Events:  {summary.reached_max_events}",
        f"  Stopped Early:       {summary.stopped_early_by_max_events}",
        f"  Source Time Range:   {summary.first_source_time} -> {summary.last_source_time}",
        f"  Started At (UTC):    {summary.started_at_utc}",
        f"  Completed At (UTC):  {summary.completed_at_utc}",
        f"  Output Path:         {summary.output_path or 'none'}",
    ]
    return "\n".join(lines)


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments for historical transaction replay."""
    parser = argparse.ArgumentParser(
        prog="datastack.replay",
        description="Stream-replay verified historical dataset records as M2 inference events.",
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
        help="Expected 64-hex SHA-256 reference checksum.",
    )
    pacing_group = parser.add_mutually_exclusive_group()
    pacing_group.add_argument(
        "--speed",
        type=float,
        default=None,
        help="Historical replay speed multiplier (> 0, finite; default: 1.0 when not --unpaced).",
    )
    pacing_group.add_argument(
        "--unpaced",
        action="store_true",
        help="Emit events immediately with no pacing delays.",
    )
    parser.add_argument(
        "--max-events",
        type=int,
        default=None,
        help="Optional maximum number of valid events to emit (>= 1).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Optional local JSONL path for emitted inference payloads (Class excluded).",
    )
    parser.add_argument(
        "--format",
        choices=("human", "json"),
        default="human",
        help="Summary output format (default: human).",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint returning 0 on reconciled replay, 2 if missing, 1 on error."""
    args = parse_args(argv)
    try:
        config = ReplayConfig(
            expected_sha256=args.expected_sha256,
            speed=None if args.unpaced else (1.0 if args.speed is None else args.speed),
            unpaced=args.unpaced,
            max_events=args.max_events,
        )
        summary = run_replay(
            args.path,
            config=config,
            output_path=args.output,
        )
    except DatasetNotFoundError:
        missing_report = build_missing_report(args.path)
        if args.format == "json":
            _safe_write_stream(json.dumps(missing_report, indent=2, ensure_ascii=True), sys.stdout)
        else:
            _safe_write_stream(format_missing_human(missing_report), sys.stdout)
        return 2
    except (ManifestError, ValueError, OSError) as exc:
        err = exc if isinstance(exc, ManifestError) else ManifestError(str(exc))
        return _emit_error(err, args.format, args.path)

    if args.format == "json":
        _safe_write_stream(json.dumps(summary.to_dict(), indent=2, ensure_ascii=True), sys.stdout)
    else:
        _safe_write_stream(format_replay_human(summary), sys.stdout)
    return 0 if summary.reconciled else 1


if __name__ == "__main__":
    raise SystemExit(main())
