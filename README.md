# DataStack

**Financial Fraud & Risk Intelligence Platform with Data Reliability**

*Designed & Developed by **Kartik Ingle*** · Original code licensed under [Apache-2.0](LICENSE)

> **Project Status:** **All 14 development milestones completed (`14/14 — 100%`)** (M1–M13 commits `4619631`..`01eae46`; M14 mentor approved; final GitHub Actions verification and `v1.0.0` publication pending).
> **Security & Scope Notice:** DataStack is a local-first portfolio system using historical ULB/Worldline dataset replay — **not** live banking software, **not** PCI DSS–certified, and **not** production-security-cleared. All risk tiers are **advisory only** and never execute or block real payments.

---

## Problem Statement

Most fraud-detection portfolio projects stop at a notebook that shuffles time-ordered data, leaks `Class`, celebrates 99.88% accuracy on a 0.17% minority class, and omits ingestion reliability, lifecycle governance, explainability, observability, or container security.

**DataStack** treats fraud intelligence as an end-to-end engineering system: verifying raw provenance, isolating ground-truth labels, persisting streaming events reliably with deterministic identity, comparing models honestly on chronological splits, explaining individual scores with TreeSHAP, enforcing versioned advisory policies, and shipping hardened non-root containers behind CI security gates.

---

## Key Capabilities

- **Verified Data Governance & Contracts (M1–M3):** Standard-library dataset manifest, SHA-256 verification, immutable `TransactionEvent` contracts (`event_id = SHA-256(dataset_sha:row:source_row_id)`), separate `GroundTruthLabel`, streaming quality audit (`284,807` valid, `0` rejected), and monotonic-clock historical replay.
- **At-Least-Once Kafka & Idempotent PostgreSQL Lineage (M4–M5):** Single-node KRaft Kafka (`datastack.transactions.v1`, 3 partitions, RF=1) with idempotent producer and fail-fast manual-commit consumer persisting transactions and Kafka coordinate lineage to PostgreSQL **before** synchronous offset commits.
- **Leak-Free Chronological ML & Model Registry (M6–M9):** 70/15/15 chronological split (`train=199,364`, `val=42,722`, `test=42,721`), train-only preprocessing, 4 evaluated models (`LogisticRegression`, `RandomForest`, `XGBoost`, label-free `IsolationForest`), MLflow `3.19.0` alias-based registry (`champion=random_forest v2`), and historical PSI/KS drift monitoring (`schema 1.1`).
- **Verified Explainability & Advisory Risk Policy (M8):** Exact local and global TreeSHAP (`tree_path_dependent`, `raw` / `predict_proba`, residual `~1.2e-13`) paired with validation-only 3-tier policy `m8-v1.0` (`LOW` / `MEDIUM` / `HIGH`).
- **Hardened Serving, Dashboard & Observability (M10–M13):** FastAPI immutable startup snapshot (`X-API-Key`, strict Pydantic v2, `64 KiB` body cap, bounded concurrency `max=4`, read-only `psycopg_pool`), React 19 + TypeScript Monospace Blueprint dashboard (9 API-driven pages, zero browser secrets), hardened Nginx `1.30.9` reverse proxy, Prometheus/Grafana monitoring with 5 alert rules, digest-pinned non-root containers, least-privilege PostgreSQL roles, and 4-job SHA-pinned GitHub Actions CI.
- **Reproducible Benchmarking & Portfolio Docs (M14):** Standard-library/existing-dep benchmark CLI (`datastack.benchmarks`), Mermaid architecture suite, 60-second demo script, portfolio/interview guide, and draft `v1.0.0` release notes.

---

## Architecture Overview

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for all **8 detailed Mermaid diagrams** (high-level system, Kafka replay flow, PostgreSQL ER schema, ML lifecycle, serving & SHAP, security boundaries, Prometheus/Grafana, and CI/security workflow).

```mermaid
flowchart LR
    CSV["ULB CSV<br/>(284,807 rows)"] --> AUDIT["Quality Audit<br/>& Offline ML"]
    AUDIT --> MLF["MLflow Registry<br/>(champion=RF v2)"]
    CSV --> REPLAY["Historical Replay<br/>(No Class)"] --> KAFKA["Kafka KRaft<br/>3p, RF=1"] --> PERSIST["DB-Before-Offset<br/>Consumer"] --> PG[("PostgreSQL 16<br/>(ro + ingest roles)")]
    MLF -. "Startup verified snapshot" .-> API["FastAPI (non-root)<br/>On-Request Scoring/SHAP"]
    PG -- "SELECT only" --> API
    NGINX["Nginx 1.30.9<br/>React 19 SPA"] -- "Server-side X-API-Key" --> API
    API & EXP["Exporter :9101"] --> PROM["Prometheus :9090"] --> GRAF["Grafana :3000"]
```

