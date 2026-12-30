"""Dataset loading, strict feature/label separation, and chronological splitting (M6)."""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Mapping, Sequence

import numpy as np
import pandas as pd

from datastack.audit import ChecksumMismatchError
from datastack.contracts import V_FEATURE_COLUMNS, derive_event_id, validate_sha256
from datastack.manifest import (
    DEFAULT_DATASET_PATH,
    EXPECTED_ULB_COLUMNS,
    VERIFIED_ULB_SHA256,
    DatasetNotFoundError,
    compute_sha256,
)

# Exact ordered inference feature contract (Class and all metadata are strictly excluded).
MODEL_FEATURE_COLUMNS: tuple[str, ...] = ("Time", "Amount", *V_FEATURE_COLUMNS)
TARGET_COLUMN: str = "Class"
FORBIDDEN_FEATURE_COLUMNS: frozenset[str] = frozenset(
    {
        "Class",
        "class",
        "label",
        "event_id",
        "source_row_id",
        "dataset_sha256",
        "replay_run_id",
        "processing_timestamp_utc",
    }
)


@dataclass(frozen=True)
class SplitStats:
    name: str
    row_count: int
    fraction: float
    start_source_row_id: int
    end_source_row_id: int
    min_time: float
    max_time: float
    legitimate_count: int
    fraud_count: int
    fraud_prevalence: float

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass(frozen=True)
class ChronologicalSplitResult:
    dataset_sha256: str
    train: pd.DataFrame
    validation: pd.DataFrame
    test: pd.DataFrame
    train_stats: SplitStats
    validation_stats: SplitStats
    test_stats: SplitStats
    duplicate_rows_train_val: int
    duplicate_rows_train_test: int
    duplicate_rows_val_test: int

    def metadata_dict(self) -> dict[str, object]:
        return {
            "dataset_sha256": self.dataset_sha256,
            "train": self.train_stats.to_dict(),
            "validation": self.validation_stats.to_dict(),
            "test": self.test_stats.to_dict(),
            "cross_split_exact_feature_duplicates": {
                "train_vs_validation": self.duplicate_rows_train_val,
                "train_vs_test": self.duplicate_rows_train_test,
                "validation_vs_test": self.duplicate_rows_val_test,
            },
        }


def load_and_validate_dataset(
    dataset_path: Path | str = DEFAULT_DATASET_PATH,
    *,
    expected_sha256: str = VERIFIED_ULB_SHA256,
) -> tuple[pd.DataFrame, str]:
    """Load the full genuine CSV after verifying SHA-256, schema, finiteness, and ordering."""
    path = Path(dataset_path)
    if not path.exists() or not path.is_file():
        raise DatasetNotFoundError(f"Dataset file not found: '{path}'.")

    normalized_expected = validate_sha256(expected_sha256)
    actual_sha256 = compute_sha256(path)
    if actual_sha256 != normalized_expected:
        raise ChecksumMismatchError(
            f"Dataset SHA-256 mismatch for '{path.as_posix()}': "
            f"expected {normalized_expected}, got {actual_sha256}."
        )

    df = pd.read_csv(path, low_memory=False, skip_blank_lines=False, on_bad_lines="error")
    actual_cols = tuple(df.columns)
    if actual_cols != EXPECTED_ULB_COLUMNS:
        raise ValueError(
            f"Invalid dataset schema: expected {list(EXPECTED_ULB_COLUMNS)}, got {list(actual_cols)}."
        )
    if len(df) == 0:
        raise ValueError("Dataset contains 0 data rows.")
    if df.isna().any().any():
        raise ValueError("Dataset contains missing or blank-line NaN values.")

    for col in MODEL_FEATURE_COLUMNS:
        if not pd.api.types.is_numeric_dtype(df[col]) or pd.api.types.is_bool_dtype(df[col]):
            raise ValueError(f"Feature column '{col}' must be numeric (non-bool).")
        values = df[col].to_numpy(dtype=np.float64, copy=False)
        if not np.all(np.isfinite(values)):
            raise ValueError(f"Feature column '{col}' contains missing or non-finite values.")

    if (df["Time"] < 0.0).any():
        raise ValueError("Column 'Time' contains negative values.")
    if (df["Amount"] < 0.0).any():
        raise ValueError("Column 'Amount' contains negative values.")
    if (df["Time"].diff().dropna() < 0.0).any():
        raise ValueError("Column 'Time' violates non-decreasing chronological order.")

    if pd.api.types.is_bool_dtype(df[TARGET_COLUMN]) or not pd.api.types.is_integer_dtype(df[TARGET_COLUMN]):
        raise ValueError("Target column 'Class' must be integer binary {0, 1}.")
    unique_labels = set(df[TARGET_COLUMN].unique().tolist())
    if not unique_labels.issubset({0, 1}):
        raise ValueError(f"Target column 'Class' contains invalid labels: {sorted(unique_labels)}.")

    df = df.copy()
    df["source_row_id"] = np.arange(1, len(df) + 1, dtype=np.int64)
    if not df["source_row_id"].is_unique or int(df["source_row_id"].iloc[-1]) != len(df):
        raise ValueError("Source row identity uniqueness or reconciliation failed.")
    return df, actual_sha256


