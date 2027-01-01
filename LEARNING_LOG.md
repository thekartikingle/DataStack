# DataStack Learning Log

## Milestone 1 — Repository Foundation, Dataset Licensing, and Environment Setup

**Date:** 29 December 2026
**Status:** Completed (verified commit `4619631`; independent tests `38 passed in 0.51s`)

### What Was Built & Verified
- Translated the master project handoff into [SPEC.md](SPEC.md) separating finalized constraints from proposed M2–M14 architecture.
- Established governance documentation ([SECURITY.md](SECURITY.md), [DATA_LICENSES.md](DATA_LICENSES.md), [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md), [LICENSE](LICENSE)) and `.gitignore` exclusions for `.venv/`, `data/`, model artifacts, credentials, and caches.
- Built a zero-dependency standard-library manifest CLI (`datastack.manifest`) using `csv.reader(..., strict=True)`, dynamic row/label calculation, checksum-bound local reference provenance, and `--output` protection against writing into `data/raw/` or overwriting the input file/aliases.

### Verified Evidence (`2026-12-29`)
- **Dataset (`data/raw/creditcard.csv`):** `150828752` bytes; SHA-256 `76274b691b16a6c49d3f159c883398e03ccd6d1ee12d9d8ee38f4b4b98551a89` (matched PowerShell SHA-256 and `datastack.manifest`).
- **Measured CSV Statistics:** `31` columns; `284807` rows (`284315` legitimate `Class=0`, `492` fraud `Class=1`, `0.172749%` fraud prevalence).
- **Licensing Review:** Kaggle declaration `"Database: Open Database, Contents: Database Contents"` verified; full ODbL 1.0 (`Sections 2.3, 3.1, 4.3, 4.4–4.6`) and DbCL 1.0 texts reviewed. `redistribution_permitted=False` is retained as DataStack local-only project policy; public outputs require separate publication review.
- **Unverified Unknowns Preserved:** `acquisition_date` and `dataset_version` remain `unverified`; checksum matching proves local reference identity, not independent cryptographic publisher authentication.
- **Prior Verified Test Checkpoints:** `29 passed in 0.71s` (user terminal baseline) and `33 passed in 0.61s` (post-checksum-bound provenance update), before final strict-CSV and `--output` protection additions.

### Key Concepts Practiced
1. **Strict CSV Parsing (`strict=True`):** Rejecting malformed quoting at ingestion prevents silent field corruption.
2. **Raw Data Immutability Guards:** Canonical path resolution plus `os.path.samefile` prevents accidental overwrites via relative path traversal or file aliases.
3. **ODbL 1.0 Share-Alike Boundaries:** Distinguishing internal/local use (Section 4.5) and Produced Work attribution notices (Section 4.3) from public Derivative Database Share-Alike triggers (Sections 4.4 and 4.6).
4. **Checksum Identity Limits:** Separating local byte-identity verification from upstream publisher authentication.

### M1 Verification Closure
- Final Git staging, commit `4619631`, and independent terminal verification (`38 passed in 0.51s`) completed.

---

## Milestone 2 — Data Contracts and Data Reliability

**Date:** 29 December 2026
**Status:** Completed (verified commit `b185254`; independent tests `83 passed in 0.92s`)

### What Was Built
- Added [datastack/contracts.py](datastack/contracts.py): frozen standard-library `TransactionEvent` (`schema_version="1.0"`, `dataset_sha256`, 1-based `source_row_id`, deterministic `event_id`, relative `Time`, `Amount`, `V1`–`V28`, optional `replay_run_id`/`processing_timestamp_utc`), separate `GroundTruthLabel` linked by `event_id`, stable `ReasonCode` constants, redacted `FieldError`/`QuarantineRecord`, and strict non-repairing `validate_record(...)`.
- Added [datastack/audit.py](datastack/audit.py): streaming quality audit and CLI (`python -m datastack.audit`) reusing `datastack.manifest` safe-output guards, verifying dataset SHA-256 against the M1 reference, reconciling `total_inspected == valid_records + rejected_records`, tracking missing/non-finite counts, `Time` ordering violations, duplicate `event_id`s, and informational duplicate numeric rows.
- Added isolated synthetic boundary test suites (`tests/test_contracts.py`, `tests/test_audit.py`) while preserving all 38 M1 regression tests.

### Actual M2 Verification Evidence (`2026-12-29`)
- **Test Suite:** `.\.venv\Scripts\python.exe -m pytest -q` -> `83 passed in 1.26s` (preserving all 38 M1 tests plus M2 contract, audit, and mentor-correction regressions).
- **Genuine Dataset Quality Audit:** `.\.venv\Scripts\python.exe -m datastack.audit`
  - `Dataset SHA-256`: `76274b691b16a6c49d3f159c883398e03ccd6d1ee12d9d8ee38f4b4b98551a89` (`Checksum Verified: True`)
  - `Total Inspected`: `284807`, `Valid Records`: `284807`, `Rejected Records`: `0`, `Reconciled`: `True`
  - `Failure Counts`: `{}` (`Missing Values: 0`, `Non-Finite Values: 0`, `Time Ordering Violations: 0`, `Duplicate Event IDs: 0`)
  - `Duplicate Numeric Rows`: `1081` (informational, computed from canonical validated floats; not deduplicated)
- **Memory Complexity:** Exact duplicate tracking (`seen_event_ids` and `seen_numeric_fingerprints`) uses `O(n)` memory in the number of valid records.

### Key Concepts Practiced
1. **Label Isolation by Construction:** `Class` is modeled in `GroundTruthLabel` and structurally excluded from `TransactionEvent.to_inference_payload()`.
2. **True Immutability:** `MappingProxyType` over a defensive copy prevents post-construction mutation of `v_features`.
3. **Strict Checksum & Overflow Bounds:** Using `\A...\Z` with `fullmatch` rejects trailing newlines; catching `OverflowError` handles arbitrarily large Python integers cleanly.
4. **Canonical Numeric Fingerprinting:** Hashing validated floats (normalizing `-0.0` to `0.0`) counts equivalent numeric representations consistently without deduplicating genuine source rows.
5. **Atomic Quarantine & Alias Protection:** Writing quarantine JSONL to a sibling temp file with `os.replace` on reconciled completion prevents partial outputs or overwriting prior valid files; `os.path.samefile` blocks report/quarantine hardlink aliases.

### M2 Verification Closure
- Final Git staging, commit `b185254`, and independent terminal verification (`83 passed in 0.92s`) completed.

---

## Milestone 3 — Historical Transaction Replay

**Date:** 29 December 2026
**Status:** Completed (verified commit `293c3d3`; independent tests `108 passed, 1 skipped`)

### What Was Built
- Added [datastack/replay.py](datastack/replay.py): generator-based historical replay over the SHA-256-verified source CSV using M2 `TransactionEvent` contracts, unique `replay_run_id` per run, deterministic `event_id` preserved across runs, genuine UTC `processing_timestamp_utc` at emission, monotonic-clock drift-minimizing pacing, explicit `--unpaced` mode, `--max-events` bound, strict chronological ordering check, label isolation (`to_inference_payload()` only), reconciled counts, and atomic JSONL output.
- Added [tests/test_replay.py](tests/test_replay.py) with injectable monotonic/sleep/UTC clocks while preserving all 83 M1/M2 tests.

### Actual M3 Verification Evidence (`2026-12-29`)
- **Test Suite:** `.\.venv\Scripts\python.exe -m pytest -q` -> `108 passed in 1.25s` (all 103 prior tests preserved + 5 new M3 final-correction regressions). Unit tests use isolated synthetic fixtures with injectable clocks—distinct from genuine ULB / Worldline dataset replay.
- **Bounded Genuine Replay:** `.\.venv\Scripts\python.exe -m datastack.replay --unpaced --max-events 100 --output outputs/m3_replay_sample.jsonl`
  - `Replay Run ID`: `replay-90b4ca465b0f4aca9452db789dd773fb`
  - `Checksum Verified`: `True` (`76274b691b16a6c49d3f159c883398e03ccd6d1ee12d9d8ee38f4b4b98551a89`)
  - `Total Inspected`: `100`, `Emitted Events`: `100`, `Rejected Records`: `0`, `Reconciled`: `True`, `Stopped Early`: `True`
  - `Source Time Range`: `0.0 -> 68.0`
  - `Output Path`: `outputs/m3_replay_sample.jsonl` (gitignored, `Class` excluded)
