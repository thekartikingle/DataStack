# DataStack Architecture

This document describes the **actual implemented architecture** of DataStack (Milestones 1–14) on local Docker Compose and Python 3.11. It explicitly distinguishes **historical dataset replay** from live banking traffic, **offline ML training** from **on-request inference**, and **streaming Kafka-to-PostgreSQL persistence** from **synchronous scoring via FastAPI**.

> **Important Scope Boundary:** DataStack maintains two distinct historical replay paths: (1) the **Kafka/PostgreSQL ingestion pipeline** (`datastack.replay` → Kafka → `datastack.kafka_persistence` → PostgreSQL, without automatic consumer-side inference), and (2) the **in-memory interactive evaluation replay** inside FastAPI (`Fraud Detection` Quick Replay / Full Evaluation), which scores bounded batches from the SHA-256-verified held-out test split directly in memory without modifying canonical persisted tables. TreeSHAP explanations execute strictly **on request** via `POST /api/v1/explain`.

---

## 1. High-Level System Architecture

```mermaid
flowchart LR
    subgraph Source["Authorized Local Dataset (Gitignored)"]
        CSV["data/raw/creditcard.csv<br/>ULB / Worldline<br/>284,807 rows · SHA-256 verified"]
    end

    subgraph Offline["Offline Path (Batch / Human-Triggered)"]
        AUDIT["datastack.audit<br/>Schema & Quality Audit"]
        TRAIN["datastack.ml_baseline / ml_compare<br/>Chronological 70/15/15 Split"]
        XAI["datastack.ml_risk<br/>Validation TreeSHAP & Policy m8-v1.0"]
        MLF["MLflow Tracking & Registry<br/>SQLite + Local Artifacts (v1..v3, champion=v2)"]
        LBL["datastack.label_import<br/>Offline Ground-Truth Labels"]
    end

    subgraph Streaming["Historical Replay & Persistence Path (Not Live Bank Traffic)"]
        REPLAY["datastack.replay<br/>Monotonic Clock · No Class"]
        KAFKA["Apache Kafka 3.9.0 KRaft<br/>datastack.transactions.v1 (3p, RF=1)"]
        PERSIST["datastack.kafka_persistence<br/>Manual Commit After DB Commit"]
        PG[("PostgreSQL 16.6-alpine<br/>127.0.0.1:5433")]
    end

    subgraph Serving["On-Request Serving & UI"]
        NGINX["Nginx 1.30.9 Reverse Proxy<br/>127.0.0.1:8080 · React SPA"]
        API["FastAPI Backend (non-root)<br/>127.0.0.1:8000 · Immutable Snapshot"]
    end

    subgraph Obs["Observability"]
        EXP["datastack.monitoring_collector<br/>127.0.0.1:9101"]
        PROM["Prometheus v2.55.1<br/>127.0.0.1:9090"]
        GRAF["Grafana 11.3.1<br/>127.0.0.1:3000"]
    end

    CSV --> AUDIT
    AUDIT --> TRAIN
    TRAIN --> XAI
    TRAIN --> MLF
    XAI --> MLF
    CSV --> LBL --> PG

    CSV --> REPLAY --> KAFKA --> PERSIST --> PG
    MLF -. "Startup verified snapshot<br/>(champion random_forest v2)" .-> API
    PG -- "Read-only role<br/>(datastack_ro_user)" --> API
    NGINX -- "Server-side X-API-Key" --> API

    API -- "Bearer /metrics" --> PROM
    EXP -- "Kafka lag + PG probes" --> PROM
    KAFKA -. "Admin/Offset probe" .-> EXP
    PG -. "datastack_ro_user" .-> EXP
    PROM --> GRAF
```

---

## 2. Historical Replay & Kafka Ingestion Flow

```mermaid
sequenceDiagram
    participant CSV as data/raw/creditcard.csv
    participant R as datastack.replay (M3)
    participant P as datastack.kafka_producer (M4)
    participant K as Kafka (datastack.transactions.v1)
    participant C as datastack.kafka_persistence (M5)
    participant DB as PostgreSQL (M5)

    R->>CSV: Verify SHA-256 (76274b69...)
    loop Each source row (1..N)
        R->>R: Validate row & derive event_id = SHA256(dataset_sha:row:source_row_id)
        R->>R: Assign replay_run_id & UTC processing_timestamp_utc
        R->>P: Emit TransactionEvent (Class excluded)
        P->>K: Produce key=event_id, value=inference JSON (acks=all, idempotent)
        K-->>P: Delivery callback ACK
    end
    P->>P: Bounded flush & exact identity accounting

    loop At-least-once consumer loop
        K-->>C: Poll message (auto-commit & auto-offset-store disabled)
        C->>C: Validate key == event_id, schema, no duplicate keys, no Class
        C->>DB: Ensure IDLE -> BEGIN -> upsert transaction + lineage -> COMMIT
        DB-->>C: Transaction committed
        C->>K: Synchronous offset commit & verify TopicPartition error
    end
```

