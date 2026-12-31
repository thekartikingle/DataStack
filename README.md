# DataStack

**Real-Time Financial Fraud & Risk Intelligence Platform with Data Reliability**

> **Status:** Milestones 1–12 Completed (**12/14 — 85.71%**; M1–M12 commits `4619631`..`51154dc`); **Milestone 13 — Security, Docker & CI: In Progress / Awaiting Final Mentor Review** (`215 passed, 2 skipped, 4 warnings in 198.18s`, frontend `13 passed`, `COMPOSE_EXIT=0`, `npm audit: 0`, Gitleaks `0` on history + 124 working-tree files, Trivy CI gates **`exit 0`** on both app images with vuln+secret scanning enabled, `ci_pip_audit.py` **`exit 0`** with approved 90-day `pillow==13.0.0` exception active until `2027-03-31`, 7/7 containers healthy, 3/3 Prometheus targets `up`, `git diff --check` clean).
> **Security Posture Notice:** DataStack is **not** production-security-cleared; 54 unfixed Debian 13 OS HIGHs in `datastack-api:local` and known CVEs across the 4 local infrastructure images remain documented maintenance risks. Milestone 14 is not started yet.

---

## Project Overview

DataStack is an independent portfolio engineering system (Project 02 of the Stack Series) designed to model how a financial intelligence platform validates, replays, scores, explains, audits, and monitors historical transaction records reliably and securely.

### Strict Scope & Advisory Boundaries
- **Advisory / Educational Only:** Future scoring policies classify records into advisory analyst review categories (`low risk`, `needs review`, `priority investigation`). DataStack never executes payments, charges cards, freezes accounts, or blocks real transactions.
- **Genuine Historical Data Only:** Never fabricate financial transactions, labels, customer identities, or benchmark metrics.
- **No Unverified Regulatory Claims:** References to payment security principles do not constitute PCI DSS certification or production banking readiness.
- **Independent Product:** Standalone repository, architecture, and lifecycle with zero dependency on other Stack Series projects.

---

## Architecture (M1 Completed, M2 Implemented, Proposed M3–M14 Target)

### Completed in Milestone 1 (`4619631`)
- Governance, security, licensing, and dependency records (`SPEC.md`, `DATA_LICENSES.md`, `SECURITY.md`, `THIRD_PARTY_NOTICES.md`, `LICENSE`, `requirements-dev.lock`).
- Standard-library dataset manifest CLI (`datastack.manifest`) with strict CSV parsing, checksum-bound local reference provenance, and `--output` immutability guards.
- Automated `pytest` verification suite (`38 passed in 0.51s` independent verification).

### Completed in Milestone 2 (`b185254`)
- Typed, versioned standard-library contracts (`datastack.contracts`): `TransactionEvent` (`schema_version="1.0"`, `dataset_sha256`, 1-based `source_row_id`, deterministic `event_id`, relative `Time`, `Amount`, immutable `MappingProxyType` `V1`–`V28`, optional `replay_run_id`/`processing_timestamp_utc`) and separate `GroundTruthLabel` linked by `event_id`. `Class` never appears in `to_inference_payload()`.
- Deterministic identity algorithm: `sha256(f"{dataset_sha256.lower()}:row:{source_row_id}".encode("utf-8")).hexdigest()` with strict `\A[0-9a-fA-F]{64}\Z` `fullmatch` checksum validation.
- Strict validation & redacted quarantine (`QuarantineRecord` / `FieldError`) with stable reason codes, `OverflowError` handling, and atomic temporary-file quarantine writes (no raw payload logging).
- Streaming data quality audit CLI (`datastack.audit`) verifying SHA-256 against the M1 reference, reconciling `total_inspected == valid_records + rejected_records`, tracking missing/non-finite values, `Time` ordering violations, duplicate `event_id`s, and informational duplicate numeric rows computed from canonical validated floats (never deduplicating genuine rows). Exact duplicate tracking uses `O(n)` memory in the number of valid records.

### Proposed Future Architecture (Not Yet Implemented)
- **Offline Training Path:** Quality audit -> chronological split -> training-only preprocessing -> class-weighted supervised models (`LogisticRegression`, `RandomForest`, `XGBoost`) + optional `IsolationForest` -> validation thresholding/calibration -> untouched held-out evaluation -> MLflow registry.
- **Online Scoring Path:** Historical replay -> Kafka (`transactions.raw`, `transactions.validated`, `transactions.scored`, `fraud.alerts`, quarantine/DLQ) -> schema & data quality validation -> inference service (excluding `Class`) -> SHAP/feature contributions -> idempotent PostgreSQL persistence -> FastAPI RBAC backend -> React analyst console.

See [SPEC.md](SPEC.md) and [ROADMAP.md](ROADMAP.md) for full details.

---

## Verified Local Environment & Dataset Evidence (Milestone 1)

