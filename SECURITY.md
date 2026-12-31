# Security Policy (`SECURITY.md`)

## Scope and Security Posture

DataStack is a local-first portfolio and research engineering system for historical financial fraud intelligence and data reliability. It is **not** certified under PCI DSS, does **not** connect to live payment networks, and executes **no** financial actions (no charges, transfers, account freezes, or payment blocks).

---

## Security Controls by Boundary

### 1. Dataset Sourcing & Local Storage
- Acquire datasets only through authorized channels with explicit license verification ([DATA_LICENSES.md](DATA_LICENSES.md)).
- Verify local raw file integrity via SHA-256 checksums (`datastack.manifest`).
- Keep raw and derived datasets strictly out of Git (`.gitignore`).
- Never collect or store PANs, CVVs, PINs, bank credentials, or real customer PII.

### 2. Ingestion & Validation (M1+)
- Allowlist expected local dataset paths and reject path-unexpected malformed CSV structures.
- Enforce strict UTF-8 decoding, exact header validation, finite numeric parsing (`NaN`/`inf` rejected), and binary label validation (`0`/`1`).
- Future M2+ streaming ingestion will isolate invalid/poison records into a dedicated quarantine/dead-letter path with bounded payload limits.

### 3. Secrets & Credentials
- Never commit `.env` files, API tokens, Kaggle credentials (`kaggle.json`), private keys, certificates, or database passwords.
- PostgreSQL credentials are read exclusively from environment variables (`.env.example` committed as template; local `.env` ignored by `.gitignore`) and redacted from `DatabaseConfig.__repr__` and connection error messages.
- Database host port is bound strictly to loopback (`127.0.0.1:5433`).
- All SQL queries in `datastack/db.py` use parameterized execution (`%s` placeholders) and strict identifier validation for isolated schemas; `sanitize_db_error` strips credentials and omits raw `DETAIL:` lines containing bound row values.
- **Local Development Limitation:** Docker's initial `POSTGRES_USER` holds elevated initialization-user (superuser) privileges in the local development container; scoped least-privilege runtime/read-only DB roles should be added before any shared or production-like deployment.
- Never print secrets in logs, exception tracebacks, or manifest outputs.

### 4. Future Milestone Controls (Proposed M4–M13)
- **Transport & Storage:** Private Docker network boundaries, parameterized SQL queries, scoped database roles, and idempotent writes.
- **ML Artifact Safety:** Load only trusted, versioned model artifacts from the controlled gitignored `artifacts/` directory; checksum validation (`validate_sha256`) verifies file integrity against metadata, not cryptographic authenticity when metadata itself is untrusted. Never deserialize untrusted uploaded pickle/joblib files. Local MLflow (`127.0.0.1:5000`, SQLite backend under gitignored `artifacts/m9/mlflow/`) has no external network exposure and no authentication bypass claims; `skops_trusted_types=["sklearn.tree._tree.Tree"]` is restricted strictly to locally verified Random Forest and Isolation Forest models. Keep ground-truth `Class` isolated from online inference inputs.
- **API Security (M10 Local Demonstration Boundary):** `datastack.api` binds by default to `127.0.0.1:8000`, requires `X-API-Key` (`>= 32` non-whitespace characters, validated via `hmac.compare_digest`, fail-closed `503` if missing/weak/placeholder), disables `/docs`, `/redoc`, and `/openapi.json` by default (`DATASTACK_ENABLE_DOCS=false`), rejects wildcard `*` CORS origins, enforces `MaxBodySizeMiddleware` (`413` before JSON parsing, default `65536` bytes), bounds concurrent inference via `BoundedSemaphore`, and uses read-only PostgreSQL transactions (`SET TRANSACTION READ ONLY`) over `psycopg_pool.ConnectionPool`. **Limitations:** Single static `X-API-Key` is a local portfolio boundary (no multi-role RBAC/IAM, no TLS termination inside Uvicorn, no distributed rate limiting); reverse-proxy TLS, per-role tokens, and external rate limiting are required outside local development.
- **Frontend Local Proxy Security (M11 Local Development Boundary):** The Vite development proxy (`frontend/server/proxy.ts`) binds strictly to loopback (`127.0.0.1:5173`), validates `DATASTACK_BACKEND_URL` as loopback-only without embedded credentials, validates `Host`/`Origin` headers, enforces an explicit allowlist of required API paths, HTTP methods, and query parameters (`403`/`405` otherwise; blocks traversal), strips client-supplied `X-API-Key`/`Authorization`/`Cookie`, injects the server-side `DATASTACK_API_KEY` only for protected routes, fails closed (`503`) if missing/weak, and keeps all secrets out of `VITE_*` variables and browser bundles. **Limitations:** Local trusted development proxy only (not a public gateway, no TLS termination, no end-user RBAC/IAM); production hardening belongs to M13.
- **Monitoring & Observability Boundaries (M12):** `GET /metrics` is protected by constant-time `X-API-Key` or `Authorization: Bearer $DATASTACK_METRICS_TOKEN` (`503` fail-closed if unconfigured). Prometheus (`127.0.0.1:9090`) authenticates to `datastack-api` via `authorization.credentials_file` (`/etc/prometheus/secrets/metrics_token`), mounted read-only from the gitignored local file `monitoring/prometheus/secrets/metrics_token`. Grafana (`127.0.0.1:3000`, `GF_USERS_ALLOW_SIGN_UP=false`, `GF_AUTH_ANONYMOUS_ENABLED=false`, env-required credentials) and the host exporter (`127.0.0.1:9101`) bind strictly to loopback. Structured JSON logs (`datastack.logging_utils`) write to `stderr` and redact DSN passwords, API keys, and bearer tokens while never logging full transaction payloads or raw dataset rows.
- **Future CI/CD & Hardening (M13):** Production reverse-proxy TLS, dependency/vulnerability/secret/container scanning, and SBOM verification.

---

## Reporting Security Issues

This is a private personal engineering repository. If you discover a leaked credential, accidental dataset commit, or vulnerability:
1. Do not push additional commits containing the sensitive artifact.
2. Rotate any exposed credential immediately.
3. Open a private issue or contact the repository owner directly via GitHub (`thekartikingle/DataStack`).
