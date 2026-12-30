"""M7 model configurations, builders, anomaly scoring, and score evaluation utilities."""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Sequence

import numpy as np
from sklearn.ensemble import IsolationForest, RandomForestClassifier
from sklearn.metrics import (
    accuracy_score,
    auc,
    average_precision_score,
    balanced_accuracy_score,
    confusion_matrix,
    f1_score,
    precision_recall_curve,
    precision_score,
    recall_score,
    roc_auc_score,
)
from xgboost import XGBClassifier

from datastack.ml_baseline import DEFAULT_RANDOM_STATE, DEFAULT_THRESHOLD, validate_threshold

MAX_WORKER_THREADS = 4
MAX_RF_CANDIDATES = 6
MAX_XGB_CANDIDATES = 6
MAX_IF_CANDIDATES = 4

DEFAULT_EARLY_STOPPING_ROUNDS = 50
IF_NATIVE_ANOMALY_THRESHOLD = 0.0


@dataclass(frozen=True)
class RandomForestConfig:
    config_id: str
    n_estimators: int
    max_depth: int
    min_samples_leaf: int
    max_features: str
    class_weight: str = "balanced"
    n_jobs: int = MAX_WORKER_THREADS
    random_state: int = DEFAULT_RANDOM_STATE

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass(frozen=True)
class XGBoostConfig:
    config_id: str
    n_estimators: int
    max_depth: int
    learning_rate: float
    subsample: float
    colsample_bytree: float
    reg_alpha: float
    reg_lambda: float
    early_stopping_rounds: int | None = DEFAULT_EARLY_STOPPING_ROUNDS
    objective: str = "binary:logistic"
    eval_metric: str = "aucpr"
    tree_method: str = "hist"
    device: str = "cpu"
    n_jobs: int = MAX_WORKER_THREADS
    random_state: int = DEFAULT_RANDOM_STATE

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass(frozen=True)
class IsolationForestConfig:
    config_id: str
    n_estimators: int
    max_samples: int
    contamination: str = "auto"
    n_jobs: int = MAX_WORKER_THREADS
    random_state: int = DEFAULT_RANDOM_STATE

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


# Predefined bounded candidate grids frozen before any M7 held-out test evaluation.
RANDOM_FOREST_CANDIDATES: tuple[RandomForestConfig, ...] = (
    RandomForestConfig(
        config_id="rf_01",
        n_estimators=100,
        max_depth=10,
        min_samples_leaf=2,
        max_features="sqrt",
        class_weight="balanced",
    ),
    RandomForestConfig(
        config_id="rf_02",
        n_estimators=200,
        max_depth=10,
        min_samples_leaf=2,
        max_features="sqrt",
        class_weight="balanced",
    ),
    RandomForestConfig(
        config_id="rf_03",
        n_estimators=200,
        max_depth=16,
        min_samples_leaf=2,
        max_features="sqrt",
        class_weight="balanced",
    ),
    RandomForestConfig(
        config_id="rf_04",
        n_estimators=200,
        max_depth=16,
        min_samples_leaf=4,
        max_features="sqrt",
        class_weight="balanced_subsample",
    ),
    RandomForestConfig(
        config_id="rf_05",
        n_estimators=200,
        max_depth=20,
        min_samples_leaf=4,
        max_features="sqrt",
        class_weight="balanced_subsample",
    ),
    RandomForestConfig(
        config_id="rf_06",
        n_estimators=300,
        max_depth=14,
        min_samples_leaf=2,
        max_features="log2",
        class_weight="balanced_subsample",
    ),
)

XGBOOST_CANDIDATES: tuple[XGBoostConfig, ...] = (
    XGBoostConfig(
        config_id="xgb_01",
        n_estimators=300,
        max_depth=4,
        learning_rate=0.05,
        subsample=0.8,
        colsample_bytree=0.8,
        reg_alpha=0.0,
        reg_lambda=1.0,
    ),
    XGBoostConfig(
        config_id="xgb_02",
        n_estimators=400,
        max_depth=4,
        learning_rate=0.05,
        subsample=0.8,
        colsample_bytree=0.8,
        reg_alpha=0.1,
        reg_lambda=5.0,
    ),
    XGBoostConfig(
        config_id="xgb_03",
        n_estimators=300,
        max_depth=6,
        learning_rate=0.05,
        subsample=0.8,
        colsample_bytree=0.8,
        reg_alpha=0.0,
        reg_lambda=1.0,
    ),
    XGBoostConfig(
        config_id="xgb_04",
        n_estimators=400,
        max_depth=6,
        learning_rate=0.03,
        subsample=0.8,
        colsample_bytree=0.8,
        reg_alpha=0.5,
        reg_lambda=5.0,
    ),
    XGBoostConfig(
        config_id="xgb_05",
        n_estimators=300,
        max_depth=3,
        learning_rate=0.08,
        subsample=0.9,
        colsample_bytree=0.7,
        reg_alpha=0.1,
        reg_lambda=2.0,
    ),
    XGBoostConfig(
        config_id="xgb_06",
        n_estimators=500,
        max_depth=5,
        learning_rate=0.03,
        subsample=0.7,
        colsample_bytree=0.7,
        reg_alpha=1.0,
        reg_lambda=10.0,
    ),
)

