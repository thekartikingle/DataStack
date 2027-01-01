"""Verified MLflow champion startup snapshot, bounded inference, SHAP, and monitoring cache (M10)."""

from __future__ import annotations

import json
import logging
import math
import shutil
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from datastack.contracts import validate_sha256
from datastack.explainability import (
    DEFAULT_ADDITIVITY_TOLERANCE,
    build_tree_explainer,
    explain_single_transaction,
    find_fraud_class_index,
)
from datastack.logging_utils import get_structured_logger, log_operational_event
from datastack.manifest import compute_sha256
from datastack.metrics import DataStackMetrics
from datastack.ml_compare import RESULTS_FILENAME, verify_m7_artifacts
from datastack.ml_data import MODEL_FEATURE_COLUMNS, validate_inference_features
from datastack.ml_lifecycle import DRIFT_REPORT_FILENAME, verify_m9_artifacts
from datastack.ml_risk import POLICY_FILENAME, load_verified_policy
from datastack.ml_tracking import get_default_tracking_uri, sanitize_error_message, validate_tracking_uri
from datastack.model_registry import (
    SUPERVISED_MODEL_NAME,
    _download_and_hash_bundle,
    get_current_champion,
    reconcile_lifecycle_state,
    verify_registered_version_integrity,
)
from datastack.risk_policy import classify_risk_score, validate_policy_document

SNAPSHOT_SEMANTICS = "startup_immutable_snapshot_restart_required_for_updates"

_METRICS_MODEL_ALLOWLIST: tuple[str, ...] = (
    "selected_config_id",
    "artifact_filename",
    "artifact_sha256",
    "preprocessing",
    "score_semantics",
    "hyperparameters",
    "train_duration_seconds",
    "validation_eval_duration_seconds",
    "test_eval_duration_seconds",
    "validation_threshold_selection",
    "test_metrics_reference",
    "test_metrics_selected",
    "reload_verification",
)

_DRIFT_TOP_ALLOWLIST: tuple[str, ...] = (
    "schema_version",
    "generated_at_utc",
    "report_type",
    "dataset_sha256",
    "model_id",
    "model_sha256",
    "policy_version",
    "policy_sha256",
    "test_data_used",
    "class_labels_used_in_model_inputs",
    "reference_definition",
    "drift_configuration",
    "computation_duration_seconds",
    "windows",
    "warnings_and_limitations",
)


class ServingUnavailableError(RuntimeError):
    """Raised when the verified champion model snapshot is unavailable."""


class ArtifactUnavailableError(RuntimeError):
    """Raised when verified historical metrics or drift artifacts are unavailable."""


class ServiceOverloadedError(RuntimeError):
    """Raised when bounded inference concurrency capacity is exhausted."""


def _validate_policy_thresholds(lower: object, upper: object) -> tuple[float, float]:
    if isinstance(lower, bool) or not isinstance(lower, (int, float)):
        raise ServingUnavailableError("Policy lower_threshold must be a finite float.")
    if isinstance(upper, bool) or not isinstance(upper, (int, float)):
        raise ServingUnavailableError("Policy upper_threshold must be a finite float.")
    lo, hi = float(lower), float(upper)
    if not (math.isfinite(lo) and math.isfinite(hi)):
        raise ServingUnavailableError("Policy thresholds must be finite.")
    if not (0.0 <= lo < hi <= 1.0):
        raise ServingUnavailableError("Policy thresholds must satisfy 0 <= lower < upper <= 1.")
    return lo, hi


@dataclass(frozen=True)
class ServingSnapshot:
    registered_model: str
    alias: str
    registry_version: str
    model_family: str
    model_sha256: str
    dataset_sha256: str
    policy_version: str
    policy_sha256: str
    score_semantics: str
    loaded_at_utc: str
    model: Any
    explainer: Any
    fraud_class_index: int
    lower_threshold: float
    upper_threshold: float
    _policy_json: str

    def __post_init__(self) -> None:
        _validate_policy_thresholds(self.lower_threshold, self.upper_threshold)

    @property
    def policy(self) -> dict[str, Any]:
        """Return a fresh copy of the verified policy so callers cannot mutate serving state."""
        return json.loads(self._policy_json)

    def policy_copy(self) -> dict[str, Any]:
        return json.loads(self._policy_json)

    def identity_dict(self) -> dict[str, str]:
        return {
            "registered_model": self.registered_model,
            "alias": self.alias,
            "registry_version": self.registry_version,
            "model_family": self.model_family,
            "model_sha256": self.model_sha256,
            "dataset_sha256": self.dataset_sha256,
            "policy_version": self.policy_version,
            "policy_sha256": self.policy_sha256,
            "score_semantics": self.score_semantics,
            "loaded_at_utc": self.loaded_at_utc,
            "snapshot_semantics": SNAPSHOT_SEMANTICS,
        }


