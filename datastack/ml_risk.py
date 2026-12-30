"""M8 CLI and artifact management for SHAP explainability and three-tier risk policy."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Mapping, Sequence

import joblib
import numpy as np
import pandas as pd

from datastack.contracts import validate_sha256
from datastack.explainability import (
    DEFAULT_ADDITIVITY_TOLERANCE,
    DEFAULT_GLOBAL_SAMPLE_SIZE,
    DEFAULT_GLOBAL_SEED,
    build_tree_explainer,
    compute_global_shap_importance,
    explain_single_transaction,
    find_fraud_class_index,
)
from datastack.manifest import (
    DEFAULT_DATASET_PATH,
    VERIFIED_ULB_SHA256,
    UnsafeOutputPathError,
    _safe_write_stream,
    compute_sha256,
)
from datastack.ml_baseline import (
    DEFAULT_PROJECT_ROOT,
    ArtifactIntegrityError,
    _is_symlink_or_reparse_point,
    _publish_staged_bundle,
    validate_artifacts_dir,
)
from datastack.ml_compare import (
    DEFAULT_M7_ARTIFACTS_DIR,
    M6_EXPECTED_MODEL_SHA256,
    RF_MODEL_FILENAME,
    verify_expected_m6_split,
    verify_m7_artifacts,
)
from datastack.ml_data import (
    MODEL_FEATURE_COLUMNS,
    extract_features_and_target,
    load_and_validate_dataset,
    split_chronological_70_15_15,
    validate_inference_features,
)
from datastack.risk_policy import (
    DEFAULT_MAX_COMBINED_ALERT_RATE,
    DEFAULT_MIN_HIGH_PRECISION,
    POLICY_VERSION,
    RiskPolicyError,
    build_policy_document,
    classify_risk_score,
    parse_strict_policy_json,
    select_validation_risk_thresholds,
    validate_policy_document,
)

DEFAULT_M8_ARTIFACTS_DIR = Path("artifacts/m8")
POLICY_FILENAME = "risk_policy.json"
GLOBAL_SHAP_FILENAME = "global_shap_importance.json"
MANIFEST_FILENAME = "m8_manifest.json"

EXPECTED_M7_RF_SHA256 = "48ad00ab5b8fd2a1c5b5c4749c257ded46cea5db0d01eacae6e8ad2cb7bb8225"
DEFAULT_MODEL_ID = "m7_random_forest_rf_06"
DEFAULT_MODEL_FAMILY = "random_forest"


def validate_m8_artifacts_dir(
    artifacts_dir: Path,
    *,
    project_root: Path | None = None,
) -> Path:
    """Restrict M8 outputs strictly to the validated ``artifacts/m8`` namespace."""
    resolved_root = (project_root if project_root is not None else DEFAULT_PROJECT_ROOT).resolve(strict=False)
    resolved_target = validate_artifacts_dir(artifacts_dir, project_root=resolved_root)
    m8_root = (resolved_root / DEFAULT_M8_ARTIFACTS_DIR).resolve(strict=False)
    if resolved_target != m8_root and not resolved_target.is_relative_to(m8_root):
        raise UnsafeOutputPathError(
            f"M8 artifact directory '{artifacts_dir.as_posix()}' must reside within '{m8_root.as_posix()}'."
        )
    return resolved_target


def _resolve_m8_file(bundle_dir: Path, filename: object, *, expected_filename: str, label: str) -> Path:
    if not isinstance(filename, str) or filename != expected_filename:
        raise ArtifactIntegrityError(
            f"Invalid {label} filename {filename!r}: expected exact '{expected_filename}'."
        )
    raw = Path(filename)
    if raw.is_absolute() or raw.name != expected_filename or len(raw.parts) != 1:
        raise ArtifactIntegrityError(f"Invalid {label} path {filename!r}.")
    candidate = bundle_dir / expected_filename
    if _is_symlink_or_reparse_point(candidate):
        raise ArtifactIntegrityError(
            f"M8 artifact file '{candidate.as_posix()}' must not be a symlink or reparse point."
        )
    resolved_dir = bundle_dir.resolve(strict=False)
    resolved_file = candidate.resolve(strict=False)
    if resolved_file.parent != resolved_dir:
        raise ArtifactIntegrityError(f"M8 artifact file '{candidate.as_posix()}' escapes M8 directory.")
    if not resolved_file.exists() or not resolved_file.is_file():
        raise ArtifactIntegrityError(f"Missing M8 {label} file: '{candidate.as_posix()}'.")
    return resolved_file


def _load_verified_m7_rf(
    m7_artifacts_dir: Path,
    *,
    project_root: Path,
    expected_rf_sha256: str | None = EXPECTED_M7_RF_SHA256,
    expected_m6_model_sha256: str | None = M6_EXPECTED_MODEL_SHA256,
) -> tuple[object, str]:
    status = verify_m7_artifacts(
        m7_artifacts_dir,
        project_root=project_root,
        expected_m6_model_sha256=expected_m6_model_sha256,
    )
    verified_map = status["verified_model_sha256"]
    assert isinstance(verified_map, dict)
    rf_sha = validate_sha256(verified_map["random_forest"])
    if expected_rf_sha256 is not None:
        exp_sha = validate_sha256(expected_rf_sha256)
        if rf_sha != exp_sha:
            raise ArtifactIntegrityError(
                f"M7 Random Forest SHA-256 mismatch: expected {exp_sha}, got {rf_sha}."
            )
    rf_path = (m7_artifacts_dir if m7_artifacts_dir.is_absolute() else (project_root / m7_artifacts_dir)) / RF_MODEL_FILENAME
    model = joblib.load(rf_path)
    find_fraud_class_index(model, fraud_class=1)
    return model, rf_sha


def _load_validation_split(
    dataset_path: Path | str,
    *,
    expected_dataset_sha256: str,
    enforce_m6_split_invariants: bool,
) -> tuple[pd.DataFrame, str]:
    df, dataset_sha = load_and_validate_dataset(dataset_path, expected_sha256=expected_dataset_sha256)
    splits = split_chronological_70_15_15(df, dataset_sha256=dataset_sha)
    if enforce_m6_split_invariants:
        verify_expected_m6_split(splits)
    return splits.validation, dataset_sha


def _verify_retained_m8_artifact(
    bundle_dir: Path,
    *,
    filename: str,
    expected_model_id: str,
    expected_model_family: str,
    expected_model_sha256: str,
    expected_dataset_sha256: str,
) -> str:
    """Verify an existing retained M8 artifact against its existing manifest and identities."""
    manifest_path = _resolve_m8_file(bundle_dir, MANIFEST_FILENAME, expected_filename=MANIFEST_FILENAME, label="manifest")
    existing_manifest = parse_strict_policy_json(manifest_path.read_text(encoding="utf-8"))
    if existing_manifest.get("model_id") != expected_model_id:
        raise ArtifactIntegrityError(
            f"Retained manifest model_id mismatch: expected {expected_model_id!r}, got {existing_manifest.get('model_id')!r}."
        )
    if existing_manifest.get("model_family") != expected_model_family:
        raise ArtifactIntegrityError(
            f"Retained manifest model_family mismatch: expected {expected_model_family!r}, got {existing_manifest.get('model_family')!r}."
        )
    if validate_sha256(existing_manifest.get("model_sha256")) != expected_model_sha256:
        raise ArtifactIntegrityError("Retained manifest model_sha256 does not match verified M7 model.")
    if validate_sha256(existing_manifest.get("dataset_sha256")) != expected_dataset_sha256:
        raise ArtifactIntegrityError("Retained manifest dataset_sha256 does not match verified dataset.")

    sha_map = existing_manifest.get("artifact_sha256")
    if not isinstance(sha_map, dict) or filename not in sha_map:
        raise ArtifactIntegrityError(f"Retained manifest missing checksum entry for '{filename}'.")

    fpath = _resolve_m8_file(bundle_dir, filename, expected_filename=filename, label=filename)
    expected_sha = validate_sha256(sha_map[filename])
    actual_sha = compute_sha256(fpath)
    if actual_sha != expected_sha:
        raise ArtifactIntegrityError(
            f"Retained artifact checksum mismatch for '{filename}': expected {expected_sha}, got {actual_sha}."
        )

    doc = parse_strict_policy_json(fpath.read_text(encoding="utf-8"))
    if filename == POLICY_FILENAME:
        validate_policy_document(
            doc,
            expected_model_sha256=expected_model_sha256,
            expected_dataset_sha256=expected_dataset_sha256,
        )
    elif filename == GLOBAL_SHAP_FILENAME:
        if doc.get("model_id") != expected_model_id:
            raise ArtifactIntegrityError("Retained global SHAP model_id mismatch.")
        if validate_sha256(doc.get("model_sha256")) != expected_model_sha256:
            raise ArtifactIntegrityError("Retained global SHAP model_sha256 mismatch.")
        if validate_sha256(doc.get("dataset_sha256")) != expected_dataset_sha256:
            raise ArtifactIntegrityError("Retained global SHAP dataset_sha256 mismatch.")
    return actual_sha


def build_and_publish_m8_bundle(
    *,
    dataset_path: Path | str = DEFAULT_DATASET_PATH,
    expected_dataset_sha256: str = VERIFIED_ULB_SHA256,
    m7_artifacts_dir: Path = DEFAULT_M7_ARTIFACTS_DIR,
    expected_rf_sha256: str | None = EXPECTED_M7_RF_SHA256,
    expected_m6_model_sha256: str | None = M6_EXPECTED_MODEL_SHA256,
    artifacts_dir: Path = DEFAULT_M8_ARTIFACTS_DIR,
    project_root: Path | None = None,
    min_high_precision: float = DEFAULT_MIN_HIGH_PRECISION,
    max_combined_alert_rate: float = DEFAULT_MAX_COMBINED_ALERT_RATE,
    global_sample_size: int = DEFAULT_GLOBAL_SAMPLE_SIZE,
    global_seed: int = DEFAULT_GLOBAL_SEED,
    policy_version: str = POLICY_VERSION,
    enforce_m6_split_invariants: bool = True,
    include_policy: bool = True,
    include_global_shap: bool = True,
) -> dict[str, object]:
    """Build validation-only risk policy and/or global SHAP summary and publish safely to artifacts/m8."""
    resolved_root = (project_root if project_root is not None else DEFAULT_PROJECT_ROOT).resolve(strict=False)
    resolved_m8_dir = validate_m8_artifacts_dir(artifacts_dir, project_root=resolved_root)
    resolved_m7_dir = m7_artifacts_dir if m7_artifacts_dir.is_absolute() else (resolved_root / m7_artifacts_dir)

    model, rf_sha = _load_verified_m7_rf(
        resolved_m7_dir,
        project_root=resolved_root,
        expected_rf_sha256=expected_rf_sha256,
        expected_m6_model_sha256=expected_m6_model_sha256,
    )
    fraud_idx = find_fraud_class_index(model, fraud_class=1)
    val_df, dataset_sha = _load_validation_split(
        dataset_path,
        expected_dataset_sha256=expected_dataset_sha256,
        enforce_m6_split_invariants=enforce_m6_split_invariants,
    )
    X_val, y_val_s = extract_features_and_target(val_df)
    y_val = y_val_s.to_numpy(dtype=np.int64)

    policy_doc: dict[str, object] | None = None
    global_shap_doc: dict[str, object] | None = None

    if include_policy:
        val_probs = np.asarray(model.predict_proba(X_val)[:, fraud_idx], dtype=np.float64)
        selection = select_validation_risk_thresholds(
            y_val,
            val_probs,
            min_high_precision=min_high_precision,
            max_combined_alert_rate=max_combined_alert_rate,
        )
        if not selection.get("feasible"):
            raise RiskPolicyError(
                f"Risk policy operational targets unattainable: {json.dumps(selection, ensure_ascii=True)}"
            )
        policy_doc = build_policy_document(
            selection_result=selection,
            model_family=DEFAULT_MODEL_FAMILY,
            model_id=DEFAULT_MODEL_ID,
            model_sha256=rf_sha,
            dataset_sha256=dataset_sha,
            policy_version=policy_version,
        )

    if include_global_shap:
        explainer = build_tree_explainer(model)
        global_shap_doc = compute_global_shap_importance(
            model,
            X_val,
            model_id=DEFAULT_MODEL_ID,
            model_sha256=rf_sha,
            dataset_sha256=dataset_sha,
            split_name="validation",
            sample_size=global_sample_size,
            random_seed=global_seed,
            explainer=explainer,
        )

    resolved_m8_dir.mkdir(parents=True, exist_ok=True)
    stage_dir = Path(tempfile.mkdtemp(prefix=".m8_stage_", dir=resolved_m8_dir.parent))
    try:
        staged_files: dict[str, Path] = {}
        manifest_files: dict[str, str] = {}

        if policy_doc is not None:
            staged_policy = stage_dir / POLICY_FILENAME
            staged_policy.write_text(json.dumps(policy_doc, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")
            staged_files[POLICY_FILENAME] = staged_policy
            manifest_files[POLICY_FILENAME] = compute_sha256(staged_policy)
        elif (resolved_m8_dir / POLICY_FILENAME).exists() or (resolved_m8_dir / POLICY_FILENAME).is_symlink():
            manifest_files[POLICY_FILENAME] = _verify_retained_m8_artifact(
                resolved_m8_dir,
                filename=POLICY_FILENAME,
                expected_model_id=DEFAULT_MODEL_ID,
                expected_model_family=DEFAULT_MODEL_FAMILY,
                expected_model_sha256=rf_sha,
                expected_dataset_sha256=dataset_sha,
            )

        if global_shap_doc is not None:
            staged_shap = stage_dir / GLOBAL_SHAP_FILENAME
            staged_shap.write_text(json.dumps(global_shap_doc, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")
            staged_files[GLOBAL_SHAP_FILENAME] = staged_shap
            manifest_files[GLOBAL_SHAP_FILENAME] = compute_sha256(staged_shap)
        elif (resolved_m8_dir / GLOBAL_SHAP_FILENAME).exists() or (resolved_m8_dir / GLOBAL_SHAP_FILENAME).is_symlink():
            manifest_files[GLOBAL_SHAP_FILENAME] = _verify_retained_m8_artifact(
                resolved_m8_dir,
                filename=GLOBAL_SHAP_FILENAME,
                expected_model_id=DEFAULT_MODEL_ID,
                expected_model_family=DEFAULT_MODEL_FAMILY,
                expected_model_sha256=rf_sha,
                expected_dataset_sha256=dataset_sha,
            )

        manifest: dict[str, object] = {
            "milestone": "M8",
            "generated_at_utc": datetime.now(timezone.utc).isoformat(),
            "model_id": DEFAULT_MODEL_ID,
            "model_family": DEFAULT_MODEL_FAMILY,
            "model_sha256": rf_sha,
            "dataset_sha256": dataset_sha,
            "artifact_sha256": manifest_files,
            "security_note": (
                "Checksums verify file integrity against local metadata, not cryptographic authenticity "
                "when metadata is untrusted. Bundle publication uses exception-based backup/rollback, "
                "not crash-safe multi-file atomicity."
            ),
        }
        staged_manifest = stage_dir / MANIFEST_FILENAME
        staged_manifest.write_text(json.dumps(manifest, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")
        staged_files[MANIFEST_FILENAME] = staged_manifest

        _publish_staged_bundle(staged_files, resolved_m8_dir)
        return {
            "manifest": manifest,
            "policy": policy_doc,
            "global_shap": global_shap_doc,
        }
    finally:
        shutil.rmtree(stage_dir, ignore_errors=True)


def load_verified_policy(
    artifacts_dir: Path = DEFAULT_M8_ARTIFACTS_DIR,
    *,
    expected_model_sha256: str | None = EXPECTED_M7_RF_SHA256,
    project_root: Path | None = None,
) -> dict[str, object]:
    """Load and strictly validate risk_policy.json against manifest checksum and expected model."""
    resolved_root = (project_root if project_root is not None else DEFAULT_PROJECT_ROOT).resolve(strict=False)
    resolved_m8_dir = validate_m8_artifacts_dir(artifacts_dir, project_root=resolved_root)
    manifest_path = _resolve_m8_file(resolved_m8_dir, MANIFEST_FILENAME, expected_filename=MANIFEST_FILENAME, label="manifest")
    manifest = parse_strict_policy_json(manifest_path.read_text(encoding="utf-8"))
    sha_map = manifest.get("artifact_sha256")
    if not isinstance(sha_map, dict) or POLICY_FILENAME not in sha_map:
        raise ArtifactIntegrityError(f"M8 manifest missing checksum entry for '{POLICY_FILENAME}'.")

    policy_path = _resolve_m8_file(resolved_m8_dir, POLICY_FILENAME, expected_filename=POLICY_FILENAME, label="policy")
    expected_sha = validate_sha256(sha_map[POLICY_FILENAME])
    actual_sha = compute_sha256(policy_path)
    if actual_sha != expected_sha:
        raise ArtifactIntegrityError(
            f"M8 policy checksum mismatch: expected {expected_sha}, got {actual_sha}."
        )
    policy = parse_strict_policy_json(policy_path.read_text(encoding="utf-8"))
    return validate_policy_document(policy, expected_model_sha256=expected_model_sha256)


def verify_m8_artifacts(
    artifacts_dir: Path = DEFAULT_M8_ARTIFACTS_DIR,
    *,
    m7_artifacts_dir: Path = DEFAULT_M7_ARTIFACTS_DIR,
    expected_rf_sha256: str | None = EXPECTED_M7_RF_SHA256,
    expected_m6_model_sha256: str | None = M6_EXPECTED_MODEL_SHA256,
    project_root: Path | None = None,
) -> dict[str, object]:
    """Verify M8 manifest checksums, policy schema/thresholds, and referenced M7 Random Forest."""
    resolved_root = (project_root if project_root is not None else DEFAULT_PROJECT_ROOT).resolve(strict=False)
    resolved_m8_dir = validate_m8_artifacts_dir(artifacts_dir, project_root=resolved_root)
    resolved_m7_dir = m7_artifacts_dir if m7_artifacts_dir.is_absolute() else (resolved_root / m7_artifacts_dir)

    manifest_path = _resolve_m8_file(resolved_m8_dir, MANIFEST_FILENAME, expected_filename=MANIFEST_FILENAME, label="manifest")
    manifest = parse_strict_policy_json(manifest_path.read_text(encoding="utf-8"))
    sha_map = manifest.get("artifact_sha256")
    if not isinstance(sha_map, dict):
        raise ArtifactIntegrityError("M8 manifest missing artifact_sha256 mapping.")

    verified: dict[str, str] = {}
    for expected_name in (POLICY_FILENAME, GLOBAL_SHAP_FILENAME):
        if expected_name not in sha_map:
            raise ArtifactIntegrityError(f"M8 manifest missing required entry '{expected_name}'.")
        fpath = _resolve_m8_file(resolved_m8_dir, expected_name, expected_filename=expected_name, label=expected_name)
        exp_sha = validate_sha256(sha_map[expected_name])
        act_sha = compute_sha256(fpath)
        if act_sha != exp_sha:
            raise ArtifactIntegrityError(
                f"M8 artifact checksum mismatch for '{expected_name}': expected {exp_sha}, got {act_sha}."
            )
        verified[expected_name] = act_sha

    m7_status = verify_m7_artifacts(
        resolved_m7_dir,
        project_root=resolved_root,
        expected_m6_model_sha256=expected_m6_model_sha256,
    )
    m7_rf_sha = validate_sha256(m7_status["verified_model_sha256"]["random_forest"])  # type: ignore[index]
    if expected_rf_sha256 is not None and m7_rf_sha != validate_sha256(expected_rf_sha256):
        raise ArtifactIntegrityError("Referenced M7 Random Forest checksum mismatch.")
    verified["m7_random_forest"] = m7_rf_sha

    manifest_model_sha = validate_sha256(manifest.get("model_sha256"))
    manifest_dataset_sha = validate_sha256(manifest.get("dataset_sha256"))
    manifest_model_id = manifest.get("model_id")
    manifest_model_family = manifest.get("model_family")
    if manifest_model_sha != m7_rf_sha:
        raise ArtifactIntegrityError("M8 manifest model_sha256 does not match verified M7 Random Forest.")

    policy = load_verified_policy(
        resolved_m8_dir,
        expected_model_sha256=m7_rf_sha,
        project_root=resolved_root,
    )
    validate_policy_document(
        policy,
        expected_model_sha256=manifest_model_sha,
        expected_dataset_sha256=manifest_dataset_sha,
    )
    if policy.get("model_id") != manifest_model_id or policy.get("model_family") != manifest_model_family:
        raise ArtifactIntegrityError("Policy model identity does not match M8 manifest.")

    shap_path = _resolve_m8_file(
        resolved_m8_dir,
        GLOBAL_SHAP_FILENAME,
        expected_filename=GLOBAL_SHAP_FILENAME,
        label=GLOBAL_SHAP_FILENAME,
    )
    global_shap = parse_strict_policy_json(shap_path.read_text(encoding="utf-8"))
    if (
        global_shap.get("model_id") != manifest_model_id
        or validate_sha256(global_shap.get("model_sha256")) != manifest_model_sha
        or validate_sha256(global_shap.get("dataset_sha256")) != manifest_dataset_sha
    ):
        raise ArtifactIntegrityError("Global SHAP identity does not match M8 manifest/policy.")

    return {
        "status": "verified",
        "artifacts_dir": resolved_m8_dir.as_posix(),
        "policy_version": policy["policy_version"],
        "verified_sha256": verified,
    }


def _select_validation_record(
    val_df: pd.DataFrame,
    model: object,
    *,
    source_row_id: int | None,
) -> tuple[pd.DataFrame, int]:
    """Select one genuine validation row without passing Class/metadata to the model."""
    if source_row_id is not None:
        matches = val_df[val_df["source_row_id"] == int(source_row_id)]
        if len(matches) != 1:
            raise ValueError(
                f"source_row_id={source_row_id} not found in the validation split (validation rows only)."
            )
        row_df = matches.iloc[[0]]
        chosen_id = int(row_df["source_row_id"].iloc[0])
    else:
        fraud_idx = find_fraud_class_index(model, fraud_class=1)
        X_val_all = val_df.loc[:, list(MODEL_FEATURE_COLUMNS)]
        scores = np.asarray(model.predict_proba(X_val_all)[:, fraud_idx], dtype=np.float64)
        best_pos = int(np.argmax(scores))
        row_df = val_df.iloc[[best_pos]]
        chosen_id = int(row_df["source_row_id"].iloc[0])
    return row_df.loc[:, list(MODEL_FEATURE_COLUMNS)].copy(), chosen_id


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="datastack.ml_risk",
        description="M8 SHAP explainability and three-tier validation-derived risk policy CLI.",
    )
    parser.add_argument(
        "command",
        choices=("build-all", "build-policy", "global-shap", "explain-one", "assess-risk", "show-policy", "verify-artifacts"),
    )
    parser.add_argument("--path", type=Path, default=DEFAULT_DATASET_PATH)
    parser.add_argument("--expected-sha256", default=VERIFIED_ULB_SHA256)
    parser.add_argument("--m7-artifacts-dir", type=Path, default=DEFAULT_M7_ARTIFACTS_DIR)
    parser.add_argument("--artifacts-dir", type=Path, default=DEFAULT_M8_ARTIFACTS_DIR)
    parser.add_argument("--source-row-id", type=int, default=None)
    parser.add_argument("--record-json", type=str, default=None)
    parser.add_argument("--top-k", type=int, default=10)
    parser.add_argument("--sample-size", type=int, default=DEFAULT_GLOBAL_SAMPLE_SIZE)
    parser.add_argument("--seed", type=int, default=DEFAULT_GLOBAL_SEED)
    parser.add_argument("--min-high-precision", type=float, default=DEFAULT_MIN_HIGH_PRECISION)
    parser.add_argument("--max-alert-rate", type=float, default=DEFAULT_MAX_COMBINED_ALERT_RATE)
    parser.add_argument("--format", choices=("human", "json"), default="human")
    return parser.parse_args(argv)


def _format_policy_human(policy: Mapping[str, object]) -> str:
    m = policy["validation_metrics"]
    assert isinstance(m, dict)
    tiers = m["tiers"]
    assert isinstance(tiers, dict)
    lines = [
        f"DataStack M8 Risk Policy ({policy['policy_version']}, schema {policy['policy_schema_version']})",
        f"  Model SHA-256:       {policy['model_sha256']}",
        f"  Thresholds (L / H):  {policy['lower_threshold']:.12g} / {policy['upper_threshold']:.12g}",
        f"  High Precision:      {m['high_precision']:.4f} (target >= {policy['operational_targets']['min_high_precision']}, met={m['high_precision_target_met']})",  # type: ignore[index]
        f"  Combined Alert Rate: {m['combined_alert_rate']:.6f} ({m['combined_alert_count']}/{m['validation_count']}, {m['combined_alerts_per_1000']:.2f}/1000, met={m['alert_rate_target_met']})",
        f"  Combined Recall:     {m['combined_recall']:.4f} | Missed Fraud in LOW: {m['missed_fraud_in_low']}",
        f"  Tiers: LOW={tiers['LOW']['transaction_count']} ({tiers['LOW']['fraud_count']} fraud), "
        f"MEDIUM={tiers['MEDIUM']['transaction_count']} ({tiers['MEDIUM']['fraud_count']} fraud), "
        f"HIGH={tiers['HIGH']['transaction_count']} ({tiers['HIGH']['fraud_count']} fraud)",
    ]
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        safe_m8_dir = validate_m8_artifacts_dir(args.artifacts_dir, project_root=DEFAULT_PROJECT_ROOT)
        m7_dir = args.m7_artifacts_dir if args.m7_artifacts_dir.is_absolute() else (DEFAULT_PROJECT_ROOT / args.m7_artifacts_dir)

        if args.command in ("build-all", "build-policy", "global-shap"):
            res = build_and_publish_m8_bundle(
                dataset_path=args.path,
                expected_dataset_sha256=args.expected_sha256,
                m7_artifacts_dir=m7_dir,
                artifacts_dir=safe_m8_dir,
                project_root=DEFAULT_PROJECT_ROOT,
                min_high_precision=args.min_high_precision,
                max_combined_alert_rate=args.max_alert_rate,
                global_sample_size=args.sample_size,
                global_seed=args.seed,
                include_policy=(args.command in ("build-all", "build-policy")),
                include_global_shap=(args.command in ("build-all", "global-shap")),
            )
            if args.format == "json":
                _safe_write_stream(json.dumps(res, indent=2, ensure_ascii=True), sys.stdout)
            else:
                parts: list[str] = []
                if res["policy"] is not None:
                    parts.append(_format_policy_human(res["policy"]))  # type: ignore[arg-type]
                if res["global_shap"] is not None:
                    gs = res["global_shap"]
                    assert isinstance(gs, dict)
                    top5 = [f"{r['feature']}({r['mean_abs_shap']:.5f})" for r in gs["ranking"][:5]]  # type: ignore[index]
                    parts.append(
                        f"Global TreeSHAP (validation n={gs['actual_sample_count']}, seed={gs['random_seed']}, "
                        f"{gs['computation_duration_seconds']:.2f}s, max_resid={gs['max_abs_additivity_residual']:.3e}): "
                        + ", ".join(top5)
                    )
                _safe_write_stream("\n".join(parts), sys.stdout)
            return 0

        if args.command == "show-policy":
            policy = load_verified_policy(safe_m8_dir, project_root=DEFAULT_PROJECT_ROOT)
            out = json.dumps(policy, indent=2, ensure_ascii=True) if args.format == "json" else _format_policy_human(policy)
            _safe_write_stream(out, sys.stdout)
            return 0

        if args.command == "verify-artifacts":
            status = verify_m8_artifacts(safe_m8_dir, m7_artifacts_dir=m7_dir, project_root=DEFAULT_PROJECT_ROOT)
            out = (
                json.dumps(status, indent=2, ensure_ascii=True)
                if args.format == "json"
                else f"Verified M8 artifacts in {status['artifacts_dir']} (policy={status['policy_version']})."
            )
            _safe_write_stream(out, sys.stdout)
            return 0

        if args.command == "explain-one":
            model, rf_sha = _load_verified_m7_rf(m7_dir, project_root=DEFAULT_PROJECT_ROOT)
            val_df, _ = _load_validation_split(
                args.path,
                expected_dataset_sha256=args.expected_sha256,
                enforce_m6_split_invariants=True,
            )
            X_one, chosen_row_id = _select_validation_record(val_df, model, source_row_id=args.source_row_id)
            explanation = explain_single_transaction(
                model,
                X_one,
                model_id=DEFAULT_MODEL_ID,
                model_sha256=rf_sha,
                top_k=args.top_k,
                additivity_tolerance=DEFAULT_ADDITIVITY_TOLERANCE,
                source_row_id=chosen_row_id,
            )
            if args.format == "json":
                _safe_write_stream(json.dumps(explanation, indent=2, ensure_ascii=True), sys.stdout)
            else:
                top_str = ", ".join(
                    f"{t['feature']}={t['shap_value']:+.5f}" for t in explanation["top_features"][:5]  # type: ignore[index]
                )
                _safe_write_stream(
                    f"Explanation source_row_id={chosen_row_id} | score={explanation['fraud_class_model_score']:.6f} "
                    f"| base={explanation['shap_base_value']:.6f} | resid={explanation['additivity_residual']:.3e} "
                    f"| ok={explanation['additivity_verified']}\n  Top 5: {top_str}",
                    sys.stdout,
                )
            return 0

        # assess-risk
        model, rf_sha = _load_verified_m7_rf(m7_dir, project_root=DEFAULT_PROJECT_ROOT)
        policy = load_verified_policy(safe_m8_dir, expected_model_sha256=rf_sha, project_root=DEFAULT_PROJECT_ROOT)
        chosen_row_id: int | None = None
        if args.record_json is not None:
            record_map = parse_strict_policy_json(args.record_json)
            X_one = validate_inference_features(record_map)
        else:
            val_df, _ = _load_validation_split(
                args.path,
                expected_dataset_sha256=args.expected_sha256,
                enforce_m6_split_invariants=True,
            )
            X_one, chosen_row_id = _select_validation_record(val_df, model, source_row_id=args.source_row_id)

        fraud_idx = find_fraud_class_index(model, fraud_class=1)
        score = float(model.predict_proba(X_one)[0, fraud_idx])
        assessment = classify_risk_score(
            score,
            lower_threshold=float(policy["lower_threshold"]),
            upper_threshold=float(policy["upper_threshold"]),
        )
        assessment["policy_version"] = policy["policy_version"]
        assessment["model_sha256"] = rf_sha
        if chosen_row_id is not None:
            assessment["source_row_id_provenance_only"] = chosen_row_id
        if args.format == "json":
            _safe_write_stream(json.dumps(assessment, indent=2, ensure_ascii=True), sys.stdout)
        else:
            _safe_write_stream(
                f"Risk Assessment (policy={policy['policy_version']}): "
                f"score={assessment['model_score']:.6f} | tier={assessment['risk_tier']} "
                f"| recommendation={assessment['recommendation']} (advisory_only=True)",
                sys.stdout,
            )
        return 0
    except Exception as exc:
        _safe_write_stream(f"Error ({type(exc).__name__}): {exc}", sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