| Component | Verified Value |
|---|---|
| OS / Shell | Windows PowerShell |
| Python | 3.11.0 (`.venv`) |
| Test Runner | `pytest 9.2.0` (`215 passed, 2 skipped, 4 warnings in 198.18s` with M13 + live Kafka/PostgreSQL integration tests; 2 Windows directory symlink skips; frontend Vitest `13 passed`) |
| Approved M4/M5 Versions | `confluent-kafka==2.16.2` (`Apache-2.0`), `psycopg[binary]==3.3.11` (`LGPL-3.0-only`), `apache/kafka:3.9.0`, `postgres:16.6-alpine` (bound to `127.0.0.1:5433` to avoid host port `5432` conflict) |
| M5 Live Persistence & Restart | `100` canonical transactions, `100` separate ground-truth labels (`0` unlabeled), `200` lineage observations across 2 replay runs (`replay-aadacf8fcc274512bf1b1c3ddeb43059`, `replay-d64ac0ef1041418e9d56b04f5bf12afe`); persisted intact after `docker compose restart postgres` |
| M4 Live Kafka E2E (`datastack.transactions.v1`) | Run `replay-ec7e462d57f94fa1a4d655d6059b9b1f`; `100` attempted/acknowledged, `0` failed, `100` unique validated events, `0` duplicates/invalid/commit errors, `100` stale skipped, partitions `{"0": 31, "1": 31, "2": 38}`, order-independent reconciliation `True` |
| Git Branch / Remote | `main` -> `https://github.com/thekartikingle/DataStack.git` |
| Original Code License | `Apache-2.0` |
| Dataset (`data/raw/creditcard.csv`) | **Acquired locally** (`150828752` bytes; local reference SHA-256 `76274b691b16a6c49d3f159c883398e03ccd6d1ee12d9d8ee38f4b4b98551a89`) |
| Measured Local Dataset Counts | `31` columns; `284807` rows (`284315` legitimate `Class=0`, `492` fraud `Class=1`, `0.172749%` prevalence) |
| Dataset License Review | **ODbL 1.0 & DbCL 1.0 reviewed (`2026-12-29`)** — Kaggle declaration `"Database: Open Database, Contents: Database Contents"`; local-only project policy (`redistribution_permitted=False`); public outputs require separate publication review |
| M2 Quality Audit (`data/raw/creditcard.csv`) | `284807` inspected, `284807` valid, `0` rejected, `reconciled=True`, `0` missing/non-finite, `0` `Time` ordering violations, `0` duplicate `event_id`s, `1081` duplicate numeric rows (informational; not deduplicated) |
| M3 Bounded Replay (`--unpaced --max-events 100`) | Run `replay-90b4ca465b0f4aca9452db789dd773fb`; `100` inspected, `100` emitted, `0` rejected, `reconciled=True`, `Time` `0.0 -> 68.0`, `outputs/m3_replay_sample.jsonl` (gitignored, restricted to project `outputs/`) |

---

## Dataset Acquisition & Manifest Usage

DataStack targets the **ULB / Worldline Credit Card Fraud Detection** dataset:
- Primary URL: `https://www.kaggle.com/datasets/mlg-ulb/creditcardfraud`
- Expected local path (gitignored, local-only): `data/raw/creditcard.csv`

Do not commit or redistribute raw datasets or derived transaction-level exports. See [DATA_LICENSES.md](DATA_LICENSES.md) for the verified publisher declaration (`Database: Open Database, Contents: Database Contents`), full ODbL 1.0 / DbCL 1.0 legal review notes (Sections 2.3, 3.1, 4.3, 4.4–4.6), local-only project policy, and checksum reference boundaries.

### Running the Dataset Manifest CLI

Check dataset status (human-readable):

```powershell
.\.venv\Scripts\python.exe -m datastack.manifest
```

Inspect a specific CSV file as JSON:

```powershell
.\.venv\Scripts\python.exe -m datastack.manifest --path data/raw/creditcard.csv --format json
```

### Running the Dataset Quality Audit CLI (M2)

Run the streaming quality audit against the local dataset (human-readable):

```powershell
.\.venv\Scripts\python.exe -m datastack.audit
```

Run as JSON (with optional gitignored quarantine JSONL output):

```powershell
.\.venv\Scripts\python.exe -m datastack.audit --path data/raw/creditcard.csv --format json --quarantine-output outputs/quarantine.jsonl
```

### Running the Historical Replay CLI (M3)

Run a bounded unpaced replay against the verified local dataset (human-readable):

```powershell
.\.venv\Scripts\python.exe -m datastack.replay --unpaced --max-events 100
```

Run as JSON with optional gitignored JSONL inference-event export (restricted to the resolved project `outputs/` directory):

```powershell
.\.venv\Scripts\python.exe -m datastack.replay --unpaced --max-events 100 --format json --output outputs/replay_events.jsonl
```

### Milestone 4 (In Progress — Kafka Integration)
- **Infrastructure (`docker-compose.yml`):** Single-node official `apache/kafka:3.9.0` in KRaft mode (no ZooKeeper, no UI), persistent volume `kafka_data`, auto topic creation disabled (`KAFKA_AUTO_CREATE_TOPICS_ENABLE=false`), host access bound to `127.0.0.1:9092`, internal listener `kafka:29092`, controller listener `CONTROLLER://kafka:9093`, health check included.
- **Kafka Configuration (`datastack/kafka_config.py`):** Validated `KafkaConfig` with `broker.address.family="v4"` (avoiding Windows IPv6 `[::1]:9092` reconnect stalls), bounded timeouts (`[1.0, 300.0]` s), `enable.auto.commit=False`, `enable.auto.offset.store=False`, topic `datastack.transactions.v1` (`3` partitions, replication factor `1`), explicit topic creation, and config mismatch validation.
- **Producer (`datastack/kafka_producer.py`):** Streams M3 `iter_replayed_events` with `event_id` as UTF-8 message key, `to_inference_payload()` JSON (excluding `Class`), `enable.idempotence=True`, `acks="all"`, `BufferError` backpressure retries, bounded `flush()` cleanup on exceptional shutdown/interruption, exact acknowledged `event_id` tracking, incomplete bounded-run detection, and partial summary reporting.
- **Consumer (`datastack/kafka_consumer.py`):** Requires non-empty message keys matching canonical `event_id`, rejects duplicate JSON keys and ground-truth fields, fails fast without committing past invalid/error/duplicate messages, verifies synchronous commit `TopicPartition` errors before counting commits, provides order-independent `reconcile_event_identities`, and supports `--filter-run-id`, `--idle-timeout`, and graceful `close()`.
- **Delivery/Ordering Guarantees & Limitations:** Single-node local broker (`replication_factor=1`) provides no fault tolerance or high availability. Producer idempotence prevents broker-level duplicate writes per producer session only—this is **not** end-to-end exactly-once delivery, and Kafka does **not** guarantee global ordering across 3 partitions (ordering is per partition key). Durable business persistence awaits PostgreSQL integration in M5.

