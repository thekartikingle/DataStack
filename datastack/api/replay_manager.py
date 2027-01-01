"""Interactive Quick Replay & Full Evaluation manager on the held-out chronological test split.

Strictly enforces:
- Uses only the verified ULB/Worldline dataset (SHA-256 verified before execution).
- Uses only the held-out chronological test split (source rows from verified split metadata).
- Never passes the Class label into model inputs; compares binary predictions against
  separate ground-truth labels strictly after inference.
- Keeps risk-policy tiers (LOW / MEDIUM / HIGH) separate from binary fraud classification
  (fixed validation-selected threshold from verified model evaluation metadata).
- Prevents duplicate evaluation counts via per-session event_id deduplication.
- Keeps replay sessions isolated from canonical persisted PostgreSQL transaction tables.
- Uses RLock so stop/shutdown can never deadlock.
"""

from __future__ import annotations

import collections
import csv
import logging
import math
import random
import secrets
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from datastack.api.config import ApiConfig
from datastack.api.inference import MonitoringService, ServingService
from datastack.contracts import LABEL_COLUMN, V_FEATURE_COLUMNS, derive_event_id
from datastack.logging_utils import get_structured_logger, log_operational_event
from datastack.manifest import VERIFIED_ULB_SHA256, compute_sha256
from datastack.ml_data import MODEL_FEATURE_COLUMNS
from datastack.replay import generate_replay_run_id

DEFAULT_TEST_START_ROW = 242087
DEFAULT_TEST_END_ROW = 284807
MIN_QUICK_WINDOW = 100
MAX_QUICK_WINDOW = 10000
DEFAULT_QUICK_WINDOW = 2000
QUICK_BATCH_SIZE = 100
FULL_BATCH_SIZE = 500
RECENT_EVENTS_LIMIT = 80
NOTABLE_EVENTS_LIMIT = 100
_ACTIVE_STATES = frozenset({"starting", "running", "paused", "stopping"})


class ReplayConflictError(RuntimeError):
    """Raised when a replay control action conflicts with the current state."""


class ReplayConfigError(ValueError):
    """Raised when replay parameters or runtime dependencies are invalid."""


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def compute_evaluation_metrics(
    *, tp: int, fp: int, fn: int, tn: int
) -> dict[str, float | None]:
    """Compute binary classification metrics honestly, returning None on zero denominators."""
    total = tp + fp + fn + tn
    accuracy = (tp + tn) / total if total > 0 else None
    recall = tp / (tp + fn) if (tp + fn) > 0 else None
    precision = tp / (tp + fp) if (tp + fp) > 0 else None
    if precision is not None and recall is not None and (precision + recall) > 0.0:
        f1 = (2.0 * precision * recall) / (precision + recall)
    else:
        f1 = None
    return {
        "accuracy": round(accuracy, 6) if accuracy is not None else None,
        "recall": round(recall, 6) if recall is not None else None,
        "precision": round(precision, 6) if precision is not None else None,
        "f1": round(f1, 6) if f1 is not None else None,
    }


