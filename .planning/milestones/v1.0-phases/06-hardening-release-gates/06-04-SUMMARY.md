---
phase: 06-hardening-release-gates
plan: 04
subsystem: cli
tags: [purge, spool, exports, incident-response, retry]
status: complete

requires:
  - phase: 06-hardening-release-gates
    provides: "06-10 brain purge (run order, file_contains, mask_preview); 06-03 core"
provides:
  - "brain purge also scans, cleans and re-scans the extraction spool and export directories (STOR-08, D-01, D-04, O-3, A-4)"
  - "brain spool SLUG [--spool-root DIR]... [--retry]: counts without a connection, re-queue of failed jobs, no delete path (H-4, A-1)"
affects: [06-11 purge runbook and physical residue rehearsal]

actuals:
  tokens: 30000
  tasks: 2
  commits: 2
plan_head_before: 41d57a7affd91ce6909538cec588547d935dee5c
plan_head_after: 2773110b93465358226a812716c21d33a558f24e

tech-stack:
  added: []
  patterns:
    - "scan_files(root) is the one read-only walk of jobs/, failed/ and ledger/ (job and orphan tmp files, header or None); purge and brain spool both build on it"
    - "this project's export directory = db_name + stamp regex, not db_name + '-', so slug foo never claims foo-bar's exports"

key-files:
  created:
    - src/typedb_brain/cli/spool.py
    - tests/unit/test_cli_spool.py
    - tests/integration/test_spool_cli.py
  modified:
    - src/typedb_brain/extraction/spool.py
    - src/typedb_brain/cli/purge.py
    - src/typedb_brain/cli/__init__.py
    - tests/past_filter.py
    - tests/unit/test_spool.py
    - tests/unit/test_cli_purge.py
    - tests/integration/test_purge.py

key-decisions:
  - "An old export of this project alone (clean database, no --rebuild) gets a verified clean export but no drop and restore; the database is only rebuilt when it held the value or --rebuild is given"
  - "A spool-only purge (value only in files) skips the database part entirely"
  - "Other projects' exports are reported with a hint and never removed; readable jobs/ files of any project are rewritten, deleted only if the value survives the rewrite or the file cannot be rewritten"

requirements-completed: [STOR-08]
---

# Phase 6 Plan 04: Purge file side and brain spool Summary

`brain purge` now removes the value from the extraction spool and from this project's old exports, proves it with a re-scan, and `brain spool` lists and re-queues failed extraction jobs with no way to delete.

## What was built

- `extraction/spool.py`: `read_header`, `SpoolFile`, `scan_files`, `scrub_job` (case-insensitive replacement in turn and mirror text via `_atomic_write`, header and job_id kept), `Spool.requeue` (never overwrites, never deletes); `_project_of` uses `read_header`.
- `cli/purge.py`: `default_spool_roots()` (HERMES_HOME, else `~/.hermes`), spool and export scan before the confirmation (roots and paths only in the preview), the database part split into `_database_part`, file cleanup after it succeeded (`_clean_files`), post re-scan that exits 1 with the remaining paths, summary line with counts and a pointer to the runbook for copies outside the brain.
- `cli/spool.py`: `run(slug, roots, *, retry, backend, out)`: per root "jobs N, failed N, orphan tmp N, unreadable N, other projects N"; `--retry` resets a window job's batch with `Backend.mark_batch(..., PENDING, attempts=0, EXTRACTION_VERSION)` before `requeue`; a done batch stays in failed/; mirror jobs just move. No unlink, remove, rmtree or rmdir (ast test).
- `cli/__init__.py`: `purge --spool-root DIR` (repeatable), `spool` subcommand; listing is dispatched before settings and connection, `--retry` connects through the version gate like `_curate`.

## Tests

- Unit: 1080 passed, ruff check and format clean. New cases cover scan classification, scrub in two letter cases plus load, requeue rules, export-hit split (foo vs foo-bar), a server-free spool-only purge, spool counts without connect, retry, done batch, pending same id, ast scan, help.
- Integration (local server, `test_` databases and tmp_path only): `test_purge.py` 8 passed (new: spool and old exports with foreign export kept), `test_spool_cli.py` 2 passed (FAILED batch becomes pending with 0 attempts, job back in jobs/).

## Deviations from Plan

- The shared `purge` helper in `tests/integration/test_purge.py` now always passes `--spool-root` (a temp directory), so no existing case scans the real Hermes home.
- `cli/__init__.py` and `cli/spool.py` are in the Task 1 commit because the purge wiring and the spool subcommand share the file; Task 2's commit holds its tests.
- `Spool.requeue` and its unit test landed with Task 1 (same file as scan_files).
- "Preview lists spool and exports before the confirmation": with only another project's export holding the value, purge prints the hint and exits 0 as "nothing found" without asking.

## Known Stubs

None.

## Threat Flags

None.

## Self-Check: PASSED

Files and both commits (0e70f78, 2773110) exist; unit suite and the two integration files pass.