### Running Milestone 4 Kafka CLIs

```powershell
docker compose up -d kafka
.\.venv\Scripts\python.exe -m datastack.kafka_config
.\.venv\Scripts\python.exe -m datastack.kafka_producer --unpaced --max-events 100
.\.venv\Scripts\python.exe -m datastack.kafka_consumer --group-id datastack-verify-run --max-events 100 --idle-timeout 15 --filter-run-id <replay_run_id>
.\.venv\Scripts\python.exe -m pytest -q -m "not integration"
.\.venv\Scripts\python.exe -m pytest -q -m integration
```

---

### Milestone 5 (Completed — PostgreSQL Persistence & Data Lineage)
- **Infrastructure (`docker-compose.yml`, `.env.example`):** Added `postgres:16.6-alpine` bound strictly to loopback `127.0.0.1:${POSTGRES_PORT:-5433}:5432` (preserving existing host process on `5432` and existing `datastack-kafka` container/volume), named volume `postgres_data`, `pg_isready` health check, and env-only credentials (local `.env` gitignored).
- **Schema & Migrations (`migrations/001_initial_schema.sql`, `migrations/002_lineage_dataset_integrity.sql`, `datastack/db.py`):** Normalized tables (`schema_migrations`, `datasets`, `replay_runs`, `transactions`, `transaction_labels`, `kafka_ingestion_lineage`) with composite FKs ensuring label-to-transaction and lineage-to-run/event dataset consistency, strict finiteness/`>= 0` CHECK constraints, no `class` column on `transactions`, UTC `TIMESTAMPTZ` columns, and single-read SHA-256 checksum-verified migrations detecting both modified and missing applied scripts.
- **Kafka Persistence Consumer (`datastack/kafka_persistence.py`):** Dedicated group `datastack-pg-persist-v1`. Rejects filtered consumption (`--filter-run-id`) on normal persistence groups, enforces `IDLE` PostgreSQL connection state (preventing accidental savepoint nesting), persists canonical transaction + lineage atomically before synchronous Kafka offset commit, verifies commit errors, detects lineage conflicts (`event_id`, `dataset_sha256`, `replay_run_id`, UTC timestamp), and cleans up consumer resources even if `subscribe()` fails.
- **Offline Label Import (`datastack/label_import.py`):** Imports binary `Class` directly from the checksum-verified source CSV into `transaction_labels`, explicitly skips/counts unmatched rows, and rolls back the entire transaction on conflict (`inserted_labels=0`, `attempted_inserts` reported accurately). Never publishes labels to Kafka.

### Running Milestone 5 CLIs

```powershell
Copy-Item .env.example .env  # set a strong local POSTGRES_PASSWORD
docker compose up -d postgres
.\.venv\Scripts\python.exe -m datastack.db status
.\.venv\Scripts\python.exe -m datastack.db migrate
.\.venv\Scripts\python.exe -m datastack.kafka_persistence --max-events 100 --filter-run-id <replay_run_id>
.\.venv\Scripts\python.exe -m datastack.label_import --max-rows 100
.\.venv\Scripts\python.exe -m datastack.db reconcile --replay-run-id <replay_run_id>
```

---

### Milestone 6 (Completed — Baseline Fraud Classification)
- **Feature Contract (`datastack/ml_data.py`):** Exact ordered 30 features `("Time", "Amount", "V1".."V28")`; target `"Class"` and all metadata (`event_id`, `source_row_id`, `dataset_sha256`, `replay_run_id`, `processing_timestamp_utc`) strictly excluded.
- **Chronological 70/15/15 Splitting:** No shuffling or random stratification; equal `Time` groups kept intact across boundaries (`train`: `199,364` / `384` fraud, `val`: `42,722` / `56` fraud, `test`: `42,721` / `52` fraud; `0` cross-split exact feature duplicates).
- **Pipeline (`datastack/ml_baseline.py`):** `StandardScaler` + `LogisticRegression(class_weight="balanced", solver="lbfgs", C=1.0, max_iter=1000, random_state=42)` fitted exclusively on train (`converged=True`, `n_iter=37/1000`).
- **Why Accuracy Alone Is Misleading & Why Chronological Splitting Matters:** On the held-out test split, an all-zero majority baseline achieves `99.88%` accuracy while detecting `0/52` fraud cases (`recall=0.0`, `F1=0.0`, `AP=0.0012`). Chronological splitting respects temporal ordering over the two-day window and prevents future-to-past leakage.
- **Held-Out Test Results (uncalibrated experimental scores):**
  - Default threshold `0.50`: AP=`0.7069`, PR-AUC (trapezoidal)=`0.7104`, ROC-AUC=`0.9772`, P=`0.0570`, R=`0.8269`, F1=`0.1067`, CM=`{tn: 41958, fp: 711, fn: 9, tp: 43}`.
  - Frozen validation max-F1 threshold (`0.9999934276023924`): P=`0.9429`, R=`0.6346`, F1=`0.7586`, CM=`{tn: 42667, fp: 2, fn: 19, tp: 33}`.
