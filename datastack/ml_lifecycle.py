"""M9 CLI for MLflow tracking import, model registry lifecycle, recovery, and historical drift."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Sequence

import joblib

from datastack.contracts import validate_sha256
from datastack.drift import DEFAULT_WINDOW_SIZE, generate_historical_drift_report
from datastack.manifest import (
    DEFAULT_DATASET_PATH,
    VERIFIED_ULB_SHA256,
    _safe_write_stream,
    compute_sha256,
)
from datastack.ml_baseline import (
    DEFAULT_PROJECT_ROOT,
    ArtifactIntegrityError,
    _publish_staged_bundle,
)
from datastack.ml_compare import (
    DEFAULT_M7_ARTIFACTS_DIR,
    M6_EXPECTED_MODEL_SHA256,
    RF_MODEL_FILENAME,
    verify_expected_m6_split,
    verify_m7_artifacts,
)
from datastack.ml_data import load_and_validate_dataset, split_chronological_70_15_15
from datastack.ml_risk import (
    DEFAULT_M8_ARTIFACTS_DIR,
    POLICY_FILENAME,
    load_verified_policy,
)
from datastack.ml_tracking import (
    DEFAULT_M9_ARTIFACTS_DIR,
    get_default_tracking_uri,
    import_historical_runs,
    sanitize_error_message,
    validate_m9_artifacts_dir,
    validate_m9_local_path,
    validate_tracking_uri,
    verify_tracking_imports,
)
from datastack.model_registry import (
    SUPERVISED_MODEL_NAME,
    get_current_champion,
    list_registered_models,
    promote_model_version,
    read_audit_history,
    reconcile_lifecycle_state,
    recover_pending_operation,
    register_verified_models,
    verify_registered_version_integrity,
)

DRIFT_REPORT_FILENAME = "drift_report.json"
M9_MANIFEST_FILENAME = "m9_manifest.json"


def _resolve_m9_file(bundle_dir: Path, filename: str, *, label: str, project_root: Path) -> Path:
    candidate = validate_m9_local_path(bundle_dir / filename, project_root=project_root)
    if not candidate.exists() or not candidate.is_file():
        raise ArtifactIntegrityError(f"Missing M9 {label} file: '{candidate.as_posix()}'.")
    return candidate


def build_and_publish_drift_report(
    *,
    dataset_path: Path = DEFAULT_DATASET_PATH,
    expected_dataset_sha256: str = VERIFIED_ULB_SHA256,
    expected_m6_model_sha256: str | None = M6_EXPECTED_MODEL_SHA256,
    m7_artifacts_dir: Path = DEFAULT_M7_ARTIFACTS_DIR,
    m8_artifacts_dir: Path = DEFAULT_M8_ARTIFACTS_DIR,
    artifacts_dir: Path = DEFAULT_M9_ARTIFACTS_DIR,
    window_size: int = DEFAULT_WINDOW_SIZE,
    project_root: Path | None = None,
    enforce_m6_split_invariants: bool = True,
) -> dict[str, object]:
    resolved_root = (project_root if project_root is not None else DEFAULT_PROJECT_ROOT).resolve(strict=False)
    resolved_m9 = validate_m9_artifacts_dir(artifacts_dir, project_root=resolved_root)
    resolved_m7 = m7_artifacts_dir if m7_artifacts_dir.is_absolute() else (resolved_root / m7_artifacts_dir)
    resolved_m8 = m8_artifacts_dir if m8_artifacts_dir.is_absolute() else (resolved_root / m8_artifacts_dir)

    m7_status = verify_m7_artifacts(
        resolved_m7,
        expected_m6_model_sha256=expected_m6_model_sha256,
        project_root=resolved_root,
    )
    rf_sha = validate_sha256(m7_status["verified_model_sha256"]["random_forest"])  # type: ignore[index]
    policy = load_verified_policy(resolved_m8, expected_model_sha256=rf_sha, project_root=resolved_root)
    policy_sha = compute_sha256(resolved_m8 / POLICY_FILENAME)
    model = joblib.load(resolved_m7 / RF_MODEL_FILENAME)

    df, dataset_sha = load_and_validate_dataset(dataset_path, expected_sha256=expected_dataset_sha256)
    splits = split_chronological_70_15_15(df, dataset_sha256=dataset_sha)
    if enforce_m6_split_invariants:
        verify_expected_m6_split(splits)

    report = generate_historical_drift_report(
        train_df=splits.train,
        validation_df=splits.validation,
        model=model,
        model_id="m7_random_forest_rf_06",
        model_sha256=rf_sha,
        policy=policy,
        policy_sha256=policy_sha,
        dataset_sha256=dataset_sha,
        window_size=window_size,
    )

    resolved_m9.mkdir(parents=True, exist_ok=True)
    stage_dir = Path(tempfile.mkdtemp(prefix=".m9_stage_", dir=resolved_m9.parent))
    try:
        staged_report = stage_dir / DRIFT_REPORT_FILENAME
        staged_report.write_text(json.dumps(report, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")
        report_sha = compute_sha256(staged_report)

        manifest = {
            "milestone": "M9",
            "generated_at_utc": datetime.now(timezone.utc).isoformat(),
            "dataset_sha256": dataset_sha,
            "model_sha256": rf_sha,
            "policy_version": str(policy["policy_version"]),
            "policy_sha256": policy_sha,
            "artifact_sha256": {
                DRIFT_REPORT_FILENAME: report_sha,
            },
            "security_note": (
                "Checksums verify local integrity, not cryptographic authenticity. "
                "Bundle publication uses exception-based backup/rollback, not crash-safe atomicity."
            ),
        }
        staged_manifest = stage_dir / M9_MANIFEST_FILENAME
        staged_manifest.write_text(json.dumps(manifest, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")

        _publish_staged_bundle(
            {
                DRIFT_REPORT_FILENAME: staged_report,
                M9_MANIFEST_FILENAME: staged_manifest,
            },
            resolved_m9,
        )
        return report
    finally:
        shutil.rmtree(stage_dir, ignore_errors=True)


def verify_m9_artifacts(
    artifacts_dir: Path = DEFAULT_M9_ARTIFACTS_DIR,
    *,
    m7_artifacts_dir: Path = DEFAULT_M7_ARTIFACTS_DIR,
    m8_artifacts_dir: Path = DEFAULT_M8_ARTIFACTS_DIR,
    expected_dataset_sha256: str = VERIFIED_ULB_SHA256,
    expected_m6_model_sha256: str | None = M6_EXPECTED_MODEL_SHA256,
    project_root: Path | None = None,
) -> dict[str, object]:
    """Verify drift report checksum and cross-check dataset, model, and policy identities."""
    resolved_root = (project_root if project_root is not None else DEFAULT_PROJECT_ROOT).resolve(strict=False)
    resolved_m9 = validate_m9_artifacts_dir(artifacts_dir, project_root=resolved_root)
    resolved_m7 = m7_artifacts_dir if m7_artifacts_dir.is_absolute() else (resolved_root / m7_artifacts_dir)
    resolved_m8 = m8_artifacts_dir if m8_artifacts_dir.is_absolute() else (resolved_root / m8_artifacts_dir)

    manifest_path = _resolve_m9_file(resolved_m9, M9_MANIFEST_FILENAME, label="manifest", project_root=resolved_root)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    sha_map = manifest.get("artifact_sha256", {})
    if not isinstance(sha_map, dict) or DRIFT_REPORT_FILENAME not in sha_map:
        raise ArtifactIntegrityError(f"M9 manifest missing checksum for '{DRIFT_REPORT_FILENAME}'.")

    report_path = _resolve_m9_file(resolved_m9, DRIFT_REPORT_FILENAME, label="drift report", project_root=resolved_root)
    exp_sha = validate_sha256(sha_map[DRIFT_REPORT_FILENAME])
    act_sha = compute_sha256(report_path)
    if act_sha != exp_sha:
        raise ArtifactIntegrityError(f"M9 drift report checksum mismatch: expected {exp_sha}, got {act_sha}.")

    report = json.loads(report_path.read_text(encoding="utf-8"))
    m7_status = verify_m7_artifacts(
        resolved_m7,
        expected_m6_model_sha256=expected_m6_model_sha256,
        project_root=resolved_root,
    )
    rf_sha = validate_sha256(m7_status["verified_model_sha256"]["random_forest"])  # type: ignore[index]
    policy = load_verified_policy(resolved_m8, expected_model_sha256=rf_sha, project_root=resolved_root)
    policy_sha = compute_sha256(resolved_m8 / POLICY_FILENAME)
    exp_ds_sha = validate_sha256(expected_dataset_sha256)

    for label, actual, expected in (
        ("manifest.dataset_sha256", manifest.get("dataset_sha256"), exp_ds_sha),
        ("manifest.model_sha256", manifest.get("model_sha256"), rf_sha),
        ("manifest.policy_version", manifest.get("policy_version"), str(policy["policy_version"])),
        ("manifest.policy_sha256", manifest.get("policy_sha256"), policy_sha),
        ("report.dataset_sha256", report.get("dataset_sha256"), exp_ds_sha),
        ("report.model_sha256", report.get("model_sha256"), rf_sha),
        ("report.policy_sha256", report.get("policy_sha256"), policy_sha),
        ("report.policy_version", report.get("policy_version"), str(policy["policy_version"])),
    ):
        if actual != expected:
            raise ArtifactIntegrityError(f"M9 identity mismatch on {label}: expected {expected!r}, got {actual!r}.")

    return {
        "status": "verified",
        "artifacts_dir": resolved_m9.as_posix(),
        "verified_sha256": {DRIFT_REPORT_FILENAME: act_sha},
        "dataset_sha256": exp_ds_sha,
        "model_sha256": rf_sha,
        "policy_sha256": policy_sha,
        "policy_version": str(policy["policy_version"]),
    }


def _format_drift_summary(report: dict[str, object]) -> str:
    lines = [
        f"DataStack M9 Historical Drift Summary ({report['computation_duration_seconds']:.2f}s, schema {report['schema_version']})",
        f"  Dataset SHA-256: {report['dataset_sha256']}",
        f"  Model SHA-256:   {report['model_sha256']} | Policy: {report['policy_version']}",
    ]
    for w in report["windows"]:  # type: ignore[union-attr]
        sc = w["summary_counts"]
        sd = w["score_drift"]
        rt = w["risk_tier_distribution"]
        lines.append(
            f"  - {w['window_id']} (rows {w['source_row_start']}-{w['source_row_end']}, n={w['sample_count']}): "
            f"PSI stable={sc['psi_stable_features']} warn={sc['psi_warning_features']} sig={sc['psi_significant_features']} "
            f"| score_PSI={sd['psi']['psi']:.4f} | alerts={rt['combined_alert_count']} ({rt['combined_alerts_per_1000']:.2f}/1000)"
        )
    return "\n".join(lines)


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="datastack.ml_lifecycle",
        description="M9 MLflow tracking, model registry lifecycle, recovery, and historical drift CLI.",
    )
    parser.add_argument(
        "command",
        choices=(
            "import-tracking",
            "verify-tracking",
            "register-models",
            "verify-registry",
            "list-registry",
            "show-champion",
            "promote",
            "rollback",
            "recover",
            "history",
            "reconcile",
            "drift-report",
            "drift-summary",
            "verify-artifacts",
        ),
    )
    parser.add_argument("--tracking-uri", default=None)
    parser.add_argument("--model-name", default=SUPERVISED_MODEL_NAME)
    parser.add_argument("--version", default=None)
    parser.add_argument("--operation-id", default=None)
    parser.add_argument("--operator", default="local_operator")
    parser.add_argument("--reason", default="")
    parser.add_argument("--approved", action="store_true")
    parser.add_argument("--window-size", type=int, default=DEFAULT_WINDOW_SIZE)
    parser.add_argument("--format", choices=("human", "json"), default="human")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        uri = validate_tracking_uri(
            args.tracking_uri or get_default_tracking_uri(DEFAULT_PROJECT_ROOT),
            project_root=DEFAULT_PROJECT_ROOT,
        )
        if args.command == "import-tracking":
            res = import_historical_runs(tracking_uri=uri)
            _safe_write_stream(json.dumps(res, indent=2, ensure_ascii=True), sys.stdout)
            return 0
        if args.command == "verify-tracking":
            res = verify_tracking_imports(tracking_uri=uri)
            _safe_write_stream(json.dumps(res, indent=2, ensure_ascii=True), sys.stdout)
            return 0
        if args.command == "register-models":
            df, sha = load_and_validate_dataset(DEFAULT_DATASET_PATH, expected_sha256=VERIFIED_ULB_SHA256)
            splits = split_chronological_70_15_15(df, dataset_sha256=sha)
            verify_expected_m6_split(splits)
            res = register_verified_models(
                X_val_sample=splits.validation.iloc[:32],
                tracking_uri=uri,
                operator=args.operator,
            )
            _safe_write_stream(json.dumps(res, indent=2, ensure_ascii=True), sys.stdout)
            return 0
        if args.command == "verify-registry":
            models = list_registered_models(tracking_uri=uri)
            verified = []
            for item in models:
                entry = verify_registered_version_integrity(
                    model_name=str(item["registered_model"]),
                    version=str(item["version"]),
                    tracking_uri=uri,
                )
                verified.append(
                    {
                        "registered_model": item["registered_model"],
                        "version": item["version"],
                        "model_family": entry["model_family"],
                        "signature_interface": entry["signature_interface"],
                        "source_artifact_sha256": entry["source_artifact_sha256"],
                    }
                )
            _safe_write_stream(json.dumps({"status": "verified", "versions": verified}, indent=2, ensure_ascii=True), sys.stdout)
            return 0
        if args.command == "list-registry":
            res = list_registered_models(tracking_uri=uri)
            _safe_write_stream(json.dumps(res, indent=2, ensure_ascii=True), sys.stdout)
            return 0
        if args.command == "show-champion":
            res = get_current_champion(tracking_uri=uri, model_name=args.model_name)
            _safe_write_stream(json.dumps(res, indent=2, ensure_ascii=True), sys.stdout)
            return 0
        if args.command in ("promote", "rollback"):
            if not args.version:
                raise ValueError("--version is required for promote/rollback.")
            policy = load_verified_policy(DEFAULT_M8_ARTIFACTS_DIR, project_root=DEFAULT_PROJECT_ROOT)
            pol_sha = compute_sha256(DEFAULT_PROJECT_ROOT / DEFAULT_M8_ARTIFACTS_DIR / POLICY_FILENAME)
            res = promote_model_version(
                model_name=args.model_name,
                target_version=args.version,
                tracking_uri=uri,
                policy=policy,
                policy_sha256=pol_sha,
                operator=args.operator,
                reason=args.reason,
                approved=args.approved,
                action="PROMOTE" if args.command == "promote" else "ROLLBACK",
            )
            _safe_write_stream(json.dumps(res, indent=2, ensure_ascii=True), sys.stdout)
            return 0
        if args.command == "recover":
            if not args.operation_id:
                raise ValueError("--operation-id is required for recover.")
            res = recover_pending_operation(
                operation_id=args.operation_id,
                tracking_uri=uri,
                model_name=args.model_name,
                operator=args.operator,
                reason=args.reason,
                approved=args.approved,
            )
            _safe_write_stream(json.dumps(res, indent=2, ensure_ascii=True), sys.stdout)
            return 0
        if args.command == "history":
            res = read_audit_history(project_root=DEFAULT_PROJECT_ROOT)
            _safe_write_stream(json.dumps(res, indent=2, ensure_ascii=True), sys.stdout)
            return 0
        if args.command == "reconcile":
            res = reconcile_lifecycle_state(tracking_uri=uri, model_name=args.model_name)
            _safe_write_stream(json.dumps(res, indent=2, ensure_ascii=True), sys.stdout)
            return 0 if res["reconciled"] else 1
        if args.command == "drift-report":
            report = build_and_publish_drift_report(window_size=args.window_size)
            out = json.dumps(report, indent=2, ensure_ascii=True) if args.format == "json" else _format_drift_summary(report)
            _safe_write_stream(out, sys.stdout)
            return 0
        if args.command == "drift-summary":
            # Verify integrity and cross-identities BEFORE displaying report contents.
            verify_m9_artifacts()
            rpath = _resolve_m9_file(
                DEFAULT_PROJECT_ROOT / DEFAULT_M9_ARTIFACTS_DIR,
                DRIFT_REPORT_FILENAME,
                label="drift report",
                project_root=DEFAULT_PROJECT_ROOT,
            )
            report = json.loads(rpath.read_text(encoding="utf-8"))
            out = json.dumps(report, indent=2, ensure_ascii=True) if args.format == "json" else _format_drift_summary(report)
            _safe_write_stream(out, sys.stdout)
            return 0
        status = verify_m9_artifacts()
        _safe_write_stream(json.dumps(status, indent=2, ensure_ascii=True), sys.stdout)
        return 0
    except Exception as exc:
        _safe_write_stream(f"Error ({type(exc).__name__}): {sanitize_error_message(exc)}", sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