ISOLATION_FOREST_CANDIDATES: tuple[IsolationForestConfig, ...] = (
    IsolationForestConfig(config_id="if_01", n_estimators=100, max_samples=256),
    IsolationForestConfig(config_id="if_02", n_estimators=200, max_samples=256),
    IsolationForestConfig(config_id="if_03", n_estimators=200, max_samples=512),
    IsolationForestConfig(config_id="if_04", n_estimators=200, max_samples=1024),
)


def _validate_candidate_ids(configs: Sequence[object], family_name: str) -> None:
    seen: set[str] = set()
    for cfg in configs:
        cid = getattr(cfg, "config_id", None)
        if not isinstance(cid, str) or not cid.strip():
            raise ValueError(f"{family_name} config_id must be a non-empty string.")
        if cid in seen:
            raise ValueError(f"Duplicate {family_name} config_id detected: '{cid}'.")
        seen.add(cid)


def validate_candidate_budgets(
    rf_candidates: Sequence[RandomForestConfig],
    xgb_candidates: Sequence[XGBoostConfig],
    if_candidates: Sequence[IsolationForestConfig],
) -> None:
    """Enforce approved M7 search budgets, unique IDs, and thread limits before any training runs."""
    if not (1 <= len(rf_candidates) <= MAX_RF_CANDIDATES):
        raise ValueError(f"RandomForest candidate count must be in [1, {MAX_RF_CANDIDATES}].")
    if not (1 <= len(xgb_candidates) <= MAX_XGB_CANDIDATES):
        raise ValueError(f"XGBoost candidate count must be in [1, {MAX_XGB_CANDIDATES}].")
    if not (1 <= len(if_candidates) <= MAX_IF_CANDIDATES):
        raise ValueError(f"IsolationForest candidate count must be in [1, {MAX_IF_CANDIDATES}].")

    _validate_candidate_ids(rf_candidates, "RandomForest")
    _validate_candidate_ids(xgb_candidates, "XGBoost")
    _validate_candidate_ids(if_candidates, "IsolationForest")

    for cfg in rf_candidates:
        if not (1 <= cfg.n_jobs <= MAX_WORKER_THREADS):
            raise ValueError(f"RandomForest '{cfg.config_id}' n_jobs must be in [1, {MAX_WORKER_THREADS}].")
        if cfg.class_weight not in ("balanced", "balanced_subsample"):
            raise ValueError(
                f"RandomForest '{cfg.config_id}' class_weight must be 'balanced' or 'balanced_subsample'."
            )
    for cfg in xgb_candidates:
        if not (1 <= cfg.n_jobs <= MAX_WORKER_THREADS):
            raise ValueError(f"XGBoost '{cfg.config_id}' n_jobs must be in [1, {MAX_WORKER_THREADS}].")
        if cfg.device != "cpu":
            raise ValueError(f"XGBoost '{cfg.config_id}' must run on CPU.")
        if cfg.objective != "binary:logistic":
            raise ValueError(f"XGBoost '{cfg.config_id}' objective must be 'binary:logistic'.")
    for cfg in if_candidates:
        if not (1 <= cfg.n_jobs <= MAX_WORKER_THREADS):
            raise ValueError(f"IsolationForest '{cfg.config_id}' n_jobs must be in [1, {MAX_WORKER_THREADS}].")
        if cfg.contamination != "auto":
            raise ValueError(f"IsolationForest '{cfg.config_id}' contamination must remain label-independent ('auto').")


def compute_scale_pos_weight(y_train: np.ndarray) -> float:
    """Compute legitimate / fraud ratio exclusively from the training target array."""
    arr = np.asarray(y_train)
    if arr.ndim != 1 or len(arr) == 0:
        raise ValueError("y_train must be a non-empty 1D array.")
    unique_vals = set(np.unique(arr).tolist())
    if not unique_vals.issubset({0, 1}):
        raise ValueError(f"y_train must contain binary labels {{0, 1}} only; got {sorted(unique_vals)}.")
    fraud_count = int(np.sum(arr == 1))
    legit_count = int(np.sum(arr == 0))
    if fraud_count == 0 or legit_count == 0:
        raise ValueError("y_train must contain both legitimate (0) and fraud (1) observations.")
    return float(legit_count / fraud_count)