- **Trusted Artifact (`artifacts/m6/`, gitignored):** `baseline_logreg.joblib` SHA-256 `7cf7db2bb2ae45eb96666ce1cb0d77d1fbf04ee111aaec7d6123d11da06070b4`; checksum verified prior to `joblib.load`. Publication uses staged backup/rollback across the 3-file bundle (exception-based rollback only, not crash-safe; rollback failure and concurrent publication are not guaranteed to be recoverable) and rejects symlinked or Windows junction-redirected `artifacts/` paths.

```powershell
.\.venv\Scripts\python.exe -m datastack.ml_baseline train
.\.venv\Scripts\python.exe -m datastack.ml_baseline verify-artifact
```

---

### Milestone 7 (Completed — Comparative ML & Anomaly Detection)
- **Approved New Dependency:** `xgboost==3.2.0` (`Apache-2.0`, CPU `tree_method="hist"`, `device="cpu"`, max `4` worker threads). No other direct dependencies added (`pip check` passed).
- **Modules (`datastack/ml_models.py`, `datastack/ml_compare.py`):** Reuses the exact verified M6 chronological split (`train=199,364`, `val=42,722`, `test=42,721`; invariants enforced) and existing M6 `LogisticRegression` artifact (`7cf7db2bb2ae45eb96666ce1cb0d77d1fbf04ee111aaec7d6123d11da06070b4`, unchanged and not retrained).
- **Final Reliability Safeguards:** SHA-256 verification of `comparison_curves.json` (`cab49b9f0d2af22d34ae06498ccd7e08968288cde4ba72ffaf2981475a0682b3`) alongside all 4 model checksums; exact expected bare filenames per family rejecting traversal/absolute paths/symlinks; M7 outputs restricted to validated `artifacts/m7`; losing candidates released promptly during search; duplicate/empty `config_id` rejection; pre-cast integer binary label validation and `[0.0, 1.0]` probability score enforcement (preserving unrestricted finite anomaly scores).
- **Model Families & Bounded Validation-Only Search:**
  - **Bagging (`RandomForestClassifier`, 6 configs):** Independent trees trained on bootstrapped subsets (`class_weight` `"balanced"` or `"balanced_subsample"`, `max_depth` 10–20, no `StandardScaler` needed). Selected `rf_06` (`Val AP=0.876412`).
  - **Boosting (`XGBClassifier`, 6 configs):** Sequential residual-correcting trees (`scale_pos_weight=518.1771` from `train` only, early stopping on `validation` only, no `StandardScaler` needed). Selected `xgb_05` (`best_iteration=158`, `Val AP=0.867587`).
  - **Unsupervised Anomaly Detection (`IsolationForest`, 4 configs):** Fitted strictly on `X_train` with zero labels or label weights (`contamination="auto"`). Scores transformed via `-decision_function(X)` (higher = more anomalous; native `> 0.0` matches `predict == -1`). Anomaly scores are **not** fraud probabilities. Selected `if_04` (`Val AP=0.039567`).
- **Held-Out Test Comparison (Validation Max-F1 Thresholds; Overall Winner Selected by Validation AP Only: `random_forest`):**
  - `logistic_regression` (M6 reused): Test AP=`0.706915`, PR-AUC(trap)=`0.710399`, ROC-AUC=`0.977236`, Thr=`0.999993`, P=`0.9429`, R=`0.6346`, F1=`0.7586`, CM=`{tn: 42667, fp: 2, fn: 19, tp: 33}`
  - `random_forest` (`rf_06`, recommended): Val AP=`0.876412`, Test AP=`0.780262`, PR-AUC(trap)=`0.779950`, ROC-AUC=`0.959148`, Thr=`0.225616`, P=`0.8298`, R=`0.7500`, F1=`0.7879`, CM=`{tn: 42661, fp: 8, fn: 13, tp: 39}`
  - `xgboost` (`xgb_05`): Test AP=`0.762143`, PR-AUC(trap)=`0.761851`, ROC-AUC=`0.981018`, Thr=`0.948498`, P=`0.7800`, R=`0.7500`, F1=`0.7647`, CM=`{tn: 42658, fp: 11, fn: 13, tp: 39}`
  - `isolation_forest` (`if_04`, unsupervised): Test AP=`0.053276`, PR-AUC(trap)=`0.051153`, ROC-AUC=`0.939593`, Thr=`0.064334`, P=`0.0870`, R=`0.5000`, F1=`0.1481`, CM=`{tn: 42396, fp: 273, fn: 26, tp: 26}`
  - Majority all-zero baseline: Acc=`0.998783`, AP=`0.001217`, PR-AUC(trap)=`0.500609` (illustrates why trapezoidal PR-AUC misleads on constant scores and why accuracy alone is misleading on imbalanced fraud data).
- **Key Caveats:** M6 held-out test metrics were already known prior to M7 design (the test split is not a completely untouched blind dataset); historical two-day PCA features lack customer/merchant semantics; model scores are uncalibrated experimental outputs (and Isolation Forest scores are ranking signals, not probabilities); artifact checksums verify integrity against local metadata rather than cryptographic authenticity; multi-file bundle publication uses exception-based backup/rollback (not crash-safe).

