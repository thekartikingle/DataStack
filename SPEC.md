# DataStack — Technical Specification (`SPEC.md`)

**Canonical Name:** DataStack
**Product:** Real-Time Financial Fraud & Risk Intelligence Platform with Data Reliability
**Status:** Milestone 1 (Repository Foundation, Dataset Licensing and Environment Setup) — Specification derived from `Project_HQ.md` and `DataStack_Project_Handoff.md` (29 December 2026).
**Important Evidence Boundary:** Unless explicitly marked as verified in the local environment, system architecture, downstream tools, pipeline components, and the 14-milestone roadmap below represent **proposed design specifications**, not implemented code or measured results.

---

## 1. Project Identity, Scope, and Mandatory Rules

### 1.1 Independent Product Boundary
- DataStack is Project 02 in the Stack Series personal engineering portfolio.
- It must maintain its own independent repository (`https://github.com/thekartikingle/DataStack.git`), architecture, database, features, and deployment.
- It must **not** depend on RetrievalStack, AgentStack, CodeStack, or CloudStack.

### 1.2 Purpose and Real-World Scenario
Demonstrate a complete, secure, reliable financial intelligence engineering system—not a static fraud-classification notebook, generic dashboard, LLM wrapper, or simulated banking product.

Target operational capabilities:
1. Authorized dataset sourcing and provenance tracking.
2. Historical event replay at adjustable speed without mutating original record values.
3. Real Kafka ingestion and independent processing services.
4. Data validation, deduplication, quarantine of invalid records, completeness/lag monitoring, provenance, and lineage.
5. Supervised fraud classification and optional unsupervised anomaly scoring.
6. Transaction-level risk ranking and validated decision thresholds.
7. Explainability of available feature contributions.
8. Analyst investigation workflow with alerts and recorded review decisions.
9. Model training, evaluation, registry, controlled promotion/rollback, and drift monitoring.
10. Secure API and dashboard with role-based access, metrics, and audit trails.
11. Reproducible Docker development environment, failure/recovery tests, benchmarks, and portfolio deliverables.

### 1.3 Strict Scope & Ethics Boundaries
- **Advisory / Educational Only:** Outputs are advisory analyst review categories (`low risk`, `needs review`, `priority investigation`). Never execute payment transfers, charge cards, freeze accounts, or block real payments.
- **No Regulatory or Real-World Banking Claims:** Do not claim PCI DSS certification, production banking readiness, or real-world modern banking effectiveness solely from historical benchmark results. An anomaly or high risk score is not proof of fraud.
- **No Customer/Account Claims on Initial Dataset:** The candidate dataset lacks customer IDs, merchant names, locations, devices, or account histories; avoid customer-level credit decisions, account-level risk claims, or Redis customer-velocity checks on the initial dataset.

### 1.4 Non-Negotiable Engineering Rules
1. **Build only the current milestone** (`M1` only; no Kafka, PostgreSQL, ML training, FastAPI, React, Docker provisioning, cloud deployment, or M2+ features in M1).
2. **Never invent data, labels, metrics, or results:** Do not fabricate financial transaction records (no PaySim/BAF synthetic data presented as historical fact). Every measured number must come from an actual repository script.
3. **Chronological splitting:** Split datasets chronologically (respecting the two-day historical boundary).
4. **Leakage prevention:** Fit preprocessing strictly on training data only.
5. **Label protection:** `Class` is never an inference feature; keep ground-truth labels out of the online inference payload and join later for evaluation via stable source identity.
6. **Test set integrity:** Never tune hyperparameters or thresholds using the held-out test set.
7. **Deterministic Event Identity:** `event_id` = dataset hash + original source row number (plus distinct `replay_run_id` per run; identical numeric rows must not be collapsed without source identity).
8. **Idempotent persistence:** Database writes must be idempotent.
9. **No data or secrets in Git:** Never commit raw/derived datasets, model artifacts, credentials, `.env` files, virtual environments, caches, or restricted outputs.
10. **Write tests with every feature** and preserve existing contracts/regressions.
11. **Ask before adding dependencies or services:** Local/free/open-source-first; no paid cloud, paid API, or unapproved infrastructure.
12. **Preserve timestamp truth:** Record original event-relative `Time` and actual processing timestamps separately; clearly distinguish recorded vs. live operation.

