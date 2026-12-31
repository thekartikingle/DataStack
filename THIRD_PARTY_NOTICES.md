# Third-Party Notices (`THIRD_PARTY_NOTICES.md`)

This file records third-party software packages actually installed in the local DataStack environment, using metadata inspected directly from `.venv` (`Python 3.11.0`), and pinned local container images declared in `docker-compose.yml`.

---

## 1. Installed Python Packages (Verified in `.venv`)

| Package | Installed Version | Role | License |
|---|---:|---|---|
| `confluent-kafka` | `2.16.2` | Runtime (M4 Kafka client) | `Apache-2.0` |
| `psycopg` | `3.3.11` | Runtime (M5 PostgreSQL client) | `LGPL-3.0-only` |
| `psycopg-binary` | `3.3.11` | Runtime (M5 binary libpq wheel) | `LGPL-3.0-only` |
| `psycopg-pool` | `3.3.4` | Runtime (M10 PostgreSQL connection pooling) | `LGPL-3.0-only` |
| `fastapi` | `0.170.5` | Runtime (M10 REST API framework) | `MIT` |
| `uvicorn` | `0.58.0` | Runtime (M10 ASGI server) | `BSD-3-Clause` |
| `pydantic` | `2.14.4` | Runtime (M10 request/response validation) | `MIT` |
| `prometheus-client` | `0.27.0` | Runtime (M12 Prometheus metrics & exposition) | `Apache-2.0 AND BSD-2-Clause` |
| `scikit-learn` | `1.9.1` | Runtime (M6 baseline ML pipeline) | `BSD-3-Clause` |
| `pandas` | `2.3.3` | Runtime (M6 tabular data loading) | `BSD-3-Clause` |
| `numpy` | `2.4.6` | Runtime (M6 numerical arrays) | `BSD-3-Clause` |
| `xgboost` | `3.2.0` | Runtime (M7 CPU gradient-boosted trees) | `Apache-2.0` |
| `shap` | `0.51.0` | Runtime (M8 TreeSHAP explainability) | `MIT` |
| `mlflow` | `3.19.0` | Runtime (M9 experiment tracking & model registry) | `Apache-2.0` |
| `mlflow-skinny` | `3.19.0` | Runtime transitive (`mlflow`) | `Apache-2.0` |
| `mlflow-tracing` | `3.19.0` | Runtime transitive (`mlflow`) | `Apache-2.0` |
| `alembic` | `1.20.1` | Runtime transitive (`mlflow` SQLite schema) | `MIT` |
| `SQLAlchemy` | `2.1.10` | Runtime transitive (`mlflow` SQLite backend) | `MIT` |
| `skops` | `0.16.0` | Runtime transitive (`mlflow` safe sklearn serialization) | `MIT` |
| `Flask` | `3.1.3` | Runtime transitive (`mlflow` local UI/API) | `BSD-3-Clause` |
| `waitress` | `3.0.2` | Runtime transitive (`mlflow` Windows WSGI server) | `ZPL-2.1` |
| `pyarrow` | `26.0.1` | Runtime transitive (`mlflow`) | `Apache-2.0` |
| `matplotlib` | `3.11.2` | Runtime transitive (`mlflow`) | `PSF-2.0` |
| `numba` | `0.68.1` | Runtime transitive (`shap`) | `BSD-2-Clause` |
| `llvmlite` | `0.50.0` | Runtime transitive (`numba`/`shap`) | `BSD-2-Clause` |
| `slicer` | `0.0.8` | Runtime transitive (`shap`) | `MIT` |
| `tqdm` | `4.70.2` | Runtime transitive (`shap`) | `MPL-2.0 AND MIT` |
| `scipy` | `1.17.1` | Runtime transitive (`scikit-learn`, `xgboost`, `shap`) | `BSD-3-Clause` |
| `joblib` | `1.6.0` | Runtime transitive (`scikit-learn` artifact serialization) | `BSD-3-Clause` |
| `narwhals` | `2.31.0` | Runtime transitive | `MIT` |
| `threadpoolctl` | `3.8.0` | Runtime transitive (`scikit-learn`) | `BSD-3-Clause` |
| `python-dateutil` | `2.9.0.post0` | Runtime transitive (`pandas`, `matplotlib`, `graphene`) — resolved from `4.0.0` due to `graphene<3,>=2.7.0` | `Apache-2.0` / `BSD-3-Clause` |
| `pytz` | `2026.6` | Runtime transitive (`pandas`) | `MIT` |
| `cloudpickle` | `3.1.3` | Runtime transitive | `BSD-3-Clause` |
| `typing_extensions` | `4.16.0` | Runtime transitive (`psycopg`) | `PSF-2.0` |
| `tzdata` | `2026.6` | Runtime transitive (`psycopg`/`pandas`) | `Apache-2.0` |
| `colorama` | `0.4.6` | Dev/test transitive | `BSD-3-Clause` |
| `iniconfig` | `2.3.1` | Dev/test transitive | `MIT` |
| `packaging` | `26.4` | Dev/test transitive | `Apache-2.0 OR BSD-2-Clause` |
| `pip` | `22.3` | Base environment tool | `MIT` |
| `pluggy` | `1.7.0` | Dev/test transitive | `MIT` |
| `Pygments` | `2.21.1` | Dev/test transitive | `BSD-2-Clause` |
| `pytest` | `9.2.0` | Dev/test runner | `MIT` |
| `httpx` | `0.29.0` | Dev/test FastAPI TestClient transport | `BSD-3-Clause` |
| `httpcore` | `1.0.9` | Dev/test transitive (`httpx`) | `BSD-3-Clause` |
| `setuptools` | `65.5.0` | Base build tool | `MIT` |