```powershell
.\.venv\Scripts\python.exe -m datastack.ml_compare train-compare
.\.venv\Scripts\python.exe -m datastack.ml_compare show-results
.\.venv\Scripts\python.exe -m datastack.ml_compare verify-artifacts
```

---

### Milestone 8 (Completed — Explainability & Risk Policy)
- **Approved New Dependency:** `shap==0.51.0` (`MIT`; transitive: `numba==0.68.1` `BSD-2-Clause`, `llvmlite==0.50.0` `BSD-2-Clause`, `slicer==0.0.8` `MIT`, `tqdm==4.70.2` `MPL-2.0 AND MIT`). Zero upgrades to existing packages (`pip check`: `No broken requirements found.`).
- **Modules (`datastack/explainability.py`, `datastack/risk_policy.py`, `datastack/ml_risk.py`):** Reuses verified M7 Random Forest (`48ad00ab5b8fd2a1c5b5c4749c257ded46cea5db0d01eacae6e8ad2cb7bb8225`, preserved unchanged) confirming `Class=1` via `model.classes_`. M6/M7 models preserved without retraining.
- **Final Reliability Safeguards:** `O(N log N)` threshold optimizer supporting empty-`MEDIUM` boundaries (`math.nextafter(H, -inf)`) with exact `Fraction` arithmetic and no tie splitting; partial-publication verification of retained artifacts against `m8_manifest.json` (checksum, symlinks/reparse points, and model/dataset identity); strict policy validation (supported versions/family/score type, UTC timestamp, strict integer `explained_class`, strict boolean flags, reconciled tier counts and derived metrics, cross-checked identities); `MAX_GLOBAL_SAMPLE_SIZE = 500` and complex-dtype rejection.
- **TreeSHAP (`feature_perturbation="tree_path_dependent"`, `model_output="raw"` -> uncalibrated `predict_proba` space):**
  - Local validation example (`source_row_id=223619`): score `0.926414`, base `0.500000`, residual `1.207e-13` (`additivity_verified=True`), top 5: `V14 (+0.11590)`, `V12 (+0.08175)`, `V10 (+0.07956)`, `V17 (+0.06750)`, `V11 (+0.05375)`.
  - Global validation sample (`n=500`, `seed=42`, without replacement, `19.84s`, `max_resid=1.228e-13`, SHA-256 `d217e536594b64a0952a49f792bf521fb5a588737d0f1fb42aceafbcad26e0c7`, preserved unchanged): top 5 mean `|SHAP|`: `V12 (0.07330)`, `V14 (0.06106)`, `V4 (0.05728)`, `V11 (0.05621)`, `V10 (0.04093)`.
- **Versioned Three-Tier Risk Policy (`artifacts/m8/risk_policy.json`, `f631eee6dc8624442b42452a3cbb09837d4749d241ea49847d4fc476993676d9`, `m8-v1.0`, validation-only):**
  - Targets: `HIGH` precision `>= 0.80` (achieved **`81.03%`**), combined alert rate `<= 0.005` / `<= 213` alerts (achieved **`165 / 42722`**, **`3.86 per 1000`**). Both operational targets achieved.
  - Thresholds: `L=0.059700642980824024`, `H=0.14545796133835204` (`LOW`: `42557` / `5` missed fraud; `MEDIUM`: `107` / `4` fraud; `HIGH`: `58` / `47` fraud; combined recall **`91.07%`**).
- **Limitations:** Advisory recommendations only (`ALLOW_RECOMMENDATION`, `MANUAL_REVIEW`, `PRIORITY_ESCALATION`); uncalibrated model scores; validation-derived policy performance (separate from M7 binary threshold); SHAP explanations are not causal evidence; checksums rely on trusted local artifact metadata; bundle publication is not crash-safe.

```powershell
.\.venv\Scripts\python.exe -m datastack.ml_risk build-all
.\.venv\Scripts\python.exe -m datastack.ml_risk show-policy
.\.venv\Scripts\python.exe -m datastack.ml_risk explain-one
.\.venv\Scripts\python.exe -m datastack.ml_risk assess-risk
.\.venv\Scripts\python.exe -m datastack.ml_risk verify-artifacts
```

---

### Milestone 9 (Completed — MLflow, Model Lifecycle & Drift Monitoring)
- **Approved New Dependency:** `mlflow==3.19.0` (`Apache-2.0`; transitive highlights: `SQLAlchemy==2.1.10`, `alembic==1.20.1`, `skops==0.16.0`, `waitress==3.0.2`, `pyarrow==26.0.1`, `matplotlib==3.11.2`). `python-dateutil` resolved from `4.0.0` to `2.9.0.post0` due to `graphene<3,>=2.7.0`. `pip check`: `No broken requirements found.`.
- **Modules:** `datastack/drift.py`, `datastack/ml_tracking.py`, `datastack/model_registry.py`, `datastack/ml_lifecycle.py`.
- **Local MLflow Server (127.0.0.1:5000 only, SQLite backend, gitignored state under `artifacts/m9/mlflow/`):**
  - Start UI/server: `.\.venv\Scripts\mlflow.exe server --backend-store-uri sqlite:///E:/DataStack/artifacts/m9/mlflow/mlflow.db --default-artifact-root file:///E:/DataStack/artifacts/m9/mlflow/mlruns --host 127.0.0.1 --port 5000`
  - Health check: `Invoke-WebRequest http://127.0.0.1:5000/health` (stop with `Ctrl+C`).