def choose_quick_window(
    *,
    test_start_row: int,
    test_end_row: int,
    window_size: int,
    seed: int | None,
    previous_start_row: int | None,
) -> tuple[int, int, int]:
    """Select a label-blind chronological window within the held-out test split."""
    total_rows = test_end_row - test_start_row + 1
    if window_size < 1 or window_size > total_rows:
        raise ReplayConfigError(f"window_size must be between 1 and {total_rows}.")
    chosen_seed = seed if seed is not None else (secrets.randbelow(2_147_483_646) + 1)
    max_offset = total_rows - window_size
    rng = random.Random(chosen_seed)
    offset = rng.randint(0, max_offset) if max_offset > 0 else 0
    candidate_start = test_start_row + offset
    # Avoid repeating the immediately preceding window on consecutive runs when possible.
    if seed is None and previous_start_row is not None and max_offset > 0 and candidate_start == previous_start_row:
        alt_offset = (offset + max(1, max_offset // 3)) % (max_offset + 1)
        if test_start_row + alt_offset == previous_start_row:
            alt_offset = (offset + 1) % (max_offset + 1)
        candidate_start = test_start_row + alt_offset
    return chosen_seed, candidate_start, candidate_start + window_size - 1


class ReplayManager:
    """Thread-safe controller for Quick Replay and Full Evaluation over the held-out test split."""

    def __init__(
        self,
        config: ApiConfig,
        serving_service: ServingService,
        monitoring_service: MonitoringService | None = None,
    ) -> None:
        self._config = config
        self._serving = serving_service
        self._monitoring = monitoring_service
        self._logger = get_structured_logger("datastack.api.replay")
        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._pause_event = threading.Event()
        self._thread: threading.Thread | None = None

        self._state: str = "idle"
        self._mode: Literal["quick", "full"] = "quick"
        self._replay_run_id: str | None = None
        self._seed: int | None = None
        self._last_quick_start_row: int | None = None
        self._window_start_row: int = DEFAULT_TEST_START_ROW
        self._window_end_row: int = DEFAULT_TEST_START_ROW + DEFAULT_QUICK_WINDOW - 1
        self._target_events: int = 0
        self._pace_ms: int = 0
        self._binary_threshold: float | None = None
        self._processed: int = 0
        self._duplicate_skipped: int = 0
        self._tp: int = 0
        self._fp: int = 0
        self._fn: int = 0
        self._tn: int = 0
        self._risk_counts: dict[str, int] = {"LOW": 0, "MEDIUM": 0, "HIGH": 0}
        self._total_batch_ms: float = 0.0
        self._latest_batch_ms: float | None = None
        self._batch_count: int = 0
        self._active_elapsed_seconds: float = 0.0
        self._dataset_verified: bool = False
        self._error_message: str | None = None
        self._started_at_utc: str | None = None
        self._updated_at_utc: str | None = None
        self._recent_events: collections.deque[dict[str, Any]] = collections.deque(maxlen=RECENT_EVENTS_LIMIT)
        self._notable_events: collections.deque[dict[str, Any]] = collections.deque(maxlen=NOTABLE_EVENTS_LIMIT)

    def _resolve_dataset_path(self) -> Path:
        raw = self._config.dataset_path
        return raw if raw.is_absolute() else (self._config.project_root / raw)

    def _resolve_test_spec(self) -> tuple[int, int, float]:
        """Resolve verified held-out test split boundaries and fixed binary threshold."""
        if self._monitoring is None or not self._monitoring.metrics_ready:
            raise ReplayConflictError("Verified model evaluation metadata is unavailable.")
        metrics = self._monitoring.get_metrics()
        test_split = metrics.get("splits", {}).get("test")
        if not isinstance(test_split, dict):
            raise ReplayConflictError("Held-out test split metadata is unavailable.")
        start_row = int(test_split["start_source_row_id"])
        end_row = int(test_split["end_source_row_id"])
        if start_row < 1 or end_row < start_row:
            raise ReplayConflictError("Invalid held-out test split row boundaries.")
        snap = self._serving.require_snapshot()
        model_entry = metrics.get("models", {}).get(snap.model_family)
        if not isinstance(model_entry, dict):
            raise ReplayConflictError(f"Evaluation metadata missing for active model '{snap.model_family}'.")
        raw_thr = model_entry.get("validation_threshold_selection", {}).get("selected_threshold")
        if isinstance(raw_thr, bool) or not isinstance(raw_thr, (int, float)) or not math.isfinite(float(raw_thr)):
            raise ReplayConflictError("Verified binary classification threshold is unavailable.")
        thr = float(raw_thr)
        if not (0.0 <= thr <= 1.0):
            raise ReplayConflictError("Binary classification threshold must be in [0, 1].")
        return start_row, end_row, thr

    def probe_kafka_ready(self, timeout_seconds: float = 2.0) -> bool:
        """Run a short bounded Kafka metadata check without creating topics."""
        try:
            from confluent_kafka.admin import AdminClient

            admin = AdminClient(
                {
                    "bootstrap.servers": self._config.kafka_bootstrap_servers,
                    "broker.address.family": "v4",
                    "socket.timeout.ms": int(timeout_seconds * 1000),
                }
            )
            metadata = admin.list_topics(timeout=timeout_seconds)
            return self._config.kafka_topic in metadata.topics
        except Exception:
            return False

    def start(
        self,
        *,
        mode: Literal["quick", "full"] = "quick",
        window_size: int = DEFAULT_QUICK_WINDOW,
        seed: int | None = None,
        pace_ms: int = 0,
    ) -> dict[str, Any]:
        if mode not in ("quick", "full"):
            raise ReplayConfigError("mode must be 'quick' or 'full'.")
        if isinstance(window_size, bool) or not isinstance(window_size, int):
            raise ReplayConfigError("window_size must be an integer.")
        if seed is not None and (isinstance(seed, bool) or not isinstance(seed, int) or seed < 1):
            raise ReplayConfigError("seed must be a positive integer or omitted.")
        if isinstance(pace_ms, bool) or not isinstance(pace_ms, int) or not (0 <= pace_ms <= 1000):
            raise ReplayConfigError("pace_ms must be an integer between 0 and 1000.")
        if not self._serving.is_ready:
            raise ReplayConflictError("Model serving is not ready yet; cannot start replay.")

        test_start, test_end, binary_thr = self._resolve_test_spec()
        dataset_path = self._resolve_dataset_path()
        if not dataset_path.is_file():
            raise ReplayConflictError("Historical dataset file is not mounted or available.")

        with self._lock:
            if self._state in _ACTIVE_STATES:
                raise ReplayConflictError(f"Replay is already {self._state}.")

            if mode == "quick":
                if not (MIN_QUICK_WINDOW <= window_size <= MAX_QUICK_WINDOW):
                    raise ReplayConfigError(
                        f"window_size must be between {MIN_QUICK_WINDOW} and {MAX_QUICK_WINDOW}."
                    )
                chosen_seed, w_start, w_end = choose_quick_window(
                    test_start_row=test_start,
                    test_end_row=test_end,
                    window_size=window_size,
                    seed=seed,
                    previous_start_row=self._last_quick_start_row,
                )
                self._last_quick_start_row = w_start
                batch_size = QUICK_BATCH_SIZE
            else:
                chosen_seed = None
                w_start = test_start
                w_end = test_end
                batch_size = FULL_BATCH_SIZE

            target_events = w_end - w_start + 1
            self._stop_event.clear()
            self._pause_event.clear()
            self._state = "starting"
            self._mode = mode
            self._replay_run_id = generate_replay_run_id()
            self._seed = chosen_seed
            self._window_start_row = w_start
            self._window_end_row = w_end
            self._target_events = target_events
            self._pace_ms = pace_ms
            self._binary_threshold = binary_thr
            self._processed = 0
            self._duplicate_skipped = 0
            self._tp = 0
            self._fp = 0
            self._fn = 0
            self._tn = 0
            self._risk_counts = {"LOW": 0, "MEDIUM": 0, "HIGH": 0}
            self._total_batch_ms = 0.0
            self._latest_batch_ms = None
            self._batch_count = 0
            self._active_elapsed_seconds = 0.0
            self._dataset_verified = False
            self._error_message = None
            now_iso = _utc_now_iso()
            self._started_at_utc = now_iso
            self._updated_at_utc = now_iso
            self._recent_events.clear()
            self._notable_events.clear()

            t = threading.Thread(
                target=self._run_worker,
                args=(dataset_path, self._replay_run_id, w_start, w_end, batch_size, binary_thr, pace_ms),
                daemon=True,
                name="datastack-eval-replay-worker",
            )
            self._thread = t
            t.start()

            return self.get_status()

    def pause(self) -> dict[str, Any]:
        with self._lock:
            if self._state != "running":
                raise ReplayConflictError(f"Cannot pause replay while state is '{self._state}'.")
            self._pause_event.set()
            self._state = "paused"
            self._updated_at_utc = _utc_now_iso()
            return self.get_status()

    def resume(self) -> dict[str, Any]:
        with self._lock:
            if self._state != "paused":
                raise ReplayConflictError(f"Cannot resume replay while state is '{self._state}'.")
            self._pause_event.clear()
            self._state = "running"
            self._updated_at_utc = _utc_now_iso()
            return self.get_status()

    def stop(self, timeout_seconds: float = 5.0) -> dict[str, Any]:
        worker: threading.Thread | None = None
        with self._lock:
            if self._state not in _ACTIVE_STATES:
                return self.get_status()
            self._stop_event.set()
            self._pause_event.clear()
            self._state = "stopping"
            self._updated_at_utc = _utc_now_iso()
            worker = self._thread
        if worker is not None and worker is not threading.current_thread():
            worker.join(timeout=timeout_seconds)
        return self.get_status()

    def shutdown(self) -> None:
        self.stop(timeout_seconds=4.0)

    def _wait_if_paused(self) -> float:
        if not self._pause_event.is_set():
            return 0.0
        p0 = time.monotonic()
        while self._pause_event.is_set() and not self._stop_event.is_set():
            self._stop_event.wait(0.05)
        return time.monotonic() - p0

    def _evaluate_and_commit_batch(
        self,
        batch_rows: list[dict[str, Any]],
        batch_labels: list[int],
        *,
        binary_thr: float,
        active_start: float,
        paused_total: float,
    ) -> None:
        # Strictly exclude ground-truth labels from model input features.
        feature_dicts: list[dict[str, float]] = [
            {col: float(r["features"][col]) for col in MODEL_FEATURE_COLUMNS} for r in batch_rows
        ]
        preds, elapsed_ms = self._serving.predict_batch(feature_dicts)
        per_tx_ms = elapsed_ms / len(preds) if preds else 0.0

        local_tp = local_fp = local_fn = local_tn = 0
        local_tiers: dict[str, int] = {"LOW": 0, "MEDIUM": 0, "HIGH": 0}
        evaluated_items: list[dict[str, Any]] = []
        notable_items: list[dict[str, Any]] = []

        for meta, pred, actual in zip(batch_rows, preds, batch_labels):
            score = float(pred["model_score"])
            tier = str(pred["risk_tier"]).upper()
            if tier in local_tiers:
                local_tiers[tier] += 1

            pred_bin = 1 if score >= binary_thr else 0
            if actual == 1 and pred_bin == 1:
                outcome = "TP"
                local_tp += 1
            elif actual == 0 and pred_bin == 1:
                outcome = "FP"
                local_fp += 1
            elif actual == 1 and pred_bin == 0:
                outcome = "FN"
                local_fn += 1
            else:
                outcome = "TN"
                local_tn += 1

            item: dict[str, Any] = {
                "event_id": meta["event_id"],
                "dataset_sha256": VERIFIED_ULB_SHA256,
                "source_row_id": meta["source_row_id"],
                "schema_version": "1.0",
                "time_seconds": float(meta["features"]["Time"]),
                "amount": float(meta["features"]["Amount"]),
                **{col: float(meta["features"][col]) for col in V_FEATURE_COLUMNS},
                "first_seen_at_utc": _utc_now_iso(),
                "persisted_predictions_available": False,
                "record_origin": "held_out_test_replay",
                "model_score": score,
                "risk_tier": tier,
                "recommendation": str(pred["recommendation"]),
                "binary_prediction": pred_bin,
                "actual_label": actual,
                "outcome": outcome,
                "latency_ms": round(per_tx_ms, 3),
            }
            evaluated_items.append(item)
            if actual == 1 or tier != "LOW" or outcome in ("FP", "FN"):
                notable_items.append(item)

        active_elapsed = max(0.001, (time.monotonic() - active_start) - paused_total)
        with self._lock:
            self._processed += len(evaluated_items)
            self._tp += local_tp
            self._fp += local_fp
            self._fn += local_fn
            self._tn += local_tn
            for k, v in local_tiers.items():
                self._risk_counts[k] += v
            self._total_batch_ms += elapsed_ms
            self._latest_batch_ms = elapsed_ms
            self._batch_count += 1
            self._active_elapsed_seconds = active_elapsed
            self._updated_at_utc = _utc_now_iso()
            for it in evaluated_items:
                self._recent_events.appendleft(it)
            for it in notable_items:
                self._notable_events.appendleft(it)

    def _run_worker(
        self,
        dataset_path: Path,
        run_id: str,
        start_row: int,
        end_row: int,
        batch_size: int,
        binary_thr: float,
        pace_ms: int,
    ) -> None:
        try:
            if compute_sha256(dataset_path) != VERIFIED_ULB_SHA256:
                raise RuntimeError("Dataset SHA-256 verification failed before replay.")
            with self._lock:
                self._dataset_verified = True
                self._state = "running"
                self._updated_at_utc = _utc_now_iso()

            seen_ids: set[str] = set()
            batch_rows: list[dict[str, Any]] = []
            batch_labels: list[int] = []
            active_start = time.monotonic()
            paused_total = 0.0

            with dataset_path.open("r", encoding="utf-8", newline="") as handle:
                reader = csv.DictReader(handle)
                if reader.fieldnames is None or any(col not in reader.fieldnames for col in (*MODEL_FEATURE_COLUMNS, LABEL_COLUMN)):
                    raise RuntimeError("Dataset header does not match expected schema.")

                for idx, raw in enumerate(reader, start=1):
                    if idx < start_row:
                        continue
                    if idx > end_row:
                        break
                    if self._stop_event.is_set():
                        break

                    event_id = derive_event_id(VERIFIED_ULB_SHA256, idx)
                    if event_id in seen_ids:
                        with self._lock:
                            self._duplicate_skipped += 1
                        continue
                    seen_ids.add(event_id)

                    features: dict[str, float] = {}
                    for col in MODEL_FEATURE_COLUMNS:
                        val = float(raw[col])
                        if not math.isfinite(val):
                            raise ValueError(f"Non-finite value in {col} at row {idx}.")
                        features[col] = val

                    label_raw = raw[LABEL_COLUMN].strip()
                    if label_raw not in ("0", "1"):
                        raise ValueError(f"Invalid binary label at row {idx}.")
                    label = int(label_raw)

                    batch_rows.append({"event_id": event_id, "source_row_id": idx, "features": features})
                    batch_labels.append(label)

                    if len(batch_rows) >= batch_size:
                        paused_total += self._wait_if_paused()
                        if self._stop_event.is_set():
                            break
                        self._evaluate_and_commit_batch(
                            batch_rows,
                            batch_labels,
                            binary_thr=binary_thr,
                            active_start=active_start,
                            paused_total=paused_total,
                        )
                        batch_rows.clear()
                        batch_labels.clear()
                        if pace_ms > 0 and not self._stop_event.is_set():
                            self._stop_event.wait(pace_ms / 1000.0)

            # Flush final partial batch cleanly if not stopped.
            if batch_rows and not self._stop_event.is_set():
                paused_total += self._wait_if_paused()
                if not self._stop_event.is_set():
                    self._evaluate_and_commit_batch(
                        batch_rows,
                        batch_labels,
                        binary_thr=binary_thr,
                        active_start=active_start,
                        paused_total=paused_total,
                    )

            with self._lock:
                self._state = "stopped" if self._stop_event.is_set() else "completed"
                self._updated_at_utc = _utc_now_iso()

            log_operational_event(
                self._logger,
                logging.INFO,
                component="api.replay",
                operation="eval_session_end",
                outcome=self._state,
                message=f"Replay {run_id} ended with {self._processed}/{self._target_events} evaluated rows.",
            )
        except Exception as exc:
            with self._lock:
                self._state = "error"
                self._error_message = (
                    f"Replay halted due to {type(exc).__name__}. Verify dataset integrity and model readiness."
                )
                self._updated_at_utc = _utc_now_iso()
            log_operational_event(
                self._logger,
                logging.ERROR,
                component="api.replay",
                operation="eval_session_error",
                outcome="failure",
                message=f"Replay failed ({type(exc).__name__}).",
            )

    def get_status(self) -> dict[str, Any]:
        with self._lock:
            processed = self._processed
            target = self._target_events
            tp, fp, fn, tn = self._tp, self._fp, self._fn, self._tn
            actual_fraud = tp + fn
            actual_legit = tn + fp
            risk_sum = self._risk_counts["LOW"] + self._risk_counts["MEDIUM"] + self._risk_counts["HIGH"]
            reconciled = (
                (tp + fp + fn + tn == processed)
                and (risk_sum == processed)
                and (actual_fraud + actual_legit == processed)
            )
            avg_tx_ms = round(self._total_batch_ms / processed, 3) if processed > 0 else None
            avg_batch_ms = round(self._total_batch_ms / self._batch_count, 2) if self._batch_count > 0 else None
            rate = (
                round(processed / self._active_elapsed_seconds, 1)
                if self._state in ("running", "paused", "completed", "stopped") and self._active_elapsed_seconds > 0
                else 0.0
            )
            snap = None
            try:
                snap = self._serving.require_snapshot()
            except Exception:
                snap = None

            return {
                "state": self._state,
                "mode": self._mode,
                "replay_run_id": self._replay_run_id,
                "seed": self._seed,
                "source_dataset": "ULB / Worldline Credit Card Fraud Detection (held-out test split)",
                "dataset_sha256_verified": self._dataset_verified,
                "window_start_row": self._window_start_row,
                "window_end_row": self._window_end_row,
                "target_events": target,
                "processed_count": processed,
                "duplicate_skipped_count": self._duplicate_skipped,
                "progress_ratio": round(processed / target, 4) if target > 0 else 0.0,
                "current_rate_eps": rate,
                "elapsed_seconds": round(self._active_elapsed_seconds, 2),
                "avg_latency_ms": avg_tx_ms,
                "latest_batch_ms": round(self._latest_batch_ms, 2) if self._latest_batch_ms is not None else None,
                "avg_batch_ms": avg_batch_ms,
                "binary_threshold": self._binary_threshold,
                "actual_fraud_count": actual_fraud,
                "actual_legit_count": actual_legit,
                "confusion_matrix": {"tp": tp, "fp": fp, "fn": fn, "tn": tn},
                "evaluation_metrics": compute_evaluation_metrics(tp=tp, fp=fp, fn=fn, tn=tn),
                "risk_counts": dict(self._risk_counts),
                "suspicious_count": self._risk_counts["MEDIUM"] + self._risk_counts["HIGH"],
                "high_risk_count": self._risk_counts["HIGH"],
                "reconciled": reconciled,
                "error_message": self._error_message,
                "started_at_utc": self._started_at_utc,
                "updated_at_utc": self._updated_at_utc,
                "active_model": (
                    {
                        "model_family": snap.model_family,
                        "registry_version": snap.registry_version,
                        "policy_version": snap.policy_version,
                    }
                    if snap is not None
                    else None
                ),
                "recent_events": list(self._recent_events),
                "notable_events": list(self._notable_events),
            }