> **Clarification:** Automatic streaming inference inside Kafka consumers is **not** implemented. Scoring and TreeSHAP run strictly **on request** via FastAPI.

---

## Technology Stack

| Layer | Technologies (Pinned Local Versions) |
|---|---|
| Data & Replay | Python `3.11`, standard library, `pandas==2.3.3`, `numpy==2.4.6` |
| Streaming & Storage | Apache Kafka `3.9.0` KRaft (`confluent-kafka==2.16.2`), PostgreSQL `16.6-alpine` (`psycopg==3.3.11`, `psycopg-pool==3.3.4`) |
| ML, XAI & MLOps | `scikit-learn==1.9.1`, `xgboost==3.2.0` (CPU), `shap==0.51.0`, `mlflow==3.19.0` (SQLite backend), `joblib==1.6.0` |
| Serving & Security | `fastapi==0.170.5`, `uvicorn==0.58.0`, `pydantic==2.14.4`, Nginx `1.30.9-alpine` (Alpine `3.24.4`) |
| Frontend | React `19.3.1`, TypeScript `7.1.2` (strict), Vite `8.4.6`, Tailwind CSS `4.3.5`, Recharts `3.11.3`, TanStack Query `5.109.0`, JetBrains Mono (`OFL-1.1`) |
| Observability | `prometheus-client==0.27.0`, Prometheus `v2.55.1`, Grafana `11.3.1`, structured redacted JSON logs |
| CI & Security Scanning | GitHub Actions (SHA-pinned), `pytest==9.2.0`, `vitest==5.1.2`, Trivy `0.58.1`, Gitleaks `v8.21.2`, `pip-audit==2.8.0`, `npm audit` |

---

## Genuine Dataset Provenance

