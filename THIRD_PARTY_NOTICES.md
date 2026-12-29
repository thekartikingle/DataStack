# Third-Party Notices (`THIRD_PARTY_NOTICES.md`)

This file records third-party software packages actually installed in the local DataStack environment, using metadata inspected directly from `.venv` (`Python 3.11.0`).

---

## 1. Installed Python Packages (Verified in `.venv`)

| Package | Installed Version | License Metadata Observed in `.venv` |
|---|---:|---|
| `colorama` | `0.4.6` | Classifier: `License :: OSI Approved :: BSD License` |
| `iniconfig` | `2.3.1` | `License-Expression: MIT` |
| `packaging` | `26.4` | `License-Expression: Apache-2.0 OR BSD-2-Clause` |
| `pip` | `22.3` | `License: MIT` (`License :: OSI Approved :: MIT License`) |
| `pluggy` | `1.7.0` | `License: MIT` (`License :: OSI Approved :: MIT License`) |
| `Pygments` | `2.21.1` | `License-Expression: BSD-2-Clause` |
| `pytest` | `9.2.0` | `License-Expression: MIT` |
| `setuptools` | `65.5.0` | Classifier: `License :: OSI Approved :: MIT License` |

### Runtime Dependency Status
- `datastack` (Milestone 1) uses the **Python 3.11.0 standard library only** (`dependencies = []` in `pyproject.toml`).
- All packages listed above except `pip` and `setuptools` are development/test dependencies pinned in [requirements-dev.lock](requirements-dev.lock).

---

## 2. Candidate Future Dependencies (Not Installed in M1)

Future milestones propose evaluating components such as Apache Kafka (`Apache-2.0`), PostgreSQL (`PostgreSQL License`), MLflow (`Apache-2.0`), FastAPI, Pydantic, scikit-learn, XGBoost, SHAP, React, and Docker Compose. None of these are installed or configured in Milestone 1; exact versions and transitive licenses will be recorded here and in lock/SBOM files only when approved and installed in their respective milestones.
