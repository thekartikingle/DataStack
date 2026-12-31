"""Focused M13 security, containerization, proxy, DB-role, and CI configuration tests."""

from __future__ import annotations

import urllib.request
from pathlib import Path
from unittest.mock import MagicMock, patch

import yaml

from datastack.recovery_verify import _NoRedirectHandler, probe_api_readiness_and_transactions


def test_recovery_http_client_disables_system_proxies():
    fake_ready = MagicMock()
    fake_ready.status = 200
    fake_ready.read.return_value = b'{"status":"ready","serving_ready":true,"database_ready":true}'
    fake_ready.__enter__.return_value = fake_ready
    fake_ready.__exit__.return_value = False
    fake_opener = MagicMock()
    fake_opener.open.return_value = fake_ready

    with patch("datastack.recovery_verify.urllib.request.build_opener", return_value=fake_opener) as mock_build:
        res = probe_api_readiness_and_transactions("http://127.0.0.1:8000", api_key="a" * 40)

    assert res["ready_ok"] is True
    handlers = mock_build.call_args.args
    assert any(isinstance(h, urllib.request.ProxyHandler) and h.proxies == {} for h in handlers)
    assert any(isinstance(h, _NoRedirectHandler) for h in handlers)


def test_backend_and_frontend_dockerfiles_hardening():
    req_lock = Path("requirements.lock").read_text(encoding="utf-8")
    req_dev_lock = Path("requirements-dev.lock").read_text(encoding="utf-8")
    assert 'pywin32==312; sys_platform == "win32"' in req_lock
    assert 'pywin32==312; sys_platform == "win32"' in req_dev_lock

    backend = Path("Dockerfile.backend").read_text(encoding="utf-8")
    assert "FROM python:3.11.18-slim@sha256:460ebf263e489b10d56154d7e3f4380623a3dbbb28c1c71d49a0a9766864801d AS builder" in backend
    assert "FROM python:3.11.18-slim@sha256:460ebf263e489b10d56154d7e3f4380623a3dbbb28c1c71d49a0a9766864801d AS runtime" in backend
    assert "apt-get upgrade -y" in backend
    assert "setuptools*" in backend
    assert "wheel*" in backend
    assert "__pycache__" in backend
    assert "*.pyc" in backend
    assert "libgomp1" in backend
    assert "USER datastack" in backend
    assert "HEALTHCHECK" in backend
    assert "COPY requirements.lock" in backend
    assert "COPY data/" not in backend
    assert "COPY artifacts/" not in backend

    frontend = Path("frontend/Dockerfile").read_text(encoding="utf-8")
    assert "FROM node:24.24.0-alpine@sha256:deb5d6677935319519001805859a80efb24b45a7e9e291f574809f3b938eba6f AS builder" in frontend
    assert "FROM nginx:1.30.9-alpine@sha256:83cc137be6094da4a311e2882a048eb15d463ff06250f4c05dd611d27468bdce AS runtime" in frontend
    assert "apk upgrade --no-cache" in frontend
    assert "npm ci" in frontend
    assert "USER nginx" in frontend
    assert "HEALTHCHECK" in frontend

    nginx_conf = Path("frontend/nginx/default.conf.template").read_text(encoding="utf-8")
    assert 'location ~ "^/api/v1/transactions/[0-9a-fA-F]{64}$"' in nginx_conf
    assert "server_tokens off;" in nginx_conf
    assert "autoindex off;" in nginx_conf
    assert "client_max_body_size 64k;" in nginx_conf
    assert 'proxy_set_header Authorization "";' in nginx_conf
    assert 'proxy_set_header Cookie "";' in nginx_conf
    assert 'proxy_set_header X-API-Key "${DATASTACK_API_KEY}";' in nginx_conf
    assert "return 403" in nginx_conf
    assert "X-Content-Type-Options" in nginx_conf
    assert "X-Frame-Options" in nginx_conf
    assert "Content-Security-Policy" in nginx_conf

    entrypoint = Path("frontend/nginx/entrypoint.sh").read_text(encoding="utf-8")
    assert "DATASTACK_API_KEY" in entrypoint
    assert "replace_with_" in entrypoint
    assert "DATASTACK_BACKEND_URL" in entrypoint
    assert "nginx -t" in entrypoint
    assert "exit 1" in entrypoint


def test_compose_security_and_loopback_bindings():
    compose = yaml.safe_load(Path("docker-compose.yml").read_text(encoding="utf-8"))
    services = compose["services"]
    for name in ("kafka", "postgres", "prometheus", "grafana", "api", "frontend", "exporter"):
        svc = services[name]
        for port in svc.get("ports", []):
            assert str(port).startswith("127.0.0.1:"), f"{name} port must bind to loopback: {port}"
        for vol in svc.get("volumes", []):
            assert "docker.sock" not in str(vol), f"{name} must not mount Docker socket"

    for name in ("api", "frontend", "exporter"):
        svc = services[name]
        assert "app" in svc["profiles"]
        assert "no-new-privileges:true" in svc.get("security_opt", [])
        assert "mem_limit" in svc
        assert "cpus" in svc


def test_least_privilege_sql_and_ci_workflow():
    sql = Path("migrations/003_least_privilege_roles.sql").read_text(encoding="utf-8")
    sql_statements = "\n".join(line for line in sql.splitlines() if not line.lstrip().startswith("--"))
    assert "CREATE ROLE datastack_readonly" in sql_statements
    assert "CREATE ROLE datastack_ingest" in sql_statements
    assert "GRANT SELECT ON TABLE" in sql_statements
    assert "DROP TABLE" not in sql_statements
    assert "TRUNCATE" not in sql_statements
    assert "DELETE FROM" not in sql_statements

    ci = yaml.safe_load(Path(".github/workflows/ci.yml").read_text(encoding="utf-8"))
    assert ci["permissions"] == {"contents": "read"}
    for job_name, job in ci["jobs"].items():
        assert "timeout-minutes" in job, f"{job_name} missing timeout-minutes"


