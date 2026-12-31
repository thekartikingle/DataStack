# DataStack — Technical Specification (`SPEC.md`)

**Canonical Name:** DataStack
**Product:** Real-Time Financial Fraud & Risk Intelligence Platform with Data Reliability
**Status:** **All 14 development milestones completed (`14/14 — 100%`)** (M1–M13 commits `4619631`..`01eae46`, all 4 M13 remote CI jobs passed; M14 mentor approved; `224 passed, 2 skipped, 4 warnings in 178.87s` backend, `13 passed` frontend, `237` total passing tests, `pip check` clean; final GitHub Actions verification and `v1.0.0` publication pending).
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
1. **Build only the current milestone** (All 14 development milestones completed — `14/14`, `100%`; M14 mentor approved; final GitHub Actions verification and `v1.0.0` publication pending).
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

### 2.2 Verified Local Reference Facts (M1 Evidence)
Local inspection of `data/raw/creditcard.csv` (`2026-12-29`, verified by PowerShell SHA-256 and `datastack.manifest`):
- File size: `150828752` bytes; SHA-256: `76274b691b16a6c49d3f159c883398e03ccd6d1ee12d9d8ee38f4b4b98551a89` (local reference identity only, not independent cryptographic publisher authentication).
- Measured schema/counts: `31` columns; `284807` rows (`284315` legitimate `Class=0`, `492` fraud `Class=1`, `0.172749%` prevalence).
- Columns:
  - `Time`: elapsed seconds from first transaction (relative time, not an absolute wall-clock timestamp).
  - `V1`–`V28`: anonymized numerical PCA-derived features (original semantic attributes and publisher PCA procedure are undisclosed; never invent interpretations such as location or merchant).
  - `Amount`: recorded transaction amount (currency unspecified; do not invent currency conversion).
  - `Class`: binary historical label (`1` = fraud, `0` = legitimate).
- **Local Verification Rule:** Never hardcode dataset counts or quality audit results in code; always compute dynamically from the actual file.

