---
phase: 06-hardening-release-gates
plan: 03
subsystem: security
tags: [purge, incident-response, typedb, stor-08]
requires:
  - "06-02: incident.read_texts, TextRecord, past_the_filter"
provides:
  - "incident.find_matches / purge_in_place / Matches / PURGED_TEXT / PURGED_ACTOR / concept_placeholder"
  - "queries: DELETE_NOTE_RELATIONS, DELETE_NOTE, REDACT_TRANSCRIPT, REDACT_CONCEPT_NAME, REDACT_DECIDED_BY, REDACT_RETRACTED_BY, REDACT_RETRACTION_REASON"
  - "lifecycle.drop_project_db"
  - "tests/past_filter.seed_incident"
affects: [06-04, 06-10, 06-11]
tech-stack:
  added: []
  patterns:
    - "match over the one proven reader of every string attribute, sort hits by field, fail closed on the rest"
key-files:
  created:
    - tests/integration/test_incident_purge.py
  modified:
    - src/typedb_brain/adapters/typedb/incident.py
    - src/typedb_brain/adapters/typedb/queries.py
    - src/typedb_brain/adapters/typedb/lifecycle.py
    - tests/unit/test_structural.py
    - tests/past_filter.py
key-decisions:
  - "find_matches rejects an empty value (it would match every record)"
  - "drop_project_db lets a driver error propagate (no new exception class); the caller in Plan 06-10 handles it"
requirements-completed: [STOR-08]
status: complete
commits: 3
plan_head_before: ff445b371cc0e7d4fa0f3dbb41b0e33ec53221f0
plan_head_after: 1fe34cab7b863d17d9d05bc746477b46975c6d72
metrics:
  completed: 2026-12-16
actuals:
  tasks: 2
  commits: 3
---

# Phase 6 Plan 03: purge database core Summary

`incident.find_matches` finds a value case-insensitively in every string attribute of a project database and `purge_in_place` removes it in one write transaction (notes deleted with all their relations, transcripts and concept names redacted, actor and reason fields rewritten), refusing before any write when a copy sits where it cannot be rewritten; `lifecycle.drop_project_db` is added for the rebuild.

## What was built

- Seven purge mutations in `queries.py`; the structural allow-list names twelve, and a new test pins them to `incident.py`.
- `find_matches`: hits over `read_texts`; `note_ids` from note.content/note_id/external_ref/content_hash; everything outside the handled fields (and not owned by a deleted note) is `blocked`; `resurrected` lists older notes whose only newer note is deleted (O-1).
- `purge_in_place`: ValueError("purge: blocked fields") before any driver call; no driver call when there is nothing to do; chunks of 200, never an empty row list; relations before notes in the same transaction; each concept gets its own `[purged-<8 hex>]`.
- The `update ... has ATTR == $p` form on review/retraction attributes, which the plan flagged as not probed on rc1, works (the per-field integration test passes).
- `drop_project_db` and `test_only_lifecycle_deletes_databases`.
- `seed_incident` fixture and `tests/integration/test_incident_purge.py` (6 tests).

## Verification

- `uv run pytest -q`: 1040 passed; ruff check and format clean.
- Integration (worktree, test_ databases on the test server): `test_incident_purge.py` 6 passed; with `test_lifecycle.py` and `test_audit_secrets.py` 39 passed. The orchestrator's post-merge run is the gate of record.

## Deviations from Plan

**1. [Rule 1 - Test determinism] attribute order varies between reads**
- **Found during:** Task 2 integration test of the blocked refusal
- **Issue:** `read_texts` returns attributes of one record in varying order, so comparing two reads list-for-list failed although nothing was written.
- **Fix:** the test compares the sorted lists.
- **Files modified:** tests/integration/test_incident_purge.py

**2. [Rule 2 - Missing safety] empty value guard** — `find_matches("")` would match every record and a purge would delete everything; it now raises ValueError.

**3. TDD note.** The Task 1 RED run failed on the structural assertion (unit) and on an import error (integration, because the symbols did not exist yet), so the integration RED is not a clean assertion failure. Task 2's `drop_project_db` was written before its structural test was run red. The plan type is `execute`, so no TDD gate applies.

**Total deviations:** 2 auto-fixed, 1 process note. **Impact:** none on behaviour.

## Known Stubs

None.

## Threat Flags

None. The value never enters a query (it is matched in Python); old values and placeholders go through given rows.

## Self-Check: PASSED

- FOUND: src/typedb_brain/adapters/typedb/incident.py (def purge_in_place), lifecycle.py (def drop_project_db), tests/past_filter.py (def seed_incident), tests/integration/test_incident_purge.py
- FOUND commits: 72570ac, 003f98a, 1fe34ca