- **Final M3 Safeguards:** Handled `speed` `OverflowError` and non-finite scheduling targets/delays prior to `sleep_fn`; split `reached_max_events` from confirmed `stopped_early_by_max_events` via unread-row peek; restricted exports to resolved project `outputs/` (`UnsafeOutputPathError`); handled expected CLI `OSError` with exit code `1` and temp-file cleanup.

### M3 Verification Closure
- Final Git staging, commit `293c3d3`, and independent verification (`108 passed, 1 skipped`) completed.

---

## Milestone 4 — Apache Kafka Integration

**Date:** 29 December 2026
**Status:** Completed (verified commit `c8456f8`)

### Exact Versions
- `confluent-kafka==2.16.2` (`Apache-2.0`) — pinned in `pyproject.toml`, `requirements.lock`, `requirements-dev.lock`.
- `apache/kafka:3.9.0` (`Apache-2.0`) — single-node KRaft in `docker-compose.yml` (`127.0.0.1:9092`, controller listener corrected to `CONTROLLER://kafka:9093`, no ZooKeeper, `KAFKA_AUTO_CREATE_TOPICS_ENABLE=false`).
- Docker CLI `29.10.2`, Docker Compose `v5.8.1`.

### Actual Verification Evidence (`2026-12-29`)
- **Topic Init:** `.\.venv\Scripts\python.exe -m datastack.kafka_config` created and validated `datastack.transactions.v1` (`3` partitions, replication factor `1`, `1` broker available).
- **Complete Test Suite (including live integration test):** `.\.venv\Scripts\python.exe -m pytest -q` -> `120 passed, 1 skipped in 5.99s` (1 Windows symlink skip in `test_replay.py`).
- **Live 100-Event Publish/Consume & Order-Independent Reconciliation:**
  - `replay_run_id`: `replay-ec7e462d57f94fa1a4d655d6059b9b1f`, `group_id`: `datastack-verify-08477ffa`
  - Producer: `100` attempted, `100` acknowledged, `0` failed, `0` remaining unflushed
  - Consumer: `200` consumed (`100` stale skipped from prior integration test run), `100` validated, `100` unique validated, `0` duplicate/invalid/commit errors, `200` confirmed commits
  - Partition distribution: `{"0": 31, "1": 31, "2": 38}`
  - Full event-ID reconciliation: `reconciled=true`, `missing=[]`, `unexpected=[]`

### Root Causes & Key Concepts Practiced
1. **Windows IPv6 Loopback Stall:** `librdkafka` attempted `ipv6#[::1]:9092` before falling back to IPv4 `127.0.0.1:9092`; setting `broker.address.family="v4"` eliminated the ~2s connection stalls.
2. **KRaft Controller Listener:** Corrected to `CONTROLLER://kafka:9093` matching `KAFKA_CONTROLLER_QUORUM_VOTERS=1@kafka:9093`.
3. **Strict Offset & Commit Correctness:** Disabled both `enable.auto.commit` and `enable.auto.offset.store`, failed fast on invalid/duplicate/error messages so offsets never skip past bad records, and verified synchronous `TopicPartition.error`.
4. **Exact Identity Reconciliation:** Compared full acknowledged and consumed `event_id` collections order-independently instead of relying only on counts or first/last IDs.
5. **Bounded Exceptional Cleanup:** Always called bounded `flush()` in `finally:` and attached partial `PublishSummary` to `KafkaDeliveryError` on interrupts, replay failures, and queue exhaustion.

### M4 Verification Closure
- Final Git staging, commit `c8456f8`, and push completed.

---

## Milestone 5 — PostgreSQL Persistence & Data Lineage

**Date:** 30 December 2026
**Status:** Completed (independent verification: `133 passed, 1 skipped in 20.42s`; `2` applied & repeatable migrations, `100` canonical transactions, `100` ground-truth labels, `200` lineage observations, `0` unlabeled transactions)

### Exact Versions
- `postgres:16.6-alpine` (`PostgreSQL License`), bound to `127.0.0.1:5433:5432` (host port `5432` was occupied by an unrelated local process PID `8320`).
- `psycopg==3.3.11`, `psycopg-binary==3.3.11` (`LGPL-3.0-only`), `typing_extensions==4.16.0` (`PSF-2.0`), `tzdata==2026.6` (`Apache-2.0`).

### Actual Verification Evidence (`2026-12-30`)
- **Initial Migrations (run twice):** #1 applied `['001_initial_schema']`; #2 skipped `['001_initial_schema']` (checksum verified, repeatable).
- **Live 100-Event Persistence & Redelivery:**
  - Run 1 (`replay-aadacf8fcc274512bf1b1c3ddeb43059`): `100` inserted canonical transactions, `100` lineage observations, `300` stale skipped, `400` confirmed commits, full identity reconciliation `true`.
  - Offline ground-truth label import (`max_rows=100`): `100` inserted, `0` unmatched.
  - Run 2 (`replay-d64ac0ef1041418e9d56b04f5bf12afe`): `0` inserted canonical transactions, `100` existing identical, `100` new lineage observations (`200` total lineage observations, `100` canonical transactions, `100` labels, `0` unlabeled).
- **Non-Destructive Restart Durability:** After `docker compose restart postgres`, `datastack.db reconcile` confirmed `100` canonical transactions, `100` labels, `200` lineage observations, `2` replay runs, `1` dataset, `['001_initial_schema']`.
- **Final M5 Mentor Corrections (`2026-12-30`):**
  - Migrations (run twice): #1 applied `['002_lineage_dataset_integrity']`, skipped `['001_initial_schema']`; #2 skipped both (`001_initial_schema.sql` checksum unchanged).
  - Enforced `IDLE` PostgreSQL connection before top-level transactions, restricted `filter_run_id` to isolated verification groups, added `ConflictingLineageError` on existing Kafka coordinate mismatches, added composite FKs in migration `002` binding `dataset_sha256` across `replay_runs`/`transactions`/`kafka_ingestion_lineage`, fixed rolled-back label import accounting (`attempted_inserts` vs committed `inserted_labels`), detected missing applied migrations, single-read SQL checksum verification, sanitized DB error messages, and moved `subscribe()` inside `try/finally`.
  - Complete Test Suite: `.\.venv\Scripts\python.exe -m pytest -q` -> `133 passed, 1 skipped in 18.02s` (includes real separate-connection DB visibility test before Kafka offset commit, real label rollback accounting, lineage/replay-run conflict checks, and live Kafka+PostgreSQL E2E).
- **Local Development Privilege Limitation:** Docker's initial `POSTGRES_USER` holds superuser/initialization privileges; least-privilege runtime DB roles are deferred to a hardening milestone.

### Key Concepts Practiced
1. **At-Least-Once + Idempotent Storage:** Commit PostgreSQL before committing Kafka offsets synchronously; handle crash/redelivery duplicates via `UNIQUE (topic, partition_id, kafka_offset, consumer_group)`.
2. **Conflict Rejection Over Silent Overwrites:** Existing `event_id` rows are strictly compared against incoming payloads (`ConflictingPayloadError`).
3. **Referential Label Separation:** Composite FK `(event_id, dataset_sha256, source_row_id)` links `transaction_labels` to `transactions` without exposing `Class` in inference tables.
4. **Migration Integrity:** Recording SHA-256 checksums per SQL migration catches post-apply tampering immediately.

### M5 Verification Closure
- Independent verification passed: `133 passed, 1 skipped in 20.42s`; `2` applied and repeatable migrations (`001_initial_schema`, `002_lineage_dataset_integrity`); `100` canonical transactions, `100` ground-truth labels, `200` lineage observations, `0` unlabeled transactions; commit `0fc822d`.
- Infrastructure limitations preserved (local single-node Kafka `RF=1`, single-node PostgreSQL on `127.0.0.1:5433`, initialization `POSTGRES_USER` privileges, at-least-once delivery with idempotent storage).

