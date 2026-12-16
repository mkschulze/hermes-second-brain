---
phase: 06-hardening-release-gates
plan: 11
subsystem: purge
tags: [purge, rehearsal, runbook, residue, typedb, stor-08]

requires:
  - phase: 06-hardening-release-gates
    provides: brain purge, audit-secrets, spool CLI, past_filter fixtures (plans 06-04, 06-10)
provides:
  - D-05 rehearsal with control-first 8-character-window residue checks on disk and in the server log
  - docs/runbooks/purge.md (stop, audit, purge, read result, recover, clear outside copies, rotate)
  - STOR-08 and ROADMAP criterion 2 reworded to what purge covers (A-4)
affects: [06-release, phase-06-verification]

requirements-completed: [STOR-08]

actuals:
  tokens: 3500
  tasks: 2
  commits: 2
plan_head_before: 9be760a8b6ded945274cc244892add21768c08a0
plan_head_after: 1ee3f705bd448e788ddb55c017fec58622866af3

tech-stack:
  added: []
  patterns:
    - "Residue check: every 8-character window at stride 1, control grep must hit before the purge, grep return codes asserted (2 fails)"
    - "Native export checked by decompressing data.typedb on the host with stdlib compression.zstd (tests only)"

key-files:
  created:
    - tests/integration/test_purge_rehearsal.py
    - docs/runbooks/purge.md
  modified:
    - tests/unit/test_runbook.py
    - .planning/REQUIREMENTS.md
    - .planning/ROADMAP.md

key-decisions:
  - "Container grep follows the plan literally (-rlaF, case-sensitive); the host-side window search is case-insensitive"
  - "The other project's export is asserted untouched (still holds the value), not scanned as residue"

duration: 20min
completed: 2026-12-16
status: complete

coverage:
  - id: D1
    description: "The rehearsal shows no 8-character window of the purged value in the database files, new export, spool, this project's exports or the server log, after a control that finds it before"
    requirement: STOR-08
    verification:
      - kind: integration
        ref: "tests/integration/test_purge_rehearsal.py#test_purge_rehearsal_leaves_no_residue"
        status: pass
    human_judgment: false
  - id: D2
    description: "docs/runbooks/purge.md order and content (A-1, A-3, A-4)"
    requirement: STOR-08
    verification:
      - kind: unit
        ref: "tests/unit/test_runbook.py#test_purge_runbook_order_and_content"
        status: pass
    human_judgment: false
  - id: D3
    description: "STOR-08 and ROADMAP criterion 2 wording matches what purge covers"
    requirement: STOR-08
    verification: []
    human_judgment: true
    rationale: "Wording of a requirement; the user allowed the change in A-4 and should read it"
---

# Phase 6 Plan 11: Purge rehearsal, runbook and STOR-08 wording Summary

**Control-first rehearsal proving, with 8-character windows at stride 1, that a purged API key is gone from the TypeDB database files, new export (jsonl and decompressed native), spool, this project's exports and the server log; plus the purge runbook and STOR-08 reworded to the A-4 scope**

## Performance

- **Duration:** about 20 min
- **Tasks:** 2
- **Files modified:** 5 (2 created)

## Accomplishments

- `test_purge_rehearsal_leaves_no_residue` (integration, test_ database and tmp_path only): seeds `ANT` past the filter with an older clean export, a holding export, a foreign export and a spool fixture. Control: `audit-secrets` exits 1, `docker exec -i hermes-brain-typedb grep -rlaF -f -` over `/var/lib/typedb/data/<db>` exits 0, the holding export and every seeded spool file hold the value. Purge with a fake no-echo prompt exits 0 and prints no value. After: `audit-secrets` exits 0, the container grep exits 1, and no window is in the new export's `data.jsonl` and decompressed `data.typedb`, the spool root, any remaining export of this project or `docker logs`. The foreign export is asserted untouched.
- It passes on the live container, so the P10 split concern did not produce residue: the database directory is dropped and restored by purge and holds no window.
- `docs/runbooks/purge.md` in the rc-bump style: step 0 stop sessions, 1 audit-secrets, 2 purge (`--export-root`, `--spool-root`, typed slug), 3 read the result, 4 recovery (`brain restore --from`, `brain purge --rebuild`), 5 what is covered and the copies to clear by hand (Hermes' `state.db` and `sessions/`, Time Machine, Docker volume snapshots, user copies), 6 rotate the secret. Limits: 8-character minimum with `brain notes retract` for shorter data (A-3), `brain spool` lists and retries only so a failed job goes with purge or `rm` (A-1), retracted notes keep a sha256.
- `test_purge_runbook_order_and_content` pins the order Stop < audit-secrets < purge < rotate and the required phrases.
- STOR-08 (checkbox and traceability row unchanged) and ROADMAP Phase 6 criterion 2 now name the database, `brain export` directories and the extraction spool, with the other copies listed in the runbook (A-4).

## Task Commits

1. **Task 1: D-05 rehearsal** - `58771c8` (test)
2. **Task 2: runbook, test_runbook cases, STOR-08 and criterion 2 wording** - `1ee3f70` (docs)

The rehearsal tests existing behavior from plans 06-04 and 06-10, so there is no separate GREEN commit and no RED phase: the test passed on first run with its control assertions satisfied.

## Deviations from Plan

None - plan executed exactly as written. The after-grep found no window, so no stop was needed. Ruff reordered the `compression.zstd` import (stdlib classification) on the first run.

## Verification

- `uv run pytest -q`: 1081 passed; `ruff check` and `ruff format --check` clean.
- `uv run pytest --load-brain-env -m "integration and not slow" -q tests/integration/test_purge_rehearsal.py`: 1 passed (run in the worktree as a check; the post-merge run in the main checkout is the run of record). The brain container was only read (`docker exec grep`, `docker logs`).
- Acceptance: `purge.md` present; `grep -c purge.md tests/unit/test_runbook.py` = 1; `grep -c "extraction spool" .planning/REQUIREMENTS.md` = 1; `grep -c "from exports and backups" .planning/ROADMAP.md` = 0.

## Issues Encountered

None.

## Known Stubs

None.

## Threat Flags

None.

## Self-Check: PASSED

- tests/integration/test_purge_rehearsal.py, docs/runbooks/purge.md, this SUMMARY: present.
- Commits 58771c8 and 1ee3f70 are in the branch history.
