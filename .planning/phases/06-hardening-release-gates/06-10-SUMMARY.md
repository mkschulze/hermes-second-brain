---
phase: 06-hardening-release-gates
plan: 10
subsystem: cli
tags: [purge, incident-response, typedb, getpass, rebuild]
status: complete

requires:
  - phase: 06-hardening-release-gates
    provides: "06-03 find_matches, purge_in_place, drop_project_db; 06-02 read_texts"
provides:
  - "brain purge SLUG [--export-root DIR]... [--rebuild]: prompt, find, preview, confirm, delete in place, verified clean export, drop, native restore, empty re-search"
affects: [06-11 purge runbook and physical residue rehearsal]

actuals:
  tokens: 12000
  tasks: 2
  commits: 2
plan_head_before: 27373c7446d3b48b4ab1610899952dded8b8f7ac
plan_head_after: c3bc95cbd1b5071e0889e182b15a44811ae2d356

tech-stack:
  added: []
  patterns:
    - "_try(fn, ...) returns (result, why): BrainError text, else the driver code only (keeps broad handlers inside the structural test's safe uses)"
    - "file_contains scans data.jsonl line by line, also after re-encoding without ASCII escapes (a value typed in another case does not match its lowercase hex escapes otherwise)"

key-files:
  created:
    - src/typedb_brain/cli/purge.py
    - tests/unit/test_cli_purge.py
    - tests/integration/test_purge.py
  modified:
    - src/typedb_brain/cli/__init__.py

key-decisions:
  - "The value is read before connect(); the parser has no value argument, so argv, env and files never carry it"
  - "Every failure after the in-place delete leaves the clean export (or nothing dropped) and prints the exact next command"
  - "--rebuild with nothing found still asks for the typed slug"

requirements-completed: [STOR-08]
---

# Phase 6 Plan 10: brain purge Summary

`brain purge` removes a value from a project database through a no-echo prompt and rebuilds the database from a verified clean export, so the value leaves the WAL as well.

## What was built

- `cli/purge.py`: `MIN_VALUE_CHARS=8`, `read_value`, `mask_preview` (value replaced by `[value]`, cut to 28 + 28 characters, `[hidden]` if a casefold-only match survives), `value_forms`, `file_contains`, `run`.
- `cli/__init__.py`: `purge` subcommand and `main(..., secret_fn=getpass.getpass)`; `read_value` runs before `connect`.
- Order in `run`: version gate, stop-sessions line, `find_matches`, blocked hits stop with exit 1 before the prompt, nothing-found exits 0 (unless `--rebuild`), previews plus resurrection count, typed-slug confirmation, `purge_in_place`, `export_project` + `read_manifest` + `file_contains` (an export still holding the value is removed, nothing dropped, exit 1), print export path, `drop_project_db` (errors caught: database kept, export kept, `--rebuild` command printed), `restore_project_db` (failure keeps the export, prints `brain restore SLUG --from DIR`), `find_matches` again.

## Tests

- Unit (`tests/unit/test_cli_purge.py`): no value argument (exit 2), short value refused before connecting with `brain notes retract` named, masking across head/middle/end/other case/3,000-character filler, JSON forms in either encoding, an exception from `find_matches` prints the code only. Full unit suite 1060 passed, ruff clean.
- Integration (`tests/integration/test_purge.py`, run here against the local server, `test_` databases only): happy path, blocked session id, wrong slug, second purge plus `--rebuild`, export still holding the value, failed restore then `brain restore` completes it, failed drop. 7 passed; with `test_incident_purge.py` and `test_export_restore.py` 50 passed. `leaked(stdout + stderr, VALUE)` asserted in every case.

## Deviations from Plan

**1. [Rule 1 - Bug] file_contains missed a value typed in a different case when the JSONL escaped non-ASCII text.** Found by the unit test: a stored umlaut is written as a lowercase hex escape, so casefolding the line does not equal the casefolded value's escape. Fix: scan line by line and also re-encode each parsed line without ASCII escapes. Commit a562d37.

**2. [Rule 1 - Bug, security finding from the coordinator] mask_preview checked for a surviving value only after truncating.** Root cause: `re.IGNORECASE` and `casefold` disagree (sharp s vs ss), so a copy find_matches matched could survive the regex; the containment check ran on the text already cut to head + tail, so a copy straddling the cut left a partial value no check saw. Fix: check the full masked text before cutting and return `[hidden]` on a match (a second check after the cut stays). Tests: casefold-only matches return `[hidden]`; a straddling copy at five cut offsets shows no 8-character window of the value. Own fix commit.

**3. Seventh integration case added** (failed drop, from the 06-03 note that drop errors propagate); the plan required 7 or more passes.

## Known Stubs

None.

## Threat Flags

None. The only new surface is a plaintext export written under the caller's `--export-root` (0700/0600, existing `export_project` behaviour).

## Not checked

- Physical residue in WAL/SST files after the rebuild is Plan 06-11's rehearsal.
- Old export directories and spool files containing the value are Plan 06-04; purge only uses `export_roots[0]`.

## Self-Check: PASSED

Files src/typedb_brain/cli/purge.py, tests/unit/test_cli_purge.py, tests/integration/test_purge.py exist; commits a562d37 and c3bc95c are on the branch.
