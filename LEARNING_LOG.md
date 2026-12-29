# DataStack Learning Log

## Milestone 1 — Repository Foundation, Dataset Licensing, and Environment Setup

**Date:** 29 December 2026
**Status:** In Progress (pending final Git verification; code, licensing review, and dataset inspection complete)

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

### Open Item Before Closing M1
- Final Git staging review, commit to `main`, and push verification.
