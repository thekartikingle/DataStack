# DataStack — Portfolio & Career Materials

> **Evidence Policy:** Every metric below comes strictly from verified DataStack scripts and terminal outputs. DataStack is a local-first portfolio engineering platform using historical ULB/Worldline replay data—never describe it as live bank fraud prevention, PCI DSS–certified, production-security-cleared, or guaranteed fraud detection.

---

## 1. Resume Project Entry

**DataStack — Financial Fraud & Risk Intelligence Platform** | *Python 3.11, FastAPI, Apache Kafka, PostgreSQL 16, scikit-learn, XGBoost, SHAP, MLflow, React 19, TypeScript, Docker, Prometheus, Grafana, GitHub Actions*
- Engineered an end-to-end financial fraud intelligence platform built on `284,807` audited genuine ULB/Worldline transactions, with verified isolated streaming workloads (`1,000 × 3` fresh inserts + `1,000` idempotent replay; `100` canonical records persisted in `public`) through KRaft Apache Kafka (`datastack.transactions.v1`) into PostgreSQL 16 using deterministic `event_id` hashing, separate ground-truth label storage, and commit-DB-before-Kafka-offset at-least-once persistence.
- Trained and compared four models on a chronological 70/15/15 split with train-only preprocessing and zero label leakage; selected Random Forest on validation AP (`0.8764`), achieving **`0.7803` held-out test AP**, **`0.7879` F1**, `82.98%` precision, and `75.00%` recall (`TN=42661, FP=8, FN=13, TP=39`).
- Implemented verified TreeSHAP local/global explainability (additivity residual `~1.2e-13`), a versioned validation-only 3-tier advisory risk policy (`m8-v1.0`: `81.03%` HIGH precision, `91.07%` combined recall, `3.86` alerts/1,000), MLflow model registry governance, and historical PSI/KS drift monitoring.
- Built a hardened FastAPI + Nginx/React 19 stack with least-privilege PostgreSQL roles, digest-pinned non-root containers (`0` fixable CRITICAL/HIGH CVEs across both app images in Trivy `0.58.1`), Prometheus/Grafana observability, a streamlined 6-section analyst dashboard featuring interactive in-memory **Quick Replay** and **Full Evaluation**, and a 4-job SHA-pinned GitHub Actions CI pipeline (**all 14 development milestones completed — 100%**; **`225` backend tests passed, `2` skipped**; **`14` frontend tests passed**; **`7/7` containers healthy**; **`11/11` HTTP endpoints `200`**; **`3/3` Prometheus targets `up`**).

---

## 2. LinkedIn Project Description

I built **DataStack**, a standalone, local-first financial fraud and risk intelligence platform focused on data reliability, ML lifecycle rigor, explainability, observability, and container security.

Using the genuine ULB/Worldline Credit Card Fraud Detection dataset (284,807 transactions, 0.1727% fraud prevalence), DataStack separates historical replay and streaming persistence from on-request scoring:

- **Reliable Data & Streaming:** Typed Python contracts, SHA-256 checksum verification, deterministic `event_id` identity, label-isolated Kafka ingestion (KRaft), and idempotent PostgreSQL storage with composite-FK lineage.
- **Chronological ML & XAI:** Compared Logistic Regression, Random Forest, XGBoost, and label-free Isolation Forest without shuffling or test-set tuning. Random Forest (`v2`) achieved `0.7803` test AP and `0.7879` F1, paired with verified TreeSHAP explanations and a versioned advisory policy (`m8-v1.0`).
- **MLOps & Observability:** MLflow experiment tracking and alias-based registry governance, historical PSI/KS drift monitoring, structured redacted JSON logging, Prometheus alerts, Grafana dashboards, and controlled service-recovery verification.
- **Security & CI/CD:** Hardened Nginx reverse proxy (server-side API key injection, strict route/method/query allowlists, CSP/security headers), least-privilege PostgreSQL roles, digest-pinned non-root Docker images (`0` fixable CVEs in Trivy), Gitleaks, enforceable time-limited `pip-audit` exception handling, and SHA-pinned GitHub Actions CI.

*(Educational portfolio system using historical replay—advisory review tiers only, not live banking software.)*

---

## 3. Portfolio Project Description

