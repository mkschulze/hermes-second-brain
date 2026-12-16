---
phase: 06-hardening-release-gates
plan: 01
subsystem: plugin-writer
tags: [typedb, hermes-memory-provider, last_used_at, writer-thread, hardening]
requires:
  - phase: 05-extraction-review
    provides: single writer thread, extraction hooks, spool
provides:
  - "Repository.touch_last_used_many / Backend.touch_last_used_many (one write transaction, chunks of 200)"
  - "provider recall-time map flushed by the writer (flush_s, default 600 s, and at shutdown)"
  - "bounded CXN39 retry on an opened write Backend (write_timeout drop)"
  - "guarded sync_turn, budgeted shutdown capture drain, _ctx rechecks"
affects: [06-05 fault drills, 06-eval volume run]
actuals:
  tokens: 5750
  tasks: 2
  commits: 4
  note: "tokens = chars/4 over the realized diff (23003 chars)"
plan_head_before: 86591ee4b70fcdd63d8ee1aef20fe04271497c96
plan_head_after: 158eb34b4ffb79ae5b2f6af617a25ea5fced1bb4
commits: 4
tech-stack:
  added: []
  patterns:
    - "recall path records, writer thread flushes (no TypeDB write from prefetch)"
    - "failed flush merges back under a size cap, newer time wins"
key-files:
  created:
    - tests/hermes_contract/test_last_used.py
  modified:
    - src/typedb_brain/adapters/typedb/repository.py
    - src/typedb_brain/backend.py
    - src/typedb_brain/hermes_plugin.py
    - tests/fake_graph.py
    - tests/hermes_contract/fakes.py
    - tests/hermes_contract/test_sync_turn.py
    - tests/hermes_contract/test_extraction_hooks.py
    - tests/integration/test_writes.py
key-decisions:
  - "flush default 600 s (D-18); _MAX_USED = 10_000, _MAX_TIMEOUTS = 3, _CAPTURE_DRAIN_S = 2.0"
  - "the writer's queue.Empty branch flushes normally, or forced (inside the final-drain budget) when stopping, instead of a regular flush followed by a forced one"
requirements-completed: [EVAL-09, EVAL-04]
coverage:
  - id: D1
    description: "last_used_at batching: recall only records; the writer flushes at most one write per note per interval and at shutdown; failed flush keeps entries"
    requirement: EVAL-09
    verification:
      - kind: unit
        ref: "tests/hermes_contract/test_last_used.py (6 cases)"
        status: pass
      - kind: integration
        ref: "tests/integration/test_writes.py#test_touch_last_used_many_updates_each_note_in_one_write, #test_touch_last_used_many_splits_into_chunks (run locally against the rc1 server on 1760, test_ database)"
        status: pass
    human_judgment: false
  - id: D2
    description: "writer and hook hardening: CXN39 drop after 3 attempts, guarded sync_turn, budgeted capture drain, _ctx rechecks"
    requirement: EVAL-04
    verification:
      - kind: unit
        ref: "tests/hermes_contract/test_sync_turn.py (CXN39, non_str cases), tests/hermes_contract/test_extraction_hooks.py (drain budget, _ctx)"
        status: pass
    human_judgment: false
duration: 25min
completed: 2026-12-16
status: complete
---

# Phase 6 Plan 01: Batched last_used_at and writer hardening Summary

**Recalled notes get `last_used_at` written by the single writer thread at most once per note per 10-minute interval (and at shutdown) through one multi-row TypeDB transaction, and a write that keeps timing out on a healthy connection is dropped after 3 attempts instead of blocking the queue.**

## Performance

- **Duration:** about 25 min
- **Tasks:** 2 (Task 1 tracer, Task 2 auto; both TDD with a RED commit first)
- **Files modified:** 9 (1 created)

## Accomplishments

- `Repository.touch_last_used_many(items)` / `Backend.touch_last_used_many(items)`: rows built like `touch_last_used`, chunks of `_TOUCH_CHUNK = 200` inside one `_write`, empty mapping returns 0 without a transaction (QEX23), unknown ids update nothing.
- Provider: `flush_s` keyword, `_used` map (insertion order = recency, capped at 10,000), `_note_used` called from `prefetch` (primary context with a writer only, no backend call), `_flush_used` on the writer thread (interval, after each item, and a forced final flush inside the `_final_by` budget). A failed flush drops the write Backend and merges its entries back, the newer time winning.
- H-1: an opened write Backend that returns CXN39 three times drops the turn (`write_timeout`); open failures keep the unbounded outage retry.
- H-7: `sync_turn` body moved to `_store_turn` behind a `try/except` (logs the code only); `_drain_captures(deadline=...)` with `_CAPTURE_DRAIN_S = 2.0` at shutdown.
- H-6: `_enqueue_pending` and `_extract_one` return unless `self._ctx == "primary"`.

## Task Commits

1. **Task 1: batched last_used_at** - `723c02d` (test, RED), `ad74a3e` (feat, GREEN)
2. **Task 2: writer and hook hardening** - `a9cfb65` (test, RED), `158eb34` (feat, GREEN)

## Verification

- `uv run pytest -q`: 1018 passed. `uv run pytest -m hermes -q tests/hermes_contract`: 321 passed. `uv run ruff check .` and `uv run ruff format --check .`: clean.
- `uv run pytest --load-brain-env -m integration -q tests/integration/test_writes.py tests/integration/test_history.py`: 24 passed against the rc1 server (test_-prefixed databases only). The orchestrator still runs the POST-MERGE gate in the main checkout.
- Acceptance greps: `def touch_last_used_many` 1 in repository.py and 1 in backend.py; `_note_used` 2; `write_timeout` 1; `_CAPTURE_DRAIN_S` 2; `-k "CXN39 or timeout or non_str"` 3 passed.

## Decisions Made

- The writer's Empty branch calls `_flush_final()` when stopping and `_flush_used()` otherwise, so a stopping writer makes one flush attempt, not two.
- Chunking is tested by monkeypatching `_TOUCH_CHUNK = 1` in an integration case rather than seeding 200+ notes.

## Deviations from Plan

None - plan executed exactly as written. RED notes: the `test_last_used.py` cases failed in the `make` fixture (unknown `flush_s` keyword) and the drain-budget case on the missing `deadline` keyword, rather than on a behavioral assertion; the plan is `type: execute`, so the RED classifier gate was not run. The CXN39-while-opening case passed before the change by design (it pins unchanged behavior).

## Issues Encountered

None.

## Known Stubs

None.

## Behavior notes for later plans

- The CXN39 drop applies to every writer item (episodes and extraction commits alike): an extraction commit that times out three times on an open connection is dropped and counted `write_timeout`, as the plan accepts (Research A4).
- `ruff format` reformatted `tests/fake_graph.py` after its RED commit; the formatting landed in the Task 1 GREEN commit.

## Next Phase Readiness

Plan 06-05 fault drills can measure the final writer. `FakeGraph.touches` / `touch_error` and the `GRAPH_CALLS` entry are available to later contract tests.

## Self-Check: PASSED

- Created/modified files present; commits `723c02d`, `ad74a3e`, `a9cfb65`, `158eb34` are ancestors of HEAD.