def build_random_forest(config: RandomForestConfig) -> RandomForestClassifier:
    return RandomForestClassifier(
        n_estimators=config.n_estimators,
        max_depth=config.max_depth,
        min_samples_leaf=config.min_samples_leaf,
        max_features=config.max_features,
        class_weight=config.class_weight,
        n_jobs=config.n_jobs,
        random_state=config.random_state,
    )


def build_xgboost(config: XGBoostConfig, *, scale_pos_weight: float) -> XGBClassifier:
    if isinstance(scale_pos_weight, bool) or not math.isfinite(scale_pos_weight) or scale_pos_weight <= 0.0:
        raise ValueError("scale_pos_weight must be a finite positive number.")
    kwargs: dict[str, object] = {
        "n_estimators": config.n_estimators,
        "max_depth": config.max_depth,
        "learning_rate": config.learning_rate,
        "subsample": config.subsample,
        "colsample_bytree": config.colsample_bytree,
        "reg_alpha": config.reg_alpha,
        "reg_lambda": config.reg_lambda,
        "scale_pos_weight": float(scale_pos_weight),
        "objective": config.objective,
        "eval_metric": config.eval_metric,
        "tree_method": config.tree_method,
        "device": config.device,
        "n_jobs": config.n_jobs,
        "random_state": config.random_state,
    }
    if config.early_stopping_rounds is not None:
        kwargs["early_stopping_rounds"] = config.early_stopping_rounds
    return XGBClassifier(**kwargs)


def build_isolation_forest(config: IsolationForestConfig) -> IsolationForest:
    return IsolationForest(
        n_estimators=config.n_estimators,
        max_samples=config.max_samples,
        contamination=config.contamination,
        n_jobs=config.n_jobs,
        random_state=config.random_state,
    )


def compute_isolation_forest_scores(model: IsolationForest, X: object) -> np.ndarray:
    """Return anomaly scores oriented so higher score means more anomalous.

    Transformation: ``anomaly_score = -model.decision_function(X)``.
    In scikit-learn, ``decision_function(X) < 0`` corresponds to ``predict(X) == -1``
    (flagged anomaly), so ``anomaly_score > 0.0`` matches the native anomaly decision.
    Raw anomaly scores are NOT calibrated fraud probabilities and are NOT bounded to [0, 1].
    """
    scores = -np.asarray(model.decision_function(X), dtype=np.float64)
    if not np.all(np.isfinite(scores)):
        raise ValueError("IsolationForest produced non-finite anomaly scores.")
    return scores


def validate_finite_score_threshold(threshold: object) -> float:
    """Validate an unrestricted continuous anomaly score threshold as finite float (non-bool)."""
    if isinstance(threshold, bool) or not isinstance(threshold, (int, float)):
        raise ValueError("score threshold must be a finite number (bool rejected).")
    try:
        thr = float(threshold)
    except OverflowError as exc:
        raise ValueError("score threshold overflows float range.") from exc
    if not math.isfinite(thr):
        raise ValueError("score threshold must be finite.")
    return thr


def _validate_labels_and_scores(
    y_true: np.ndarray,
    scores: np.ndarray,
    *,
    score_is_probability: bool,
) -> tuple[np.ndarray, np.ndarray]:
    """Validate original labels (before integer cast) and scores for binary ranking metrics."""
    y_raw = np.asarray(y_true)
    if y_raw.ndim != 1 or len(y_raw) == 0:
        raise ValueError("y_true must be a non-empty 1D array.")
    if y_raw.dtype == np.bool_ or not np.issubdtype(y_raw.dtype, np.integer):
        raise ValueError(
            f"y_true must have an integer binary dtype (bool/float/object rejected); got {y_raw.dtype}."
        )
    y_arr = y_raw.astype(np.int64, copy=False)
    unique_labels = set(np.unique(y_arr).tolist())
    if unique_labels != {0, 1}:
        raise ValueError(
            f"y_true must contain both binary classes {{0, 1}} for ranking metrics; got {sorted(unique_labels)}."
        )

    s_raw = np.asarray(scores)
    if s_raw.ndim != 1 or s_raw.shape != y_arr.shape:
        raise ValueError("y_true and scores must be 1D arrays of identical length.")
    if s_raw.dtype == np.bool_ or not np.issubdtype(s_raw.dtype, np.number) or np.issubdtype(s_raw.dtype, np.complexfloating):
        raise ValueError(
            f"scores must have a real numeric dtype (bool/complex/object rejected); got {s_raw.dtype}."
        )
    s_arr = s_raw.astype(np.float64, copy=False)
    if not np.all(np.isfinite(s_arr)):
        raise ValueError("Scores contain non-finite values.")
    if score_is_probability and (np.any(s_arr < 0.0) or np.any(s_arr > 1.0)):
        raise ValueError("Supervised probability scores must lie within [0.0, 1.0].")
    return y_arr, s_arr