def load_verified_champion_snapshot(
    *,
    project_root: Path,
    m8_artifacts_dir: Path,
    tracking_uri: str | None = None,
) -> ServingSnapshot:
    """Resolve MLflow champion dynamically, verify bundle & M8 policy, and load native model."""
    import mlflow.sklearn
    from mlflow.tracking import MlflowClient

    uri = validate_tracking_uri(tracking_uri or get_default_tracking_uri(project_root), project_root=project_root)

    # 1. Verify lifecycle reconciliation before serving.
    rec = reconcile_lifecycle_state(tracking_uri=uri, model_name=SUPERVISED_MODEL_NAME, project_root=project_root)
    if not rec.get("reconciled"):
        raise ServingUnavailableError("Lifecycle state is not reconciled; refusing to serve champion.")

    # 2. Resolve live champion alias dynamically (do not hardcode version 2).
    champ = get_current_champion(tracking_uri=uri, model_name=SUPERVISED_MODEL_NAME, project_root=project_root)
    if champ is None:
        raise ServingUnavailableError("No active MLflow champion alias found.")
    version = str(champ["version"])

    # 3. Verify registered bundle against trusted M9 ledger.
    ledger_entry = verify_registered_version_integrity(
        model_name=SUPERVISED_MODEL_NAME,
        version=version,
        tracking_uri=uri,
        project_root=project_root,
    )
    model_family = str(ledger_entry["model_family"])
    if model_family != "random_forest":
        raise ServingUnavailableError(f"Unsupported champion model_family for M10 serving: {model_family!r}.")
    if ledger_entry.get("feature_schema") != ",".join(MODEL_FEATURE_COLUMNS):
        raise ServingUnavailableError("Champion feature_schema mismatch.")
    if ledger_entry.get("score_semantics") != "uncalibrated_supervised_probability":
        raise ServingUnavailableError("Champion score_semantics incompatible with M10 supervised serving.")

    model_sha = validate_sha256(ledger_entry["source_artifact_sha256"])
    dataset_sha = validate_sha256(ledger_entry["dataset_sha256"])

    # 4. Verify trusted M8 risk policy compatibility.
    resolved_m8 = m8_artifacts_dir if m8_artifacts_dir.is_absolute() else (project_root / m8_artifacts_dir)
    policy = load_verified_policy(resolved_m8, expected_model_sha256=model_sha, project_root=project_root)
    validate_policy_document(policy, expected_model_sha256=model_sha, expected_dataset_sha256=dataset_sha)
    policy_sha = compute_sha256(resolved_m8 / POLICY_FILENAME)
    lo, hi = _validate_policy_thresholds(policy["lower_threshold"], policy["upper_threshold"])
    policy_json = json.dumps(policy, sort_keys=True, ensure_ascii=True)

    # 5. Download & verify bundle snapshot into temp dir, then load directly from that verified local dir.
    client = MlflowClient(tracking_uri=uri)
    tmpdir, actual_files = _download_and_hash_bundle(
        client,
        SUPERVISED_MODEL_NAME,
        version,
        tracking_uri=uri,
        project_root=project_root,
    )
    try:
        expected_files = ledger_entry["registered_bundle_files"]
        if set(actual_files.keys()) != set(expected_files.keys()) or any(
            actual_files[k] != expected_files[k] for k in expected_files
        ):
            raise ServingUnavailableError("Registered bundle snapshot failed post-download checksum verification.")
        model_dir = Path(tmpdir)
        if not (model_dir / "MLmodel").is_file():
            candidates = list(model_dir.rglob("MLmodel"))
            if len(candidates) != 1:
                raise ServingUnavailableError("Unable to locate verified MLmodel inside downloaded snapshot.")
            model_dir = candidates[0].parent
        model = mlflow.sklearn.load_model(str(model_dir))
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)

    fraud_idx = find_fraud_class_index(model, fraud_class=1)
    explainer = build_tree_explainer(model)

    return ServingSnapshot(
        registered_model=SUPERVISED_MODEL_NAME,
        alias="champion",
        registry_version=version,
        model_family=model_family,
        model_sha256=model_sha,
        dataset_sha256=dataset_sha,
        policy_version=str(policy["policy_version"]),
        policy_sha256=policy_sha,
        score_semantics=str(ledger_entry["score_semantics"]),
        loaded_at_utc=datetime.now(timezone.utc).isoformat(),
        model=model,
        explainer=explainer,
        fraud_class_index=fraud_idx,
        lower_threshold=lo,
        upper_threshold=hi,
        _policy_json=policy_json,
    )