### 2.3 Licensing and Redistribution Rules
- Kaggle publisher declaration verified (`2026-12-29`): `"Database: Open Database, Contents: Database Contents"`.
- Full ODbL 1.0 (`https://opendatacommons.org/licenses/odbl/1-0/`; Sections `2.3`, `3.1`, `4.3`, `4.4–4.6`) and DbCL 1.0 (`https://opendatacommons.org/licenses/dbcl/1-0/`) texts reviewed.
- `redistribution_permitted=False` is retained as a DataStack **local-only project policy** (not a blanket ODbL prohibition); public outputs require separate publication review. **Apache-2.0** ([LICENSE](LICENSE)) applies solely to original DataStack source code and documentation — **not** to the third-party ULB/Worldline dataset (ULB Machine Learning Group & Worldline, [Kaggle source](https://www.kaggle.com/datasets/mlg-ulb/creditcardfraud), [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/), [DbCL 1.0](https://opendatacommons.org/licenses/dbcl/1-0/)). Unknown `acquisition_date` and `dataset_version` remain `unverified`; see [DATA_LICENSES.md](DATA_LICENSES.md) for conditional derivative-database obligations.
- Do not commit or redistribute raw datasets, derived replay files, or restricted artifacts in Git or container images.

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

## 4. Proposed 14-Milestone Roadmap (M4 Active)

| # | Milestone | Minimum Acceptance / Evidence | Status |
|---:|---|---|---|
| 1 | Repository foundation and dataset licensing | Governance docs, ODbL 1.0 & DbCL 1.0 review, local dataset SHA-256 verification, manifest CLI, `pytest` suite | Completed (`4619631`, 38 passed in 0.51s) |
| 2 | Data contracts and data reliability | Typed contracts, deterministic `event_id`, label isolation, structured quarantine, streaming quality audit CLI, regression tests | Completed (`b185254`, 83 passed in 0.92s) |
| 3 | Historical replay | Preserve source values/order/time, bounded adjustable/unpaced replay, unique `replay_run_id`, monotonic scheduling, atomic JSONL output, verified counts | Completed (`293c3d3`, 108 passed, 1 skipped) |
| 4 | Kafka streaming / durable processing | Single-node KRaft Compose (`apache/kafka:3.9.0`, `CONTROLLER://kafka:9093`), `confluent-kafka==2.16.2`, explicit topic init (`datastack.transactions.v1`, 3 partitions, RF=1), idempotent producer, fail-fast manual-commit consumer, order-independent identity reconciliation, live 100-event E2E + 120 passed tests | Completed (`c8456f8`) |
| 5 | PostgreSQL storage and lineage | `postgres:16.6-alpine` (`127.0.0.1:5433`), `psycopg[binary]==3.3.11`, 2 applied & repeatable checksum-verified SQL migrations, strict `transactions` / `transaction_labels` / `kafka_ingestion_lineage` separation, DB-commit-before-Kafka-commit persistence consumer, offline label import, restart durability, 133 passed, 1 skipped in 20.42s | Completed (100 canonical tx, 100 labels, 200 lineage, 0 unlabeled) |
| 6 | Fraud classification baseline | Chronological 70/15/15 splits, training-only `StandardScaler`, balanced `LogisticRegression` (`n_iter=37/1000`), validation max-F1 threshold `0.999993`, held-out test AP `0.7069` / ROC-AUC `0.9772`, checksum-verified artifact reload, exception-based backup/rollback, 156 passed, 2 skipped in 38.56s | Completed (`4d4c1d4`, mentor approved) |
| 7 | Comparative ML and anomaly detection | Reused M6 `LogisticRegression` (unchanged), bounded `RandomForestClassifier` (6), `XGBClassifier` (6, CPU `xgboost==3.2.0`), label-free `IsolationForest` (4) on exact M6 split; validation AP selected `random_forest` (`rf_06`, Val AP `0.876412`, Test AP `0.780262`, P `0.8298`, R `0.7500`, F1 `0.7879`, CM `42661/8/13/39`); curves + 4 model checksums verified; `pip check` passed; `170 passed, 2 skipped in 51.30s` | Completed (mentor approved) |
| 8 | Explainable predictions and risk policy | `shap==0.51.0` TreeExplainer (`tree_path_dependent`, `raw` / `predict_proba`), validation-only global summary (`n=500`, `seed=42`, `max_resid=1.228e-13`, unchanged), local validation explanation (`row=223619`, `resid=1.207e-13`), versioned 3-tier policy `m8-v1.0` (`L=0.059700642980824024`, `H=0.14545796133835204`, HIGH precision `81.03%`, combined recall `91.07%`, alerts `165/42722` `3.86/1000`, missed `5`), `pip check` clean, `182 passed, 2 skipped in 63.34s` | Completed (mentor approved; Git publication pending) |
| 9 | MLflow, model lifecycle and drift | `mlflow==3.19.0` (SQLite + HTTP `127.0.0.1:5000`), 4 historical runs (`267` metrics, `63` params; `M6: 4d4c1d4`, `M7: ed1e7d1`), 4 registered versions (`champion=random_forest v2`, `m8-v1.0`, `reconciled=true`, `0` unresolved), drift schema `1.1` (`709bfdc2...`, `42,722` validation tx, `165` alerts), `pip check` clean, `189 passed, 2 skipped, 3 warnings in 128.59s` | Completed (mentor approved) |
| 10 | Secure FastAPI | Application factory + lifespan (`datastack.api`), `X-API-Key` constant-time auth (fail-closed if weak/missing), strict Pydantic v2 + overflow guard + chunked `413` / invalid `Content-Length` `400` middleware, bounded `psycopg_pool` read-only DB access with partial-init cleanup & deterministic pagination, verified MLflow `champion` (`random_forest v2`) + `TreeExplainer` + immutable `m8-v1.0` policy + cached M7/M9 monitoring snapshots, M9 `expected_m6_model_sha256` fix, `201 passed, 2 skipped, 4 warnings in 171.42s`, `pip check` & `git diff --check` clean | Completed (mentor approved) |
| 11 | Financial intelligence frontend | React 19 + TypeScript (strict) + Vite 8 + Tailwind CSS 4 + Recharts + Lucide + TanStack Query Monospace Blueprint dashboard (`frontend/`), 9 pages, bundled JetBrains Mono (`OFL-1.1`), strict allowlisted loopback Vite API proxy with server-side `X-API-Key` injection, `tsc --noEmit` clean, `13 passed` Vitest/RTL tests, production build `2.36s`, live proxy smoke test passed | Completed (`860ba37`) |
| 12 | Observability and failure recovery | `prometheus-client==0.27.0`, structured JSON logging (`datastack.logging_utils`), centralized metrics + authenticated `/metrics`, live Kafka lag + PG + CLI snapshot exporter (`9101`), `prom/prometheus:v2.55.1` (`9090`), `grafana/grafana:11.3.1` (`3000`), 5 alert rules, `datastack.recovery_verify`, DB recovery fix, `210 passed, 2 skipped, 4 warnings` | Completed (`51154dc`) |
| 13 | Security, Docker and CI/CD | Digest-pinned patched non-root `Dockerfile.backend` (`python:3.11.18-slim` Debian `13.8`, `TRIVY_API_EXIT=0`, `0C/0H` fixable, `0C/54H` unfixed) & `frontend/Dockerfile` (`nginx:1.30.9-alpine` Alpine `3.24.4`, `TRIVY_FE_EXIT=0`, `0/0/0/0`), `migrations/003_least_privilege_roles.sql`, `ci_pip_audit.py` (`pillow 13.0.0` 90-day exception -> `2027-03-31`), all 4 remote GitHub Actions CI jobs passed | Completed (`01eae46`) |
| 14 | Benchmarking and portfolio delivery | `datastack.benchmarks`, genuine ML/SHAP & API/Nginx (`146,400` req: `128,451` `200`, `17,948` `503`, `1` timeout) & isolated Kafka/PG (`1,000 × 3` fresh + replay; `public` counts `100/100/215` unchanged; `10k`/`50k` unexecuted), `224 passed, 2 skipped, 4 warnings in 178.87s` backend / `13 passed` frontend (`237` total), `pip check` clean, `docs/ARCHITECTURE.md`, `docs/DEMO_SCRIPT.md`, `docs/PORTFOLIO.md`, draft `docs/RELEASE_NOTES_v1.0.0.md`, `README.md` | Completed (mentor approved; final CI & `v1.0.0` publication pending) |

---

## 5. Milestone 3 Specific Scope & Deliverables

1. **Streaming Historical Replay (`datastack/replay.py`):** Standard-library generator-based replay over the verified immutable source CSV reusing M2 `TransactionEvent` contracts and M1 safe-output/checksum guards.
2. **Identity & Timestamps:** Unique `replay_run_id` generated per execution; deterministic `event_id` preserved across replay runs; original relative `Time` preserved untouched; genuine UTC `processing_timestamp_utc` assigned at emission.
3. **Scheduling & Modes:** Adjustable historical replay speed (`speed > 0`, finite, non-boolean), explicit `--unpaced` mode (mutually exclusive with `--speed`), `--max-events` bound, monotonic-clock drift-minimizing scheduling, equal-timestamp handling, and strict rejection of chronological `Time` violations.
4. **Label Isolation & Output Safety:** Emit `event.to_inference_payload()` only (`Class` excluded). Optional local JSONL output is gitignored, validated against raw data/input/alias paths, and finalized atomically via a sibling temporary file + `os.replace`.
5. **Reconciliation & Testing (`tests/test_replay.py`):** Reconcile `total_inspected == emitted_events + rejected_records`; fail non-zero on incomplete/fatal runs. Preserve all 83 M1/M2 tests and add deterministic injectable-clock replay tests.
6. **Out of Scope for M3:** Kafka, PostgreSQL, ML training, FastAPI, React, Docker provisioning, cloud deployment, installing dependencies, committing or pushing.