def _advance_boundary_off_equal_time(times: np.ndarray, raw_idx: int) -> int:
    """Keep equal Time groups intact across a split boundary where avoidable."""
    n = len(times)
    if raw_idx <= 0 or raw_idx >= n:
        return raw_idx
    if times[raw_idx - 1] != times[raw_idx]:
        return raw_idx
    boundary_time = times[raw_idx]
    forward = raw_idx
    while forward < n and times[forward] == boundary_time:
        forward += 1
    if forward < n:
        return forward
    backward = raw_idx - 1
    while backward > 0 and times[backward - 1] == boundary_time:
        backward -= 1
    return backward


def _compute_split_stats(name: str, frame: pd.DataFrame, total_rows: int) -> SplitStats:
    fraud = int((frame[TARGET_COLUMN] == 1).sum())
    legit = int((frame[TARGET_COLUMN] == 0).sum())
    count = len(frame)
    return SplitStats(
        name=name,
        row_count=count,
        fraction=count / total_rows,
        start_source_row_id=int(frame["source_row_id"].iloc[0]),
        end_source_row_id=int(frame["source_row_id"].iloc[-1]),
        min_time=float(frame["Time"].iloc[0]),
        max_time=float(frame["Time"].iloc[-1]),
        legitimate_count=legit,
        fraud_count=fraud,
        fraud_prevalence=(fraud / count) if count > 0 else 0.0,
    )


def _count_cross_split_duplicates(left: pd.DataFrame, right: pd.DataFrame) -> int:
    """Count exact MODEL_FEATURE_COLUMNS overlaps using row hashes (not direct equality)."""
    left_hashes = set(
        pd.util.hash_pandas_object(left[list(MODEL_FEATURE_COLUMNS)], index=False).tolist()
    )
    right_hashes = pd.util.hash_pandas_object(right[list(MODEL_FEATURE_COLUMNS)], index=False).tolist()
    return int(sum(1 for h in right_hashes if h in left_hashes))