def evaluate_score_metrics(
    y_true: np.ndarray,
    scores: np.ndarray,
    *,
    threshold: float,
    score_is_probability: bool = True,
    strict_greater: bool = False,
) -> dict[str, object]:
    """Compute classification/ranking metrics and reconciled confusion matrix for any score direction.

    When ``score_is_probability=True``, enforces scores and threshold in [0.0, 1.0].
    For anomaly scores (``score_is_probability=False``), allows any finite float score/threshold.
    ``strict_greater=True`` uses ``score > threshold`` (used for IsolationForest native 0.0 boundary).
    """
    y_arr, s_arr = _validate_labels_and_scores(
        y_true,
        scores,
        score_is_probability=score_is_probability,
    )

    thr = validate_threshold(threshold) if score_is_probability else validate_finite_score_threshold(threshold)
    y_pred = (s_arr > thr).astype(np.int64) if strict_greater else (s_arr >= thr).astype(np.int64)

    tn, fp, fn, tp = (int(v) for v in confusion_matrix(y_arr, y_pred, labels=[0, 1]).ravel())
    if tn + fp + fn + tp != len(y_arr):
        raise ValueError(
            f"Confusion matrix reconciliation failed: {tn + fp + fn + tp} != {len(y_arr)}."
        )

    precision_curve, recall_curve, _ = precision_recall_curve(y_arr, s_arr)
    ap = float(average_precision_score(y_arr, s_arr))
    pr_auc_trap = float(auc(recall_curve, precision_curve))
    roc_auc = float(roc_auc_score(y_arr, s_arr))

    fpr = (fp / (fp + tn)) if (fp + tn) > 0 else 0.0
    fnr = (fn / (fn + tp)) if (fn + tp) > 0 else 0.0

    return {
        "threshold": thr,
        "comparison_operator": "gt" if strict_greater else "ge",
        "average_precision": ap,
        "pr_auc_trapezoidal": pr_auc_trap,
        "roc_auc": roc_auc,
        "precision": float(precision_score(y_arr, y_pred, zero_division=0)),
        "recall": float(recall_score(y_arr, y_pred, zero_division=0)),
        "f1": float(f1_score(y_arr, y_pred, zero_division=0)),
        "accuracy": float(accuracy_score(y_arr, y_pred)),
        "balanced_accuracy": float(balanced_accuracy_score(y_arr, y_pred)),
        "confusion_matrix": {"tn": tn, "fp": fp, "fn": fn, "tp": tp},
        "reconciled_total": int(tn + fp + fn + tp),
        "false_positive_rate": float(fpr),
        "false_negative_rate": float(fnr),
        "predicted_fraud_count": int(fp + tp),
    }


def select_score_threshold(
    y_val: np.ndarray,
    val_scores: np.ndarray,
    *,
    score_is_probability: bool,
    reference_threshold: float,
    reference_strict_greater: bool = False,
) -> dict[str, object]:
    """Select threshold maximizing F1 on validation data only.

    Deterministic tie-breaking: highest F1, then highest recall, then highest threshold.
    """
    y_arr, s_arr = _validate_labels_and_scores(
        y_val,
        val_scores,
        score_is_probability=score_is_probability,
    )
    precision_curve, recall_curve, thresholds = precision_recall_curve(y_arr, s_arr)
    best_key: tuple[float, float, float] = (-1.0, -1.0, -float("inf"))
    best_threshold = float(reference_threshold)
    for idx, thr in enumerate(thresholds):
        p = float(precision_curve[idx])
        r = float(recall_curve[idx])
        f1 = (2.0 * p * r / (p + r)) if (p + r) > 0.0 else 0.0
        thr_val = float(thr)
        key = (f1, r, thr_val)
        if key > best_key:
            best_key = key
            best_threshold = thr_val

    return {
        "objective": "max_f1_validation_only",
        "tie_breaking": "highest_f1_then_highest_recall_then_highest_threshold",
        "selected_threshold": best_threshold,
        "validation_metrics_reference": evaluate_score_metrics(
            y_arr,
            s_arr,
            threshold=reference_threshold,
            score_is_probability=score_is_probability,
            strict_greater=reference_strict_greater,
        ),
        "validation_metrics_selected": evaluate_score_metrics(
            y_arr,
            s_arr,
            threshold=best_threshold,
            score_is_probability=score_is_probability,
            strict_greater=False,
        ),
    }


def supervised_default_reference_threshold() -> float:
    return DEFAULT_THRESHOLD