---

## Milestone 6 — Baseline Fraud Classification

**Date:** 30 December 2026
**Status:** Completed (mentor source review approved; independent verification: `156 passed, 2 skipped in 38.56s`)

### Exact Versions
- `scikit-learn==1.9.1`, `pandas==2.3.3`, `numpy==2.4.6`, `scipy==1.17.1`, `joblib==1.6.0`.

### Actual Verification Evidence (`2026-12-30`)
- Chronological 70/15/15 split (`data/raw/creditcard.csv`, SHA-256 `76274b69...`, `284807` rows):
  - `train`: `199364` rows (`384` fraud), `Time` `0.0 -> 132928.0`
  - `validation`: `42722` rows (`56` fraud), `Time` `132929.0 -> 151328.0`
  - `test`: `42721` rows (`52` fraud), `Time` `151329.0 -> 172792.0`
  - Exact cross-split feature duplicates: `0` / `0` / `0`.
- Pipeline: `StandardScaler` + `LogisticRegression(class_weight="balanced", solver="lbfgs", C=1.0, max_iter=1000, random_state=42)` converged at `n_iter=37`.
- Validation max-F1 threshold: `0.9999934276023924` (validation P=`0.9149`, R=`0.7679`, F1=`0.8350`).
- Held-out test metrics:
  - Majority all-zero baseline: Acc=`0.9988`, P/R/F1=`0.0`, CM=`{tn: 42669, fp: 0, fn: 52, tp: 0}`.
  - Default `0.50`: AP=`0.7069`, PR-AUC(trap)=`0.7104`, ROC-AUC=`0.9772`, P=`0.0570`, R=`0.8269`, F1=`0.1067`, CM=`{tn: 41958, fp: 711, fn: 9, tp: 43}`.
  - Frozen validation-selected `0.9999934276023924`: P=`0.9429`, R=`0.6346`, F1=`0.7586`, CM=`{tn: 42667, fp: 2, fn: 19, tp: 33}`.
- Artifact: `artifacts/m6/baseline_logreg.joblib` (`7cf7db2bb2ae45eb96666ce1cb0d77d1fbf04ee111aaec7d6123d11da06070b4`), `reload_consistency_verified=True`.
- **Final M6 Reliability Corrections (`2026-12-30`):** Restricted CLI artifacts strictly to gitignored `artifacts/` (including symlink/Windows reparse-point rejection, always enforced even when `project_root` is omitted); staged model/metadata/curves with **exception-based backup and rollback** across all 3 files (not crash/power-loss multi-file atomicity) and `reload_consistency_verified: true` persisted; caught `ConvergenceWarning` and aborted non-converged fits; validated finite `[0.0, 1.0]` thresholds and returned scores; enabled `skip_blank_lines=False`, `on_bad_lines="error"`, and source-row uniqueness checks; documented row-hash cross-split duplicate checks and checksum integrity-vs-authenticity limit; `pip check` clean (`No broken requirements found.`).
- **Final M6 Artifact Safety Verification (`2026-12-30`):** `.\.venv\Scripts\python.exe -m datastack.ml_baseline verify-artifact` verified existing `7cf7db2bb2ae45eb96666ce1cb0d77d1fbf04ee111aaec7d6123d11da06070b4` without retraining. Complete `pytest -q` -> `156 passed, 2 skipped in 35.99s` (2 platform-dependent Windows directory symlink skips: `tests/test_ml_baseline.py:346`, `tests/test_replay.py:394`).

### M6 Verification Closure
- Mentor source review approved; independent verification passed: `156 passed, 2 skipped in 38.56s` (both skips are Windows directory symlink privilege limitations: `tests/test_ml_baseline.py:346`, `tests/test_replay.py:394`).
- Existing genuine model artifact checksum verified (`7cf7db2bb2ae45eb96666ce1cb0d77d1fbf04ee111aaec7d6123d11da06070b4`).
- Limitations preserved: scores are uncalibrated experimental outputs; artifact rollback is exception-based and not crash-safe; rollback failure and concurrent publication are not guaranteed to be recoverable.

---

## Milestone 7 — Comparative Machine Learning & Anomaly Detection

**Date:** 30 December 2026
**Status:** Completed (final mentor approval; independent verification: `170 passed, 2 skipped in 51.30s`, `0` failures, `pip check` passed; project completion **7/14 — 50%**)

### Exact Versions
- Newly approved direct dependency: `xgboost==3.2.0` (`Apache-2.0`; no new transitive packages required on Windows CPU; `pip check` clean).
- Existing pinned ML stack: `scikit-learn==1.9.1`, `pandas==2.3.3`, `numpy==2.4.6`, `scipy==1.17.1`, `joblib==1.6.0`.

### Actual Verification Evidence (`2026-12-30`)
- **Dataset & Exact Split Reuse:** `data/raw/creditcard.csv` (`76274b69...`); `train=199364` (`384` fraud), `validation=42722` (`56` fraud), `test=42721` (`52` fraud), `0` cross-split exact feature duplicates.
- **M6 Artifact Preserved:** `artifacts/m6/baseline_logreg.joblib` verified unchanged (`7cf7db2bb2ae45eb96666ce1cb0d77d1fbf04ee111aaec7d6123d11da06070b4`).
- **Selected Configs (Validation AP Only; overall winner `random_forest`):**
  - `logistic_regression` (reused M6): Val AP=`0.839355`, Test AP=`0.706915`, ROC-AUC=`0.977236`, Thr=`0.999993`, P=`0.9429`, R=`0.6346`, F1=`0.7586`, CM=`{tn: 42667, fp: 2, fn: 19, tp: 33}`.
  - `random_forest` (`rf_06`: `300` trees, `max_depth=14`, `min_samples_leaf=2`, `max_features="log2"`, `class_weight="balanced_subsample"`, fit `114.35s`): Val AP=`0.876412`, Test AP=`0.780262`, ROC-AUC=`0.959148`, Thr=`0.225616`, P=`0.8298`, R=`0.7500`, F1=`0.7879`, CM=`{tn: 42661, fp: 8, fn: 13, tp: 39}`.
  - `xgboost` (`xgb_05`: `max_depth=3`, `lr=0.08`, `subsample=0.9`, `colsample_bytree=0.7`, `reg_alpha=0.1`, `reg_lambda=2.0`, `scale_pos_weight=518.1771` train-only, `best_iteration=158`, fit `7.03s`): Val AP=`0.867587`, Test AP=`0.762143`, ROC-AUC=`0.981018`, Thr=`0.948498`, P=`0.7800`, R=`0.7500`, F1=`0.7647`, CM=`{tn: 42658, fp: 11, fn: 13, tp: 39}`.
  - `isolation_forest` (`if_04`: `200` trees, `max_samples=1024`, `contamination="auto"`, zero labels used in fit, fit `1.87s`): Val AP=`0.039567`, Test AP=`0.053276`, ROC-AUC=`0.939593`, Thr=`0.064334`, P=`0.0870`, R=`0.5000`, F1=`0.1481`, CM=`{tn: 42396, fp: 273, fn: 26, tp: 26}`.
- **Majority All-Zero Reference:** Acc=`0.998783`, AP=`0.001217`, PR-AUC(trap)=`0.500609`, ROC-AUC=`0.500000`, P/R/F1=`0.0`, CM=`{tn: 42669, fp: 0, fn: 52, tp: 0}`.
- **M7 Artifact Checksums (`artifacts/m7/`):**
  - `random_forest.joblib`: `48ad00ab5b8fd2a1c5b5c4749c257ded46cea5db0d01eacae6e8ad2cb7bb8225` (`max_abs_diff=0.0`)
  - `xgboost.joblib`: `5eda8b5b32995d64ec414381fb96829477f9bc80d72764d8420eb6b46d394058` (`max_abs_diff=0.0`)
  - `isolation_forest.joblib`: `833b0e82710cc65ad772a30fb9b814253f85d089dfca5f8b626cd08561bf22db` (`max_abs_diff=0.0`)