- **Idempotent Tracking & Alias-Based Registry:** 4 historical runs verified (`267` metrics, `63` params; M6-M8 model and policy identities preserved). Registry was rebuilt cleanly once to fix `pyfunc_predict_fn`/signature mismatches (updating run IDs while keeping exact version numbers: `datastack-fraud-classifier` v1 `logistic_regression`, **v2 `random_forest` champion**, v3 `xgboost`, and `datastack-anomaly-detector` v1 `isolation_forest`). Policy `m8-v1.0` verified; lifecycle `reconciled: true` (`0` unresolved operations).
- **Historical Drift Report (`artifacts/m9/drift_report.json`, schema `1.1`, `709bfdc2236f492546a1b7dc19eb126ccbaff652cbbe568b4f45b0651431b946`):** `42,722` historical validation transactions across 5 windows vs `train` reference (`165` combined alerts matching M8; `score_PSI` `0.0418 -> 0.0596`, all `< 0.10` stable; includes `feature_bins`, `score_bins`, `ref_bin_counts`, `mon_bin_counts`, collapsed-quantile midpoint fallback, and per-window BH-FDR note).
- **Final Safeguards & Limitations:** Trusted disk M8 policy verified on promotion/rollback/`RECOVERY_COMMITTED`; unknown alias-update exceptions leave `PENDING` unresolved for explicit recovery; `manifest.policy_version` cross-checked in `verify_m9_artifacts`. Limitations: trusted local artifact metadata, single-operator JSONL audit log (no distributed atomicity), and historical validation replay is not live production monitoring.

```powershell
.\.venv\Scripts\python.exe -m datastack.ml_lifecycle import-tracking
.\.venv\Scripts\python.exe -m datastack.ml_lifecycle verify-tracking
.\.venv\Scripts\python.exe -m datastack.ml_lifecycle list-registry
.\.venv\Scripts\python.exe -m datastack.ml_lifecycle show-champion
.\.venv\Scripts\python.exe -m datastack.ml_lifecycle reconcile
.\.venv\Scripts\python.exe -m datastack.ml_lifecycle drift-summary
.\.venv\Scripts\python.exe -m datastack.ml_lifecycle verify-artifacts
```

---

## Milestone 10 — Secure FastAPI Backend (Completed, Mentor Approved)

- **Stack & Dependencies:** `fastapi==0.170.5`, `uvicorn==0.58.0`, `pydantic==2.14.4`, `psycopg-pool==3.3.4`, `httpx==0.29.0` (`httpcore==1.0.9`). Existing ML, Kafka, and PostgreSQL package versions preserved unchanged (`pip check: No broken requirements found.`).
- **Architecture (`datastack/api/`):** Application factory (`create_app`) + FastAPI lifespan managing startup verification of the MLflow `champion` (`datastack-fraud-classifier` v2 `random_forest`, SHA-256 `48ad00ab...`, policy `m8-v1.0` SHA-256 `f631eee6...`, `TreeExplainer`), immutable `MonitoringService` startup snapshots for M7 metrics and M9 drift (explicit field allowlists, no filesystem paths), bounded `psycopg_pool.ConnectionPool` (`min=1, max=4, timeout=5.0`, `SET TRANSACTION READ ONLY`, partial-init cleanup, deterministic cross-dataset pagination), and `BoundedSemaphore` inference concurrency control. Startup snapshots are immutable; adopting a new champion or updated artifacts requires a controlled restart.
- **Security Controls:** Constant-time `X-API-Key` header authentication (`>= 32` non-whitespace chars, fail-closed `503` if missing/weak), `/docs`/`/redoc`/`/openapi.json` disabled by default (`DATASTACK_ENABLE_DOCS=false`), strict CORS origin validation (non-wildcard), `MaxBodySizeMiddleware` (rejecting invalid/negative/duplicate `Content-Length` with `400` and pre-reading chunked bodies up to `max_body_bytes` with single `413`), strict Pydantic v2 `extra="forbid"` + `StrictFiniteFloat` (`OverflowError` guarded, `Class` forbidden), and sanitized `400`/`401`/`404`/`413`/`422`/`500`/`503` responses.
- **Run & Verify Locally (PowerShell):**
  - Generate an ephemeral key in memory (never commit `.env`): `$env:DATASTACK_API_KEY = [Convert]::ToHexString((1..24 | ForEach-Object { Get-Random -Maximum 256 }) -as [byte[]])` (or use `RandomNumberGenerator`), then start Uvicorn: `.\.venv\Scripts\python.exe -m datastack.api` (binds `127.0.0.1:8000`, `workers=1`).
  - Health/readiness: `GET /health` (`200`), `GET /ready` (`200` when serving snapshot + PostgreSQL pool are ready).
  - Protected endpoints (`X-API-Key`): `POST /api/v1/predict`, `POST /api/v1/explain`, `GET /api/v1/transactions`, `GET /api/v1/transactions/{event_id}`, `GET /api/v1/models/champion`, `GET /api/v1/models/metrics`, `GET /api/v1/drift`, `GET /api/v1/risk/policy`.
- **Independent Verification Evidence (`2026-12-31`):** `201 passed, 2 skipped, 4 warnings in 171.42s` (historical observed full-suite runtime reduced from `1627.88s` to `171.42s`; not a controlled benchmark). Kafka and PostgreSQL healthy; `pip check: No broken requirements found.`; `git diff --check` passed; M6–M9 artifact identities preserved; M9 undefined `expected_m6_model_sha256` defect corrected with regression coverage; all M10 mentor corrections completed. Live Uvicorn (`127.0.0.1:8000`) + PostgreSQL (`127.0.0.1:5433`) verified: `/health` (`200`), `/ready` (`200`), unauthorized (`401`), genuine ULB validation row `source_row_id=223619` `POST /api/v1/predict` (`200`, `model_score=0.9264142310591734`, `score_abs_diff=0.0`, `HIGH` / `PRIORITY_ESCALATION`), `POST /api/v1/explain` (`200`, `additivity_verified=True`, `residual=1.2068124277675452e-13`, top feature `V14`), `GET /api/v1/transactions?page=1&page_size=5` (`200`, `total_count=100`, `persisted_predictions_available=False`), and `/models/champion`, `/models/metrics`, `/drift`, `/risk/policy` (`200`).