def split_chronological_70_15_15(
    frame: pd.DataFrame,
    *,
    dataset_sha256: str,
) -> ChronologicalSplitResult:
    """Split dataset chronologically into ~70/15/15 without shuffling or dividing Time groups."""
    n = len(frame)
    if n < 6:
        raise ValueError("Dataset is too small for chronological 70/15/15 splitting.")

    times = frame["Time"].to_numpy(dtype=np.float64, copy=False)
    train_end = _advance_boundary_off_equal_time(times, int(n * 0.70))
    val_end = _advance_boundary_off_equal_time(times, int(n * 0.85))
    if not (0 < train_end < val_end < n):
        raise ValueError(
            f"Unable to produce valid chronological 70/15/15 boundaries: "
            f"train_end={train_end}, val_end={val_end}, n={n}."
        )

    train_df = frame.iloc[:train_end].copy()
    val_df = frame.iloc[train_end:val_end].copy()
    test_df = frame.iloc[val_end:].copy()

    # Verify zero source-row and event_id overlap.
    train_ids = set(train_df["source_row_id"].tolist())
    val_ids = set(val_df["source_row_id"].tolist())
    test_ids = set(test_df["source_row_id"].tolist())
    if (train_ids & val_ids) or (train_ids & test_ids) or (val_ids & test_ids):
        raise ValueError("Split integrity failed: overlapping source_row_id values detected.")

    # Verify canonical event_id uniqueness on boundary rows.
    boundary_rows = (
        int(train_df["source_row_id"].iloc[0]),
        int(train_df["source_row_id"].iloc[-1]),
        int(val_df["source_row_id"].iloc[0]),
        int(val_df["source_row_id"].iloc[-1]),
        int(test_df["source_row_id"].iloc[0]),
        int(test_df["source_row_id"].iloc[-1]),
    )
    boundary_eids = {derive_event_id(dataset_sha256, r) for r in boundary_rows}
    if len(boundary_eids) != len(set(boundary_rows)):
        raise ValueError("Split integrity failed: duplicate canonical event_id at boundary.")

    # Verify chronological ordering.
    if not (
        float(train_df["Time"].max()) <= float(val_df["Time"].min())
        and float(val_df["Time"].max()) <= float(test_df["Time"].min())
    ):
        raise ValueError("Split integrity failed: chronological separation violated.")

    # Verify both classes are present in every split.
    for split_name, split_df in (("train", train_df), ("validation", val_df), ("test", test_df)):
        classes = set(split_df[TARGET_COLUMN].unique().tolist())
        if classes != {0, 1}:
            raise ValueError(
                f"Split '{split_name}' is missing required class(es); observed={sorted(classes)}."
            )

    return ChronologicalSplitResult(
        dataset_sha256=validate_sha256(dataset_sha256),
        train=train_df,
        validation=val_df,
        test=test_df,
        train_stats=_compute_split_stats("train", train_df, n),
        validation_stats=_compute_split_stats("validation", val_df, n),
        test_stats=_compute_split_stats("test", test_df, n),
        duplicate_rows_train_val=_count_cross_split_duplicates(train_df, val_df),
        duplicate_rows_train_test=_count_cross_split_duplicates(train_df, test_df),
        duplicate_rows_val_test=_count_cross_split_duplicates(val_df, test_df),
    )


def extract_features_and_target(frame: pd.DataFrame) -> tuple[pd.DataFrame, pd.Series]:
    """Return strictly ordered inference features X and binary target y."""
    X = frame.loc[:, list(MODEL_FEATURE_COLUMNS)].copy()
    y = frame[TARGET_COLUMN].astype(np.int64).copy()
    return X, y


def validate_inference_features(record: Mapping[str, object]) -> pd.DataFrame:
    """Validate a single inference feature mapping against the exact M6 contract."""
    if not isinstance(record, Mapping):
        raise ValueError("Inference input must be a mapping of approved features.")
    keys = set(record.keys())
    forbidden = sorted(FORBIDDEN_FEATURE_COLUMNS.intersection(keys))
    if forbidden:
        raise ValueError(f"Forbidden label/metadata columns in inference input: {forbidden}.")
    expected = set(MODEL_FEATURE_COLUMNS)
    if keys != expected:
        missing = sorted(expected - keys)
        extra = sorted(keys - expected)
        raise ValueError(f"Inference feature mismatch (missing={missing}, extra={extra}).")

    row: dict[str, float] = {}
    for col in MODEL_FEATURE_COLUMNS:
        raw = record[col]
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            raise ValueError(f"Feature '{col}' must be numeric (bool rejected).")
        try:
            val = float(raw)
        except OverflowError as exc:
            raise ValueError(f"Feature '{col}' overflows finite float range.") from exc
        if not math.isfinite(val):
            raise ValueError(f"Feature '{col}' must be finite.")
        if col in ("Time", "Amount") and val < 0.0:
            raise ValueError(f"Feature '{col}' must be non-negative.")
        row[col] = val

    return pd.DataFrame([row], columns=list(MODEL_FEATURE_COLUMNS))