- **Full Test Suite (pre-correction baseline):** `.\.venv\Scripts\python.exe -m pytest -q` -> `165 passed, 2 skipped in 45.72s` (2 Windows directory symlink skips).
- **Final M7 Reliability Corrections (`2026-12-30`):** Stored and verified `comparison_curves.json` SHA-256 (`cab49b9f0d2af22d34ae06498ccd7e08968288cde4ba72ffaf2981475a0682b3`) in `artifacts/m7/comparison_results.json` without retraining; enforced exact expected bare artifact filenames rejecting traversal/absolute paths/symlinks; restricted M7 outputs strictly to validated `artifacts/m7`; released losing candidates immediately while keeping all metric records and deterministic tie-breaking; rejected empty/duplicate `config_id`s; validated original labels before integer casting (requiring non-empty integer binary `{0, 1}` with both classes) and rejected non-finite or out-of-`[0, 1]` supervised probability scores while preserving unrestricted finite anomaly scores.

### M7 Verification Closure
- Final mentor approval received (**7/14 milestones completed — 50%**).
- Independent verification passed: `170 passed, 2 skipped in 51.30s` (`0` test failures; 2 Windows directory symlink skips: `tests/test_ml_baseline.py:346`, `tests/test_replay.py:394`).
- `pip check` passed; all four model checksums (`random_forest`, `xgboost`, `isolation_forest`, unchanged M6 `logistic_regression`) and `comparison_curves.json` checksum verified.
- Random Forest (`rf_06`) selected strictly by validation AP: Val AP `0.876412`, Test AP `0.780262`, Precision `0.8298`, Recall `0.7500`, F1 `0.7879`, TN `42661`, FP `8`, FN `13`, TP `39`.
- Limitations preserved: M6 test metrics were already known prior to M7 design (test split is not completely blind); two-day anonymized PCA dataset lacks customer/merchant semantics; scores across families are uncalibrated (and Isolation Forest scores are ranking signals, not probabilities); checksums verify local integrity rather than cryptographic authenticity; bundle publication uses exception-based backup/rollback (not crash-safe).

---

## Milestone 8 — Explainability & Risk Policy

**Date:** 30 December 2026
**Status:** Completed (mentor technical approval; independent verification: `182 passed, 2 skipped in 63.34s`, `0` failures, `pip check` clean; project completion **8/14 — 57.14%**; Git publication pending)

### Exact Versions
- Newly approved direct dependency: `shap==0.51.0` (`MIT`), transitive: `numba==0.68.1` (`BSD-2-Clause`), `llvmlite==0.50.0` (`BSD-2-Clause`), `slicer==0.0.8` (`MIT`), `tqdm==4.70.2` (`MPL-2.0 AND MIT`). Zero upgrades to existing packages.

### Actual Verification Evidence (`2026-12-30`)
- **Verified Model Reused (Unchanged):** `artifacts/m7/random_forest.joblib` (`48ad00ab5b8fd2a1c5b5c4749c257ded46cea5db0d01eacae6e8ad2cb7bb8225`); `Class=1` confirmed dynamically via `model.classes_` (`index=1`).
- **Local TreeSHAP (`source_row_id=223619`, validation split, `tree_path_dependent`, `model_output="raw"`):**
  - Model score: `0.9264142310591734`, Base value: `0.4999999999999454` (near `0.50` because `class_weight="balanced_subsample"` balances weighted root nodes), Sum SHAP: `0.4264142310593487`, Residual: `1.2068124277675452e-13` (`<= 1e-6`, `additivity_verified=True`).
  - Top 5 signed contributions: `V14 (+0.11590)`, `V12 (+0.08175)`, `V10 (+0.07956)`, `V17 (+0.06750)`, `V11 (+0.05375)`.
- **Global TreeSHAP (`validation n=500`, `seed=42`, without replacement, `19.84s` computation, `max_resid=1.228e-13`):**
  - Top 5 mean `|SHAP|`: `V12 (0.07330)`, `V14 (0.06106)`, `V4 (0.05728)`, `V11 (0.05621)`, `V10 (0.04093)`.
- **Validation-Only Three-Tier Risk Policy (`m8-v1.0`, schema `1.0`, `O(U log U)` search without splitting ties):**
  - `L=0.059700642980824024`, `H=0.14545796133835204`
  - `LOW`: `42557` (`5` fraud, `42552` legit); `MEDIUM`: `107` (`4` fraud, `103` legit); `HIGH`: `58` (`47` fraud, `11` legit).
  - High precision: `0.810345` (`>= 0.80`, met); Combined alerts: `165 / 42722` (`0.003862`, `3.86 / 1000`, `<= 213` budget, met); Combined recall: `0.910714` (`51/56`).
- **Artifacts (`artifacts/m8/`):** `risk_policy.json` (`f631eee6dc8624442b42452a3cbb09837d4749d241ea49847d4fc476993676d9`), `global_shap_importance.json` (`d217e536594b64a0952a49f792bf521fb5a588737d0f1fb42aceafbcad26e0c7`, preserved unchanged), `m8_manifest.json`.
- **Final M8 Reliability Corrections (`2026-12-30`):** Extended `select_validation_risk_thresholds` to support valid empty-`MEDIUM` boundaries (`math.nextafter(H, -inf)`) and corrected complexity to `O(N log N)` overall; added `_verify_retained_m8_artifact` so partial publication verifies retained files against existing manifest checksums, symlinks, and model/dataset identities; strengthened `validate_policy_document` (supported family/versions/score type, UTC timestamp, strict integer `explained_class`, strict boolean flags, reconciled tier counts and derived metrics, cross-checked identities); enforced `MAX_GLOBAL_SAMPLE_SIZE = 500` and rejected complex-valued feature inputs.
- **M8 Verification Closure:** Mentor technical approval granted (**8/14 milestones completed — 57.14%**; Git publication pending). Independent verification passed: `182 passed, 2 skipped in 63.34s` (`0` failures; both skips are existing Windows directory symlink limitations: `tests/test_ml_baseline.py:346`, `tests/test_replay.py:394`); `pip check: No broken requirements found.`; M8 artifact verification passed; M6/M7 models and global SHAP artifact preserved unchanged without retraining.
- **Limitations Preserved:** Advisory recommendations only; uncalibrated model scores; validation-derived policy performance; SHAP explanations are not causal evidence; trusted local artifact metadata (checksums verify integrity, not cryptographic authenticity); bundle publication is not crash-safe.

---

## Milestone 9 — MLflow, Model Lifecycle & Drift Monitoring

**Date:** 30 December 2026
**Status:** Completed (mentor approved; independent verification: `189 passed, 2 skipped, 3 warnings in 128.59s`, `pip check` clean; project completion **9/14 — 64.29%**; next: **M10 — Secure FastAPI Backend**)