class ServingService:
    """Thread-safe, concurrency-bounded wrapper around the startup ServingSnapshot."""

    def __init__(
        self,
        *,
        max_concurrent_inference: int = 4,
        metrics: DataStackMetrics | None = None,
    ) -> None:
        self._snapshot: ServingSnapshot | None = None
        self._startup_error: str | None = None
        self._semaphore = threading.BoundedSemaphore(value=max_concurrent_inference)
        self._predict_lock = threading.Lock()
        self._stats_lock = threading.Lock()
        self._predictions_count = 0
        self._explanations_count = 0
        self._tier_counts: dict[str, int] = {"LOW": 0, "MEDIUM": 0, "HIGH": 0}
        self._total_predict_latency_ms = 0.0
        self._last_predict_latency_ms: float | None = None
        self._metrics = metrics
        self._logger = get_structured_logger("datastack.api.inference")

    def get_activity_stats(self) -> dict[str, Any]:
        """Return real in-process prediction and explanation counts and latency."""
        with self._stats_lock:
            avg_ms = (
                round(self._total_predict_latency_ms / self._predictions_count, 2)
                if self._predictions_count > 0
                else None
            )
            return {
                "predictions_count": self._predictions_count,
                "explanations_count": self._explanations_count,
                "tier_counts": dict(self._tier_counts),
                "suspicious_count": self._tier_counts["MEDIUM"] + self._tier_counts["HIGH"],
                "high_risk_count": self._tier_counts["HIGH"],
                "avg_latency_ms": avg_ms,
                "last_latency_ms": (
                    round(self._last_predict_latency_ms, 2)
                    if self._last_predict_latency_ms is not None
                    else None
                ),
            }

    def set_metrics(self, metrics: DataStackMetrics) -> None:
        self._metrics = metrics

    @property
    def is_ready(self) -> bool:
        return self._snapshot is not None

    @property
    def startup_error(self) -> str | None:
        return self._startup_error

    def set_snapshot(self, snapshot: ServingSnapshot) -> None:
        self._snapshot = snapshot
        self._startup_error = None

    def set_unavailable(self, reason: Exception | str) -> None:
        self._snapshot = None
        self._startup_error = sanitize_error_message(reason)

    def require_snapshot(self) -> ServingSnapshot:
        if self._snapshot is None:
            raise ServingUnavailableError("Verified serving model snapshot is unavailable.")
        return self._snapshot

    def get_policy_response(self) -> dict[str, Any]:
        """Return an immutable copy of the risk policy actually loaded in the serving snapshot."""
        snap = self.require_snapshot()
        out = snap.policy_copy()
        out["policy_sha256"] = snap.policy_sha256
        out["serving_identity"] = snap.identity_dict()
        out["snapshot_semantics"] = SNAPSHOT_SEMANTICS
        return out

    def predict(self, features: Mapping[str, object]) -> dict[str, Any]:
        start = time.monotonic()
        try:
            snap = self.require_snapshot()
            X_row = validate_inference_features(features)
            if not self._semaphore.acquire(blocking=False):
                raise ServiceOverloadedError("Inference capacity limit reached; retry shortly.")
            try:
                with self._predict_lock:
                    probs = snap.model.predict_proba(X_row)
                    score = float(probs[0, snap.fraud_class_index])
                if not math.isfinite(score) or score < 0.0 or score > 1.0:
                    raise ServingUnavailableError("Model returned an invalid non-finite or out-of-range score.")
                risk = classify_risk_score(
                    score,
                    lower_threshold=snap.lower_threshold,
                    upper_threshold=snap.upper_threshold,
                )
                elapsed_s = time.monotonic() - start
                if self._metrics is not None:
                    self._metrics.prediction_duration_seconds.observe(elapsed_s)
                tier_key = str(risk["risk_tier"]).upper()
                with self._stats_lock:
                    self._predictions_count += 1
                    if tier_key in self._tier_counts:
                        self._tier_counts[tier_key] += 1
                    elapsed_ms = elapsed_s * 1000.0
                    self._total_predict_latency_ms += elapsed_ms
                    self._last_predict_latency_ms = elapsed_ms
                return {
                    "model_score": risk["model_score"],
                    "score_type": snap.score_semantics,
                    "calibrated": False,
                    "risk_tier": risk["risk_tier"],
                    "recommendation": risk["recommendation"],
                    "advisory_only": True,
                    "lower_threshold": risk["lower_threshold"],
                    "upper_threshold": risk["upper_threshold"],
                    "serving_identity": snap.identity_dict(),
                    "disclaimer": (
                        "Uncalibrated experimental model score; not a calibrated fraud probability. "
                        "Advisory recommendation only; executes no financial actions."
                    ),
                }
            finally:
                self._semaphore.release()
        except Exception as exc:
            if self._metrics is not None:
                self._metrics.inference_failures_total.labels(
                    operation="predict",
                    error_type=type(exc).__name__,
                ).inc()
            log_operational_event(
                self._logger,
                logging.ERROR,
                component="api.inference",
                operation="predict",
                outcome="failure",
                message=f"Prediction failed ({type(exc).__name__}).",
                duration_seconds=time.monotonic() - start,
            )
            raise

    def predict_batch(self, feature_rows: list[Mapping[str, object]]) -> tuple[list[dict[str, Any]], float]:
        """Score a bounded batch of 30-feature rows (no Class/metadata) using the verified champion.

        Returns ``(predictions, elapsed_ms)`` without mutating the model or policy thresholds.
        """
        import pandas as pd

        if not feature_rows:
            return [], 0.0
        snap = self.require_snapshot()
        ordered_cols = list(MODEL_FEATURE_COLUMNS)
        matrix: list[list[float]] = []
        for row in feature_rows:
            if "Class" in row or "class" in row:
                raise ValueError("Forbidden ground-truth label column present in inference batch.")
            vec: list[float] = []
            for col in ordered_cols:
                val = row[col]
                if isinstance(val, bool) or not isinstance(val, (int, float)):
                    raise ValueError(f"Invalid feature value for {col!r}.")
                fval = float(val)
                if not math.isfinite(fval):
                    raise ValueError(f"Non-finite feature value for {col!r}.")
                vec.append(fval)
            matrix.append(vec)
        X_batch = pd.DataFrame(matrix, columns=ordered_cols)

        start = time.monotonic()
        if not self._semaphore.acquire(blocking=False):
            raise ServiceOverloadedError("Inference capacity limit reached; retry shortly.")
        try:
            with self._predict_lock:
                probs = snap.model.predict_proba(X_batch)[:, snap.fraud_class_index]
            elapsed_s = time.monotonic() - start
            elapsed_ms = elapsed_s * 1000.0
            results: list[dict[str, Any]] = []
            batch_tiers: dict[str, int] = {"LOW": 0, "MEDIUM": 0, "HIGH": 0}
            for raw_score in probs:
                score = float(raw_score)
                if not math.isfinite(score) or score < 0.0 or score > 1.0:
                    raise ServingUnavailableError("Model returned an invalid non-finite or out-of-range score.")
                risk = classify_risk_score(
                    score,
                    lower_threshold=snap.lower_threshold,
                    upper_threshold=snap.upper_threshold,
                )
                tier_key = str(risk["risk_tier"]).upper()
                if tier_key in batch_tiers:
                    batch_tiers[tier_key] += 1
                results.append(
                    {
                        "model_score": float(risk["model_score"]),
                        "risk_tier": tier_key,
                        "recommendation": str(risk["recommendation"]),
                        "lower_threshold": float(risk["lower_threshold"]),
                        "upper_threshold": float(risk["upper_threshold"]),
                    }
                )
            if self._metrics is not None:
                self._metrics.prediction_duration_seconds.observe(elapsed_s)
            per_tx_ms = elapsed_ms / len(results)
            with self._stats_lock:
                self._predictions_count += len(results)
                for k, v in batch_tiers.items():
                    self._tier_counts[k] += v
                self._total_predict_latency_ms += elapsed_ms
                self._last_predict_latency_ms = per_tx_ms
            return results, elapsed_ms
        finally:
            self._semaphore.release()

    def explain(self, features: Mapping[str, object], *, top_k: int = 10) -> dict[str, Any]:
        start = time.monotonic()
        try:
            snap = self.require_snapshot()
            X_row = validate_inference_features(features)
            if not self._semaphore.acquire(blocking=False):
                raise ServiceOverloadedError("Inference capacity limit reached; retry shortly.")
            try:
                with self._predict_lock:
                    exp = explain_single_transaction(
                        snap.model,
                        X_row,
                        model_id=f"{snap.registered_model}:v{snap.registry_version}",
                        model_sha256=snap.model_sha256,
                        explainer=snap.explainer,
                        top_k=top_k,
                        additivity_tolerance=DEFAULT_ADDITIVITY_TOLERANCE,
                    )
                if self._metrics is not None:
                    self._metrics.explanation_duration_seconds.observe(time.monotonic() - start)
                with self._stats_lock:
                    self._explanations_count += 1
                return {
                    "model_score": exp["fraud_class_model_score"],
                    "score_type": exp["score_type"],
                    "calibrated": False,
                    "explained_class": exp["explained_class"],
                    "shap_base_value": exp["shap_base_value"],
                    "sum_shap_contributions": exp["sum_shap_contributions"],
                    "reconstructed_score": exp["reconstructed_score"],
                    "additivity_residual": exp["additivity_residual"],
                    "additivity_tolerance": exp["additivity_tolerance"],
                    "additivity_verified": exp["additivity_verified"],
                    "explanation_method": exp["explanation_method"],
                    "feature_perturbation": exp["feature_perturbation"],
                    "model_output": exp["model_output"],
                    "shap_version": exp["shap_version"],
                    "contributions": exp["contributions"],
                    "top_features": exp["top_features"],
                    "serving_identity": snap.identity_dict(),
                    "interpretation_note": exp["interpretation_note"],
                }
            finally:
                self._semaphore.release()
        except Exception as exc:
            if self._metrics is not None:
                self._metrics.inference_failures_total.labels(
                    operation="explain",
                    error_type=type(exc).__name__,
                ).inc()
            log_operational_event(
                self._logger,
                logging.ERROR,
                component="api.inference",
                operation="explain",
                outcome="failure",
                message=f"Explanation failed ({type(exc).__name__}).",
                duration_seconds=time.monotonic() - start,
            )
            raise