## Milestone 13 — Security, Docker & CI (In Progress / Awaiting Mentor Review)

- **Containers:** Multi-stage non-root `Dockerfile.backend` (`python:3.11.11-slim`, `USER datastack`) and `frontend/Dockerfile` (`node:24.1-alpine` → `nginx:1.27.4-alpine`, `USER nginx`) with runtime `envsubst` secret injection, fail-closed `entrypoint.sh`, exact allowlisted reverse proxy (`frontend/nginx/default.conf.template`), and security headers.
- **Unified Compose (`docker-compose.yml --profile app`):** Preserves existing `kafka`, `postgres`, `prometheus`, and `grafana` services and volumes; adds `api` (`127.0.0.1:8000`), `frontend` (`127.0.0.1:8080`), and `exporter` (`127.0.0.1:9101`) with `no-new-privileges:true`, CPU/RAM limits, read-only mounts, and zero Docker socket mounts.
- **Least-Privilege Roles & Hardening:** `migrations/003_least_privilege_roles.sql` defines idempotent `datastack_readonly` and `datastack_ingest` roles; `recovery_verify.py` disables inherited system HTTP proxies via `urllib.request.ProxyHandler({})` alongside `_NoRedirectHandler`.
- **CI (`.github/workflows/ci.yml`):** Minimum permissions (`contents: read`), bounded timeouts, backend non-integration pytest, frontend `npm ci`/typecheck/Vitest/build/`npm audit`, Compose validation, Docker builds, Trivy, Gitleaks, and `pip-audit`.

---

## Milestone 12 — Observability, Monitoring & Recovery (Completed, `51154dc`)

- **Stack & Pinned Versions:** `prometheus-client==0.27.0` (`Apache-2.0 AND BSD-2-Clause`), `prom/prometheus:v2.55.1` (`127.0.0.1:9090`), `grafana/grafana:11.3.1` (`127.0.0.1:3000`).
- **Metrics & Process-Lifetime Architecture:**
  - **FastAPI (`datastack.api`):** Exposes `GET /metrics` protected by `X-API-Key` or `Authorization: Bearer $DATASTACK_METRICS_TOKEN` (`503` fail-closed if unconfigured). Tracks HTTP request counts/latency/errors/active requests by normalized route template (`route="/api/v1/transactions/{event_id}"`, `"unmatched"` for 404s) plus prediction/explanation durations and failures.
  - **Exporter (`datastack.monitoring_collector`):** Live `once` probe or `serve` HTTP exporter (`127.0.0.1:9101`) measuring actual Kafka committed offsets vs high watermarks (`broker.address.family=v4`), PostgreSQL connectivity/query duration/canonical row counts, and reading atomic bounded CLI execution snapshots from `artifacts/m12/cli_metrics/*.json` (written by `audit`, `replay`, `kafka_producer`, `kafka_consumer`, `kafka_persistence`).
  - **Structured Logging (`datastack.logging_utils`):** Single-line redacted JSON to `stderr` (preserving CLI `stdout` JSON contracts).
- **Prometheus, Alerts & Grafana:** `monitoring/prometheus/prometheus.yml` (scrapes `datastack-api` `/metrics` using `authorization.credentials_file: /etc/prometheus/secrets/metrics_token` mounted read-only from gitignored `monitoring/prometheus/secrets/metrics_token`), `monitoring/prometheus/alerts.yml` (5 configurable local demonstration rules), and auto-provisioned Grafana dashboard `monitoring/grafana/dashboards/datastack_operations.json`. Operational monitoring is strictly distinct from M9 historical ML drift.
- **Controlled Recovery CLI (`datastack.recovery_verify`):** `baseline` (non-disruptive), `replay-check`, and `full-disruptive --confirm-disruptive`.
- **Verification Evidence (`2026-12-31`):** Independent verification: `209 passed, 2 skipped, 4 warnings`; all 4 Docker services (`kafka`, `postgres`, `prometheus`, `grafana`) healthy; all 3 Prometheus targets `UP`; API `/ready` and `/transactions` HTTP `200` after PostgreSQL recovery (`ReadOnlyTransactionRepository` lazy reconnect + `ConnectionPool.check_connection`); canonical transactions (`100`) and labels (`100`) unchanged, lineage increased to `215`. `pip check` clean; `docker compose config --quiet` valid; `promtool check rules` passed (`5 rules found`).

---

## Milestone 11 — Frontend & Interactive Dashboard (Completed)

