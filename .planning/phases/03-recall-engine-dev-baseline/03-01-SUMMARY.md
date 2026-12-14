---
phase: 03-recall-engine-dev-baseline
plan: 01
subsystem: database
tags: [typedb, schema-migration, recall-policy, typeql-functions]
requires:
  - phase: 02
    provides: migration runner, create_project_db, Repository, export/restore
provides:
  - "migration 0002: fun is_approved($n: note), fun is_recallable($n: note)"
  - "schema_version 2 for every new or migrated project database"
  - "Python mirror oracle and 64-300 link parity tests for the policy"
affects: [03-05, 03-08, recall queries]
tech-stack:
  added: []
  patterns: ["policy as schema functions; Python mirror only in tests"]
key-files:
  created:
    - src/typedb_brain/adapters/typedb/schema/0002_recall_policy.tql
    - tests/integration/test_recall_policy.py
  modified:
    - tests/unit/test_migrations.py
    - tests/unit/test_structural.py
    - tests/integration/test_migrate.py
    - tests/integration/test_lifecycle.py
    - tests/integration/test_cli.py
    - tests/integration/test_export_restore.py
key-decisions:
  - "D-03 form used verbatim; rc1 accepted nested functions, so no inline fallback and queries.py is untouched"
patterns-established:
  - "Test-only migration follows the code version: TEST_0002 = queries.SCHEMA_VERSION + 1"
requirements-completed: [RECL-03]
status: complete
commits: 4
plan_head_before: 04b1e0cfde70672c40eb7c3a7e2f0ab267e32209
plan_head_after: 311b1652e55c625958f8b326054a5ea76ce5b3ec
actuals:
  tokens: 5300
  tasks: 3
  commits: 4
---

# Phase 3 Plan 01: Recall policy as schema functions Summary

**Migration 0002 ships `is_approved` and `is_recallable` as TypeQL functions; they equal a Python mirror at 64, 100, 200 and 300 supersession links right after commit and after the 1.5 s statistics wait, with no duplicate rows.**

## Performance

- Tasks: 3 of 3
- Commits: 4 (RED tests, migration, scale and upgrade tests, version assumptions)
- Slowest policy read over all notes: 34 ms (64 links) to 232 ms (300 links, 600 notes)

## Accomplishments

- `0002_recall_policy.tql` defines only the two functions (no types, no dimension slot). `queries.SCHEMA_VERSION` is now 2, and `create_project_db` reaches it through the existing `migrate.migrate` call, so no lifecycle code changed.
- `test_policy_truth_table` (13 named cases incl. chain a <- b <- c recalls only c, candidate/rejected/retracted newer notes do not supersede, two-branch note returned once) and `test_policy_parity_after_stats_wait` (4 sizes, raw rows, two-branch older and newer notes) pass against the Python mirror.
- `test_v1_database_upgrades_to_v2_keeping_data`: a v1 database with 25 records upgrades through `migrate`, per-type counts unchanged, `is_recallable` answers the exact expected set.
- Native export/restore keeps the functions: the restored database returns the same non-empty `is_recallable` id set as its source (no restore fix needed).
- Existing tests that assumed schema v1 now follow `queries.SCHEMA_VERSION`; the runner tests use a version-3 test migration.

## Task Commits

1. Task 1 RED: `cdf2fb1` failing truth table and migration expectations
2. Task 1 GREEN: `51b677f` migration 0002
3. Task 2: `c736b90` scale parity and v1 -> v2 upgrade, TEST_0002 renumbered
4. Task 3: `311b165` schema-version assertions, restore keeps `is_recallable`

## Deviations from Plan

None in code. The inline-TypeQL fallback (step 5 of Task 1, step 3 of Task 2) was not needed: nested functions and the positive `or` body held at every size and wait, so neither `queries.py` nor `lifecycle.py`/`export.py` changed.

Test additions beyond the list: `test_lifecycle.py` also had `expected_version=2` (the mismatch-direction test, now `SCHEMA_VERSION + 1`) and a `read_meta` assertion of version 1; both updated (Rule 3, blocked by the new version).

## Deferred Issues

Two pre-existing environment-dependent failures, not caused by this plan (see `deferred-items.md`): `tests/integration/test_safe_wire.py::test_driver_errors_leak_nothing[CNT9]` and `[GVN7]` fail only when the checkout path contains `agent-a...`. The `leaked()` helper treats any 4-gram of the test key `sk-ant-...` as a leak, and the traceback path of a worktree named `agent-aa9ab...` contains `nt-a`. The full integration run here is 177 passed, 2 failed (those), 1 xfailed (#8061 canary). Not run elsewhere; expected to pass in a checkout whose path has no such 4-gram.

## Known Stubs

None.

## Threat Flags

None. Only function definitions and tests; no new endpoint, auth path or file access. T-03-01..03 mitigations are the tests above; the #8063 shape appears nowhere; tests touch only `test_` databases.

## Self-Check: PASSED

Files exist (0002_recall_policy.tql, test_recall_policy.py); commits cdf2fb1, 51b677f, c736b90, 311b165 are ancestors of HEAD; `SCHEMA_VERSION == 2`; REQUIREMENTS.md and ROADMAP.md each carry "newer note is itself approved".