DataStack demonstrates how production-style engineering practices apply to a rare-event financial classification problem. Rather than stopping at a Jupyter notebook, it integrates verified data contracts, durable Kafka-to-PostgreSQL persistence, leak-free chronological evaluation, TreeSHAP explainability, MLflow lifecycle management, a hardened FastAPI serving snapshot, a React 19 Monospace Blueprint analyst console, Prometheus/Grafana monitoring, and reproducible DevSecOps CI.

All model outputs are explicitly labeled as **uncalibrated advisory scores** (`LOW` / `MEDIUM` / `HIGH` analyst review categories), keeping human investigators in the loop and documenting real engineering trade-offs (alert fatigue vs. missed fraud, at-least-once vs. exactly-once semantics, and base-image OS CVE debt).

---

## 4. Measured Benchmark Highlights (Genuine Data, Local Single-Node)

- **Audited dataset vs. streaming workloads:** All `284,807` genuine ULB/Worldline rows were audited and used for chronological ML training/evaluation (`train=199,364`, `val=42,722`, `test=42,721`). Isolated Kafka + PostgreSQL streaming benchmarks executed preflight (`10` events) + `1,000 × 3` fresh inserts + `1,000` idempotent replay (`public` table **counts** remained `100/100/215` before and after—counts alone do not prove complete row content integrity). Larger `10,000` and `50,000` × 3 fresh-insert streaming workloads were **not** executed due to single-event fsync duration (~`54 min` projected for 150k synchronous commits).
- **Direct ML inference (`random_forest.joblib`, `n=3` reps):** Single-record `predict_proba` + policy (`1,000 × 3`): `11.1–11.8 rps`; `batch_1000`: **`7,590.6–7,805.1 records/sec`** across three repetitions; TreeSHAP (`100 × 3`): `7.14–7.17 rps` (`max_residual=1.224e-13`).
- **HTTP API & Nginx (`146,400` measured requests across `c=1, 5, 10, 20`, `3` reps):** **`128,451` HTTP `200`** (`120,000` successful `GET`s + `8,451` successful `POST`s), **`17,948` HTTP `503`** (expected backpressure from `DATASTACK_MAX_CONCURRENT_INFERENCE=4`—never counted as success), and **`1` timeout** (Nginx `POST /api/v1/predict` at `c=1`). Direct `/health`: **`169.6–406.1 rps`**.
- **Measurement methodology note:** Reported API latency percentiles include HTTP response handling (including fast-failed `503` responses where applicable). Any cross-repetition averages summarize individual repetition values and are **not** pooled latency percentiles across all raw requests.

---

## 5. 90-Second Interview Explanation

"DataStack solves a classic ML-systems problem: most fraud projects are notebooks that shuffle data, leak `Class`, celebrate 99.88% accuracy, and never address reliability or security.

I started with strict data contracts over the 284,807 genuine ULB/Worldline transactions—deriving deterministic `event_id`s from the dataset SHA-256 and source row number, isolating `Class` into a separate table, and verifying 100% quality reconciliation. Next, I built a monotonic-clock replay engine streaming into Kafka KRaft, with a manual-commit consumer that commits PostgreSQL transaction + lineage records *before* committing Kafka offsets synchronously, giving at-least-once durability with idempotent storage.

For ML, I used a chronological 70/15/15 split, train-only preprocessing, and validation AP selection across Logistic Regression, Random Forest, XGBoost, and label-free Isolation Forest. Random Forest won on validation AP (`0.8764`) and delivered `0.7803` test AP and `0.7879` F1. On top of that, I built TreeSHAP additivity-verified explanations and a versioned validation-only 3-tier risk policy hitting `81.03%` HIGH precision at `3.86` alerts per 1,000.

Finally, FastAPI loads the checksum-verified MLflow `champion` snapshot at startup behind a hardened non-root Nginx proxy that injects API keys server-side, backed by least-privilege read-only PostgreSQL roles, Prometheus/Grafana observability, and a SHA-pinned GitHub Actions CI suite."

---

## 6. Technical Interview Q&A

**Q1: Why didn't you optimize for accuracy or ROC-AUC?**
With only `0.1727%` fraud prevalence, an all-zero baseline achieves `99.88%` accuracy while catching `0/52` test frauds. ROC-AUC measures ranking across thresholds using TPR versus FPR (`FP / (FP + TN)`); with `42,669` legitimate test transactions, even hundreds of false positives keep FPR very low (for example, Isolation Forest produces `273` false positives—just `0.64%` FPR and `0.9396` ROC-AUC—while precision collapses to `8.70%`). Average Precision (AP) directly reflects the precision–recall trade-off on the rare fraud class.

