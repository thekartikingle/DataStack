# DataStack Roadmap

This roadmap tracks the proposed 14-milestone delivery plan from [SPEC.md](SPEC.md). Milestones 1–7 are **completed (7/14 — 50%)** (`4619631`, `b185254`, `293c3d3`, `c8456f8`, `0fc822d`, `4d4c1d4`, and mentor-approved M7); Milestones 8–14 remain proposed design targets until verified with implemented code and test evidence.

| # | Milestone | Minimum Acceptance / Evidence | Status |
|---:|---|---|---|
| 1 | Repository foundation and dataset licensing | Confirm license/provenance and exact source, environment prerequisites, no secrets/data in Git, governance docs, standard-library manifest CLI, reproducible tests | Completed (`4619631`; 38 passed in 0.51s independent verification; SHA-256 `76274b69...`; ODbL 1.0 & DbCL 1.0 reviewed) |
| 2 | Data contracts and data reliability | Schema/validation on genuine records, explicit invalid inputs, deterministic identity (`event_id`), quarantine, streaming quality audit CLI, regression tests | Completed (`b185254`; 83 passed in 0.92s independent verification; 284807 valid, 0 rejected) |
| 3 | Historical replay | Preserve source values/order/`Time`, bounded adjustable/unpaced replay, unique `replay_run_id`, monotonic scheduling, atomic JSONL output, verified counts | Completed (`293c3d3`; 108 passed, 1 skipped) |
| 4 | Kafka streaming / durable processing | Single-node KRaft Compose (`apache/kafka:3.9.0`, `CONTROLLER://kafka:9093`), `confluent-kafka==2.16.2`, explicit topic init, idempotent producer, fail-fast manual-commit consumer, order-independent reconciliation, live 100-event E2E + 120 passed tests | Completed (`c8456f8`) |
| 5 | PostgreSQL storage and lineage | `postgres:16.6-alpine` (`127.0.0.1:5433`), `psycopg[binary]==3.3.11`, 2 applied & repeatable SQL migrations, canonical `transactions` / separate `transaction_labels` / `kafka_ingestion_lineage`, DB-before-Kafka commit order, offline label import, restart durability | Completed (`133 passed, 1 skipped in 20.42s`; 100 tx, 100 labels, 200 lineage, 0 unlabeled) |
| 6 | Fraud classification baseline | Chronological 70/15/15 splits, training-only `StandardScaler`, balanced `LogisticRegression` (converged `37/1000`), validation max-F1 threshold, held-out test AP `0.7069` / ROC-AUC `0.9772`, checksum-verified artifact | Completed (`4d4c1d4`; `156 passed, 2 skipped in 38.56s`; mentor approved) |
| 7 | Comparative ML and anomaly detection | Reused M6 `LogisticRegression` (unchanged), `RandomForestClassifier` (6), `XGBClassifier` (6, CPU), label-free `IsolationForest` (4) on exact M6 split; validation AP selected `random_forest` (`rf_06`, Val AP `0.876412`, Test AP `0.780262`, P `0.8298`, R `0.7500`, F1 `0.7879`, CM `42661/8/13/39`); 4 model + curves checksums verified; `pip check` passed | Completed (`170 passed, 2 skipped in 51.30s`; mentor approved) |
| 8 | Explainable predictions and risk policy | SHAP/feature contributions, calibrated or relative score, validated thresholds, provenance/model/policy versions | Planned |
| 9 | MLflow, model lifecycle and drift | Reproducible versioned artifact, experiment records, controlled promotion/rollback, drift monitoring | Planned |
| 10 | Secure FastAPI | Auth/RBAC (`viewer`, `analyst`, `admin`), validated endpoints, read/approval boundaries, security/API tests | Planned |
| 11 | Financial intelligence frontend | Genuine API-driven metrics/alerts, evidence views, replay controls, accessibility, empty/loading/error states | Planned |
| 12 | Observability and failure recovery | Metrics/log correlation IDs, intentional crash/restart reconciliation, measured performance/reliability | Planned |
| 13 | Security, Docker and CI/CD | Reproducible Docker Compose, scoped services, security/secret/container scanning, SBOM & license checks | Planned |
| 14 | Benchmarking and portfolio delivery | Measured performance/ML/recovery report, ADRs, README, 60s actual demo, optional licensed static showcase | Planned |
