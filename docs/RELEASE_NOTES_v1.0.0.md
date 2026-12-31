# DataStack `v1.0.0` Release Notes (DRAFT — Not Tagged or Published)

> **Status:** DRAFT — **All 14 development milestones completed (`14/14 — 100%`)** and M14 mentor-approved. Final GitHub Actions verification and `v1.0.0` publication remain pending; no Git tag, release, or external publication has been created.

## Summary

DataStack is a local-first, standalone Financial Fraud & Risk Intelligence Platform built with data reliability, explainability, lifecycle governance, security hardening, and observability across 14 milestones.

### Key Highlights (All Measured on Genuine ULB / Worldline Historical Data)
- **Data Reliability (M1–M3):** Standard-library dataset manifest, SHA-256 checksum provenance (`76274b69...`), typed immutable contracts, deterministic `event_id` (`SHA-256(dataset_sha:row:source_row_id)`), strict label isolation, streaming audit (`284,807` valid, `0` rejected), and monotonic-clock historical replay.
- **Streaming & Persistence (M4–M5):** Single-node KRaft Kafka `3.9.0` (`datastack.transactions.v1`, 3 partitions, RF=1) with idempotent producer and fail-fast manual-commit consumer persisting into PostgreSQL `16.6-alpine` before synchronous Kafka offset commits. Separate `transaction_labels` table and composite FK lineage across 3 versioned SQL migrations.
- **ML, Explainability & Lifecycle (M6–M9):** Chronological 70/15/15 split (`train=199,364`, `val=42,722`, `test=42,721`), train-only preprocessing, 4 evaluated models (`LogisticRegression`, `RandomForest`, `XGBoost`, label-free `IsolationForest`). Validation AP selected `random_forest` (`rf_06`: Val AP `0.876412`, Test AP `0.780262`, Precision `0.8298`, Recall `0.7500`, F1 `0.7879`, CM `42661/8/13/39`). Verified TreeSHAP local/global explainability, versioned validation-only policy `m8-v1.0` (`L=0.059701`, `H=0.145458`, HIGH precision `81.03%`, combined recall `91.07%`, alerts `3.86/1,000`), MLflow `3.19.0` registry (`champion=v2`), and historical validation drift report (`schema 1.1`, `score PSI 0.0418..0.0596`).
- **Serving & Dashboard (M10–M11):** Secure FastAPI backend with immutable startup snapshot, constant-time `X-API-Key`, strict Pydantic v2 validation, read-only `psycopg_pool`, and bounded inference concurrency (`max 4`). React 19 + TypeScript Monospace Blueprint dashboard (9 API-driven pages, bundled JetBrains Mono, strict proxy/Nginx isolation).
- **Observability, Security & CI (M12–M13):** Structured JSON logs, authenticated `/metrics`, Prometheus (`v2.55.1`), Grafana (`11.3.1`), 5 alert rules, controlled recovery verification CLI, digest-pinned non-root multi-stage Docker images (`python:3.11.18-slim` Debian `13.8`, `node:24.24.0-alpine` → `nginx:1.30.9-alpine` Alpine `3.24.4`), least-privilege PostgreSQL roles (`datastack_readonly`, `datastack_ingest`), and SHA-pinned 4-job GitHub Actions CI (`TRIVY_API_EXIT=0`, `TRIVY_FE_EXIT=0`, `Gitleaks` `0`, `npm audit` `0`, `ci_pip_audit.py` `exit 0` with approved 90-day `pillow==13.0.0` exception expiring `2027-03-31`).
- **Benchmarking & Portfolio (M14):** Reproducible local benchmarking CLI (`datastack.benchmarks`), ML/SHAP (`batch_1000` `7,590.6–7,805.1 rps`) & API/Nginx (`146,400` measured HTTP requests: `128,451` `200`, `120,000` successful `GET`s, `17,948` `503` overload rejections never counted as success, `1` timeout; direct `/health` `169.6–406.1 rps`) & isolated Kafka/PG (`1,000 × 3` fresh + replay; `public` table counts `100/100/215` unchanged; `10k`/`50k` unexecuted), 8 Mermaid architecture diagrams, 60s demo script, portfolio materials, and updated recruiter-ready `README.md`.
- **Final Local Verification:** **`224 passed, 2 skipped, 4 warnings in 178.87s`** backend (`pytest`), **`13 passed`** frontend (`vitest`), **`237` total passing tests**, **`pip check` clean**.

### Known Limitations (Explicitly Disclosed)
- Historical replay of anonymized PCA features — **not** live bank/card-network integration.
- Uncalibrated model scores; advisory review tiers only (never executes or blocks real payments).
- At-least-once Kafka delivery with idempotent PostgreSQL persistence — **not** exactly-once delivery.
- Single-node local Docker Compose infrastructure (no HA, no TLS inside containers, single static API key).
- **Not production-security-cleared:** `datastack-api:local` retains `54` unfixed Debian 13 OS HIGH findings (`0` fixable, `0` CRITICAL); all 4 local infrastructure images carry documented CVEs awaiting separate upgrade approval; `pillow==13.0.0` exception expires `2027-03-31`.
- Trivy AWS EC2 Rego policy parsing limitation noted in remote CI environment.

### Pre-Release Checklist (Manual Operator Approval Required)
- [x] Final mentor approval of M14 benchmarks, docs, and test suite (`237` total passing tests; `pip check` clean).
- [ ] Final GitHub Actions verification on the M14 closure commit.
- [ ] Verify `git status` contains zero datasets, `.env`, `artifacts/`, `outputs/`, or secrets.
- [ ] Confirm dataset licensing review before publishing any screenshots or derived tables.
- [ ] Re-verify `pillow==13.0.0` exception expiry (`2027-03-31`) prior to release.
- [ ] Obtain explicit operator approval before `git commit`, `git push`, or `git tag v1.0.0`.

---

## Dataset Attribution & License Scope

Aggregate results referenced in these release notes derive from the **ULB / Worldline Credit Card Fraud Detection** dataset ([Kaggle source](https://www.kaggle.com/datasets/mlg-ulb/creditcardfraud)) by the Machine Learning Group, Université Libre de Bruxelles (ULB) and Worldline, made available under [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/) (database) and [DbCL 1.0](https://opendatacommons.org/licenses/dbcl/1-0/) (contents).

Original DataStack source code and documentation are licensed under **Apache-2.0** ([LICENSE](../LICENSE)), which does **not** apply to the third-party dataset. Raw datasets, derived data, model artifacts, and raw benchmark reports are excluded from Git and release assets; see [DATA_LICENSES.md](../DATA_LICENSES.md) for conditional derivative-database obligations.