### Key Measured Evidence (`2026-12-30`)
- **Tracking (`datastack-fraud-intelligence-m9`, SQLite + HTTP `127.0.0.1:5000`):** After registry rebuild to fix `pyfunc_predict_fn`/signature mismatches, final verified historical run IDs are: `logistic_regression` (`20034878db904542b2099422c0adf49c`, `M6: 4d4c1d4`, `66` metrics / `12` params), `random_forest` (`bfff574027314f82b31a1067fc23ddf7`, `M7: ed1e7d1`, `67` / `15`), `xgboost` (`176fdfbe9d64418ead9cf82726d9f49d`, `M7: ed1e7d1`, `67` / `23`), and `isolation_forest` (`0a96d72e607747fdbaa8a53447028c35`, `M7: ed1e7d1`, `67` / `13`) — **`267` metric entries and `63` parameter entries total**. (Supersedes pre-rebuild run IDs `b6c087b0...`, `8c660947...`, `0b7f9e3d...`, `5de0bd46...`.)
- **Registry (Aliases, No Deprecated Stages):** 4 registered versions verified (`max_abs_reload_diff=0.0` each): `datastack-fraud-classifier` v1 (`logistic_regression`, `predict_proba`), **v2 (`random_forest`, `champion`, `predict_proba`, `policy_compatible=true`, `m8-v1.0`)**, v3 (`xgboost`, `predict_class_label_native_xgboost_pyfunc`), and `datastack-anomaly-detector` v1 (`isolation_forest`, `decision_function`). Lifecycle `reconciled: true`, `0` unresolved operations.
- **Historical Drift (`8.32s`, schema `1.1`, `artifacts/m9/drift_report.json` `709bfdc2236f492546a1b7dc19eb126ccbaff652cbbe568b4f45b0651431b946`):** `42,722` historical validation transactions across 5 windows (`n=10000` x4 + `2722`) vs `train` reference (`199364`). `score_PSI`: `0.0418`, `0.0459`, `0.0576`, `0.0591`, `0.0596` (all `< 0.10` stable); alerts: `38`, `39`, `35`, `41`, `12` (`165` combined alerts, exact match with M8).
- **Final Corrections & Closure (`2026-12-30`):** Enforced disk-based trusted M8 policy verification (`_verify_trusted_m8_policy`) before promotion, rollback, and `RECOVERY_COMMITTED`; retained `PENDING` unresolved on alias-update exceptions (`ALIAS_UPDATE_ERROR`); cross-checked `manifest.policy_version` in `verify_m9_artifacts`. Independent verification: `189 passed, 2 skipped, 3 warnings in 128.59s`; `pip check: No broken requirements found.`; M6–M8 model and policy identities preserved unchanged.
- **Limitations Preserved:** Local trusted-artifact metadata (not cryptographic authenticity); single-operator JSONL audit trail (no distributed transactional guarantees); historical validation drift replay is not live production monitoring; elapsed `Time` exhibits expected chronology shift; feature/score drift does not prove concept drift.

### Concepts Learned, Industry Relevance & Interview Topics
1. **MLOps, Experiment Tracking & Model Registry:** Separating offline training metadata (runs, params, metrics, curves) from versioned deployable artifacts using aliases (`champion`) rather than deprecated stages (`Production`/`Staging`).
2. **Champion/Challenger Governance & Auditability:** Promotion requires verified checksum, compatible feature schema, supervised score semantics, compatible risk policy (`model_sha256`), and explicit operator approval — preventing silent model-threshold mismatches and recording `PENDING -> COMMITTED/FAILED` audit records.
3. **Data vs. Prediction vs. Concept Drift:** Feature drift (PSI/KS on inputs) and prediction drift (score/tier distributions) signal distribution shift, **not** proven concept drift or degraded fraud recall without delayed ground-truth labels.
4. **PSI, KS & Statistical vs. Operational Significance:** On large windows (`n=10000`), tiny shifts yield tiny KS p-values; pair BH-FDR adjusted p-values with effect size (`ks_statistic`) and heuristic PSI bands (`0.10`/`0.25`).

### Key Concepts, Industry Applications & Interview Takeaways
1. **Explainable AI, Shapley Values & TreeSHAP:** Shapley values attribute a prediction fairly across features using cooperative game theory marginal contributions. TreeSHAP computes exact values in polynomial time over tree paths (`tree_path_dependent`, `raw` output = `predict_proba` for RF).
2. **Local vs. Global Explainability & Additivity:** Local SHAP explains a single transaction (`base + sum(SHAP) == score`, residual `~1.2e-13`), whereas global `mean(|SHAP|)` ranks average attribution magnitude across a sample — distinct from impurity-based (Gini) importance, which biases toward high-cardinality features.
3. **Score vs. Calibrated Probability:** `class_weight="balanced_subsample"` shifts the RF base rate to `~0.50`, so raw `predict_proba` scores are uncalibrated ranking signals, not true real-world fraud probabilities (hence why `H=0.1455` achieves `81%` precision on validation!).
4. **Risk Policy vs. Model Prediction & Operational Constraints:** ML predicts a continuous score; the versioned risk policy translates that score into advisory tiers (`LOW`/`MEDIUM`/`HIGH`) under explicit business constraints (precision floor vs. alert-rate budget to control analyst alert fatigue).
5. **Policy Versioning, Model Governance & Human-in-the-Loop:** Binding `policy_version` to `model_sha256`, failing closed on schema/checksum mismatches, rejecting duplicate JSON keys, and routing `MEDIUM`/`HIGH` tiers to analysts (`MANUAL_REVIEW` / `PRIORITY_ESCALATION`) enable auditable human-in-the-loop investigations without automated blocking.
6. **Industry / Interview Framing:** Distinguish model behavior attribution from causal proof (especially on anonymized PCA `V1`–`V28`), explain why equal-score tie splitting cheats alert budgets, and articulate how changing `L`/`H` trades false positives (alert fatigue) against missed fraud (`LOW` false negatives).

### Key Concepts Practiced
1. **Bagging vs. Boosting:** Random Forest reduces variance by averaging independent trees trained on bootstrap samples; XGBoost reduces bias sequentially by fitting shallow trees to gradient residuals using `scale_pos_weight` derived strictly from `y_train` and validation-only early stopping.
2. **Supervised Classification vs. Unsupervised Anomaly Detection:** Isolation Forest isolates geometric outliers using path length on `X_train` without `Class`. Its negated `decision_function` scores are ranking signals, not fraud probabilities—generating strong ROC-AUC (`0.9396`) but much lower AP (`0.0533`) and higher false alerts (`273`) than supervised models.
3. **Why Average Precision & Validation-Only Selection Matter:** Accuracy (`99.88%` for all-zero baseline) and trapezoidal PR-AUC (`0.5006` for constant all-zero scores) mislead severely on rare-event fraud data. Selecting models and thresholds strictly on validation AP prevents overfitting to test outcomes (noting M6 test metrics were already known prior to M7).
4. **Operational Trade-Offs:** Comparing Random Forest (`39 TP / 8 FP`), XGBoost (`39 TP / 11 FP`), Logistic Regression (`33 TP / 2 FP`), and Isolation Forest (`26 TP / 273 FP`) highlights alert-fatigue vs. missed-fraud costs.

---

## Milestone 10 — Secure FastAPI Backend

**Date:** 31 December 2026
**Status:** Completed (mentor approved; independent verification: `201 passed, 2 skipped, 4 warnings in 171.42s`, Kafka & PostgreSQL healthy, `pip check` clean, `git diff --check` passed; project completion **10/14 — 71.43%**; next: **M11 — Frontend and Interactive Dashboard**, not started)

### Key Measured Evidence (`2026-12-30`)
- **Dependencies:** Added `psycopg-pool==3.3.4`, `httpx==0.29.0` (`httpcore==1.0.9`) alongside already-installed `fastapi==0.170.5`, `uvicorn==0.58.0`, `pydantic==2.14.4`; preserved all M1–M9 ML/DB/Kafka versions (`pip check: No broken requirements found.`).
- **Live Uvicorn (`127.0.0.1:8000`) + PostgreSQL (`127.0.0.1:5433`) Verification:**
  - Startup resolved `datastack-fraud-classifier` alias `champion` -> `v2` (`random_forest`, SHA-256 `48ad00ab5b8fd2a1c5b5c4749c257ded46cea5db0d01eacae6e8ad2cb7bb8225`), verified M9 ledger + M8 `m8-v1.0` policy (`f631eee6dc8624442b42452a3cbb09837d4749d241ea49847d4fc476993676d9`), initialized `TreeExplainer`, and opened `psycopg_pool.ConnectionPool`.
  - `GET /health` -> `200`, `GET /ready` -> `200` (`serving_ready=true`, `database_ready=true`); missing/wrong `X-API-Key` -> `401`.
  - Genuine ULB validation row (`source_row_id=223619`, no `Class`): `POST /api/v1/predict` -> `200` (`model_score=0.9264142310591734`, `score_abs_diff=0.0` vs direct native `predict_proba`, `HIGH` / `PRIORITY_ESCALATION`, `calibrated=false`, `advisory_only=true`); `POST /api/v1/explain` -> `200` (`additivity_verified=true`, `residual=1.2068124277675452e-13`, `30` contributions, top feature `V14`).
  - Live PostgreSQL read-only endpoints: `GET /api/v1/transactions?page=1&page_size=5` -> `200` (`total_count=100`, `5` items, `persisted_predictions_available=false`, `Class` excluded); `GET /api/v1/transactions/c523a2fdd3effb3d6f78142484dd0f6971e73ec3aabe0ce8e7dd158cddc9dc86` -> `200`; `GET /api/v1/models/champion`, `/models/metrics`, `/drift`, `/risk/policy` -> `200`.
