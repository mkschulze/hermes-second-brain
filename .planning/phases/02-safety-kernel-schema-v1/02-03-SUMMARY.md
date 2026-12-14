---
phase: 02-safety-kernel-schema-v1
plan: 03
subsystem: cli
tags: [typedb, cli, migrations, project-isolation]
requires:
  - phase: 02-safety-kernel-schema-v1
    provides: create_project_db, open_project gate, queries.SET_SCHEMA_VERSION, load_migrations (02-02)
provides:
  - brain console script (init, migrate) at typedb_brain.cli:main
  - adapters.typedb.migrate.migrate versioned runner
affects: [02-05, 02-06, phase-3]
status: complete
commits: 2
plan_head_before: f6fa21e1e86441518617c6192e4c62b17c0291c6
plan_head_after: 4ad71b196a9606f0532c44555fd11695836fbd22
actuals:
  tokens: 9000
  tasks: 2
  commits: 2
tech-stack:
  added: []
  patterns: [slug and embedding validated before connect, code-only printing of foreign exceptions, version re-read under schema lock]
key-files:
  created:
    - src/typedb_brain/cli/__init__.py
    - src/typedb_brain/adapters/typedb/migrate.py
    - tests/unit/test_cli.py
    - tests/integration/test_cli.py
    - tests/integration/test_migrate.py
    - tests/unit/__init__.py
    - tests/integration/__init__.py
  modified:
    - pyproject.toml
    - src/typedb_brain/adapters/typedb/lifecycle.py
key-decisions:
  - "No new query constants were needed; the runner re-reads brain_meta through queries.READ_BRAIN_META"
  - "create_project_db calls migrate after the init commit and outside the cleanup path: a database valid at v1 stays and brain migrate retries"
requirements-completed: [ISOL-01, STOR-06]
---

# Phase 2 Plan 03: brain init and brain migrate Summary

`brain init SLUG` and `brain migrate SLUG` exist as a console script; the runner applies versioned migrations one schema transaction each (version bump inside), refuses a database newer than the code, and two concurrent runners apply a migration exactly once.

## Tasks

| Task | Commit | Result |
|------|--------|--------|
| 1 tracer: brain init end to end | 4c74567 | init creates the project, re-init exits 1 "already exists", bad slug or embedding flags exit 2 before connecting, foreign exceptions print the code only |
| 2 brain migrate runner | 4ad71b1 | populated 20-note database keeps per-type counts, replay no-op, race applies once, downgrade refused, init lands at the code version |

## Verification

- `uv run pytest`: 254 passed (unit). `uv run pytest --load-brain-env -m integration`: 84 passed, 1 xfailed (pre-existing). ruff check and format clean.
- uv.lock was NOT rewritten (the console-script entry changed nothing in the lock).
- Concurrent-runner test: both threads finished in about 0.01 s. That is too short to prove the two runners overlapped, so a deterministic companion test makes the runner see a stale version 1 while the database is at 2; the in-transaction re-read skips and returns [] (A1 logic covered).
- The test-only migration 0002 `define ... note owns test_marker @card(0..1); fun note_total() ...` works on a populated database as written (A2 not touched).

## Deviations from Plan

**1. [Rule 3 - Blocking] tests/unit/__init__.py and tests/integration/__init__.py added.** The plan names both tests/unit/test_cli.py and tests/integration/test_cli.py; without packages pytest fails collection of a plain `uv run pytest` with an "import file mismatch" on the duplicate basename. Empty `__init__.py` files fix it and keep every plan-named file path; `from conftest import ...` still works.

**2. Unit tests for migrate arguments** (bad slug exits 2, help lists migrate) were added in Task 2, since the subcommand does not exist in Task 1.

**3. scripts/brain-up** not run from the worktree (shared server was already up); same as 02-02.

**4. Extra test** test_stale_version_read_is_rechecked_under_the_lock added (see above).

## Known Stubs

None.

## Threat Flags

None. New surface (argv to slug, dim, prefixes) is covered by T-02-29 and validated before connect.

## Notes for later plans

- Plan 02-05 adds export and restore subparsers to `_parser()` and `main()` in src/typedb_brain/cli/__init__.py; the `else` branch in main currently routes anything but init to migrate, so add explicit dispatch there.
- The cli module must not import the driver (test_structural); it reaches it only through infra.settings.connect.

## Self-Check: PASSED

Files exist (cli/__init__.py, migrate.py, three test files); commits 4c74567 and 4ad71b1 are on the branch; STATE.md and ROADMAP.md untouched.
