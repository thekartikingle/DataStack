# DataStack — 60-Second Portfolio Demo Script

> **Honest Disclosure:** No video recording has been published yet. This script matches the streamlined **6-section dashboard** at `http://127.0.0.1:8080` using genuine ULB/Worldline historical transactions. Label any published recording as `"Historical dataset replay — not live bank processing"`.

| Time | Section | Exact Action | Key Talking Point |
|---:|---|---|---|
| **0:00–0:08** | **Overview** | Show operational KPIs, risk distribution, and service availability | "DataStack brings reliable data engineering, explainable risk scoring, and interactive model evaluation together in a single local-first fraud intelligence platform—advisory only, never blocking real payments." |
| **0:08–0:24** | **Fraud Detection** | Select **Quick Replay** or **Full Evaluation**, click **Start**, then show risk guide and evaluation metrics | "In-memory replay scores genuine held-out test transactions (`42,721` rows) with the verified Random Forest champion without touching persisted PostgreSQL records. Labels stay excluded from model inputs and produce `39/52` detected frauds, `8` false positives, `75%` recall, and `82.98%` precision." |
| **0:24–0:34** | **Transactions** | Browse paginated PostgreSQL records and click **Investigate** on a row | "Our separate Kafka-to-PostgreSQL pipeline persists canonical records before committing offsets synchronously, keeping ground-truth labels isolated in a separate table." |
| **0:34–0:46** | **Fraud Investigation** | Click **Run Prediction**, then **Explain Score**, and expand **Advanced SHAP Details** | "Analysts get an immediate plain-English summary of the top risk drivers—without inventing meanings for anonymized PCA features—plus an expandable TreeSHAP chart and consistency check." |
| **0:46–0:54** | **System Health** | Show live availability across API, Model Serving, PostgreSQL, and Apache Kafka | "Seven healthy containers run behind a hardened non-root Nginx proxy with server-side API key injection and Prometheus/Grafana observability." |
| **0:54–1:00** | **About DataStack** | Briefly expand **Model Performance**, **Risk Policy**, **Model Registry**, and **Model Reliability → Advanced Drift Diagnostics** | "Technical governance, thresholds, model checksums, and historical validation drift diagnostics stay accessible cleanly inside About DataStack without cluttering daily analyst screens." |

---

## Dataset Attribution & License Scope

Dataset-derived results referenced above come from the **ULB / Worldline Credit Card Fraud Detection** dataset ([Kaggle source](https://www.kaggle.com/datasets/mlg-ulb/creditcardfraud)) by the Machine Learning Group, Université Libre de Bruxelles (ULB) and Worldline, made available under [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/) (database) and [DbCL 1.0](https://opendatacommons.org/licenses/dbcl/1-0/) (contents). Original DataStack source code is licensed under **Apache-2.0** ([LICENSE](../LICENSE)), which does **not** apply to the third-party dataset. Review screenshots/videos displaying individual transaction values before external posting; see [DATA_LICENSES.md](../DATA_LICENSES.md).