---

## 2. Dataset, Provenance, and Licensing Constraints

### 2.1 Primary Dataset Candidate
- **Dataset:** ULB / Worldline Credit Card Fraud Detection
- **Publisher:** Machine Learning Group, Université Libre de Bruxelles (ULB), in research collaboration with Worldline
- **Primary Source:** `https://www.kaggle.com/datasets/mlg-ulb/creditcardfraud`
- **Alternate Catalog:** `https://www.openml.org/search?id=1597&type=data`
- **Expected Local Path:** `data/raw/creditcard.csv` (gitignored, immutable local copy)

### 2.2 Source-Reported Facts (Unverified Locally Until Dataset Acquisition)
From HQ research (`DataStack_Project_Handoff.md`):
- Reported 284,807 European cardholder transactions over two days in September 2013.
- Reported 492 fraud-labeled transactions and 284,315 legitimate transactions (~0.172% fraud prevalence).
- Columns reported:
  - `Time`: elapsed seconds from first transaction (relative time, not an absolute wall-clock timestamp).
  - `V1`–`V28`: anonymized numerical PCA-derived features (original semantic attributes and publisher PCA procedure are undisclosed; never invent interpretations such as location or merchant).
  - `Amount`: recorded transaction amount (currency unspecified; do not invent currency conversion).
  - `Class`: binary historical label (`1` = fraud, `0` = legitimate).
- **Local Verification Rule:** Do not hardcode these statistics in code or report them as locally measured until `data/raw/creditcard.csv` is authorized, acquired, and scanned by the repository manifest tool.

### 2.3 Licensing and Redistribution Rules
- Previous metadata check identified `Database: Open Database / Contents: Database Contents` (ODbL summary reference: `https://opendatacommons.org/licenses/odbl/summary/`), while the exact active publisher license field was not directly retrieved.
- **M1 Governance Requirement:** Unknown metadata (acquisition date, exact confirmed license text/version, local checksum, local row/label counts) must remain explicitly `unverified` or `pending` until verified directly from authorized acquisition and local file inspection.
- Do not download without authorized access; do not redistribute raw datasets, derived replay files, or restricted artifacts in Git or public deployments without confirmed license permission.

### 2.4 Data Governance Lifecycle
- Maintain a machine-generated dataset manifest capturing: publisher, source URL, retrieval/acquisition date (if verified), version, SHA-256 checksum, actual CSV schema, actual row count, actual label distribution, license/usage restrictions, attribution, retention policy, and permitted output policy.
- Preserve raw files immutably under `data/raw/`; store derived/normalized outputs separately under gitignored paths.
- Tests may only use isolated, explicitly labeled fixtures (e.g., minimal invalid/boundary CSV inputs) and must never fabricate financial transaction records.

---

## 3. Proposed System Architecture (M2–M14 Reference)

### 3.1 Dual-Path Architecture
1. **Offline Training Path:**
   Authorized immutable dataset -> quality audit -> chronological train / validation / held-out test split -> preprocessing fitted on training only -> class weighting -> baseline (`LogisticRegression`) & model comparisons (`RandomForest`, `XGBoost`, optional `IsolationForest`) -> calibration / validation threshold selection -> untouched test evaluation -> trusted trained artifact & MLflow model registry.
2. **Online Scoring Path:**
   Historical replay engine -> Kafka `transactions.raw` -> schema/data-quality validation -> `transactions.validated` (or `quarantine`/dead-letter topic) -> inference service (`V1`–`V28`, justified `Time`/`Amount`, never `Class`) -> prediction + explanation + review policy -> idempotent PostgreSQL persistence (`transactions.scored`, `fraud.alerts`) -> live metrics & secure REST/SSE FastAPI backend -> React intelligence console.