- **Mentor Corrections & Independent Closure (`2026-12-31`):** Closed partially initialized PostgreSQL pools on startup failure; enforced finite positive pool timeouts, strict config/CORS bounds, and deterministic cross-dataset pagination (`page <= 10000`); served immutable `ServingSnapshot` policy copies from `GET /api/v1/risk/policy`; pre-read chunked/streamed bodies (`413`) with duplicate-response guard and rejected negative/malformed/duplicate `Content-Length` (`400`); guarded numeric `OverflowError` (`422`); cached M7/M9 monitoring snapshots at startup with explicit allowlists; and fixed the undefined `expected_m6_model_sha256` defect in M9 `build_and_publish_drift_report` with regression coverage. Historical observed full-suite runtime reduced from `1627.88s` to `171.42s` (not a controlled benchmark). M6–M9 artifact identities preserved.
- **Limitations Preserved:** Single static `X-API-Key` local boundary (no multi-role RBAC/IAM or TLS inside Uvicorn); single-worker (`workers=1`) immutable startup snapshots require controlled restart for champion or artifact updates; `GET /api/v1/transactions` returns persisted transactions without persisted scores (`persisted_predictions_available=false`).

### Concepts Learned, Industry Relevance & Interview Topics
1. **Startup Snapshot & Lifespan Verification:** Verifying the MLflow registry ledger, model checksum, policy compatibility, and `TreeExplainer` once during FastAPI lifespan prevents per-request model loading overhead and fails closed (`/ready` `503`) if any integrity check fails.
2. **Fail-Closed API Security Boundaries:** Constant-time `hmac.compare_digest` key comparison, rejecting weak/placeholder keys at startup (`503`), disabling interactive OpenAPI docs in non-local/default config, rejecting oversized bodies before JSON parsing (`413`), and forbidding extra fields (`Class`) enforce defense-in-depth.
3. **Read-Only Connection Pooling & Concurrency:** `psycopg_pool.ConnectionPool` with bounded pool size (`min=1, max=4`), `statement_timeout`, and `SET TRANSACTION READ ONLY` isolates read queries, while `BoundedSemaphore` protects CPU-bound TreeSHAP inference from threadpool saturation (`503 SERVICE_OVERLOADED`).

---

## Milestone 11 — Frontend & Interactive Dashboard

**Date:** 31 December 2026
**Status:** In Progress / Awaiting Mentor Review (`tsc --noEmit` clean, `13 passed` Vitest/RTL tests in `11.47s`, `vite build` `2.36s`, `0` npm vulnerabilities, live Vite proxy → FastAPI → PostgreSQL smoke test passed)

### Key Measured Evidence (`2026-12-31`)
- **Environment & Dependencies:** Node `v24.19.0`, npm `11.17.0`; `react@19.3.1`, `typescript@7.1.2`, `vite@8.4.6`, `tailwindcss@4.3.5`, `recharts@3.11.3`, `lucide-react@1.97.0`, `@tanstack/react-query@5.109.0`, `@fontsource/jetbrains-mono@6.0.2` (`OFL-1.1`), `vitest@5.1.2`. `npm install` reported `0` vulnerabilities.
- **Live Vite Proxy → FastAPI → PostgreSQL Smoke Test (`127.0.0.1:5173` → `127.0.0.1:8000`):**
  - `GET /health` (`200`), `GET /ready` (`200`), spoofed client `X-API-Key` stripped & server key injected for `GET /api/v1/transactions?page=1&page_size=5` (`total_count=100`, `Class` excluded).
  - Genuine persisted row `#1` (`c523a2fdd3effb3d6f78142484dd0f6971e73ec3aabe0ce8e7dd158cddc9dc86`): `POST /api/v1/predict` (`200`, `model_score=0.0002018005855474749`, `LOW`), `POST /api/v1/explain` (`200`, `additivity_verified=true`, `residual=1.2145709785138514e-13`).
  - `GET /api/v1/models/champion` (`v2`, `48ad00ab...`), `/models/metrics` (`200`), `/drift` (`5` windows), `/risk/policy` (`m8-v1.0`); disallowed path `POST /api/v1/admin/promote` (`403`), disallowed method `GET /api/v1/predict` (`405`), zero API key leakage in responses or HTML.
- **Limitations Preserved:** Trusted local development proxy only (not public auth/TLS); browser visual screenshot capture unavailable in this terminal-only session; no ROC/PR curves or global SHAP charts invented where API does not expose them; `/ready` does not check Kafka.

### Concepts Learned, Industry Relevance & Interview Topics
1. **BFF / Dev-Proxy Secret Isolation:** Keeping API keys strictly inside the server-side proxy (`DATASTACK_API_KEY`, never `VITE_*`), stripping client headers, and enforcing path/method/query allowlists prevent credential exposure in browser bundles and block open-proxy abuse.
2. **Contract-Strict Data Mapping in UI:** Mapping `time_seconds → Time`, `amount → Amount`, and `V1..V28` explicitly in a pure tested mapper prevents silent schema drift and guarantees ground-truth `Class` or metadata never enter inference requests.
3. **Honest ML UI Semantics:** Distinguishing full offline datasets from persisted subsets, uncalibrated scores from probabilities, anomaly scores from supervised models, historical replay drift from live monitoring, and non-color-only monochrome accessibility patterns reflects enterprise risk-platform standards.

---

## Milestone 12 — Observability, Monitoring & Recovery

**Date:** 31 December 2026
**Status:** In Progress / Awaiting Final Mentor Approval (`207 passed, 2 skipped, 4 warnings in 206.07s`, `pip check` clean, `docker compose config --quiet` valid, live `monitoring_collector once` & `recovery_verify baseline` passed)

### Key Measured Evidence (`2026-12-31`)
- **Added Dependencies & Images:** `prometheus-client==0.27.0` (`Apache-2.0 AND BSD-2-Clause`), `prom/prometheus:v2.55.1` (`127.0.0.1:9090`), `grafana/grafana:11.3.1` (`127.0.0.1:3000`).
- **Live Probe Results (`2026-12-31`):** `monitoring_collector once` (with `broker.address.family=v4` to avoid Windows IPv6 `::1` localhost fallback timeouts) measured `datastack-pg-persist-v1` partition lags (`p0: 155/2945 lag 2790`, `p1: 155/2945 lag 2790`, `p2: 190/3610 lag 3420`) and PostgreSQL (`up=true`, `0.266s`, `100` transactions, `100` labels, `200` lineage). `recovery_verify baseline` verified Kafka/PostgreSQL health and synthetic malformed `NaN`/`Class` rejection (`NON_FINITE_VALUE`).
- **Independent Recovery & Verification Evidence (`2026-12-31`):** `209 passed, 2 skipped, 4 warnings`; all 4 Docker services healthy; all 3 Prometheus targets `UP`; API `/ready` and `/transactions` returned HTTP `200` after PostgreSQL recovery (`ReadOnlyTransactionRepository` lazy reconnect + `ConnectionPool.check_connection`); canonical transactions (`100`) and labels (`100`) remained unchanged while lineage increased to `215`. `recovery_verify.py` hardened to enforce loopback-only URLs, block credential-forwarding redirects, require authenticated transaction retrieval when `--api-url` is supplied, and distinguish `reconciled` from `duplicate_safe_verified`.
- **Limitations:** Alert rules are local demonstration defaults without Alertmanager; disruptive stop/start recovery simulation requires explicit `--confirm-disruptive`.