---

## 3. PostgreSQL Persistence & Lineage Schema

```mermaid
erDiagram
    datasets {
        text dataset_sha256 PK
        text dataset_name
        text publisher
        text primary_source_url
        text license_status
        timestamptz registered_at_utc
    }
    replay_runs {
        text replay_run_id PK
        text dataset_sha256 FK
        timestamptz started_at_utc
    }
    transactions {
        text event_id PK
        text dataset_sha256 FK
        bigint source_row_id
        text schema_version
        double time_seconds
        double amount
        double v1_to_v28
        timestamptz first_seen_at_utc
    }
    transaction_labels {
        text event_id PK_FK
        text dataset_sha256 FK
        bigint source_row_id
        text schema_version
        smallint label
        timestamptz imported_at_utc
    }
    kafka_ingestion_lineage {
        bigserial lineage_id PK
        text event_id FK
        text replay_run_id FK
        text consumer_group
        text topic
        integer partition_id
        bigint kafka_offset
        timestamptz processing_timestamp_utc
        timestamptz ingested_at_utc
    }
    schema_migrations {
        text version PK
        text checksum_sha256
        timestamptz applied_at_utc
    }

    datasets ||--o{ replay_runs : "scopes"
    datasets ||--o{ transactions : "proves origin"
    transactions ||--o| transaction_labels : "offline join only (no Class in inference)"
    transactions ||--o{ kafka_ingestion_lineage : "observed via"
    replay_runs ||--o{ kafka_ingestion_lineage : "groups"
```

---

## 4. Offline ML Training & Model Lifecycle

```mermaid
flowchart TD
    DATA["Verified ULB CSV (284,807 rows, 492 fraud)"] --> SPLIT["Chronological 70/15/15 Split<br/>Train 199,364 · Val 42,722 · Test 42,721"]
    SPLIT --> FEAT["Exact 30 Features (Time, Amount, V1..V28)<br/>Class & metadata excluded"]
    FEAT --> MODELS["Train-Only Preprocessing & Model Fits<br/>LogReg (M6) · RF (6) · XGB (6) · IsoForest (4, label-free)"]
    MODELS --> VALSEL["Validation AP Selection<br/>Winner: random_forest (rf_06, Val AP 0.876412)"]
    VALSEL --> TESTEVAL["Untouched Held-Out Test Eval<br/>RF Test AP 0.780262 · F1 0.7879 · CM 42661/8/13/39"]
    VALSEL --> POLICY["Validation-Only 3-Tier Policy (m8-v1.0)<br/>L=0.059701 · H=0.145458 · HIGH P=81.03% · Recall=91.07%"]
    VALSEL --> SHAP["TreeSHAP Global Summary (n=500, seed=42)<br/>tree_path_dependent · raw predict_proba"]
    MODELS --> REG["MLflow SQLite Registry<br/>4 versions · alias champion=random_forest v2"]
    POLICY --> REG
    REG --> DRIFT["Historical Validation Drift Report (schema 1.1)<br/>5 windows · score PSI 0.0418..0.0596"]
```

---

## 5. Verified Model Serving & On-Request SHAP Explanation

```mermaid
flowchart LR
    START["FastAPI Lifespan Startup"] --> REC["Verify MLflow Lifecycle<br/>Reconciled = true · 0 unresolved"]
    REC --> LEDGER["Verify Registered Bundle SHA-256<br/>against registry_verifications.json"]
    LEDGER --> POL["Verify M8 Policy (m8-v1.0)<br/>model_sha256 & dataset_sha256 match"]
    POL --> SNAP["Immutable ServingSnapshot<br/>RF model + TreeExplainer + thresholds"]

    REQ["POST /api/v1/predict or /explain<br/>30 strict finite floats (extra=forbid)"] --> AUTH["Constant-time X-API-Key<br/>+ 64 KiB body limit"]
    AUTH --> SEM["BoundedSemaphore (max 4 concurrent)<br/>503 SERVICE_OVERLOADED if saturated"]
    SEM --> SNAP
    SNAP --> PRED["Uncalibrated score + Advisory tier<br/>LOW / MEDIUM / HIGH (never auto-blocks)"]
    SNAP --> EXPL["Local TreeSHAP (30 contributions)<br/>Additivity verified (residual <= 1e-6)"]
```

---

## 6. Frontend, Nginx & API Security Boundaries

