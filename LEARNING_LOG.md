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
**Status:** In Progress (pending independent mentor verification)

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

### Remaining Open Item Before Closing M2
- Independent mentor verification, review of staged files, and Git commit/push.
