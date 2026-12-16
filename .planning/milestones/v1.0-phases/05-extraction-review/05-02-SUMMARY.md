---
phase: 05-extraction-review
plan: 02
subsystem: storage
tags: [typedb, migration, extraction, retraction, repository]
requires: []
provides:
  - schema v3 (migration 0003_extraction)
  - Repository.commit / mark_batch / retract
  - core.extraction_model (CommitPlan and parts, GraphPort)
affects: [05-05, 05-06, 05-10]
tech-stack:
  added: []
  patterns: [one-transaction commit with done marker, given-row writes, define-only migration]
key-files:
  created:
    - src/typedb_brain/adapters/typedb/schema/0003_extraction.tql
    - src/typedb_brain/core/extraction_model.py
    - tests/integration/test_extraction_store.py
  modified:
    - src/typedb_brain/core/identifiers.py
    - src/typedb_brain/adapters/typedb/queries.py
    - src/typedb_brain/adapters/typedb/repository.py
    - tests/unit/test_structural.py
    - tests/unit/test_migrations.py
    - tests/integration/test_migrate.py
    - tests/integration/test_recall_policy.py
decisions:
  - "mark_batch refuses state done (ValueError): done is written only by commit(), inside the notes transaction (R-1)"
  - "commit() validates and builds every statement before opening the transaction, so a bad plan raises before any write"
  - "Without a batch, commit() returns True when any part was new (replay of a batch-less plan returns False)"
metrics:
  duration: ~1h
  completed: 2026-12-15
status: complete
actuals:
  tokens: 11000
  tasks: 2
  commits: 2
plan_head_before: 86278b50cf1b123db253861379ed360413ecc5c4
plan_head_after: fead337d15b4d9998e3aba9eb960740138f939fa
---

# Phase 5 Plan 02: Extraction store Summary

Schema v3 with persisted extraction batches and evidence roles, a one-transaction `Repository.commit` that writes a whole extraction plan together with its done marker (a replay writes nothing), and retraction that redacts for users and only excludes from recall for MEMORY.md removals.

## What was built

- **0003_extraction.tql** (define-only, additive): `extraction_batch` (key `batch_key`, `extraction_state` pending/done/failed, `extraction_attempts`, `extraction_version`, `recorded_at`, `message_key` 0..), relation `batch_session`, `session plays batch_session:session`, `derivation owns evidence_role` (user/assistant/tool). `SCHEMA_VERSION` is 3; v1 migrates through [2, 3], v2 through [3].
- **core/extraction_model.py**: the frozen plan dataclasses, `BatchState`, `Neighbour`, `GraphPort` exactly as listed in the plan. `EvidenceRole` and `ExtractionState` added to core/identifiers.py.
- **queries.py**: `INSERT_BATCH`, `SET_BATCH_STATE`, `ADD_BATCH_KEY`, `BATCH_EXISTS`, `BATCH_DONE`, `RETRACT_CONTENT`, `DROP_EMBEDDING`; `insert_derivation(..., with_role=False)`.
- **repository.py**: add_note, add_mention, _pair, add_derivation, record_review bodies factored into module helpers shared with `commit`; new `commit`, `mark_batch`, `retract`, `RETRACTED_CONTENT`, `add_derivation(evidence_role=)`.

## Exact TypeQL accepted by rc1 (verified against the live test server)

```
SET_BATCH_STATE:
given $b: string, $st: string, $at: integer;
match $x isa extraction_batch, has batch_key == $b;
update $x has extraction_state == $st; update $x has extraction_attempts == $at;

DROP_EMBEDDING:
given $i: string;
match $n isa note, has note_id == $i, has embedding $e;
delete has $e of $n;

RETRACT_CONTENT:
given $i: string, $p: string;
match $n isa note, has note_id == $i;
update $n has content == $p;
```

## Verification

- Worktree unit tier: `uv run pytest -q` 708 passed; ruff check and format clean.
- The integration tier also ran from this worktree (conftest falls back to the main checkout's env file, `--load-brain-env`, test_ databases on 127.0.0.1:1760): `tests/integration/test_extraction_store.py`, `test_migrate.py`, `test_recall_policy.py` all pass. Full integration run: 219 passed, 1 xfailed (typedb#8061); the only failures were the known worktree-only `test_driver_errors_leak_nothing[CNT9]` and `[GVN7]`.
- Soft retraction asserts all three facts: raw `vector_unfiltered` still finds the note with content unchanged, `vector_candidates` and `is_recallable` do not.

## Deviations from Plan

**1. [Rule 3 - Blocking] Hard-coded schema version in a Phase 3 test**
- **Found during:** full integration run
- **Issue:** `tests/integration/test_recall_policy.py::test_create_project_db_reaches_schema_2_with_policy` asserted `SCHEMA_VERSION == 2`; migration 0003 breaks it by design.
- **Fix:** renamed to `..._reaches_the_current_schema_with_policy`, compares against `SCHEMA_VERSION`.
- **Files modified:** tests/integration/test_recall_policy.py
- **Commit:** f384719

Also: the post-merge integration gate named in the plan was runnable here, so it was run; the orchestrator should still re-run it after merge. The per-commit sentinel/ledger files in the shared git dir were not written (the sandbox refuses git-dir writes from this worktree); `commits`/`plan_head_*` above come from `git rev-list --count 86278b5..HEAD` (2 task commits).

## Known Stubs

None.

## Threat Flags

None. All new write queries take values through given rows; `test_commit_sends_no_value_in_query_text` spies the wire (T-05-05); retraction is one transaction and verified against recall (T-05-06); add_note on a retracted id returns False (T-05-07); v1/v2 upgrades keep every count (T-05-09); a done batch writes nothing and mark_batch never downgrades it (T-05-10).

## User step after merge

Run `brain migrate <slug>` on each existing project database; until then the plugin keeps memory off with its schema notice.

## Self-Check: PASSED

Files exist (0003_extraction.tql, extraction_model.py, test_extraction_store.py); commits f384719 and fead337 are in HEAD.
