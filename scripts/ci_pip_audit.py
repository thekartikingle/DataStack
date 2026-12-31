"""Enforceable CI pip-audit runner with approved time-limited exception (M13).

Runs ``pip-audit -r requirements.lock --no-deps --disable-pip -f json``,
prints the complete unfiltered vulnerability summary for transparency, and
fails closed on:
- any exception past its expiry date (UTC),
- any non-empty ``fix_versions`` (upstream fix available -> requires review),
- any package version mismatch against the exact approved version,
- any unapproved vulnerability in any package, or
- malformed/unreadable pip-audit output.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class ApprovedException:
    package: str
    version: str
    advisory_id: str
    aliases: frozenset[str]
    approval_date: date
    expiry_date: date
    rationale: str


APPROVED_EXCEPTIONS: tuple[ApprovedException, ...] = (
    ApprovedException(
        package="pillow",
        version="13.0.0",
        advisory_id="GHSA-rr9w-vmjp-9cg9",
        aliases=frozenset({"CVE-2026-137940"}),
        approval_date=date(2026, 12, 31),
        expiry_date=date(2027, 3, 31),
        rationale=(
            "Transitive dependency of matplotlib==3.11.2 with no upstream fix "
            "available at approval (latest PyPI release 13.0.0). DataStack exposes "
            "no image, TIFF, or ImageMath code paths."
        ),
    ),
)

MAX_EXCEPTION_DAYS = 90


def _validate_exception_definitions(exceptions: tuple[ApprovedException, ...]) -> None:
    for exc in exceptions:
        span = (exc.expiry_date - exc.approval_date).days
        if span <= 0 or span > MAX_EXCEPTION_DAYS:
            raise ValueError(
                f"Exception {exc.advisory_id} duration ({span} days) exceeds max {MAX_EXCEPTION_DAYS} days."
            )


def evaluate_audit_report(
    report: dict[str, Any],
    *,
    today_utc: date | None = None,
    exceptions: tuple[ApprovedException, ...] = APPROVED_EXCEPTIONS,
) -> dict[str, Any]:
    """Evaluate parsed pip-audit JSON against exact approved time-limited exceptions."""
    _validate_exception_definitions(exceptions)
    today = today_utc if today_utc is not None else datetime.now(timezone.utc).date()

    if not isinstance(report, dict):
        raise ValueError("pip-audit JSON report must be an object.")
    deps = report.get("dependencies")
    if not isinstance(deps, list):
        raise ValueError("pip-audit JSON missing 'dependencies' list.")

    unfiltered: list[dict[str, Any]] = []
    accepted: list[dict[str, Any]] = []
    blocking: list[dict[str, Any]] = []

    for dep in deps:
        if not isinstance(dep, dict):
            raise ValueError("Malformed dependency entry in pip-audit JSON.")
        if dep.get("skip_reason") or dep.get("skipped"):
            raise ValueError(
                f"Skipped dependency entry in pip-audit JSON: {dep.get('name')!r} "
                f"(reason={dep.get('skip_reason')!r})."
            )
        raw_name = dep.get("name")
        raw_version = dep.get("version")
        if not isinstance(raw_name, str) or not raw_name.strip():
            raise ValueError("Dependency entry missing valid non-empty 'name'.")
        if not isinstance(raw_version, str) or not raw_version.strip():
            raise ValueError(f"Dependency '{raw_name}' missing valid non-empty 'version'.")
        pkg = raw_name.strip().lower()
        version = raw_version.strip()
        if "vulns" not in dep:
            raise ValueError(f"Dependency '{pkg}' missing required 'vulns' list.")
        vulns = dep["vulns"]
        if not isinstance(vulns, list):
            raise ValueError(f"Malformed vulns list for package '{pkg}'.")
        for vuln in vulns:
            if not isinstance(vuln, dict):
                raise ValueError(f"Malformed vuln entry for package '{pkg}'.")
            raw_id = vuln.get("id")
            if not isinstance(raw_id, str) or not raw_id.strip():
                raise ValueError(f"Vulnerability entry for '{pkg}' missing valid non-empty 'id'.")
            vuln_id = raw_id.strip()
            raw_aliases = vuln.get("aliases", [])
            if not isinstance(raw_aliases, list) or not all(isinstance(a, str) for a in raw_aliases):
                raise ValueError(f"Malformed 'aliases' list for vulnerability '{vuln_id}' in '{pkg}'.")
            aliases = {a.strip() for a in raw_aliases if a.strip()}
            raw_fixes = vuln.get("fix_versions", [])
            if not isinstance(raw_fixes, list) or not all(isinstance(fv, str) for fv in raw_fixes):
                raise ValueError(f"Malformed 'fix_versions' list for vulnerability '{vuln_id}' in '{pkg}'.")
            fix_versions = [fv.strip() for fv in raw_fixes if fv.strip()]
            record = {
                "package": pkg,
                "version": version,
                "id": vuln_id,
                "aliases": sorted(aliases),
                "fix_versions": fix_versions,
            }
            unfiltered.append(record)

            match = None
            for exc in exceptions:
                if pkg == exc.package.lower() and (vuln_id == exc.advisory_id or exc.advisory_id in aliases):
                    match = exc
                    break

            if match is None:
                blocking.append({**record, "reason": "no_approved_exception"})
            elif today > match.expiry_date:
                blocking.append({
                    **record,
                    "reason": f"exception_expired_on_{match.expiry_date.isoformat()}",
                })
            elif today < match.approval_date:
                blocking.append({
                    **record,
                    "reason": f"exception_not_yet_active_before_{match.approval_date.isoformat()}",
                })
            elif version != match.version:
                blocking.append({
                    **record,
                    "reason": f"version_mismatch_expected_{match.version}_got_{version}",
                })
            elif fix_versions:
                blocking.append({
                    **record,
                    "reason": f"upstream_fix_available_requires_review_{','.join(fix_versions)}",
                })
            else:
                accepted.append({
                    **record,
                    "approval_date": match.approval_date.isoformat(),
                    "expiry_date": match.expiry_date.isoformat(),
                    "rationale": match.rationale,
                })

    return {
        "evaluated_date_utc": today.isoformat(),
        "unfiltered_count": len(unfiltered),
        "unfiltered_findings": unfiltered,
        "accepted_exceptions_count": len(accepted),
        "accepted_exceptions": accepted,
        "blocking_count": len(blocking),
        "blocking_findings": blocking,
        "passed": len(blocking) == 0,
    }


def validate_exit_code_consistency(raw_exit: int, unfiltered_count: int) -> None:
    """Fail closed on unexpected pip-audit exit codes or exit/finding mismatches."""
    if raw_exit not in (0, 1):
        raise ValueError(f"Unexpected pip-audit exit code: {raw_exit} (expected 0 or 1).")
    if raw_exit == 0 and unfiltered_count > 0:
        raise ValueError(
            f"Inconsistent pip-audit state: exit code 0 but {unfiltered_count} vulnerability finding(s) reported."
        )
    if raw_exit == 1 and unfiltered_count == 0:
        raise ValueError(
            "Inconsistent pip-audit state: exit code 1 but 0 vulnerability findings reported."
        )


def _run_pip_audit(lock_file: Path) -> tuple[int, dict[str, Any]]:
    proc = subprocess.run(
        [
            sys.executable, "-m", "pip_audit",
            "-r", str(lock_file),
            "--no-deps",
            "--disable-pip",
            "-f", "json",
        ],
        capture_output=True,
        text=True,
    )
    if proc.returncode not in (0, 1):
        raise RuntimeError(f"Unexpected pip-audit exit code: {proc.returncode}: {proc.stderr[:400]}")
    raw = proc.stdout.strip()
    start = raw.find("{")
    if start == -1:
        raise RuntimeError(f"pip-audit produced no JSON output (exit={proc.returncode}): {proc.stderr[:400]}")
    return proc.returncode, json.loads(raw[start:])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run pip-audit with approved time-limited exceptions.")
    parser.add_argument("--requirements", type=Path, default=Path("requirements.lock"))
    parser.add_argument("--audit-json", type=Path, default=None, help="Optional pre-generated pip-audit JSON for testing.")
    args = parser.parse_args(argv)

    try:
        if args.audit_json is not None:
            raw_exit = None
            report = json.loads(args.audit_json.read_text(encoding="utf-8"))
        else:
            raw_exit, report = _run_pip_audit(args.requirements)
        result = evaluate_audit_report(report)
        if raw_exit is not None:
            validate_exit_code_consistency(raw_exit, result["unfiltered_count"])
    except Exception as exc:
        print(json.dumps({"error": str(exc), "passed": False}, indent=2), file=sys.stderr)
        return 1

    result["raw_pip_audit_exit_code"] = raw_exit
    print(json.dumps(result, indent=2))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
