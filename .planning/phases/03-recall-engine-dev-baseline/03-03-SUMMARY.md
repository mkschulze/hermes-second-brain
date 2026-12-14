---
phase: 03-recall-engine-dev-baseline
plan: 03
subsystem: recall
tags: [recall, rrf, ranking, budget, trace, ports]
requires: []
provides:
  - "core/ports.py: Embedder, NoteSnapshot, NoteReader protocols, NoteDetails"
  - "core/recall.py: RecallConfig, CALIBRATED_FLOORS, RecallRequest, RecalledNote, RecallResult, RecallEngine"
  - "core/rank.py, core/budget.py, core/trace.py"
affects: [03-02, 03-05, 03-08, 03-12, 03-13]
tech-stack:
  added: []
  patterns: ["engine over structural ports, per-call _Run state only", "trace diagnostics gated on trace=True"]
key-files:
  created:
    - src/typedb_brain/core/ports.py
    - src/typedb_brain/core/recall.py
    - src/typedb_brain/core/rank.py
    - src/typedb_brain/core/budget.py
    - src/typedb_brain/core/trace.py
    - tests/unit/test_recall_engine.py
    - tests/unit/test_rank.py
    - tests/unit/test_budget.py
  modified: []
key-decisions:
  - "Budget fill checks fit before the max_notes cap: the 9th fitting note is max_notes, a non-fitting one is budget"
  - "Concept leg is skipped when the vector query returns no row at or above floor_low (no note can become a seed), saving three queries on every miss"
  - "Below-floor and policy-filtered trace entries carry category/final None; details are fetched only for seeds and expansion notes"
status: complete
metrics:
  tasks: 3
  commits: 3
plan_head_before: 04b1e0cfde70672c40eb7c3a7e2f0ab267e32209
plan_head_after: 6380d04f0b8de05a4faf6c92e1db2327f0dcab4f
commits: 3
actuals:
  tokens: 40000
  tasks: 3
  commits: 3
---

# Phase 3 Plan 03: Recall Engine Summary

Pure-Python recall engine over Embedder/NoteReader ports: vector, concept and 1-2 hop expansion legs fused with RRF k=60, clamped recency/staleness/link factors, greedy budget with session and content de-duplication, and a versioned JSON trace; 507 unit tests pass.

## What was built

- Task 1 (`2017c74`): ports, rank, budget, RecallConfig/CALIBRATED_FLOORS and the vector-leg engine with the empty_query, embedder_not_ready, no_seed and TypeError short-circuits.
- Task 2 (`9b90b0d`): concept leg with word-boundary re-check and hub cap, seed gate, expansion with hop decay on the best path, factors.
- Task 3 (`6380d04`): trace (trace_version 1, 4-decimal rounding only in `to_json`), already_injected and duplicate exclusion, trace-only diagnostics, no-state guarantees.

## Deviations from Plan

None in behaviour. Process notes:

- **TDD order:** the pure helper modules (rank, budget, trace) and each task's engine code were written before their tests, so no separate RED commits exist; every task is one commit with its tests. Tests were run and pass.
- **Plan commit ledger:** the ledger file under the shared `.git/worktrees` directory could not be written from the sandbox; `plan_head_before` is the dispatch base commit and `commits` is the actual count on the branch.
- **Interpretation choices** (plan was silent): `RecallRequest` also validates `now` is timezone-aware; the vector leg ranks every seed that has a cosine row (including concept-confirmed notes between floor_low and floor); an expansion-only note's `rrf` in the trace is its decayed base score and `factors.hop` is the decay shown for information (not multiplied twice); `exclusion_reasons` entries the reader does not return are skipped.

## Known Stubs

None.

## Threat Flags

None. The engine exposes no write operation and imports no driver, fastembed or numpy.

## Self-Check: PASSED

- core/ports.py, recall.py, rank.py, budget.py, trace.py and the three test files exist.
- Commits 2017c74, 9b90b0d, 6380d04 are on the branch; `uv run pytest`, `ruff check` and `ruff format --check` exit 0.