Pinned lock files: [requirements.lock](requirements.lock) (runtime) and [requirements-dev.lock](requirements-dev.lock) (full environment).

---

## 2. Local Infrastructure Container Images (Milestones 4–5)

| Image | Pinned Tag | License | Notes |
|---|---|---|---|
| `apache/kafka` | `3.9.0` | `Apache-2.0` | Single-node KRaft local broker (`127.0.0.1:9092`) |
| `postgres` | `16.6-alpine` | `PostgreSQL License` | Local PostgreSQL 16 service (`127.0.0.1:5433`, named volume `postgres_data`) |
| `prom/prometheus` | `v2.55.1` | `Apache-2.0` | Local Prometheus server (`127.0.0.1:9090`, volume `prometheus_data`) |
| `grafana/grafana` | `11.3.1` | `AGPL-3.0` | Local Grafana UI & provisioned dashboards (`127.0.0.1:3000`, volume `grafana_data`) |
| `python` | `3.11.18-slim@sha256:460ebf263e489b10d56154d7e3f4380623a3dbbb28c1c71d49a0a9766864801d` | `PSF-2.0` | Backend & exporter multi-stage base image (Debian `13.8`, M13 patched) |
| `node` | `24.24.0-alpine@sha256:deb5d6677935319519001805859a80efb24b45a7e9e291f574809f3b938eba6f` | `MIT` | Frontend build stage base image (M13 patched) |
| `nginx` | `1.30.9-alpine@sha256:83cc137be6094da4a311e2882a048eb15d463ff06250f4c05dd611d27468bdce` | `BSD-2-Clause` | Frontend static & reverse-proxy runtime image (Alpine `3.24.4`, M13 patched) |
| `aquasec/trivy` | `0.58.1` | `Apache-2.0` | Isolated container/config vulnerability scanner (M13 CI & local scan) |
| `zricethezav/gitleaks` | `v8.21.2` | `MIT` | Isolated secret scanner (M13 CI & local scan; no paid license required) |

---

## 3. Frontend npm Packages (Milestone 11, Verified in `frontend/node_modules`)

Pinned lock file: [frontend/package-lock.json](frontend/package-lock.json).

| Package | Installed Version | Role | License |
|---|---:|---|---|
| `react` | `19.3.1` | Runtime UI framework | `MIT` |
| `react-dom` | `19.3.1` | Runtime DOM renderer | `MIT` |
| `recharts` | `3.11.3` | Runtime grayscale charting | `MIT` |
| `lucide-react` | `1.97.0` | Runtime icons | `ISC` |
| `@tanstack/react-query` | `5.109.0` | Runtime API caching & state | `MIT` |
| `@fontsource/jetbrains-mono` | `6.0.2` | Bundled JetBrains Mono `.woff2` font | `OFL-1.1` |
| `vite` | `8.4.6` | Dev server, proxy host & bundler | `MIT` |
| `@vitejs/plugin-react` | `6.4.0` | Dev Vite React plugin | `MIT` |
| `tailwindcss` | `4.3.5` | Dev utility CSS | `MIT` |
| `@tailwindcss/vite` | `4.3.5` | Dev Tailwind Vite plugin | `MIT` |
| `typescript` | `7.1.2` | Dev strict type checker | `Apache-2.0` |
| `vitest` | `5.1.2` | Dev test runner | `MIT` |
| `jsdom` | `31.3.0` | Dev DOM test environment | `MIT` |
| `@testing-library/react` | `16.3.3` | Dev React testing utilities | `MIT` |
| `@testing-library/jest-dom` | `8.0.0` | Dev DOM assertions | `MIT` |
| `@testing-library/user-event` | `14.6.15` | Dev interaction testing | `MIT` |
| `@types/node` | `24.10.0` | Dev Node typings | `MIT` |
| `@types/react` | `19.2.14` | Dev React typings | `MIT` |
| `@types/react-dom` | `19.2.3` | Dev React DOM typings | `MIT` |

---

## 4. Third-Party Dataset Attribution & License Scope

- **Original Code vs. Third-Party Dataset:** The **Apache License, Version 2.0** ([LICENSE](LICENSE)) applies solely to original DataStack source code, configuration, and documentation. It does **not** apply to third-party packages listed above or to the third-party dataset below.
- **Dataset:** ULB / Worldline Credit Card Fraud Detection ([Kaggle source](https://www.kaggle.com/datasets/mlg-ulb/creditcardfraud))
- **Attribution:** Machine Learning Group, Université Libre de Bruxelles (ULB), in research collaboration with Worldline.
- **Dataset Licenses:** [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/) (database) and [DbCL 1.0](https://opendatacommons.org/licenses/dbcl/1-0/) (contents). The dataset and derived artifacts are **not** included in or redistributed by this repository; see [DATA_LICENSES.md](DATA_LICENSES.md).
