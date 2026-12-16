---
phase: 06-hardening-release-gates
plan: 02
subsystem: security
tags: [audit-secrets, secret-filter, typedb, cli, incident-response]
requires: []
provides:
  - "core.secrets.detect(text, exact) -> sorted family names"
  - "queries.STRING_ATTRIBUTES / CLOSED_ATTRIBUTES parsed from the schema files"
  - "adapters/typedb/incident.py: TextRecord, read_texts, concept_ref, safe_ref"
  - "brain audit-secrets SLUG"
  - "tests/past_filter.py past_the_filter(monkeypatch)"
affects: [06-03, 06-04, 06-10, 06-11]
tech-stack:
  added: []
  patterns:
    - "schema-derived attribute set instead of a hand-written list, guarded by a coverage test"
key-files:
  created:
    - src/typedb_brain/adapters/typedb/incident.py
    - tests/past_filter.py
    - tests/integration/test_audit_secrets.py
  modified:
    - src/typedb_brain/core/secrets.py
    - src/typedb_brain/adapters/typedb/queries.py
    - src/typedb_brain/adapters/typedb/export.py
    - src/typedb_brain/cli/__init__.py
    - src/typedb_brain/extraction/pipeline.py
    - tests/unit/test_secrets.py
    - tests/unit/test_cli.py
    - tests/unit/test_migrations.py
    - tests/unit/test_pipeline.py
    - tests/integration/test_extraction_store.py
key-decisions:
  - "detect reports 'split' only for a key the direct scan did not already see whole"
  - "read_texts reuses export.records plus two READ fetches (extraction_batch, brain_meta), keeping only keys in STRING_ATTRIBUTES"
status: complete
commits: 2
plan_head_before: 86591ee4b70fcdd63d8ee1aef20fe04271497c96
plan_head_after: 03fb0289643cd6d8d9f60005dfba0f76101e099c
metrics:
  completed: 2026-12-16
actuals:
  tasks: 2
  commits: 2
---

# Phase 6 Plan 02: audit-secrets Summary

`brain audit-secrets SLUG` scans all 24 schema string attributes of a project database in one READ transaction and prints field, record id and pattern kinds per finding, never the value; masked head...tail text can no longer become a note, and a redacting retract is proven to drop the embedding instance.

## What was built

- `core.secrets.detect`: `_scan` became a thin wrapper over the generator `_scan_named`, so existing callers and tests are unchanged. `bool(detect(t)) == (redact(t) != t)` is asserted over the whole secret corpus, the split cases, the clean corpus and the accepted false negatives.
- `queries.STRING_ATTRIBUTES` (24 names) and `CLOSED_ATTRIBUTES` are parsed from `load_migrations()`; `AUDIT_BATCHES` and `AUDIT_META` cover the two types the export leaves out.
- `export._records` is now `export.records` (one caller, no behaviour change).
- `incident.read_texts` walks every exported record plus batches and meta; an integration test proves the reported attribute set equals `STRING_ATTRIBUTES` on a project holding every record type.
- CLI `audit-secrets`: version gate (`inspect_project` + `open_project`), env secret values on, exit 1 on findings, ids that hold a finding printed as `<type>#<sha256 prefix>`, concepts as `concept#<sha256 prefix>`.
- H-5: pipeline `_clean` also refuses `is_masked` text (drafts and concepts).
- H-3: the redacting retract test counts embedding attribute instances and asserts exactly one fewer after the retract.

## Verification

- `uv run pytest -q`: 1026 passed; ruff check and format clean; `brain audit-secrets --help` exits 0; `test_structural` unchanged and green.
- Integration (run in the worktree against the test server, test_ databases only): `test_audit_secrets.py` 3 passed, `test_export_restore.py` passed (40 together), `test_extraction_store.py` 8 passed. The orchestrator's post-merge run is still the gate of record.

## Deviations from Plan

**1. [Rule 1 - Bug in plan example] `detect("token " + ANT)` is not `["anthropic"]`**
- **Found during:** Task 1 unit tests
- **Issue:** the word "token" followed by a key also matches the `bearer` family, so the plan's literal expectation cannot hold.
- **Fix:** the test uses `"here: " + ANT` (the corpus form), which yields exactly `["anthropic"]`.
- **Files modified:** tests/unit/test_secrets.py

**2. [Rule 1 - Bug] `split` reported for every prefix-shaped key**
- **Found during:** Task 1 unit tests
- **Issue:** `_squashed_spans` also matches unsplit keys, so a plain key would always carry `split`.
- **Fix:** `detect` adds `split` only when a squashed span is not contained in a direct span.
- **Files modified:** src/typedb_brain/core/secrets.py
- **Commit:** d3cd9bf

**3. Known-value unit test uses `+` as the interleaved separator.** `-` is not a separator in `_strip`, so the plan-style `-` insertion would not exercise the exact-value path.

## Known Stubs

None.

## Threat Flags

None. `incident.read_texts` calls the private `export._docs` for the two audit fetches (same package, no new surface).

## Self-Check: PASSED

- FOUND: src/typedb_brain/adapters/typedb/incident.py, tests/past_filter.py, tests/integration/test_audit_secrets.py
- FOUND commits: d3cd9bf, 03fb028
