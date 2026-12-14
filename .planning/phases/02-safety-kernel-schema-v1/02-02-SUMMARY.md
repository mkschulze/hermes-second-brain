---
phase: 02-safety-kernel-schema-v1
plan: 02
subsystem: database
tags: [typedb, schema, hnsw, gate, project-isolation]
requires:
  - phase: 01-foundations
    provides: Settings/connect, boundary helpers, Scratch fixtures, driver facts
provides:
  - core.project (slug, NamePolicy, EmbeddingConfig)
  - schema v1 migration 0001 shipped as package data
  - create_project_db (only database creator) and the open_project gate
  - shared test fixtures TEST_NAMING, TEST_EMBEDDING, fresh_slug, project_slug
affects: [02-03, 02-04, 02-05, 02-06, phase-3, phase-4]
status: complete
commits: 2
plan_head_before: 784f9584b5c031ff1c169862f3e0eb9a4cb95818
plan_head_after: ee692d715e707f129674a4c57d8e75314d2e42a0
actuals:
  tokens: 14000
  tasks: 2
  commits: 2
tech-stack:
  added: []
  patterns: [one schema tx for schema + brain_meta, gate never creates, relative imports, importlib.resources package data]
key-files:
  created:
    - src/typedb_brain/core/project.py
    - src/typedb_brain/adapters/typedb/schema/0001_initial.tql
    - src/typedb_brain/adapters/typedb/values.py
    - src/typedb_brain/adapters/typedb/errors.py
    - src/typedb_brain/adapters/typedb/queries.py
    - src/typedb_brain/adapters/typedb/lifecycle.py
    - src/typedb_brain/adapters/typedb/connection.py
    - tests/integration/test_lifecycle.py
    - tests/unit/test_project.py
    - tests/unit/test_migrations.py
    - tests/unit/test_structural.py
  modified:
    - tests/conftest.py
key-decisions:
  - "Migration loader lives in queries.py (owns all TypeQL text, D-09)"
  - "Cleanup after a failed init deletes the database only if read_meta says NotInitialised (T-02-15)"
requirements-completed: [ISOL-01, STOR-01, STOR-03, STOR-04, STOR-05, STOR-06]
---

# Phase 2 Plan 02: Project database, schema v1 and the gate Summary

`create_project_db` builds `hermes_memory_<slug>` with schema v1 (four note subtypes, typed links, supersession newer/older, review/retraction at most one per note, HNSW embedding) and one `brain_meta` in a single schema transaction; `open_project` refuses anything missing, uninitialised, version-mismatched or embedding-mismatched and never creates.

## Tasks

| Task | Commit | Result |
|------|--------|--------|
| 1 tracer: slug -> NamePolicy -> schema tx -> gate | 22dbf97 | Tracer passes against the live server; wheel ships the schema file |
| 2 refusals, schema behaviour, loader, structure | ee692d7 | 114 unit tests, 27 lifecycle integration tests, full integration suite 75 passed + 1 xfail (pre-existing) |

## Observed error codes (schema v1 must-fail cases)

| Case | Code |
|------|------|
| insert abstract `note` | INF11 |
| same note_id under another subtype | CNT9 |
| project_fact without content | CNT5 |
| origin "bogus" | CNT8 |
| decision "maybe" | CNT8 |
| second review on one note (D-01) | CNT5 |
| second retraction on one note (D-02) | CNT5 |
| supersession via source/target | INF11 |
| 2-dim embedding in an 8-dim schema | GVN7 |
| episode `has content` (D-03) | INF11 |

## Deviations from Plan

- **[Rule 3 - Environment]** The plan's verify command starts with `scripts/brain-up`; the shared server `hermes-brain-typedb` was already up and healthy, so it was not re-run from the worktree (it would run `docker compose` against the worktree copy). Pytest commands ran as specified.
- The tracer test was rewritten onto the Task 2 fixtures (`fresh_slug`) as the plan directed; Task 1's commit contains the pre-fixture version.
- Plan-commit ledger file was not written before the first commit; `commits` is measured against the known base `784f958` (2 commits).

Auto-fixed: none beyond ruff findings (BLE001/S110 in lifecycle cleanup, handled with a targeted noqa and `contextlib.suppress`).

## Known Stubs

None.

## Threat Flags

None. All new surface (slug to database name, dim to schema text) is covered by T-02-08/09.

## Not covered here

- `UtcDatetime` four-time-zone tests are Plan 02-04 as specified; only the naive-datetime refusal exists.
- The migration runner and `brain init` CLI (Plan 02-03); `create_project_db` does not yet call a runner.

## Self-Check: PASSED

All created files exist; commits 22dbf97 and ee692d7 are on the branch; ruff check and format clean; wheel contains `adapters/typedb/schema/0001_initial.tql`.