### 3.2 Proposed Event & Reliability Contracts
- **Proposed Event Fields:** `dataset_id`/version/checksum reference, `source_row_id`, `replay_run_id`, deterministic `event_id` (dataset hash + source row number), original relative `Time`, actual processing timestamp, `Amount`, `V1`–`V28`, `schema_version`. `Class` stored separately for post-prediction evaluation join.
- **Proposed Kafka Topics:** `transactions.raw`, `transactions.validated`, `transactions.scored`, `fraud.alerts`, and a quarantine/dead-letter topic.
- **Reliability Model:** At-least-once delivery + idempotent PostgreSQL persistence keyed by stable source identity and `replay_run_id`; bounded retries, poison-record quarantine, lag monitoring, crash/recovery reconciliation tests (no claims of global exactly-once or zero loss without measured proof).

### 3.3 Proposed Database Entities
`datasets`, `replay_runs`, `transactions`, `predictions`, `fraud_alerts`, `investigations`, `model_versions`, `evaluation_runs`, `data_quality_events`, `users`, `audit_logs`.

### 3.4 Candidate Technology Stack (Proposed for Future Milestones)
- **Languages:** Python 3.11, SQL, TypeScript
- **Data / Contracts:** Pydantic, Pandas, NumPy, Python Kafka consumers
- **Streaming & Storage:** Apache Kafka (Apache-2.0), PostgreSQL (PostgreSQL License), SQLAlchemy, Alembic
- **ML / XAI / MLOps:** scikit-learn, XGBoost, Isolation Forest, SHAP, MLflow (Apache-2.0)
- **API & Frontend:** FastAPI, REST/SSE or WebSockets, React, TypeScript, Tailwind CSS
- **Observability / Infra / Testing:** Prometheus, Grafana, structured logs, Docker Compose, GitHub Actions, Pytest, Playwright, k6 or Locust
- **Original Code License:** Apache-2.0 (approved).

### 3.5 Security & Privacy Boundaries
- **Sourcing/Ingestion:** Allowlisted local source, SHA-256 verification, bounded payload sizes, finite numeric validation, quarantine isolation.
- **Transport/Processing/DB:** Private container networking, least-privilege roles/ACLs, parameterized SQL, scoped service identities.
- **ML/API/Frontend:** Trusted artifact loading (no arbitrary pickle uploads), RBAC (`viewer`, `analyst`, `admin`), input/output validation, rate limiting, XSS/CSRF protections, redacted structured logs, correlation IDs, audit trail.
- **Secrets/CI:** Env vars / local secret storage only; pinned dependencies, SBOM, dependency/secret/container scanning.

### 3.6 Portfolio & Presentation Plan (Future Milestones)
- 3 audience layers: Recruiter (60s actual-processing proof video + optional static showcase explicitly labeled `"Recorded pipeline replay — not live backend processing"`), Hiring Manager (README, ADRs, measured benchmarks, ML evaluation, tests/CI, limitations), Senior Engineer (reproducible local Docker Compose setup + dataset acquisition instructions).
- Required ADRs (to be written as decisions are executed): historical replay vs. synthetic data, Kafka vs. synchronous API, PostgreSQL schema/constraints, class weighting vs. resampling, calibration & thresholding, idempotence & recovery, model promotion, local-first vs. cloud, data licensing/privacy, deferred tools.

---

## 4. Proposed 14-Milestone Roadmap (M1 Active)