### Concepts Learned, Industry Relevance & Interview Topics
1. **Observability & Structured Logging:** Single-line JSON logs to `stderr` with correlation IDs, duration, outcome, and credential redaction separate machine-parseable operational telemetry from CLI `stdout` outputs.
2. **Counters, Gauges & Histograms + PromQL:** Counters track monotonic cumulative totals (`rate()`), gauges track point-in-time state (`up`, lag, active requests), and histograms enable `histogram_quantile(0.95, sum(rate(..._bucket[5m])) by (le))` without raw-URL label cardinality explosion.
3. **Process-Lifetime & Multi-Process Metrics:** Short-lived CLI processes cannot be scraped directly by Prometheus; combining live broker/DB probes with atomic bounded CLI snapshots avoids Pushgateway while keeping counter-reset semantics explicit.
4. **Consumer Lag, Alerting & Fault Recovery:** Computing `high_watermark - committed_offset` per partition distinguishes uncommitted offsets (`-1001`) from true zero lag; minimum observation guards prevent sparse-traffic alert flapping; recovery verification measures monotonic detection/restoration durations functionally.

---

## Milestone 13 — Security, Docker & CI

**Date:** 31 December 2026
**Status:** Completed (`01eae46`; all 4 remote GitHub Actions CI jobs passed; `215 passed, 2 skipped, 4 warnings in 198.18s`, frontend `13 passed`, `COMPOSE_EXIT=0`, `pip check` clean, `npm audit: 0 vulnerabilities`, Gitleaks `no leaks found`, `TRIVY_API_EXIT=0`, `TRIVY_FE_EXIT=0`, `git diff --check` clean)

### Key Decisions & Evidence (`2026-12-31`)
- **Containerization & Hardened Nginx Proxy:** Multi-stage non-root `Dockerfile.backend` (`python:3.11.11-slim`, `USER datastack` UID `10001`, `libgomp1`, `; sys_platform == "win32"` on `pywin32==312`) and `frontend/Dockerfile` (`node:24.1-alpine` → `nginx:1.27.4-alpine`, `USER nginx`, `pid /tmp/nginx.pid;`). Hardened `frontend/nginx/default.conf.template` + `security_headers.conf` fixed a double-quote regex escaping defect caught by live HTTP testing (`%2f`/`%2F` now return `403`, `%00` returns `400`), added `Host`/`Origin` allowlists, explicit `GET`/`POST`-only checks (`HEAD` → `405`), query allowlisting (`page`/`page_size`), `proxy_hide_header` for `X-API-Key`/`Set-Cookie`, and `Cache-Control: no-store`. All 7 fail-closed startup checks and all HTTP positive/negative checks passed with zero key leakage.
- **PostgreSQL Least Privilege:** Applied `migrations/003_least_privilege_roles.sql` (`current_schema()`-aware) and provisioned `datastack_ro_user` / `datastack_ingest_user` outside Git. Verified rollback-safe: `datastack_ro_user` can `SELECT` (`100` tx, `100` labels, `215` lineage) and is denied `INSERT`/`UPDATE`/`DELETE`/DDL (`InsufficientPrivilege`); `datastack_ingest_user` can `SELECT`/`INSERT` (rolled back, `0` probe rows persisted) and is denied `UPDATE`/`DELETE`/DDL/label `INSERT` (`InsufficientPrivilege`). Compose `api` and `exporter` connect via `datastack_ro_user`.
- **Live Container Integration (`--profile app`):** Fixed `_download_and_hash_bundle` in `datastack/model_registry.py` to fall back to the validated local bundle dir when MLflow returns an empty dir for Windows `file:///E:/...` URIs (still hashing every file against `registry_verifications.json`; `mlflow.db` and artifacts untouched). All 7 containers are healthy; `/health` & `/ready` return `200` (`serving_ready=true, database_ready=true`); genuine-row `/api/v1/predict` (`0.0002018...`, `LOW`) and `/api/v1/explain` (`top_features=10`, `additivity_verified=true`) succeed via Nginx with zero key leakage; `datastack-exporter` reports `datastack_postgres_connectivity_up 1.0` & `datastack_kafka_broker_up 1.0`; all 3 Prometheus targets are `up`; Grafana health is `ok`.
- **Security Scans & CI Hardening:** Pinned `.github/workflows/ci.yml` external actions to verified immutable commit SHAs (`checkout` `v4.2.2`, `setup-python` `v5.4.0`, `setup-node` `v4.2.0`), pinned `pip-audit==2.8.0`, and replaced `trivy-action`/`gitleaks-action` with pinned `aquasec/trivy:0.58.1` and `zricethezav/gitleaks:v8.21.2` CLI containers (free for private repos). Actual scan results:
  - `gitleaks v8.21.2`: `12 commits scanned`, **`no leaks found`** (exit `0`).
  - `npm audit`: **`found 0 vulnerabilities`** (exit `0`).
  - `trivy 0.58.1 config`: **`0` CRITICAL/HIGH/MEDIUM findings** (exit `0`).
  - `pip-audit 2.8.0` (`requirements.lock`): **1 unfixed transitive vulnerability** — `pillow==13.0.0` (`GHSA-rr9w-vmjp-9cg9` / `CVE-2026-137940`, `fix_versions: []`, ImageMath `INT32_MIN / -1` on crafted mode-`I` TIFF; DataStack processes no untrusted images).
  - `trivy 0.58.1 image` (`datastack-frontend:local`, Alpine `3.21.3`): **`4 CRITICAL`, `82 HIGH`** (`86` OS CVEs across `brotli-libs`, `libcrypto3`/`libssl3`, `libxml2`, `curl`, `libcurl`, `libxslt`, `musl`, `nghttp2-libs`, `pcre2`, `busybox`, `tiff`, `xz-libs`, `zlib`).
  - `trivy 0.58.1 image` (`datastack-api:local`, Debian `12.10`): **`9 CRITICAL`, `156 HIGH`** (`165` OS CVEs including `libgnutls30`, `apt`, `bsdutils`, `dpkg`, `gpgv`, `gzip`, `libc6`, `libgssapi-krb5-2`).
- **Remaining Limitations:** Not production-security-cleared. `datastack-api:local` still carries `54` unfixed Debian 13 OS HIGHs (`115` MEDIUM, `72` LOW). All 4 infrastructure images were scanned read-only (`kafka:3.9.0` `10C/89H`, `postgres:16.6-alpine` `7C/110H`, `prometheus:v2.55.1` `5C/126H`, `grafana:11.3.1` `10C/158H`) and remain documented maintenance risks. `pillow==13.0.0` (`GHSA-rr9w-vmjp-9cg9`) runs under an approved 90-day exception (`2026-12-31..2027-03-31`) enforced by `scripts/ci_pip_audit.py` (fails closed on expiry/version change/upstream fix/other vulns).
- **Final Closure Verification (`2026-12-31`):** Classified Trivy third-party `.pyc` secret hits as false positives (`google/auth` PEM marker constants, `mlflow` `"service_account"` validator); cleaned packaging tools and bytecode in `Dockerfile.backend` `builder` stage before copying to `runtime`. Verified **`TRIVY_API_EXIT=0`** and **`TRIVY_FE_EXIT=0`** (vuln + secret scanning enabled), `ci_pip_audit.py` (`exit 0`, unfiltered finding retained), `npm audit` (`0`), Gitleaks (`12` commits + `124` working-tree files, `no leaks found`), `LINUX_IMPORTS_OK uid=10001 py=3.11.18`, `215 passed, 2 skipped, 4 warnings in 198.18s`, frontend `13 passed`, `COMPOSE_EXIT=0`, 7/7 containers healthy, and 3/3 Prometheus targets `up`.

### Concepts Learned, Industry Relevance & Interview Topics
1. **Multi-Stage Non-Root Containers & Least Privilege:** Separating build toolchains from runtime images minimizes attack surface, and running as UID `10001`/`nginx` with `no-new-privileges:true` and read-only DB roles limits blast radius.
2. **Runtime Secret Injection vs. Build-Time Baking:** Passing `DATASTACK_API_KEY` at container start (`entrypoint.sh` + `envsubst`) ensures credentials never enter browser bundles or immutable image layers; real HTTP tests caught subtle Nginx double-quote regex escaping that static `nginx -t` alone missed.
3. **CI/CD Supply-Chain Hygiene:** Pinning actions to immutable commit SHAs, using pinned CLI containers instead of third-party wrapper actions, and distinguishing genuine unfixed transitive findings from zero-vulnerability claims reflects production DevSecOps rigor.

---