**Q2: Why chronological splitting instead of stratified k-fold?**
Random stratification leaks future patterns into the past across the 2-day window. Keeping equal `Time` groups intact across 70/15/15 chronological boundaries approximates deploying a model trained on yesterday's transactions against tomorrow's stream.

**Q3: Does your Kafka + PostgreSQL pipeline guarantee exactly-once delivery?**
No. It provides **at-least-once delivery with idempotent persistence**. Kafka auto-commit and auto-offset-store are disabled; PostgreSQL commits both the canonical transaction and Kafka coordinate lineage *before* the consumer commits the Kafka offset synchronously. If the process crashes between the two commits, Kafka redelivers the message, and PostgreSQL recognizes the duplicate without overwriting or double-counting.

**Q4: Why is the Random Forest threshold `0.1455` so low for `HIGH` risk?**
Because `class_weight="balanced_subsample"` shifts the training effective prior near `0.50` (TreeSHAP base value `~0.5000`). The returned `predict_proba` scores are **uncalibrated ranking signals**, not real-world posterior probabilities—so thresholds must be selected strictly on validation precision and alert-budget constraints.

**Q5: How do you protect secrets in the browser dashboard?**
Zero API keys live in `VITE_*` variables or the built JS bundle. Both the Vite dev proxy and production Nginx container strip client-supplied `X-API-Key`, `Authorization`, and `Cookie` headers, validate `Host`/`Origin`/route/method/query allowlists, and inject the runtime `DATASTACK_API_KEY` server-side before forwarding to FastAPI.

**Q6: How did you handle Trivy and `pip-audit` findings without bypassing security?**
Refreshing pinned base images (`python:3.11.18-slim` Debian `13.8`, `node:24.24.0-alpine` → `nginx:1.30.9-alpine` Alpine `3.24.4`), removing unused runtime packaging tools (`pip`/`setuptools`/`wheel`) and `.pyc` caches in the `builder` stage reduced both app images to **`0` fixable CRITICAL/HIGH CVEs and `0` secrets**. For unfixed transitive `pillow==13.0.0` (`GHSA-rr9w-vmjp-9cg9`), a fail-closed 90-day CI exception (`scripts/ci_pip_audit.py`) retains unfiltered output and fails automatically on expiry (`2027-03-31`), version change, upstream fix, or any other advisory.

---

## 7. Project Limitations & Future Improvements

- **Historical replay, not live bank integration:** Anonymized PCA features (`V1`–`V28`) lack customer, merchant, device, or currency semantics.
- **On-request & in-memory scoring:** Automatic streaming inference inside Kafka consumers is intentionally not claimed. Interactive `Fraud Detection` replay runs in memory against the held-out test split (keeping canonical persisted PostgreSQL records untouched), separate from the durable Kafka/PostgreSQL ingestion pipeline.
- **Uncalibrated scores & advisory tiers:** Adding Platt/isotonic calibration on a dedicated calibration split and an analyst feedback loop for delayed labels would be strong next steps.
- **Single-node local infrastructure:** High availability, TLS termination, multi-role RBAC/IAM, distributed rate limiting, and infrastructure image upgrades (`kafka`, `postgres`, `prometheus`, `grafana`) remain outside local portfolio scope.
- **Security clearance:** DataStack is **not** production-security-cleared; `datastack-api:local` retains `54` unfixed Debian 13 OS HIGH findings.

---

## 8. Dataset Attribution & License Scope

Aggregate model metrics, risk-policy metrics, and benchmark summaries in this document derive from the **ULB / Worldline Credit Card Fraud Detection** dataset ([Kaggle source](https://www.kaggle.com/datasets/mlg-ulb/creditcardfraud)) by the Machine Learning Group, Université Libre de Bruxelles (ULB) and Worldline, made available under [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/) (database) and [DbCL 1.0](https://opendatacommons.org/licenses/dbcl/1-0/) (contents).

**Apache-2.0** ([LICENSE](../LICENSE)) applies strictly to original DataStack source code and documentation — **not** to the third-party dataset. Raw data, derived data, and model artifacts are excluded from Git and public redistribution; see [DATA_LICENSES.md](../DATA_LICENSES.md).