| # | Milestone | Minimum Acceptance / Evidence | Status |
|---:|---|---|---|
| 1 | Repository foundation and dataset licensing | Confirm license/provenance and exact source, environment prerequisites, no secrets/data in Git, governance docs, manifest CLI, reproducible tests | In Progress |
| 2 | Data contracts and data reliability | Schema/validation on genuine records, explicit invalid inputs, deterministic identity, quarantine, regression tests | Planned |
| 3 | Historical replay | Preserve source values/order/time, bounded adjustable replay, run identity, verified counts | Planned |
| 4 | Kafka streaming / durable processing | Real producer/consumers and topics, restart/redelivery/offset behavior, observable lag, tests | Planned |
| 5 | PostgreSQL storage and lineage | Migrations, constraints, traceable source/run, idempotence, recovery reconciliation, DB permissions | Planned |
| 6 | Fraud classification baseline | Chronological splits, class weighting, Logistic Regression, held-out confusion matrix/PR metrics | Planned |
| 7 | Comparative ML and anomaly detection | Random Forest/XGBoost + optional Isolation Forest on same split; validation-driven selection | Planned |
| 8 | Explainable predictions and risk policy | SHAP/feature contributions, calibrated/relative score, validated thresholds, provenance/policy versions | Planned |
| 9 | MLflow, model lifecycle and drift | Versioned artifact, experiment tracking, controlled promotion/rollback, drift checks | Planned |
| 10 | Secure FastAPI | Auth/RBAC, validated endpoints, read/approval boundaries, security/API integration tests | Planned |
| 11 | Financial intelligence frontend | API-driven metrics/alerts, evidence, replay controls, accessibility, empty/loading/error states | Planned |
| 12 | Observability and failure recovery | Metrics/log correlation, intentional crash/restart reconciliation, measured performance/reliability | Planned |
| 13 | Security, Docker and CI/CD | Reproducible Compose, scoped services, scanning/tests, no leaked secrets/data, license/SBOM checks | Planned |
| 14 | Benchmarking and portfolio delivery | Measured performance/ML/recovery report, ADRs, README, 60s demo, optional licensed static showcase | Planned |

---

## 5. Milestone 1 Specific Scope & Deliverables

1. **Workspace & Environment Verification:** Python 3.11.0 in existing `.venv`, `pytest 9.2.0`, Windows PowerShell, Git branch `main`, remote `https://github.com/thekartikingle/DataStack.git`. Do not recreate repo/venv or install new dependencies.
2. **Governance & Documentation Files:**
   - `SPEC.md` (this specification)
   - `README.md`
   - `ROADMAP.md`
   - `LEARNING_LOG.md`
   - `SECURITY.md`
   - `DATA_LICENSES.md`
   - `THIRD_PARTY_NOTICES.md`
   - `LICENSE` (Apache-2.0)
   - `.gitignore` (datasets, derived data, model artifacts, credentials, venvs, caches, restricted outputs)
   - `pyproject.toml`
   - Development dependency lock file (`requirements-dev.lock` recorded from actual `.venv` `pip freeze` / installed metadata)
3. **Minimal Python Package (`datastack`):**
   - Clean `src/datastack/` layout (or minimal package layout configured in `pyproject.toml`), standard-library only (no external runtime dependencies).
   - Dataset manifest module and CLI (`python -m datastack.manifest ...` or entry point) calculating from an actual CSV file:
     - SHA-256 checksum
     - Actual CSV schema (column names in exact order, column count)
     - Actual row count
     - Actual label distribution (`Class` value counts / unknown-nonbinary handling without hardcoding)
     - Dataset provenance and licensing metadata (explicitly marking unverified metadata as `unverified`, never hardcoding dataset statistics)
     - Support JSON and human-readable output, plus graceful handling of missing dataset file (`data/raw/creditcard.csv` absent -> clear pending/not-found status without fabricating counts).
4. **Tests (`tests/`):**
   - Pytest suite covering manifest calculation, missing files, malformed CSV inputs, invalid headers, invalid labels, deterministic checksums, CLI output/exit codes, and explicit unverified metadata defaults.
   - Use isolated, explicitly labeled test fixtures only (synthetic minimal schema/edge-case test fixtures, never fabricated financial transaction records).
5. **Out of Scope for M1:** Kafka, PostgreSQL, ML training, FastAPI, React, Docker provisioning, cloud deployment, M2+ features, installing dependencies, committing or pushing.