- **Dataset:** ULB / Worldline Credit Card Fraud Detection ([Kaggle source](https://www.kaggle.com/datasets/mlg-ulb/creditcardfraud))
- **Attribution:** Machine Learning Group, Université Libre de Bruxelles (ULB), in research collaboration with Worldline.
- **Local Path (gitignored, immutable):** `data/raw/creditcard.csv` (`150,828,752` bytes)
- **Local Reference SHA-256:** `76274b691b16a6c49d3f159c883398e03ccd6d1ee12d9d8ee38f4b4b98551a89` *(local reference identity, not cryptographic publisher authentication)*
- **Measured Counts:** `31` columns; `284,807` rows (`284,315` legitimate, `492` fraud, `0.172749%` prevalence); `1,081` informational duplicate numeric rows (not deduplicated).
- **Licensing:** Database made available under [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/) and contents under [DbCL 1.0](https://opendatacommons.org/licenses/dbcl/1-0/) (reviewed `2026-12-29`). Raw datasets, derived replay outputs, model binaries, and raw reports are kept strictly local (`redistribution_permitted=False` project policy). Aggregate metrics reported in this repository are Produced Works / summaries containing ODbL attribution notice; see [DATA_LICENSES.md](DATA_LICENSES.md) for conditional derivative-database obligations.

---

## Measured Model Performance (Chronological 70/15/15 Split)

Split boundaries: `train=199,364` (`384` fraud), `validation=42,722` (`56` fraud), `test=42,721` (`52` fraud); `0` cross-split exact feature duplicates.

| Model Family | Val AP | Test AP | Test ROC-AUC | Val Max-F1 Thr | Test Precision | Test Recall | Test F1 | Test CM (`TN/FP/FN/TP`) |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| Majority all-zero baseline | — | `0.0012` | `0.5000` | — | `0.0000` | `0.0000` | `0.0000` | `42669 / 0 / 52 / 0` |
| `logistic_regression` (M6 reused) | `0.8394` | `0.7069` | `0.9772` | `0.999993` | `0.9429` | `0.6346` | `0.7586` | `42667 / 2 / 19 / 33` |
| **`random_forest` (`rf_06`, Selected `champion` v2)** | **`0.8764`** | **`0.7803`** | **`0.9591`** | **`0.225616`** | **`0.8298`** | **`0.7500`** | **`0.7879`** | **`42661 / 8 / 13 / 39`** |
| `xgboost` (`xgb_05`, CPU) | `0.8676` | `0.7621` | `0.9810` | `0.948498` | `0.7800` | `0.7500` | `0.7647` | `42658 / 11 / 13 / 39` |
| `isolation_forest` (`if_04`, label-free) | `0.0396` | `0.0533` | `0.9396` | `0.064334` | `0.0870` | `0.5000` | `0.1481` | `42396 / 273 / 26 / 26` |

### Explainability & Advisory Risk Policy (`m8-v1.0`, Validation-Only)
- **TreeSHAP:** Local (`row=223619`) and global (`n=500`, `seed=42`, top features `V12`, `V14`, `V4`, `V11`, `V10`) explanations with verified additivity (`max residual = 1.228e-13 <= 1e-6`).
- **3-Tier Policy (`m8-v1.0`):** `L=0.059700642980824024`, `H=0.14545796133835204` → `HIGH` precision **`81.03%`** (target `>= 80%`), combined alert rate **`3.86 / 1,000`** (`165 / 42,722`, target `<= 5 / 1,000`), combined recall **`91.07%`** (`51 / 56`), missed in `LOW`: **`5`**.
- **Historical Drift (`schema 1.1`):** 5 validation windows (`42,722` tx vs `train` reference), `score_PSI` **`0.0418`–`0.0596`** (all `< 0.10`), `165` combined alerts (exact match with M8).

---

## Measured Local System Benchmarks (M14, Genuine Data)

Hardware: Windows 11 / AMD64 (16 logical CPUs), Python `3.11.0`, Docker Desktop single-node stack. Full machine-readable evidence resides locally under gitignored `artifacts/m14/`. *(Client-observed latencies include HTTP/JSON/auth/proxy overhead — not pure model execution time.)*

### 1. Isolated Kafka & PostgreSQL (`1,000` events × 3 reps; `public` table counts `100/100/215` unchanged)
- **Kafka producer (`acks=all`, idempotent):** **`1,832 – 2,122 events/s`** (`0.47 – 0.55s`)
- **PostgreSQL single-event persist:** **`66.1 – 67.0 events/s`** (~`15 ms` fsync commit per event)
- **End-to-end (produce → consume → DB commit-before-offset → sync Kafka commit):** **`54.3 – 55.4 events/s`** (`18.1 – 18.4s`, `reconciled=true`)
- **Idempotent replay (`1,000` existing rows, new `replay_run_id`):** `0` inserted, `1,000` existing identical, `1,000` new lineage (`49.4 events/s`)
- *Note:* `public` row counts matched before and after (`100/100/215`); counts alone do not prove complete row content integrity. `10,000` and `50,000` × 3 fresh-insert Kafka+PG workloads were **not** executed in this session due to per-message fsync duration (~`54 min` projected for 150k single-event sync commits).

### 2. Local ML Inference & TreeSHAP (`random_forest.joblib`, `n=3` reps, 15/15 artifacts unchanged)
- **Model load:** `170.9 – 282.6 ms` | **TreeExplainer init:** `2,891.1 ms` (cold), `38.1 – 40.3 ms` (warm)
- **Single-record `predict_proba` + policy (`n=1,000 × 3`):** p50 `76.5 – 85.2 ms`, p95 `102.1 – 122.6 ms`, p99 `126.2 – 130.6 ms`, **`11.1 – 11.8 records/s`**
- **Batch `predict_proba` + policy:** `batch_1`: `9.7 rps` | `batch_10`: `82.3 rps` | `batch_100`: `931.7 rps` | **`batch_1000`: `7,590.6 – 7,805.1 records/s` (`0.13 ms/rec`)**
- **Single-record TreeSHAP (`n=100 × 3`):** p50 `138.9 – 140.0 ms`, p95 `152.7 – 152.8 ms`, p99 `156.4 – 159.3 ms`, **`7.14 – 7.17 explanations/s`**, `max residual = 1.224e-13`

### 3. Containerized API & Nginx Concurrency (`c=1, 5, 10, 20`; `3` reps; `1,000` ordinary / `100` SHAP)
- **Total measured HTTP requests:** **`146,400`** → **`128,451` HTTP `200`** (`120,000` successful `GET`s + `8,451` successful `POST`s), **`17,948` HTTP `503`** (expected backpressure from `DATASTACK_MAX_CONCURRENT_INFERENCE=4`; **never** counted as success), and **`1` timeout**.
- **Direct `/health`:** **`169.6–406.1 rps`** (p50 `4.6 ms` @ `c=1`, `47.9 ms` @ `c=20`, `0` errors)
- **Direct `/api/v1/transactions?page=1&page_size=20`:** `88–125 rps` (p50 `10.7 ms` @ `c=1`, `175.3 ms` @ `c=20`, `0` errors)
- **Direct `POST /api/v1/predict` (`c=1`):** `3,000/3,000` `200 OK`, p50 `126.2 ms`, p95 `151.4 ms`, `4.6–7.9 rps` *(at `c=5/10/20`, `DATASTACK_MAX_CONCURRENT_INFERENCE=4` fast-failed excess load with `503 SERVICE_OVERLOADED`)*
- **Direct `POST /api/v1/explain` (`c=1`):** `300/300` `200 OK`, p50 `160.7 ms`, p95 `183.0 ms`, `6.1–6.6 rps`
- **Nginx-proxied (`127.0.0.1:8080`):** `/health` `147–342 rps` (p50 `6.3 ms` @ `c=1`), `/transactions` `75–133 rps` (p50 `12.5 ms` @ `c=1`), `/predict` (`c=1`) `2,999/3,000` `200 OK` (1 timeout, p50 `127.9 ms`), `/explain` (`c=1`) `300/300` `200 OK` (p50 `161.7 ms`).
- *Percentile note:* Recorded latency percentiles include HTTP responses (including fast-failed `503` responses where applicable). Any cross-repetition averages are means of per-repetition summaries, **not** pooled latency percentiles.

### 4. Sampled Container Resource Usage (`docker stats`, `2s` interval, `479` API-benchmark snapshots)
- `datastack-api` (`2.52 GB` image): idle `0.27%` / `331.8 MiB` → benchmark mean `110.0%` (sampled max `171.4%` of 2 CPUs), mean `343.2 MiB` (sampled max `360.6 MiB` of 2 GiB)
- `datastack-frontend` (`108 MB` image): idle `0.00%` / `17.8 MiB` → benchmark mean `2.0%` (sampled max `22.6%`), mean `18.2 MiB` (sampled max `23.8 MiB` of 256 MiB)
- `datastack-kafka` (`627 MB`), `datastack-postgres` (`394 MB`), `datastack-prometheus` (`407 MB`), `datastack-grafana` (`646 MB`): healthy throughout; idle `0–4.6%` CPU. *(Sampled max ≠ true instantaneous peak.)*

---

## Dashboard Overview & Portfolio Materials

All 9 Monospace Blueprint dashboard pages were verified live at `http://127.0.0.1:8080`: **Overview**, **Transactions**, **Fraud Investigation**, **AI Explainability**, **Model Performance**, **Model Registry**, **Drift Monitoring**, **Risk Policy**, and **System Health**. A genuine live screenshot is stored locally under gitignored `artifacts/m14/screenshots/system_health_live.png` pending publication rights review.

- **60-Second Demo Script:** [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md) *(no video recorded yet)*
- **Portfolio, Resume & Interview Q&A:** [docs/PORTFOLIO.md](docs/PORTFOLIO.md)
- **Draft Release Notes (`v1.0.0`):** [docs/RELEASE_NOTES_v1.0.0.md](docs/RELEASE_NOTES_v1.0.0.md)

---

## Quick Start (Local PowerShell)

### Prerequisites (Local-Only, Not Committed to Git)
- **Authorized dataset:** Place the genuine ULB/Worldline CSV at `data/raw/creditcard.csv` (verified local reference SHA-256 `76274b69...`; see [DATA_LICENSES.md](DATA_LICENSES.md)).
- **Verified local artifacts:** Ensure the M6–M9 artifacts exist under `artifacts/` (`m6/`, `m7/`, `m8/`, `m9/mlflow/mlflow.db`, `m9/registry_verifications.json`). The API container mounts `./artifacts` read-only and fails closed if any verified artifact is missing or tampered.
- **Secrets & environment variables (`.env`):** Copy `.env.example` to `.env` and populate strong random values for:
  - PostgreSQL admin (`POSTGRES_USER`, `POSTGRES_PASSWORD`) — used for migrations only.
  - Least-privilege DB roles (`POSTGRES_RO_USER` / `POSTGRES_RO_PASSWORD`, `POSTGRES_INGEST_USER` / `POSTGRES_INGEST_PASSWORD`).
  - API & metrics tokens (`DATASTACK_API_KEY`, `DATASTACK_METRICS_TOKEN`, each ≥ 32 random characters).
  - Grafana admin (`GRAFANA_ADMIN_USER`, `GRAFANA_ADMIN_PASSWORD`).
- **Prometheus bearer token file:** Create the gitignored read-only credential file `monitoring/prometheus/secrets/metrics_token` containing the exact `DATASTACK_METRICS_TOKEN` value (no trailing clutter).

```powershell
# 1. Create local env file and set strong random credentials (never commit .env)
Copy-Item .env.example .env

# 2. Start Kafka & PostgreSQL, apply migrations (including 003 least-privilege roles), and init topic
docker compose up -d kafka postgres
.\.venv\Scripts\python.exe -m datastack.db migrate
.\.venv\Scripts\python.exe -m datastack.kafka_config
# Provision datastack_ro_user & datastack_ingest_user login roles outside Git matching .env

# 3. Ensure monitoring/prometheus/secrets/metrics_token matches DATASTACK_METRICS_TOKEN, then start monitoring
docker compose up -d prometheus grafana

# 4. Run containerized API, hardened Nginx frontend, and exporter
docker compose --profile app up -d api frontend exporter

# 5. Open http://127.0.0.1:8080 (frontend), :9090 (Prometheus), :3000 (Grafana)
```

---

## Security, Testing & CI Status

- **Remote GitHub Actions CI (`.github/workflows/ci.yml`):** **All 4 jobs passed** on M13 commit `01eae46` (`backend-tests`, `frontend-checks`, `docker-and-compose`, `security-scans`).
- **Final Local Test Counts:** Backend **`224 passed, 2 skipped, 4 warnings in 178.87s`** (`pytest`); Frontend **`13 passed`** (`vitest`); **`237` total passing tests**. **`pip check` clean.** *(Final GitHub Actions verification and `v1.0.0` publication pending.)*
- **Container Image Scans (Trivy `0.58.1`, DB `2026-12-31`):** `datastack-frontend:local`: **`0C / 0H / 0M / 0L`** (`TRIVY_FE_EXIT=0`). `datastack-api:local`: **`0C / 0H` fixable, `0` secrets** (`TRIVY_API_EXIT=0`); `0C / 54H / 115M / 72L` complete (unfixed Debian 13 OS packages).
- **Dependency & Secret Audits:** `npm audit`: **`0` vulnerabilities**. Gitleaks `v8.21.2`: **`no leaks found`** (history + working tree). `scripts/ci_pip_audit.py`: **exit `0`** under the approved **90-day `pillow==13.0.0` exception (`GHSA-rr9w-vmjp-9cg9` / `CVE-2026-137940`, active `2026-12-31` → `2027-03-31`)**, retaining unfiltered findings and failing closed on expiry, version change, upstream fix, or any new advisory.
- **Documentation & Governance:** [SPEC.md](SPEC.md), [ROADMAP.md](ROADMAP.md), [SECURITY.md](SECURITY.md), [DATA_LICENSES.md](DATA_LICENSES.md), [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md), [LEARNING_LOG.md](LEARNING_LOG.md).

---

## Limitations (Explicitly Disclosed)

- **Historical replay, not live bank integration.** No real accounts, cards, currencies, or payment blocking.
- **Anonymized PCA features (`V1`–`V28`)** prevent domain-semantic or causal interpretation.
- **Uncalibrated scores** from `class_weight="balanced_subsample"` models are ranking signals, not true fraud probabilities.
- **At-least-once Kafka delivery** with idempotent PostgreSQL persistence — **not** end-to-end exactly-once delivery.
- **Local single-node infrastructure** (`RF=1`, single Uvicorn worker, static `X-API-Key`, no TLS inside containers, no HA).
- **Not production-security-cleared:** `54` unfixed Debian 13 OS HIGHs in `datastack-api:local`; all 4 local infrastructure images (`kafka:3.9.0`, `postgres:16.6-alpine`, `prometheus:v2.55.1`, `grafana:11.3.1`) carry documented CVEs awaiting upgrade approval; `pillow==13.0.0` exception expires **`2027-03-31`**.
- **Trivy AWS EC2 Rego policy parsing limitation** observed during remote config scanning (does not affect application runtime).
- **Minor UI CSP notice:** 9 harmless browser console notices for Vite-inlined `data:font/woff2` fonts under strict `font-src 'self'`.

---

## License & Author

- **Author:** **Kartik Ingle** (`https://github.com/thekartikingle/DataStack`)
- **Original Source Code License:** **Apache License, Version 2.0** ([LICENSE](LICENSE)) — applies **solely to original DataStack source code, configuration, and documentation**, **not** to the third-party ULB/Worldline dataset or third-party packages.
- **Dataset Attribution:** Results reported in this repository derive from the ULB / Worldline Credit Card Fraud Detection dataset ([Kaggle source](https://www.kaggle.com/datasets/mlg-ulb/creditcardfraud)), made available by the Machine Learning Group, Université Libre de Bruxelles (ULB) and Worldline under [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/) (database) and [DbCL 1.0](https://opendatacommons.org/licenses/dbcl/1-0/) (contents).
- **Third-Party & Dataset Notices:** [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) · [DATA_LICENSES.md](DATA_LICENSES.md)