def _build_metrics_payload(raw: dict[str, Any], *, verified_at_utc: str) -> dict[str, Any]:
    """Explicit allowlist for M6/M7 historical metrics (prevents filesystem path exposure)."""
    models_out: dict[str, Any] = {}
    for fam, entry in raw["models"].items():
        if not isinstance(entry, dict):
            continue
        models_out[str(fam)] = {k: entry[k] for k in _METRICS_MODEL_ALLOWLIST if k in entry}
    return {
        "evaluation_origin": "verified_historical_offline_evaluation_not_live_metrics",
        "snapshot_semantics": SNAPSHOT_SEMANTICS,
        "verified_at_utc": verified_at_utc,
        "milestone": raw.get("milestone"),
        "generated_at_utc": raw.get("generated_at_utc"),
        "dataset_sha256": raw["dataset_sha256"],
        "recommended_model_family": raw["recommended_model_family"],
        "recommended_model_basis": raw.get("recommended_model_basis"),
        "splits": raw["splits"],
        "selection_policy": raw.get("selection_policy"),
        "models": models_out,
        "test_majority_baseline_all_zero": raw.get("test_majority_baseline_all_zero"),
        "curves_filename": raw.get("curves_filename"),
        "curves_sha256": raw.get("curves_sha256"),
    }