## Milestone 14 — Benchmarking & Portfolio Finalization

**Date:** 31 December 2026
**Status:** Completed — mentor approved (**All 14 development milestones completed, `14/14 — 100%`**; `224 passed, 2 skipped, 4 warnings in 178.87s` backend, `13 passed` frontend, `237` total passing tests, `pip check` clean; final GitHub Actions verification and `v1.0.0` publication pending)

### Key Measured Evidence (`2026-12-31`, Genuine ULB / Worldline Data, `artifacts/m14/`)
- **Final Verified Test Counts (After Mentor Review Corrections):** `224 passed, 2 skipped, 4 warnings in 178.87s` backend (`pytest`); `13 passed` frontend (`vitest`); **`237` total passing tests**; **`pip check` clean**. *(Prior pre-correction baseline: `219 passed, 2 skipped, 4 warnings in 211.93s` backend.)* Final GitHub Actions verification and `v1.0.0` publication remain pending.
- **ML Inference & TreeSHAP (`ml_benchmarks.json`, `artifacts_unchanged: true`, 0 errors):**
  - Model load: `170.9–282.6 ms`; TreeExplainer init: `2,891.1 ms` cold / `38.1–40.3 ms` warm.
  - Single-record `predict_proba` + policy (`1,000 × 3`): p50 `76.5–85.2 ms`, p95 `102.1–122.6 ms`, p99 `126.2–130.6 ms`, `11.1–11.8 rps`.
  - Batch `predict_proba` + policy: `batch_1` `9.7 rps`, `batch_10` `82.3 rps`, `batch_100` `931.7 rps`, `batch_1000` **`7,590.6–7,805.1 rps`** across 3 repetitions (`0.13 ms/rec`).
  - TreeSHAP (`100 × 3`): p50 `138.9–140.0 ms`, p95 `152.7–152.8 ms`, p99 `156.4–159.3 ms`, `7.14–7.17 rps`, `max_residual=1.224e-13`.
- **Isolated Kafka & PostgreSQL (`kafka_pg_benchmarks.json`, `public` table counts `100/100/215` unchanged; counts alone do not prove complete row content integrity):**
  - Preflight (`10` events) + `1,000 × 3` fresh inserts: producer `1,832–2,122 events/s`, PG persist `66.1–67.0 events/s`, E2E `54.3–55.4 events/s` (`18.1–18.4s`, `reconciled=true`).
  - Idempotent replay (`1,000` existing): `0` inserted, `1,000` existing identical, `1,000` new lineage (`49.4 events/s`).
  - `10,000` and `50,000` × 3 fresh-insert Kafka+PG scenarios were **not** executed due to per-message fsync duration (~`54 min` projected for 150k single-event sync commits).
- **Containerized API & Nginx Concurrency (`api_benchmarks.json`, `c=1,5,10,20`, `3` reps, `479` `docker stats` snapshots @ `2s`):**
  - Total measured HTTP requests: **`146,400`** (`128,451` HTTP `200` including `120,000` successful `GET`s + `8,451` successful `POST`s, `17,948` HTTP `503` overload rejections never counted as success, `1` timeout).
  - Direct `/health`: **`169.6–406.1 rps`** (`0` err); `/transactions`: `88–125 rps` (`0` err); `/predict` (`c=1`): `3,000/3,000` `200`, p50 `126.2 ms`; `/explain` (`c=1`): `300/300` `200`, p50 `160.7 ms`. At `c=5/10/20`, `DATASTACK_MAX_CONCURRENT_INFERENCE=4` fast-failed excess inference with `503 SERVICE_OVERLOADED`.
  - Nginx (`127.0.0.1:8080`): `/health` `147–342 rps`, `/transactions` `75–133 rps`, `/predict` (`c=1`) `2,999/3,000` `200` (1 timeout, p50 `127.9 ms`), `/explain` (`c=1`) `300/300` `200` (p50 `161.7 ms`).
  - Latency percentiles include HTTP responses (including fast-failed `503`s where applicable); cross-repetition averages are not pooled latency percentiles.
  - `datastack-api` mean `110.0%` CPU (sampled max `171.4%`), mean `343.2 MiB` (sampled max `360.6 MiB`); `datastack-frontend` mean `2.0%` CPU, `18.2 MiB`.
- **Dashboard & Deliverables:** Verified all 9 live pages (`http://127.0.0.1:8080`, zero API/JS errors, zero secrets exposed, footer verified, genuine screenshot saved locally at gitignored `artifacts/m14/screenshots/system_health_live.png`; noted 9 harmless `data:font/woff2` CSP notices). Added `docs/ARCHITECTURE.md` (8 Mermaid diagrams), `docs/DEMO_SCRIPT.md`, `docs/PORTFOLIO.md`, draft `docs/RELEASE_NOTES_v1.0.0.md`, and upgraded `README.md`.
- **Targeted Final Review Corrections:** Added upfront input validation, `verify_artifact_hashes_unchanged` (rejects `"MISSING"`), `check_kafka_pg_counts` (exact fresh vs idempotent replay counts), explicit `overload_rejected` (`503`) tracking never counted as success, strict ML/API/Kafka-PG CLI exit codes, and regression tests in `tests/test_benchmarks.py`. Original JSON reports in `artifacts/m14/` were left unchanged.

### Concepts Learned, Industry Relevance & Interview Topics
1. **Per-Call vs. Vectorized ML Overhead:** Random Forest `batch_1000` runs ~650× faster per record (`0.13 ms` vs `85 ms`) than single-record calls because sklearn's Python/validation dispatch dominates small inputs.
2. **Durability vs. Throughput Trade-Off:** Single-event fsync PostgreSQL commits + per-message synchronous Kafka offset commits deliver strong crash-safety (`~55 events/s` on Docker Desktop) but motivate micro-batching in high-volume production pipelines.
3. **Honest Capacity & Backpressure Reporting:** Measuring `503 SERVICE_OVERLOADED` above `max_concurrent_inference=4` proves backpressure protects a single-worker service from memory exhaustion and unbounded queue growth.

---

## Post-M14 Functional Dashboard & Replay Evaluation Refinement

**Date:** 01 January 2027
**Status:** Locally Verified — Pending Mentor Approval (`225` backend passed / `2` skipped, `14` frontend passed, `7/7` containers healthy, `11/11` HTTP endpoints `200`, `3/3` Prometheus targets `up`)

- **Interactive Evaluation Engine (`datastack/api/replay_manager.py`):** Added **Quick Replay** (label-blind rotating chronological window with reproducible seed) and **Full Evaluation** (`42,721` held-out test rows once; exact match `TP=39, FP=8, FN=13, TN=42661`, `Recall=75%`, `Precision=82.98%`, `F1=0.7879`), keeping risk-policy tiers (`m8-v1.0`) separate from the fixed binary threshold (`0.225616`) and running strictly in memory so canonical persisted PostgreSQL tables stay untouched (distinct from the durable Kafka/PostgreSQL CLI ingestion pipeline).
- **Streamlined Analyst UI:** Simplified sidebar to 6 sections (`Overview`, `Fraud Detection`, `Transactions`, `Fraud Investigation`, `System Health`, `About DataStack`), integrated plain-English explanations + collapsible **Advanced SHAP Details** inside `Fraud Investigation`, and moved `Model Performance`, `Risk Policy`, `Model Registry`, and historical `Advanced Drift Diagnostics` into expandable sections inside `About DataStack`.
- **Deadlock Fix:** Replaced non-reentrant `threading.Lock` with `threading.RLock` in `ReplayManager` after `faulthandler` caught a shutdown deadlock in `stop() → get_status()`.

---

*Dataset-derived metrics in this log come from the **ULB / Worldline Credit Card Fraud Detection** dataset ([Kaggle source](https://www.kaggle.com/datasets/mlg-ulb/creditcardfraud)) by ULB Machine Learning Group & Worldline under [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/) and [DbCL 1.0](https://opendatacommons.org/licenses/dbcl/1-0/). Original DataStack code is licensed under **Apache-2.0** ([LICENSE](LICENSE)), not the third-party dataset; see [DATA_LICENSES.md](DATA_LICENSES.md).*
