# Third-Party Notices (`THIRD_PARTY_NOTICES.md`)

This file records third-party software packages actually installed in the local DataStack environment, using metadata inspected directly from `.venv` (`Python 3.11.0`), and pinned local container images declared in `docker-compose.yml`.

---

## 1. Installed Python Packages (Verified in `.venv`)

| Package | Installed Version | Role | License Metadata Observed in `.venv` |
|---|---:|---|---|
| `confluent-kafka` | `2.16.2` | Runtime (M4 Kafka client) | Classifier: `License :: OSI Approved :: Apache Software License` (`Apache-2.0`) |
| `psycopg` | `3.3.11` | Runtime (M5 PostgreSQL client) | `License-Expression: LGPL-3.0-only` |
| `psycopg-binary` | `3.3.11` | Runtime (M5 binary libpq wheel) | `License-Expression: LGPL-3.0-only` |
| `typing_extensions` | `4.16.0` | Runtime transitive (`psycopg`) | `License-Expression: PSF-2.0` |
| `tzdata` | `2026.6` | Runtime transitive (`psycopg`) | `License: Apache-2.0` |
| `colorama` | `0.4.6` | Dev/test transitive | Classifier: `License :: OSI Approved :: BSD License` |
| `iniconfig` | `2.3.1` | Dev/test transitive | `License-Expression: MIT` |
| `packaging` | `26.4` | Dev/test transitive | `License-Expression: Apache-2.0 OR BSD-2-Clause` |
| `pip` | `22.3` | Base environment tool | `License: MIT` (`License :: OSI Approved :: MIT License`) |
| `pluggy` | `1.7.0` | Dev/test transitive | `License: MIT` (`License :: OSI Approved :: MIT License`) |
| `Pygments` | `2.21.1` | Dev/test transitive | `License-Expression: BSD-2-Clause` |
| `pytest` | `9.2.0` | Dev/test runner | `License-Expression: MIT` |
| `setuptools` | `65.5.0` | Base build tool | Classifier: `License :: OSI Approved :: MIT License` |

Pinned lock files: [requirements.lock](requirements.lock) (runtime) and [requirements-dev.lock](requirements-dev.lock) (full environment).

---

## 2. Local Infrastructure Container Images (Milestones 4–5)

| Image | Pinned Tag | License | Notes |
|---|---|---|---|
| `apache/kafka` | `3.9.0` | `Apache-2.0` | Single-node KRaft local broker in [docker-compose.yml](docker-compose.yml) (no ZooKeeper, host bound to `127.0.0.1:9092`) |
| `postgres` | `16.6-alpine` | `PostgreSQL License` | Local PostgreSQL 16 service in [docker-compose.yml](docker-compose.yml) (host bound to `127.0.0.1:5433`, named volume `postgres_data`) |

---

## 3. Candidate Future Dependencies (Not Installed in M5)

Future milestones propose evaluating scikit-learn, XGBoost, SHAP, MLflow (`Apache-2.0`), FastAPI, Pydantic, React, and observability tooling. None of these are installed or configured yet; exact versions and licenses will be recorded when approved and installed.