def _build_drift_payload(
    raw: dict[str, Any],
    *,
    report_sha256: str,
    verified_at_utc: str,
) -> dict[str, Any]:
    """Explicit allowlist for M9 historical drift report (prevents filesystem path exposure)."""
    payload: dict[str, Any] = {k: raw[k] for k in _DRIFT_TOP_ALLOWLIST if k in raw}
    payload["report_sha256"] = report_sha256
    payload["snapshot_semantics"] = SNAPSHOT_SEMANTICS
    payload["verified_at_utc"] = verified_at_utc
    return payload


class MonitoringService:
    """Startup-verified immutable snapshot cache for historical M7 metrics and M9 drift."""

    def __init__(self) -> None:
        self._metrics_json: str | None = None
        self._metrics_error: str | None = None
        self._drift_json: str | None = None
        self._drift_error: str | None = None

    @property
    def metrics_ready(self) -> bool:
        return self._metrics_json is not None

    @property
    def drift_ready(self) -> bool:
        return self._drift_json is not None

    def set_metrics_payload(self, payload: dict[str, Any]) -> None:
        self._metrics_json = json.dumps(payload, sort_keys=True, ensure_ascii=True)
        self._metrics_error = None

    def set_metrics_unavailable(self, reason: Exception | str) -> None:
        self._metrics_json = None
        self._metrics_error = sanitize_error_message(reason)

    def set_drift_payload(self, payload: dict[str, Any]) -> None:
        self._drift_json = json.dumps(payload, sort_keys=True, ensure_ascii=True)
        self._drift_error = None

    def set_drift_unavailable(self, reason: Exception | str) -> None:
        self._drift_json = None
        self._drift_error = sanitize_error_message(reason)

    def get_metrics(self) -> dict[str, Any]:
        if self._metrics_json is None:
            raise ArtifactUnavailableError("Verified historical model metrics snapshot is unavailable.")
        return json.loads(self._metrics_json)

    def get_drift(self) -> dict[str, Any]:
        if self._drift_json is None:
            raise ArtifactUnavailableError("Verified historical drift report snapshot is unavailable.")
        return json.loads(self._drift_json)

    def load_from_disk(
        self,
        *,
        project_root: Path,
        m7_artifacts_dir: Path,
        m8_artifacts_dir: Path,
        m9_artifacts_dir: Path,
        expected_m6_model_sha256: str | None,
    ) -> None:
        """Verify M7 metrics and M9 drift once at startup without failing app liveness."""
        resolved_m7 = m7_artifacts_dir if m7_artifacts_dir.is_absolute() else (project_root / m7_artifacts_dir)
        resolved_m8 = m8_artifacts_dir if m8_artifacts_dir.is_absolute() else (project_root / m8_artifacts_dir)
        resolved_m9 = m9_artifacts_dir if m9_artifacts_dir.is_absolute() else (project_root / m9_artifacts_dir)
        now_utc = datetime.now(timezone.utc).isoformat()

        try:
            verify_m7_artifacts(
                resolved_m7,
                expected_m6_model_sha256=expected_m6_model_sha256,
                project_root=project_root,
            )
            raw_metrics = json.loads((resolved_m7 / RESULTS_FILENAME).read_text(encoding="utf-8"))
            self.set_metrics_payload(_build_metrics_payload(raw_metrics, verified_at_utc=now_utc))
        except Exception as exc:
            self.set_metrics_unavailable(exc)

        try:
            m9_status = verify_m9_artifacts(
                resolved_m9,
                m7_artifacts_dir=resolved_m7,
                m8_artifacts_dir=resolved_m8,
                expected_m6_model_sha256=expected_m6_model_sha256,
                project_root=project_root,
            )
            raw_drift = json.loads((resolved_m9 / DRIFT_REPORT_FILENAME).read_text(encoding="utf-8"))
            report_sha = str(m9_status["verified_sha256"][DRIFT_REPORT_FILENAME])  # type: ignore[index]
            self.set_drift_payload(
                _build_drift_payload(raw_drift, report_sha256=report_sha, verified_at_utc=now_utc)
            )
        except Exception as exc:
            self.set_drift_unavailable(exc)