- **Stack (`frontend/`, Node `v24.19.0`, npm `11.17.0`):** `react@19.3.1`, `react-dom@19.3.1`, `typescript@7.1.2` (strict), `vite@8.4.6`, `tailwindcss@4.3.5` (`@tailwindcss/vite@4.3.5`), `recharts@3.11.3`, `lucide-react@1.97.0`, `@tanstack/react-query@5.109.0`, bundled `@fontsource/jetbrains-mono@6.0.2` (`OFL-1.1`), `vitest@5.1.2`, `@testing-library/react@16.3.3`. `npm install` audit reported `0` vulnerabilities.
- **Design & 9 Pages (Monospace Blueprint):** Enterprise `#F3F4F6` / `#FFFFFF` / `#111827` / `#E5E7EB` grayscale design with JetBrains Mono everywhere, abstract SVG blueprint patterns, 256px sidebar + 64px sticky header with module search + mobile drawer: **Overview**, **Transactions**, **Fraud Investigation**, **Model Performance**, **AI Explainability**, **Model Registry (Champion Registry Overview)**, **Drift Monitoring**, **Risk Policy**, and **System Health**.
- **Secure Local Vite API Proxy (`frontend/server/proxy.ts`):** Binds to `127.0.0.1:5173`, restricts backend target to loopback (`http://127.0.0.1:8000`), allowlists exact required paths/methods/query params, rejects traversal and unknown routes (`403`/`405`), validates `Host`/`Origin`, strips client `X-API-Key`/`Authorization`/`Cookie`, injects server-side `DATASTACK_API_KEY` only on protected routes, and fails closed (`503`) if missing/weak. Zero `VITE_` secrets.
- **Run Locally (PowerShell):**
  - Copy `frontend/.env.example` to `frontend/.env` (gitignored) with the same `DATASTACK_API_KEY` as the running FastAPI backend, then run `npm --prefix frontend run dev` (`http://127.0.0.1:5173`).
  - Checks: `npm --prefix frontend run typecheck`, `npm --prefix frontend test`, `npm --prefix frontend run build`.
- **Verification Evidence (`2026-12-31`):** `tsc --noEmit` clean; Vitest `3 passed (13 tests) in 11.47s`; production build `2.36s`; live Vite proxy → FastAPI → PostgreSQL smoke test verified `/health` (`200`), `/ready` (`200`), `GET /api/v1/transactions` (`total_count=100`, row `#1` `c523a2fd...`), `POST /api/v1/predict` (`200`, `score=0.0002018005855474749`, `LOW`), `POST /api/v1/explain` (`200`, `additivity_verified=true`, `residual=1.2145709785138514e-13`), `/champion` (`v2`), `/models/metrics` (`200`), `/drift` (`5` windows), `/risk/policy` (`m8-v1.0`), blocked path (`403`), blocked method (`405`), and zero key leakage.

---

## Repository Structure (Milestone 11)

```text
DataStack/
├── datastack/
│   ├── __init__.py
│   ├── api/                  # Secure FastAPI backend (M10)
│   │   ├── __init__.py
│   │   ├── __main__.py
│   │   ├── app.py
│   │   ├── config.py
│   │   ├── dependencies.py
│   │   ├── inference.py
│   │   ├── repositories.py
│   │   ├── schemas.py
│   │   ├── security.py
│   │   └── routes/
│   │       ├── __init__.py
│   │       ├── health.py
│   │       ├── models.py
│   │       ├── monitoring.py
│   │       ├── predictions.py
│   │       └── transactions.py
│   ├── audit.py              # Streaming quality audit & CLI (M2)
│   ├── contracts.py          # Versioned contracts, identity & quarantine (M2)
│   ├── db.py                 # PostgreSQL config, migrations, repository & CLI (M5)
│   ├── explainability.py     # TreeSHAP local/global explainability (M8)
│   ├── kafka_config.py       # Kafka config, topic init & readiness CLI (M4)
│   ├── kafka_consumer.py     # Fail-fast verification consumer & reconciliation (M4)
│   ├── kafka_persistence.py  # Atomic Kafka-to-PostgreSQL persistence consumer (M5)
│   ├── kafka_producer.py     # Idempotent replay producer & callback accounting (M4)
│   ├── label_import.py       # Offline ground-truth label import CLI (M5)
│   ├── manifest.py           # Dataset manifest builder & CLI (M1)
│   ├── ml_baseline.py        # Baseline LogisticRegression & artifact safety (M6)
│   ├── ml_compare.py         # Comparative ML training, evaluation & CLI (M7)
│   ├── ml_data.py            # Dataset validation, feature contract & 70/15/15 split (M6)
│   ├── ml_models.py          # M7 model configs, builders & score evaluation
│   ├── ml_risk.py            # M8 CLI & artifact bundle manager
│   ├── replay.py             # Streaming historical replay engine & CLI (M3)
│   └── risk_policy.py        # Three-tier risk policy & validation-only selector (M8)
├── migrations/
│   ├── 001_initial_schema.sql
│   ├── 002_lineage_dataset_integrity.sql
│   └── 003_least_privilege_roles.sql
├── tests/
│   ├── test_api.py
│   ├── test_audit.py
│   ├── test_contracts.py
│   ├── test_db_and_persistence.py
│   ├── test_explainability_and_policy.py
│   ├── test_kafka.py
│   ├── test_kafka_integration.py
│   ├── test_manifest.py
│   ├── test_ml_baseline.py
│   ├── test_ml_compare.py
│   ├── test_pg_kafka_integration.py
│   ├── test_replay.py
│   └── test_security_deployment.py
├── .env.example              # Safe env var template (.env is gitignored)
├── docker-compose.yml        # Local Kafka (9092) + PostgreSQL 16 (5433)
├── requirements.lock         # Pinned runtime dependencies
└── requirements-dev.lock     # Pinned full environment dependencies
```

---

## License

Original source code in this repository is licensed under the **Apache License, Version 2.0** ([LICENSE](LICENSE)). Third-party development packages are documented in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). External dataset terms are governed separately by their publisher; see [DATA_LICENSES.md](DATA_LICENSES.md).
