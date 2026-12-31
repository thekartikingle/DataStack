# Data Licenses & Provenance (`DATA_LICENSES.md`)

This document tracks dataset provenance, licensing review status, project policy, and retention rules for DataStack.

---

## Primary Dataset

| Field | Value / Status |
|---|---|
| **Dataset Name** | ULB / Worldline Credit Card Fraud Detection |
| **Publisher** | Machine Learning Group, Université Libre de Bruxelles (ULB), in research collaboration with Worldline |
| **Primary Source URL** | `https://www.kaggle.com/datasets/mlg-ulb/creditcardfraud` |
| **Alternate Catalog URL** | `https://www.openml.org/search?id=1597&type=data` |
| **Expected Local Path** | `data/raw/creditcard.csv` (gitignored, immutable local copy) |
| **Acquisition Status** | Acquired locally (SHA-256 matches local reference checksum) |
| **Acquisition Date** | `unverified` |
| **Dataset Version** | `unverified` |
| **Local File Size** | `150828752` bytes (measured `2026-12-29`) |
| **Local SHA-256 Checksum** | `76274b691b16a6c49d3f159c883398e03ccd6d1ee12d9d8ee38f4b4b98551a89` (matched via PowerShell & `datastack.manifest`, `2026-12-29`) |
| **Measured Local Schema / Counts** | `31` columns; `284807` rows (`284315` legitimate `Class=0`, `492` fraud `Class=1`, `0.172749%` prevalence) |
| **Publisher License Declaration** | `"Database: Open Database, Contents: Database Contents"` (verified via Kaggle screenshot, `2026-12-29`) |
| **License Legal Review Status** | **Reviewed (`2026-12-29`)** — Full ODbL 1.0 and DbCL 1.0 legal texts reviewed |

---

## Licensing Review Summary (ODbL 1.0 & DbCL 1.0 — Reviewed 2026-12-29)

- **Publisher Declaration:** The Kaggle listing declares `"Database: Open Database, Contents: Database Contents"`, referencing:
  - **Database:** Open Data Commons Open Database License (ODbL) v1.0 (`https://opendatacommons.org/licenses/odbl/1-0/`)
  - **Contents:** Open Data Commons Database Contents License (DbCL) v1.0 (`https://opendatacommons.org/licenses/dbcl/1-0/`)
- **Key ODbL 1.0 Provisions Reviewed:**
  - **Section 2.3 (Rights Not Covered):** ODbL 1.0 does not cover computer programs used to create or operate the database, patents, or trademarks.
  - **Section 3.1 (License Grant / Permitted Uses):** Grants a worldwide, royalty-free, non-exclusive license to use the database (including commercial use and across media/formats), subject to license conditions.
  - **Section 4.3 (Notice for Using Output / Produced Works):** Publicly using a Produced Work derived from the database (such as evaluation reports, charts, or UI outputs) requires an attribution notice informing recipients that the work contains data from the database made available under ODbL 1.0.
  - **Sections 4.4–4.6 (Share Alike, Limits of Share Alike, and Access):**
    - *Section 4.4 (Share Alike):* Any Derivative Database publicly used (directly or via a Produced Work) must be licensed under ODbL 1.0 or a designated compatible license.
    - *Section 4.5 (Limits of Share Alike):* Collective Databases and Produced Works themselves do not have to be licensed under ODbL 1.0; internal use without Public Use does not trigger Section 4.4 Share-Alike obligations.
    - *Section 4.6 (Access to Derivative Databases):* Publicly using a Derivative Database or a Produced Work derived from it requires providing machine-readable access to the Derivative Database or the file of alterations.

---

## Project Policy & Checksum Boundary

- **Local-Only Project Policy (`redistribution_permitted=False`):** DataStack keeps `redistribution_permitted=False` in `datastack.manifest` as an intentional **project-level local-only policy**—not as a blanket prohibition imposed by ODbL 1.0. Raw `creditcard.csv` and derived transaction-level artifacts are excluded from Git and container images.
- **Public Outputs Require Separate Review:** Any future public output (such as aggregate benchmark charts, static demos, or Produced Works under ODbL 1.0 Sections 4.3–4.6) requires a separate publication review to verify attribution and Share-Alike compliance before release.
- **Checksum Verification Boundary:** Matching `76274b691b16a6c49d3f159c883398e03ccd6d1ee12d9d8ee38f4b4b98551a89` verifies **local reference identity** (that the local file matches the inspected reference artifact byte-for-byte), **not** independent cryptographic publisher authentication (no upstream publisher-signed PGP/GPG signature is provided).
- **Unverified Source Fields:** Exact `acquisition_date` and `dataset_version` remain explicitly `unverified`.

---

## Dataset Constraints, Attribution & Retention

- **Attribution:** Machine Learning Group, Université Libre de Bruxelles (ULB) and Worldline.
- **Scope Limitations:** Historical anonymized European cardholder transactions over two days in September 2013 (`Time`, `V1`–`V28`, `Amount`, `Class`). Original feature semantics and publisher PCA procedure are undisclosed.
- **No Fabricated Data:** Never substitute synthetic transaction generators (e.g., PaySim, Bank Account Fraud) as historical financial records.
- **Immutable Raw Storage:** `data/raw/creditcard.csv` is read-only/immutable; `datastack.manifest --output` explicitly rejects writing inside `data/raw/` or over the input dataset or its file aliases.
- **Test Fixtures:** Automated tests use only minimal, explicitly labeled synthetic schema/edge-case fixtures created dynamically in temporary directories.

---

## `v1.0.0` Public Repository Publication Review (`2026-12-31`)

- **License Scope Confirmation:** **Apache-2.0** ([LICENSE](LICENSE)) applies solely to original DataStack source code, configuration, and documentation — **not** to the third-party ULB/Worldline dataset or third-party dependencies.
- **Aggregate Public Results:** Published summary metrics (dataset counts, chronological model evaluation metrics, risk-policy metrics, PSI/KS drift summaries, and benchmark statistics) contain **no** raw or transaction-level records and comply with DataStack's local-only raw-data policy. Attribution and links to the [original Kaggle source](https://www.kaggle.com/datasets/mlg-ulb/creditcardfraud), [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/), and [DbCL 1.0](https://opendatacommons.org/licenses/dbcl/1-0/) are included per ODbL 1.0 Section `4.3`.
- **Unresolved / Conditional Derivative-Database Obligations *(Engineering Compliance Note, Not Legal Advice)*:**
  - Publicly distributing or exposing any **Derivative Database** (e.g., transformed/normalized/labeled CSVs, feature tables, PostgreSQL dumps, or replay JSONLs) — or a Produced Work publicly used from such a Derivative Database — would trigger **ODbL 1.0 Sections `4.4` (Share Alike) and `4.6` (machine-readable access)**.
  - Legal classification of **trained model weights** (`*.joblib`) and serialized **SHAP background summaries** as either *Produced Works* or *Derivative Databases* under ODbL 1.0 is not conclusively resolved here; DataStack keeps all raw datasets, derived data, model artifacts, and raw benchmark reports strictly local and excluded from Git and public release.
  - Any future public **screenshots or demo videos** displaying individual transaction-level values require a separate publication review before external posting.
  - Exact upstream `acquisition_date` and `dataset_version` remain `unverified`.
