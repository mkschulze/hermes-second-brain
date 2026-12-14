---
phase: 02-safety-kernel-schema-v1
plan: 04
subsystem: typedb-write-path
tags: [repository, bound-parameters, idempotent-writes, bitemporal, wire-spy, log-hygiene, structural-tests]
requires:
  - phase: 02-01
    provides: CleanText/ensure_clean, SecretFilter, identifiers (enums, label, parse_id, parse_external_ref)
  - phase: 02-02
    provides: open_project gate, UtcDatetime, error_code, schema v1, test fixtures
provides:
  - "adapters.typedb.repository: run_write, Repository (add_note, add_concept, add_mention, add_link, supersede, add_session, add_episode, add_derivation, record_review, restore_retraction, touch_last_used)"
  - "adapters.typedb.queries: insert_note, insert_link, INSERT_SUPERSESSION, INSERT_SESSION, INSERT_EPISODE, insert_derivation, PUT_CONCEPT, PUT_MENTION, NOTE_EXISTS, INSERT_REVIEW, insert_retraction_record, TOUCH_LAST_USED"
  - "adapters.typedb.errors.WriteFailed(code)"
  - "tests/conftest.py fixtures secret_filter, repo, db"
affects: [02-05-import, phase-3-recall, phase-4-sync-turn, phase-5-extraction-retract]
tech-stack:
  added: []
  patterns: ["match not + insert for everything with attributes", "put only for concepts and attribute-less mentions", "log and raise the [CODE] only, WriteFailed raised outside the except block", "AST structural tests with mutation checks"]
key-files:
  created:
    - src/typedb_brain/adapters/typedb/repository.py
    - tests/unit/test_repository_guards.py
    - tests/integration/test_writes.py
    - tests/integration/test_history.py
    - tests/integration/test_safe_wire.py
  modified:
    - src/typedb_brain/adapters/typedb/queries.py
    - src/typedb_brain/adapters/typedb/errors.py
    - tests/conftest.py
    - tests/unit/test_structural.py
key-decisions:
  - "run_write catches TypeDBDriverException only and raises WriteFailed after the except block, so __cause__ and __context__ are both None"
  - "add_mention checks the note exists first inside its transaction, so a missing note creates no orphan concept"
  - "Structural rule (b) scans the whole package, not just queries.py: any update/delete literal anywhere must be one of the two allowed assignments in queries.py"
  - "Structural rule (f) checks every Repository method, so a new free-text parameter named content/transcript/concept_name/name/reason without ensure_clean fails the build"
patterns-established:
  - "Raw-query error tests call run_write directly with a hostile query; a premise assertion proves the driver echoes the key (CNT9), so the leak test can fail"
duration: n/a
completed: 2026-12-14
status: complete
commits: 3
plan_head_before: f6fa21e1e86441518617c6192e4c62b17c0291c6
plan_head_after: 0690dd54754291d688eb0cecf6933ac576d5d508
actuals:
  tokens: 60000
  tasks: 3
  commits: 3
---

# Phase 2 Plan 04: Repository write path and wire-level safety proofs Summary

The only write path into a project database: free text enters as CleanText through bound given rows, labels from enums, ids in strict shapes, every write an idempotent `match not ... insert` that never overwrites, and driver errors surface as a coded `WriteFailed` with no value from the failed query anywhere in logs or tracebacks.

## What was built

- `repository.py`: `run_write` (one WRITE tx per attempt, STC2 retried with backoff, everything else raised as `WriteFailed(code)` after one attempt) and `Repository` with the eleven write methods. All validation (ids, enums, CleanText, aware datetimes, vector dim/finite/non-zero, external refs) runs before any transaction.
- `queries.py`: all write TypeQL. `insert_note` carries refs and embedding in the creating insert, so a replay can never add refs. `put` is used only for `concept` and the attribute-less `mention`. `TOUCH_LAST_USED` and the existing `SET_SCHEMA_VERSION` are the only mutating queries.
- Tests: 21 unit guard tests (no server), 21 history/write integration tests, 16 wire-safety integration tests, 6 new structural rules (a-f).

