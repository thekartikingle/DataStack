# DataStack — 60-Second Portfolio Demo Script

> **Honest Disclosure:** No video recording has been created yet. This script is designed to be recorded against the live local stack (`http://127.0.0.1:8080`) using genuine ULB/Worldline historical replay rows. Label any published recording as `"Historical dataset replay — not live bank processing"`.

| Time | Page | Exact Action | Key Talking Point |
|---:|---|---|---|
| **0:00–0:08** | **Overview** | Show hero metrics & provenance notice | "DataStack validates, replays, persists, scores, explains, and monitors genuine ULB/Worldline transactions end-to-end—advisory only, never executing real payments." |
| **0:08–0:16** | **Transactions** | Show paginated persisted rows (no `Class`) and select row #1 | "Rows arrive via Kafka with deterministic `event_id`s and are committed to PostgreSQL before Kafka offsets commit. Ground-truth `Class` is isolated in a separate table." |
| **0:16–0:24** | **Fraud Investigation** | Click **Run Prediction** on selected genuine row | "FastAPI loads a checksum-verified MLflow champion snapshot at startup and returns an uncalibrated risk score plus an advisory tier (`LOW` / `MEDIUM` / `HIGH`)." |
| **0:24–0:32** | **Explainability** | Click **Generate Explanation** | "Local TreeSHAP breaks down all 30 features with verified additivity (`residual ~1e-13`), showing which anonymized PCA components pushed the score up or down." |
| **0:32–0:40** | **Model Performance & Registry** | Show 4-model comparison & `champion` alias | "All four models were evaluated on a chronological 70/15/15 split. Random Forest (`v2`) won on validation AP (`0.8764`), achieving `0.7803` test AP and `0.7879` F1." |
| **0:40–0:48** | **Drift Monitoring** | Show 5 validation windows | "Historical drift replay tracks PSI and KS across time windows (`score PSI 0.0418–0.0596`) without mistaking distribution shift for proven concept drift." |
| **0:48–0:54** | **Risk Policy** | Show `m8-v1.0` thresholds | "A versioned validation-only policy maps scores to tiers under precision (`81.03%` HIGH) and alert-budget (`3.86/1,000`) constraints." |
| **0:54–1:00** | **System Health** | Show API/DB readiness + Grafana link | "Seven healthy containers run behind a hardened non-root Nginx proxy with least-privilege DB roles, Prometheus alerts, and SHA-pinned GitHub Actions CI." |

---

## Dataset Attribution & License Scope

Dataset-derived results referenced above come from the **ULB / Worldline Credit Card Fraud Detection** dataset ([Kaggle source](https://www.kaggle.com/datasets/mlg-ulb/creditcardfraud)) by the Machine Learning Group, Université Libre de Bruxelles (ULB) and Worldline, made available under [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/) (database) and [DbCL 1.0](https://opendatacommons.org/licenses/dbcl/1-0/) (contents). Original DataStack source code is licensed under **Apache-2.0** ([LICENSE](../LICENSE)), which does **not** apply to the third-party dataset. Review screenshots/videos displaying individual transaction values before external posting; see [DATA_LICENSES.md](../DATA_LICENSES.md).