def test_ci_pip_audit_pillow_exception_enforcement():
    from datetime import date
    from scripts.ci_pip_audit import evaluate_audit_report

    base_report = {
        "dependencies": [
            {
                "name": "pillow",
                "version": "13.0.0",
                "vulns": [
                    {
                        "id": "GHSA-rr9w-vmjp-9cg9",
                        "aliases": ["CVE-2026-137940"],
                        "fix_versions": [],
                    }
                ],
            }
        ]
    }
    # Accepted inside approved 90-day window (2026-12-31..2027-03-31)
    ok = evaluate_audit_report(base_report, today_utc=date(2026, 12, 31))
    assert ok["passed"] is True
    assert ok["unfiltered_count"] == 1
    assert ok["accepted_exceptions_count"] == 1
    assert ok["blocking_count"] == 0

    ok_last_day = evaluate_audit_report(base_report, today_utc=date(2027, 3, 31))
    assert ok_last_day["passed"] is True

    # Fails closed when expired
    expired = evaluate_audit_report(base_report, today_utc=date(2027, 4, 1))
    assert expired["passed"] is False
    assert "exception_expired" in expired["blocking_findings"][0]["reason"]

    # Fails closed when package version changes
    wrong_ver = {
        "dependencies": [
            {
                "name": "pillow",
                "version": "13.0.1",
                "vulns": base_report["dependencies"][0]["vulns"],
            }
        ]
    }
    ver_res = evaluate_audit_report(wrong_ver, today_utc=date(2027, 1, 10))
    assert ver_res["passed"] is False
    assert "version_mismatch" in ver_res["blocking_findings"][0]["reason"]

    # Fails closed when upstream fix becomes available
    with_fix = {
        "dependencies": [
            {
                "name": "pillow",
                "version": "13.0.0",
                "vulns": [
                    {
                        "id": "GHSA-rr9w-vmjp-9cg9",
                        "aliases": ["CVE-2026-137940"],
                        "fix_versions": ["13.0.1"],
                    }
                ],
            }
        ]
    }
    fix_res = evaluate_audit_report(with_fix, today_utc=date(2027, 1, 10))
    assert fix_res["passed"] is False
    assert "upstream_fix_available" in fix_res["blocking_findings"][0]["reason"]

    # Fails closed on any other vulnerability
    extra_vuln = {
        "dependencies": [
            *base_report["dependencies"],
            {
                "name": "requests",
                "version": "2.34.2",
                "vulns": [{"id": "GHSA-0000-0000-0001", "aliases": [], "fix_versions": ["2.35.0"]}],
            },
        ]
    }
    extra_res = evaluate_audit_report(extra_vuln, today_utc=date(2027, 1, 10))
    assert extra_res["passed"] is False
    assert extra_res["blocking_count"] == 1
    assert extra_res["blocking_findings"][0]["package"] == "requests"


def test_ci_pip_audit_fail_closed_validation():
    import pytest
    from datetime import date
    from scripts.ci_pip_audit import evaluate_audit_report, validate_exit_code_consistency

    # Unexpected exit codes fail closed
    for bad_code in (-1, 2, 127):
        with pytest.raises(ValueError, match="Unexpected pip-audit exit code"):
            validate_exit_code_consistency(bad_code, 0)

    # Exit status / findings mismatches fail closed
    with pytest.raises(ValueError, match="Inconsistent pip-audit state"):
        validate_exit_code_consistency(0, 1)
    with pytest.raises(ValueError, match="Inconsistent pip-audit state"):
        validate_exit_code_consistency(1, 0)
    validate_exit_code_consistency(0, 0)
    validate_exit_code_consistency(1, 1)

    # Skipped dependency fails closed
    with pytest.raises(ValueError, match="Skipped dependency"):
        evaluate_audit_report(
            {"dependencies": [{"name": "pillow", "version": "13.0.0", "skip_reason": "uninstalled"}]},
            today_utc=date(2027, 1, 10),
        )

    # Missing / invalid vulns list fails closed
    for bad_dep in (
        {"name": "pillow", "version": "13.0.0"},
        {"name": "pillow", "version": "13.0.0", "vulns": None},
        {"name": "pillow", "version": "13.0.0", "vulns": "none"},
    ):
        with pytest.raises(ValueError):
            evaluate_audit_report({"dependencies": [bad_dep]}, today_utc=date(2027, 1, 10))

    # Malformed required fields fail closed
    for bad_report in (
        [],
        {},
        {"dependencies": [{"name": "", "version": "1.0.0", "vulns": []}]},
        {"dependencies": [{"name": "pkg", "version": "", "vulns": []}]},
        {"dependencies": [{"name": "pkg", "version": "1.0.0", "vulns": [{"id": ""}]}]},
        {"dependencies": [{"name": "pkg", "version": "1.0.0", "vulns": [{"id": "GHSA-1", "aliases": "bad"}]}]},
        {"dependencies": [{"name": "pkg", "version": "1.0.0", "vulns": [{"id": "GHSA-1", "fix_versions": [123]}]}]},
    ):
        with pytest.raises(ValueError):
            evaluate_audit_report(bad_report, today_utc=date(2027, 1, 10))  # type: ignore[arg-type]