## Verification

- `uv run pytest`: 269 passed (no server).
- `uv run pytest --load-brain-env -m integration -rA`: 112 passed, 1 xfailed (the #8061 canary), 0 skipped.
- ruff check and format clean.

## Structural mutation checks (planned by the task)

| Rule | Planted line | Result |
|------|--------------|--------|
| (a) TypeQL only in queries.py | `PLANT = "match $n isa note; fetch { $n.* };"` in repository.py | `test_typeql_text_lives_only_in_queries_py` FAILED as planted |
| (b) only touch and version bump mutate | `PLANT = "match $n isa note; update $n has content == 'x';"` in queries.py (a planted update in repository.py would trip rule (a) first, so (b) was exercised where it matters) | `test_only_touch_and_schema_version_mutate` FAILED as planted |
| (c) no formatted driver error | `log.warning("planted %s", e)` inside run_write's handler | `test_driver_errors_are_never_formatted_or_logged_with_tracebacks` FAILED as planted |

All three plants were removed; `git diff` against the task commit is empty for src.

## Observed error codes

- Duplicate key in one batch (two rows, same note_id): `CNT9` (echoes the key value in the driver message, which is what the log-hygiene test proves is not propagated).
- Wrong vector length against a declared `vector(8)` given type: `GVN7` (message echoes the vector).
- Declared given type `vector(3)` against an 8-dim attribute: `DVL15`, not GVN7. Worth knowing: GVN7 needs the given type to match the schema dimension and the value to differ.
- STC2 retry path is unit-tested with a fake driver; the real-server STC2 race is covered by Phase 1's test_transactions.

## For the verifier

ROADMAP Phase 2 criterion 3 lists NUL among byte-exact values, while D-17 stores NUL stripped from free text and rejects it in keys (the driver truncates at NUL, F2). `test_nul_is_stripped_not_stored` and `test_nul_is_stripped_from_text` pin the D-17 behaviour (`"nul\x00inside"` is stored as `"nulinside"`). Flag the criterion wording per 02-CONTEXT.md; the behaviour is correct per docs/driver-facts.md "NUL handling".

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 1 - Bug in own test] Structural rule (b) compared node ids across separate parses**
- **Found during:** Task 3
- **Issue:** `_trees()` re-parsed the sources on every call, so the allowed-node ids collected from one parse never matched the literals from another.
- **Fix:** parse once per process with `functools.cache`.
- **Files modified:** tests/unit/test_structural.py
- **Commit:** 0690dd5

**2. [Plan wording] GVN7 case uses a declared `vector(8)` given with a 3-element value**
- The plan's "wrong-dimension vector" first produced `DVL15` (declared dimension differs from the schema); switched to the shape that yields GVN7.

### Other notes

- Tasks 1-3 each have one commit (tests and implementation together), not separate RED and GREEN commits: `tests/conftest.py` imports `Repository`, so a RED commit would have broken collection of the whole suite.
- The tracer gate for Task 1 was satisfied by the Task 1 verify (unit plus integration, all passing) before expansion.
- The driver's own `Datetime.__init__` emits a `utcfromtimestamp` DeprecationWarning (typedb/common/datetime.py:67) on every `UtcDatetime`; it comes from `super().__init__` in `values.py` (Plan 02-02's file). Not changed here; passing `offset_seconds=0, tz_adjust_timestamp=True` to the base class would avoid it but changes the driver-side value type handling and needs its own check.
- `cli/` does not exist in this worktree (02-03 owns it); structural rule (c) already covers `cli/` once it lands.

## Known Stubs

None.

## Threat Flags

None. No new network surface; `test_package_imports_no_network_module` enforces that for STOR-05.

## Self-Check: PASSED

Files verified present: repository.py, queries.py, errors.py, test_repository_guards.py, test_writes.py, test_history.py, test_safe_wire.py, test_structural.py; commits c533e5c, 8b9bfa9, 0690dd5 are ancestors of HEAD.
