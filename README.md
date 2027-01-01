<div align="center">
# DataStack

**Financial Fraud & Risk Intelligence Platform with Data Reliability**

*End-to-end fraud detection, explainable risk triage, durable event streaming, and interactive model evaluation.*

[![License: Apache-2.0](https://img.shields.io/badge/Code%20License-Apache--2.0-111827.svg)](LICENSE)
[![Tests: 239 Passing](https://img.shields.io/badge/Tests-225%20Backend%20%7C%2014%20Frontend-111827.svg)](#testing-monitoring--security)

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.11-111827?style=flat-square&logo=python&logoColor=white" alt="Python" />
  <img src="https://img.shields.io/badge/FastAPI-111827?style=flat-square&logo=fastapi&logoColor=white" alt="FastAPI" />
  <img src="https://img.shields.io/badge/React-19-111827?style=flat-square&logo=react&logoColor=white" alt="React" />
  <img src="https://img.shields.io/badge/TypeScript-111827?style=flat-square&logo=typescript&logoColor=white" alt="TypeScript" />
  <img src="https://img.shields.io/badge/Apache_Kafka-111827?style=flat-square&logo=apachekafka&logoColor=white" alt="Kafka" />
  <img src="https://img.shields.io/badge/PostgreSQL-111827?style=flat-square&logo=postgresql&logoColor=white" alt="PostgreSQL" />
  <img src="https://img.shields.io/badge/MLflow-111827?style=flat-square" alt="MLflow" />
  <img src="https://img.shields.io/badge/SHAP-111827?style=flat-square" alt="SHAP" />
  <img src="https://img.shields.io/badge/Docker-111827?style=flat-square&logo=docker&logoColor=white" alt="Docker" />
  <img src="https://img.shields.io/badge/Prometheus-111827?style=flat-square&logo=prometheus&logoColor=white" alt="Prometheus" />
  <img src="https://img.shields.io/badge/Grafana-111827?style=flat-square&logo=grafana&logoColor=white" alt="Grafana" />
</p>

<table>
  <tr>
    <td align="center" width="33%">
      <h2>284,807</h2>
      Dataset Records
    </td>
    <td align="center" width="33%">
      <h2>239</h2>
      Passing Local Tests
    </td>
    <td align="center" width="33%">
      <h2>75%</h2>
      Held-out Fraud Recall
    </td>
  </tr>
</table>



---

**Designed & Developed by Kartik Ingle**
## Project Demonstration

[![Watch DataStack Demonstration](https://img.youtube.com/vi/7_pTEDhtT7k/maxresdefault.jpg)](https://www.youtube.com/watch?v=7_pTEDhtT7k)

Watch the complete demonstration of DataStack's working fraud detection platform, historical transaction replay, risk assessment and explainable AI.
</div>

## Public Project Showcase

**[Explore DataStack →](https://thekartikingle.github.io/DataStack/)**

Explore the project's architecture, fraud detection workflow,
verified model performance, technology stack, industry
applications and recorded demonstration.

The showcase is publicly hosted on GitHub Pages and does not
require local installation.

> The public showcase is informational. The complete interactive
> fraud detection platform runs locally using Docker Compose.

> **Scope & Safety Notice:** DataStack is a local-first portfolio engineering platform operating on **historical ULB/Worldline dataset replay**. It is **not** live banking software, **not** PCI DSS–certified, and **not** production-security-cleared. All risk tiers are **advisory recommendations** for human analysts and never approve, block, or execute real payments.

---

## Table of Contents

- [The Problem](#the-problem)
- [Product Features & Dashboard](#product-features--dashboard)
- [System Architecture](#system-architecture)
- [Technology Stack](#technology-stack)
- [Dataset & Chronological Methodology](#dataset--chronological-methodology)
- [Quick Replay & Full Evaluation](#quick-replay--full-evaluation)
- [Verified Evaluation Results](#verified-evaluation-results)
- [Explainable AI (SHAP)](#explainable-ai-shap)
- [Industry Applications](#industry-applications)
- [Demo](#demo)
- [Local Setup (Docker & PowerShell)](#local-setup-docker--powershell)
- [Testing, Monitoring & Security](#testing-monitoring--security)
- [Documentation](#documentation)
- [Limitations & Production Requirements](#limitations--production-requirements)
- [Dataset Attribution, Licensing & Author](#dataset-attribution-licensing--author)

---

## The Problem

Real-world payment fraud is rare (**0.1727%** in the ULB/Worldline dataset), time-ordered, and operationally costly on both sides:

- **Missed fraud** causes direct financial losses and customer trust damage.
- **False alarms** overwhelm fraud analysts with unnecessary review queues.

Many fraud-detection demos stop at a notebook that randomly shuffles chronological data, leaks the target label into preprocessing, reports misleading **99.88% accuracy**, and ignores streaming reliability, explainability, observability, and API security.

**DataStack** approaches fraud intelligence as a complete engineering platform: strict data contracts, label-isolated Kafka-to-PostgreSQL persistence, leak-free chronological model comparison, interactive replay evaluation, plain-English SHAP explanations, hardened container serving, and automated CI security checks.

---

## Product Features & Dashboard

The analyst console uses a clean monochrome blueprint interface organized into **six focused sections**:

| Group | Section | Purpose |
|---|---|---|
| **Operations** | **Overview** | Real-time operational statistics from the running backend: transactions analyzed, suspicious alerts, high-risk count, risk distribution, replay progress, latency, and service availability. |
| **Operations** | **Fraud Detection** | Interactive **Quick Replay** and **Full Evaluation** engine with `Start`, `Pause`, `Resume`, and `Stop` controls, confusion-matrix counts, separate risk-level distribution (`Low Risk`, `Needs Review`, `High Risk`) with plain-English guides, and binary evaluation metrics. |
| **Operations** | **Transactions** | Server-side paginated explorer over persisted PostgreSQL records showing elapsed time, unspecified-currency amount, anonymized features, and copyable deterministic event IDs (ground-truth labels excluded). |
| **Operations** | **Fraud Investigation** | Individual transaction scoring, advisory risk recommendations, and integrated plain-English risk-factor explanations with expandable **Advanced SHAP Details**. |
| **Platform** | **System Health** | Live operational availability across FastAPI, model serving, PostgreSQL, and Apache Kafka. |
| **Platform** | **About DataStack** | Consolidated reference containing project overview, architecture, stack, dataset attribution, benchmarks, industry applications, and expandable **Model Performance**, **Risk Policy**, **Model Registry**, and **Model Reliability → Advanced Drift Diagnostics** (historical validation only). |

*Zero API keys or secrets are bundled into the browser; all requests route through a hardened reverse proxy that injects credentials server-side.*

---

## System Architecture

DataStack maintains a clear separation between its **durable Kafka/PostgreSQL ingestion pipeline** and its **in-memory interactive inference replay engine**:

```mermaid
flowchart LR
    CSV["ULB / Worldline CSV<br/>(284,807 rows · gitignored)"]

    subgraph Offline["Offline Training & Governance"]
        AUDIT["Schema Audit<br/>& Chronological 70/15/15 Split"]
        MLF["MLflow Registry<br/>(champion = Random Forest v2)"]
        AUDIT --> MLF
    end

    subgraph Persist["Kafka / PostgreSQL Ingestion Pipeline"]
        REPLAY["CLI Replay Engine<br/>(No Class labels)"]
        KAFKA["Apache Kafka KRaft<br/>(3 partitions, RF=1)"]
        CONS["Manual-Commit Consumer<br/>(DB commit before offset)"]
        PG[("PostgreSQL 16<br/>(canonical tx + isolated labels)")]
        REPLAY --> KAFKA --> CONS --> PG
    end

    subgraph Eval["In-Memory Replay & On-Request Serving"]
        API["FastAPI Backend (non-root)<br/>• Quick Replay / Full Evaluation<br/>• /predict & /explain (TreeSHAP)"]
    end

    subgraph Edge["Analyst Console & Monitoring"]
        NGINX["Nginx 1.30.9 Proxy<br/>React 19 SPA (:8080)"]
        PROM["Prometheus (:9090)<br/>+ Grafana (:3000)"]
    end

    CSV --> AUDIT
    CSV --> REPLAY
    CSV -. "SHA-256 verified<br/>held-out test split (ro)" .-> API
    MLF -. "Verified startup snapshot<br/>+ m8-v1.0 policy" .-> API
    PG -- "SELECT only<br/>(datastack_ro_user)" --> API
    NGINX -- "Server-side X-API-Key" --> API
    API & EXP["Exporter (:9101)"] --> PROM
```

- **Kafka/PostgreSQL ingestion pipeline:** Streams historical transactions without `Class`, persists canonical records and Kafka coordinate lineage to PostgreSQL **before** committing Kafka offsets synchronously (at-least-once delivery with idempotent storage), and stores ground-truth labels in a separate table.
- **In-memory inference replay (`Fraud Detection`):** Reads the SHA-256-verified held-out test split (`242087–284807`) in bounded batches, scores transactions through the loaded Random Forest champion, and evaluates predictions separately against ground-truth labels—keeping canonical persisted PostgreSQL tables completely untouched.

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for all **8 detailed Mermaid diagrams** covering ingestion sequences, database ER schema, ML lifecycle, serving security boundaries, observability, and CI workflows.

---

## Technology Stack

| Purpose | Technologies (Pinned Versions) |
|---|---|
| **Data Reliability & Contracts** | Python `3.11`, standard library, `pandas==2.3.3`, `numpy==2.4.6`, SHA-256 deterministic event identity |
| **Event Streaming & Storage** | Apache Kafka `3.9.0` KRaft (`confluent-kafka==2.16.2`), PostgreSQL `16.6-alpine` (`psycopg==3.3.11`, `psycopg-pool==3.3.4`), versioned SQL migrations |
| **ML, Explainability & Registry** | `scikit-learn==1.9.1`, `xgboost==3.2.0` (CPU), `shap==0.51.0` (TreeSHAP), `mlflow==3.19.0` (SQLite backend), `joblib==1.6.0` |
| **API & Edge Security** | `fastapi==0.170.5`, `uvicorn==0.58.0`, `pydantic==2.14.4`, Nginx `1.30.9-alpine` (Alpine `3.24.4`), constant-time `X-API-Key` auth |
| **Frontend Console** | React `19.3.1`, TypeScript `7.1.2` (strict), Vite `8.4.6`, Tailwind CSS `4.3.5`, Recharts `3.11.3`, TanStack Query `5.109.0`, JetBrains Mono |
| **Observability** | `prometheus-client==0.27.0`, Prometheus `v2.55.1`, Grafana `11.3.1`, structured redacted JSON logs |
| **Testing & DevSecOps CI** | `pytest==9.2.0`, `vitest==5.1.2`, Docker Compose, GitHub Actions (SHA-pinned), Trivy `0.58.1`, Gitleaks `v8.21.2`, `pip-audit==2.8.0`, `npm audit` |

---

## Dataset & Chronological Methodology

- **Source:** ULB / Worldline Credit Card Fraud Detection ([Kaggle](https://www.kaggle.com/datasets/mlg-ulb/creditcardfraud)) — `284,807` historical European cardholder transactions (`284,315` legitimate, `492` fraud, `0.172749%` prevalence).
- **Features:** Elapsed seconds (`Time`), transaction amount with unspecified currency (`Amount`), and 28 anonymized PCA-derived components (`V1–V28`).
- **Chronological 70 / 15 / 15 Split (no random shuffling):**
  - **Train:** `199,364` rows (`384` fraud) — rows `1–199,364`
  - **Validation:** `42,722` rows (`56` fraud) — rows `199,365–242,086`
  - **Held-Out Test:** `42,721` rows (`52` fraud) — rows `242,087–284,807`
- **Leakage Controls:** Preprocessing fits on training data only; `Class` labels are strictly excluded from all inference payloads; hyperparameters, model selection (`Average Precision`), classification thresholds, and 3-tier risk-policy thresholds were chosen on validation data only.

---

## Quick Replay & Full Evaluation

Inside **Fraud Detection**, analysts can run genuine historical inference interactively against the verified **Random Forest (`v2`)** champion:

- **Quick Replay:** Selects a different bounded chronological window from the held-out test split on each new run (`500`–`5,000` rows, default `2,000`), recording the window range and random seed for reproducibility without inspecting fraud labels or expected model performance.
- **Full Evaluation:** Replays all **`42,721` held-out test transactions** exactly once in original chronological order, producing reproducible metrics with the fixed validation-selected threshold (`0.225616`, `>=`) and deduplicating by `event_id` so double-counting cannot occur.
- **Separation of Concerns:** The 3-tier advisory risk policy (`m8-v1.0`: **Low Risk** / **Needs Review** / **High Risk**) is tracked separately from binary fraud evaluation (`TP` / `FP` / `FN` / `TN`). Metrics with zero denominators display honestly as unavailable rather than misleading values.

---

## Verified Evaluation Results

Measured on the untouched chronological held-out test split (**`42,721` transactions**, **`52` actual fraud cases**) using the verified **Random Forest (`rf_06`, `v2`)** champion:

| Metric | Value | Practical Meaning |
|---|---:|---|
| **Total Historical Records** | `284,807` | Full audited dataset (`284,315` legitimate, `492` fraud) |
| **Held-Out Test Transactions** | `42,721` | Unseen chronological evaluation window (`52` actual fraud) |
| **Correctly Detected Fraud (TP)** | `39` | Fraudulent transactions flagged by the model |
| **Missed Fraud (FN)** | `13` | Fraudulent transactions not caught at the fixed threshold |
| **False Positives (FP)** | `8` | Legitimate transactions incorrectly flagged as fraud |
| **Correct Legitimate (TN)** | `42,661` | Legitimate transactions cleared correctly |
| **Accuracy** | **`99.95%`** | Overall share correct *(misleading alone because >99.8% are legitimate)* |
| **Fraud Detection Rate (Recall)** | **`75.00%`** | `39 / 52` actual fraud cases caught |
| **Precision** | **`82.98%`** | `39 / 47` fraud alerts that were genuinely fraudulent |
| **F1 Score** | **`78.79%`** (`0.7879`) | Balanced precision–recall score on the rare fraud class |

### Comparative Model Summary (Held-Out Test Split)

| Model | Val AP | Test AP | Precision | Recall | F1 | Test CM (`TN / FP / FN / TP`) |
|---|---:|---:|---:|---:|---:|---|
| Majority all-zero baseline | — | `0.0012` | `0.00%` | `0.00%` | `0.0000` | `42669 / 0 / 52 / 0` |
| Logistic Regression (baseline) | `0.8394` | `0.7069` | `94.29%` | `63.46%` | `0.7586` | `42667 / 2 / 19 / 33` |
| **Random Forest (selected `v2`)** | **`0.8764`** | **`0.7803`** | **`82.98%`** | **`75.00%`** | **`0.7879`** | **`42661 / 8 / 13 / 39`** |
| XGBoost (CPU) | `0.8676` | `0.7621` | `78.00%` | `75.00%` | `0.7647` | `42658 / 11 / 13 / 39` |
| Isolation Forest (unsupervised) | `0.0396` | `0.0533` | `8.70%` | `50.00%` | `0.1481` | `42396 / 273 / 26 / 26` |

*Risk Policy (`m8-v1.0`, validation-only):* `HIGH` precision **`81.03%`** (`≥ 80%` target), combined alert rate **`3.86 / 1,000`** (`≤ 5 / 1,000` target), combined recall **`91.07%`**.

---

## Explainable AI (SHAP)

- **Plain-English Investigation Summary:** Inside **Fraud Investigation**, analysts see the top 5 input factors that pushed a transaction's score higher or lower without needing ML background.
- **Expandable Advanced SHAP Details:** Full horizontal grayscale contribution bar chart (top 12 features), ranked 30-feature table, and verified additivity check (`residual ~1.2e-13 ≤ 1e-6`).
- **Honest Interpretation:** `V1–V28` are anonymized PCA components—DataStack never invents business meanings (such as merchant, location, or device) and clearly states that SHAP explains model behavior rather than proving fraud.

---

## Industry Applications

- **Payment Processors:** Prioritize high-risk authorizations for rapid review while keeping false positives within strict analyst queue budgets.
- **Fintech & Digital Banking:** Pair event-level audit lineage with explainable risk-score breakdowns for internal risk and compliance reviews.
- **Risk Operations Teams:** Track feature/score distribution shifts across historical windows and test threshold policies before changing escalation workflows.

---

## Demo

A 60-second walkthrough script is prepared in [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md).

> **Video Walkthrough:** *Coming soon — this section will be updated with the published YouTube demonstration link after recording against the local stack (no external link yet).*

---

## Local Setup (Docker & PowerShell)

### Prerequisites (Local-Only, Not Committed to Git)
- **Authorized dataset:** Place `creditcard.csv` at `data/raw/creditcard.csv` (reference SHA-256 `76274b69...`; see [DATA_LICENSES.md](DATA_LICENSES.md)).
- **Verified local model artifacts:** Ensure `artifacts/m6`, `artifacts/m7`, `artifacts/m8`, and `artifacts/m9` (`mlflow.db` + `registry_verifications.json`) are present. The API mounts `./artifacts` read-only and fails closed if tampered or missing.
- **Local secrets (`.env`):** Copy `.env.example` to `.env` and populate strong random values for:
  - PostgreSQL admin (`POSTGRES_USER`, `POSTGRES_PASSWORD`) for migrations only.
  - Least-privilege roles (`POSTGRES_RO_USER` / `POSTGRES_RO_PASSWORD`, `POSTGRES_INGEST_USER` / `POSTGRES_INGEST_PASSWORD`).
  - Tokens (`DATASTACK_API_KEY`, `DATASTACK_METRICS_TOKEN` — ≥ 32 random chars each).
  - Grafana admin (`GRAFANA_ADMIN_USER`, `GRAFANA_ADMIN_PASSWORD`).
- **Prometheus scrape token file:** Create gitignored `monitoring/prometheus/secrets/metrics_token` matching `DATASTACK_METRICS_TOKEN`.

```powershell
# 1. Copy environment template and populate strong local secrets
Copy-Item .env.example .env

# 2. Start Kafka & PostgreSQL, apply SQL migrations, and initialize Kafka topic
docker compose up -d kafka postgres
.\.venv\Scripts\python.exe -m datastack.db migrate
.\.venv\Scripts\python.exe -m datastack.kafka_config
# Provision datastack_ro_user & datastack_ingest_user login roles outside Git matching .env

# 3. Start Prometheus & Grafana monitoring (requires metrics_token file)
docker compose up -d prometheus grafana

# 4. Build/start the containerized API, hardened Nginx frontend, and metrics exporter
docker compose --profile app up -d api frontend exporter

# 5. Open local interfaces (loopback only)
# Dashboard:  http://127.0.0.1:8080
# Prometheus: http://127.0.0.1:9090
# Grafana:    http://127.0.0.1:3000
```

---

## Testing, Monitoring & Security

- **Local Verification Status:**
  - **Backend (`pytest`):** **`225 passed, 2 skipped`** *(Windows directory symlink limitations)*
  - **Frontend (`vitest`):** **`14 passed`** *(3 test files; TypeScript check & production build clean)*
  - **Live Stack:** **`7/7` Docker containers healthy**, **`11/11` checked HTTP endpoints returning `200`**, **`3/3` Prometheus targets `up`**
  - **Dependency Hygiene:** `pip check` clean · `npm audit`: `0` vulnerabilities
- **Container & Supply-Chain Security:**
  - Digest-pinned non-root multi-stage images (`python:3.11.18-slim` Debian `13.8`, `nginx:1.30.9-alpine` Alpine `3.24.4`).
  - Trivy `0.58.1`: `datastack-frontend:local` **`0C / 0H / 0M / 0L`**; `datastack-api:local` **`0C / 0H` fixable, `0` secrets** (`54` unfixed Debian 13 OS HIGHs disclosed).
  - Gitleaks `v8.21.2`: **`no leaks found`** across full history and working tree.
  - `scripts/ci_pip_audit.py`: fail-closed dependency audit enforcing a time-limited 90-day exception for unfixed transitive `pillow==13.0.0` (`GHSA-rr9w-vmjp-9cg9` / `CVE-2026-137940`, expiring **`2027-03-31`**).
  - Hardened Nginx reverse proxy strips client `X-API-Key` / `Authorization` / `Cookie`, validates `Host` / `Origin` / route / method / query allowlists, and injects `DATASTACK_API_KEY` server-side.
- **GitHub Actions CI (`.github/workflows/ci.yml`):** 4 SHA-pinned jobs (`backend-tests`, `frontend-checks`, `docker-and-compose`, `security-scans`).

*Local single-node benchmark highlights (not production SLAs):* `batch_1000` Random Forest **`7,590.6–7,805.1 rec/s`**, Kafka+PG single-event sync E2E **`54.3–55.4 events/s`**, direct `/health` **`169.6–406.1 rps`**, HTTP load run **`146,400` requests** (`128,451` HTTP `200`, `17,948` HTTP `503` backpressure, `1` timeout). Full methodology and details are documented in [docs/PORTFOLIO.md](docs/PORTFOLIO.md).

---

## Documentation

| Document | Contents |
|---|---|
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | 8 Mermaid diagrams covering ingestion, schema, ML lifecycle, serving, security, observability, and CI |
| [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md) | 60-second dashboard walkthrough script |
| [docs/PORTFOLIO.md](docs/PORTFOLIO.md) | Resume bullet points, interview explanation, technical Q&A, and benchmark summary |
| [docs/RELEASE_NOTES_v1.0.0.md](docs/RELEASE_NOTES_v1.0.0.md) | Draft `v1.0.0` release notes |
| [SPEC.md](SPEC.md) · [ROADMAP.md](ROADMAP.md) | Engineering specification and 14-milestone delivery record |
| [SECURITY.md](SECURITY.md) | Threat boundaries, proxy hardening, and `pillow` exception details |
| [DATA_LICENSES.md](DATA_LICENSES.md) · [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) | Dataset license review, conditional obligations, and pinned dependency licenses |
| [LEARNING_LOG.md](LEARNING_LOG.md) | Engineering decisions, lessons learned, and verification history |

---

## Limitations & Production Requirements

- **Historical replay only:** No live banking integration, payment networks, customer IDs, merchant names, or real payment blocking.
- **Anonymized PCA features (`V1–V28`):** Prevent domain-semantic or causal interpretation.
- **Uncalibrated scores:** Balanced class weights shift training priors; scores rank risk rather than representing true fraud probabilities.
- **Pipeline semantics:** Kafka-to-PostgreSQL ingestion provides **at-least-once delivery with idempotent storage** (not exactly-once). Interactive `Fraud Detection` replay runs in memory against the held-out test split to keep canonical persisted tables untouched.
- **Local single-node infrastructure:** Production deployment would require TLS termination, multi-broker HA Kafka/PostgreSQL, multi-worker serving, RBAC/IAM, secret managers, Alertmanager routing, model calibration, delayed-label feedback loops, and micro-batched persistence.
- **Not production-security-cleared:** `datastack-api:local` carries `54` unfixed Debian 13 OS HIGH findings; local infrastructure images (`kafka:3.9.0`, `postgres:16.6-alpine`, `prometheus:v2.55.1`, `grafana:11.3.1`) carry documented CVEs awaiting upgrade approval; `pillow==13.0.0` exception expires **`2027-03-31`**.

---

## Dataset Attribution, Licensing & Author

- **Author:** **Designed & Developed by Kartik Ingle** — [GitHub Repository](https://github.com/thekartikingle/DataStack)
- **Original Source Code License:** **Apache License, Version 2.0** ([LICENSE](LICENSE)) — applies **solely to original DataStack source code, configuration, and documentation**, **not** to the third-party dataset or third-party software dependencies.
- **Third-Party Dataset Attribution:** ULB / Worldline Credit Card Fraud Detection ([Kaggle source](https://www.kaggle.com/datasets/mlg-ulb/creditcardfraud)), created by the Machine Learning Group, Université Libre de Bruxelles (ULB) in research collaboration with Worldline, made available under [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/) (database) and [DbCL 1.0](https://opendatacommons.org/licenses/dbcl/1-0/) (contents). Raw datasets, derived data, model artifacts, and raw benchmark reports are excluded from this repository; see [DATA_LICENSES.md](DATA_LICENSES.md) for conditional derivative-database obligations.
