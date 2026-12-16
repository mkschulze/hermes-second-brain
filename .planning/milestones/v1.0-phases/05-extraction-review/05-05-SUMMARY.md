---
phase: 05-extraction-review
plan: 05
subsystem: backend-reads
tags: [typedb, backend, graphport, review, recall, extraction]
requires: [05-02]
provides:
  - Backend GraphPort (covered_keys, existing_ids, origins, neighbours, batch_state)
  - Backend review/status reads (list_notes, note_record, status_counts, pending_count)
  - Backend write pass-throughs (commit, mark_batch, record_review, retract)
  - recall status " unverified" for assistant-only learned_workflow notes
affects: [05-06, 05-07, 05-08, 05-09, 05-10]
tech-stack:
  added: []
  patterns: [one READ snapshot per Backend read, code-only error mapping, given-row queries, module-level policy function driven by a fake snapshot]
key-files:
  created:
    - tests/integration/test_brain_read.py
    - tests/unit/test_backend_reads.py
  modified:
    - src/typedb_brain/adapters/typedb/queries.py
    - src/typedb_brain/adapters/typedb/recall_read.py
    - src/typedb_brain/backend.py
    - src/typedb_brain/core/ports.py
    - src/typedb_brain/core/recall.py
    - tests/unit/test_recall_engine.py
decisions:
  - "neighbours_of() is a module-level function in backend.py (fake-snapshot unit test); it over-fetches max(limit*4, 20) capped at MAX_VECTOR_LIMIT because the neighbour policy drops rows after the cosine stage"
  - "Snapshot.summaries() is the one place that turns exclusion_reasons into a status word (reason or live); list_notes, status_counts and record share it"
  - "pending_count() asks exclusion_reasons over steering-kind ids only (user_preference, architectural_rule)"
  - "The Backend write pass-throughs re-map non-Brain, non-TypeError/ValueError exceptions to WriteFailed(code); Repository already raises WriteFailed for driver errors"
metrics:
  duration: ~45min
  completed: 2026-12-15
status: complete
actuals:
  tokens: 14000
  tasks: 3
  commits: 3
plan_head_before: 3a2407609d42e45ba2d6a5098b3c52efe541bc5b
plan_head_after: 9a3716ac244ff0e845f6b5b4aa657857ae80679a
---

# Phase 5 Plan 05: Backend reads Summary

One Hermes-free Backend facade now answers every graph question the extraction worker, CLI and chat tools ask: coverage by done batches, existing ids, origins, dedup neighbours under the D-13 policy, batch state, list/show/status counts, and thin code-only write pass-throughs; recall marks assistant-only workflows "unverified".

## What was built

- **queries.py** (all given rows, no `or`/`like` on the recall path): `NOTE_IDS_PRESENT`, `NOTE_ORIGINS`, `BATCH_STATE_OF`, `SESSION_COVERAGE`, `ALL_NOTES`, `NOTE_RECORD`, `REVIEW_OF`, `RETRACTION_OF`, `SUPERSEDES_OF`, `SUPERSEDED_BY_OF`, `NOTE_LINKS`, `DERIVATIONS_OF`, `BATCH_STATES`, `NOTE_EVIDENCE`. All were accepted by rc1 on the first run, including two `try {}` blocks in one query (`DERIVATIONS_OF`).
- **recall_read.py**: `_Snapshot.present`, `origins`, `batch_state`, `covered_keys`, `all_notes`, `batch_counts`, `summaries`, `record`; `details()` fills `evidence_roles` with one extra given-rows query (every `details()` call, so also the recall path, now costs one more READ query; measure if prefetch latency moves).
- **backend.py**: `EXTRACT_TIMEOUT_MS = 10_000`, `neighbours_of()`, the GraphPort methods, `list_notes`, `note_record`, `status_counts`, `pending_count`, and `commit`, `mark_batch`, `record_review`, `retract`. Reads go through `_read` (one snapshot, ReadFailed with the code only), writes through `_write` (WriteFailed with the code only; BrainError, TypeError, ValueError pass through unchanged).
- **core/ports.py**: `NoteDetails.evidence_roles` (defaulted), `NoteSummary`, `NoteRecord`, `StatusCounts` exactly as in the plan interfaces.
- **core/recall.py**: `_status()` returns "current"/"stale" plus " unverified" for a `learned_workflow` whose derivations carry evidence roles and none is "user". Render output is unchanged except those status words.

## Verification

- Worktree: `pytest -q` 862 passed (unit tier), `ruff check` and `ruff format --check` clean, `pytest -m hermes tests/hermes_contract/test_prefetch.py` 40 passed.
- Integration tier run from this worktree (conftest falls back to the main checkout env file, `--load-brain-env`, test_ databases on 127.0.0.1:1760): `pytest -m "integration or hermes_e2e"` gave 240 passed, 1 xfailed (typedb#8061), 2 failed. The two failures are the known worktree-only artifact `test_safe_wire.py::test_driver_errors_leak_nothing[CNT9]` and `[GVN7]`. `tests/integration/test_brain_read.py` (11 tests) passes, including "neighbours never returns a soft-retracted note".
- Deferred to the orchestrator post-merge gate (main checkout, before wave 3): `uv run pytest --load-brain-env -m "integration or hermes_e2e" -q` (expect green apart from the typedb#8061 xfail).

## Deviations from Plan

None - plan executed as written. Minor choices: `_Snapshot._rows` now defaults `given` to None so the two no-given queries (`ALL_NOTES`, `BATCH_STATES`) need no empty row list.

## Known Stubs

None.

## Known shortcuts (commented in code)

- `list_notes` / `status_counts` run one given row per note; page them when a graph outgrows a few thousand notes.
- `pending_count` makes one pass over the steering ids per call; cache when it shows up in prefetch latency (the nudge rides on it in Plan 05-09).
- `DERIVATIONS_OF` shows session-sourced derivations only; episode-sourced ones from Phase 3 fixtures are not shown.

## Threat Flags

None. All new surface is READ-only queries and thin delegations; no new endpoint, auth path or schema change.

## Self-Check: PASSED

- Files: tests/integration/test_brain_read.py, tests/unit/test_backend_reads.py present.
- Commits: eebf80a, b7b86b7, 9a3716a are ancestors of HEAD.