```mermaid
flowchart LR
    BROWSER["Analyst Browser<br/>React 19 SPA · Zero Secrets"] -->|"127.0.0.1:8080<br/>Host/Origin validated"| NGINX["Nginx 1.30.9 (USER nginx, uid=101)<br/>CSP · XFO · nosniff · no-store<br/>Route/Method/Query Allowlist<br/>Blocks .., //, %2e, %2f, %5c, %00, HEAD"]
    NGINX -->|"Strips client X-API-Key/Auth/Cookie<br/>Injects runtime DATASTACK_API_KEY"| API["FastAPI (USER datastack, uid=10001)<br/>no-new-privileges · 2 GiB / 2 CPU<br/>Strict Pydantic · 64 KiB cap"]
    API -->|"SET TRANSACTION READ ONLY<br/>datastack_ro_user"| PG[("PostgreSQL 16.6<br/>127.0.0.1:5433")]
    API -->|"Read-only mount"| ART["./artifacts:ro<br/>(no raw CSVs, no .env)"]
```

> **Note:** In the Docker Compose `--profile app` configuration, `api` also mounts `./data/raw/creditcard.csv` read-only solely to power the SHA-256-verified in-memory `Quick Replay` / `Full Evaluation` endpoints (canonical PostgreSQL read pool remains `datastack_ro_user`, read-only).

---

## 9. Interactive In-Memory Evaluation Replay vs. Kafka/PostgreSQL Ingestion

| Aspect | Kafka / PostgreSQL Ingestion Pipeline (CLI) | Interactive Evaluation Replay (`Fraud Detection` UI) |
|---|---|---|
| **Purpose** | Durable streaming ingestion, deterministic identity, and lineage storage | Interactive model evaluation on the held-out test split (`242087–284807`) |
| **Execution Path** | `datastack.replay` → Kafka (`datastack.transactions.v1`) → `datastack.kafka_persistence` → PostgreSQL | `ReplayManager` inside FastAPI → `ServingService.predict_batch` (in memory) |
| **Database Writes** | Persists canonical `transactions` and `kafka_ingestion_lineage` (commit DB before Kafka offset) | **None** — keeps canonical persisted PostgreSQL tables completely untouched |
| **Label Handling** | `Class` excluded; imported separately offline to `transaction_labels` | `Class` excluded from model inputs; compared afterward against fixed threshold (`0.225616`) |
| **Modes** | Configurable paced/unpaced stream | **Quick Replay** (label-blind rotating window) & **Full Evaluation** (`42,721` rows once) |

---

## 7. Prometheus & Grafana Observability

```mermaid
flowchart LR
    API["datastack-api:8000/metrics<br/>Bearer DATASTACK_METRICS_TOKEN"] -->|"15s scrape"| PROM["Prometheus v2.55.1<br/>127.0.0.1:9090<br/>5 alert rules"]
    EXP["datastack-exporter:9101/metrics<br/>Kafka lag + PG connectivity + CLI snapshots"] -->|"15s scrape"| PROM
    SELF["Prometheus :9090/metrics"] -->|"15s scrape"| PROM
    PROM --> GRAF["Grafana 11.3.1<br/>127.0.0.1:3000<br/>Provisioned dashboards (auth required)"]
    LOG["Structured JSON Logs (stderr)<br/>DSN/API key/Bearer redacted"]
```

---

## 8. CI & Security Scanning Workflow (`.github/workflows/ci.yml`)

```mermaid
flowchart TD
    TRIG["Push / PR to main<br/>permissions: contents: read"] --> J1["backend-tests<br/>Python 3.11 · pip check<br/>pytest -m 'not integration'"]
    TRIG --> J2["frontend-checks<br/>Node 24 · npm ci · typecheck<br/>Vitest (14) · build · npm audit"]
    TRIG --> J3["docker-and-compose<br/>Compose --profile app config<br/>Build api & frontend images<br/>Trivy 0.58.1 (--exit-code 1, vuln+secret)"]
    TRIG --> J4["security-scans<br/>Gitleaks v8.21.2 (full history, --redact)<br/>scripts/ci_pip_audit.py (pip-audit 2.8.0)<br/>90-day pillow 13.0.0 exception -> 2027-03-31"]
```

---

## Dataset Attribution & License Scope

Aggregate counts, model metrics, risk-policy metrics, and drift summaries referenced in this document derive from the **ULB / Worldline Credit Card Fraud Detection** dataset ([Kaggle source](https://www.kaggle.com/datasets/mlg-ulb/creditcardfraud)) by the Machine Learning Group, Université Libre de Bruxelles (ULB) and Worldline, made available under [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/) (database) and [DbCL 1.0](https://opendatacommons.org/licenses/dbcl/1-0/) (contents).

Original DataStack source code and documentation are licensed under **Apache-2.0** ([LICENSE](../LICENSE)), which does **not** apply to the third-party dataset. Raw datasets, derived data, and trained model artifacts are not redistributed by this repository; see [DATA_LICENSES.md](../DATA_LICENSES.md) for conditional derivative-database obligations.
