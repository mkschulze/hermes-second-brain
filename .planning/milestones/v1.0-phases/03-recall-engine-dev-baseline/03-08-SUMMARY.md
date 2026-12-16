---
phase: 03-recall-engine-dev-baseline
plan: 08
subsystem: recall
tags: [typedb, typeql, recall, concept-leg, expansion, trace]
requires:
  - phase: 03-05
    provides: RecallReader snapshot with empty concept/neighbour/exclusion stubs
provides:
  - real concepts_in, mention_counts, concept_notes, note_concepts, neighbours, exclusion_reasons on TypeDB
  - shape regression tests after the 1.5 s statistics wait
  - RC-bump runbook entry for the policy-mirror and recall-shape tests
affects: [03-10, 03-13]
tech-stack:
  added: []
  patterns: [reverse contains for concept matching, counting and self/supersession dropping in Python, trace-only diagnostics]
key-files:
  created: []
  modified:
    - src/typedb_brain/adapters/typedb/queries.py
    - src/typedb_brain/adapters/typedb/recall_read.py
    - tests/integration/test_recall_shapes.py
    - docs/runbooks/rc-bump.md
    - tests/unit/test_runbook.py
key-decisions:
  - "Mention counts are counted in Python from one row per mention (no reduce under given rows); exact, and hub concepts above the cap still return correct counts"
  - "exclusion_reasons derives candidate from the note kind (details) plus no accepted review; precedence retracted, rejected, superseded (smallest newer id), candidate"
status: complete
commits: 2
plan_head_before: 278d10d68592cb67e44caa2ae8f98592927a8a70
plan_head_after: 03edac18c0d083a10a4771dd32f85f9e1b9814fa
actuals:
  tokens: 9000
  tasks: 2
  commits: 2
---

# Phase 3 Plan 08: Concept leg, expansion and trace diagnostics on TypeDB Summary

**All three recall legs and the trace exclusion reasons now run against a real TypeDB project through `brain recall --trace`, with every read shape proven exact and duplicate-free before and after the 1.5 s statistics wait.**

## Accomplishments

- queries.py: `CONCEPTS_IN_TEXT` (reverse contains, bound text), `CONCEPT_MENTION_COUNTS`, `CONCEPT_NOTES`, `NOTE_CONCEPTS`, `NEIGHBOURS`, `EXCLUDED_RETRACTED`, `EXCLUDED_REVIEW`, `EXCLUDED_SUPERSEDED_BY`. No like, or or not{}; is_recallable on every concept and neighbour note, is_approved on the newer note of a supersession.
- recall_read.py: the six stub methods are real, inside the snapshot's single READ transaction; values only through given rows (bindable_text / bindable_key); supersession labels and self dropped in Python; empty inputs make no query.
- tests/integration/test_recall_shapes.py: end-to-end trace test (seed with vector + concept legs, linked note with expansion hop 1 via the seed, unreviewed preference absent), shape test on a fixture with 70 each of superseded, rejected and retracted notes, a 25-mention hub and link chains (exact sets after commit and after 1.5 s, including S1 with is_recallable at floor 0.0), exclusion-reasons test (precedence, accepted preference not excluded), and the D-17 test (counting wrapper shows exclusion_reasons is never called without --trace; trace shows filtered:candidate).
- docs/runbooks/rc-bump.md step 6 names test_recall_policy.py and test_recall_shapes.py as must-pass with roll back on failure; test_runbook.py asserts both after "docker compose down".

## Task Commits

1. Task 1 (tracer): `bbad8f1` concept leg, expansion and exclusion reads on TypeDB
2. Task 2: `03edac1` trace exclusion-reason tests and runbook entry

## Deviations from Plan

- **Task split:** the EXCLUDED_* queries and `exclusion_reasons` landed in the Task 1 commit (written together with the reader); Task 2 holds their tests, the D-17 test and the runbook. No behaviour difference.
- **TDD:** tests were written after the implementation in the same task (RED commit not separate); the tests were run and corrected (two wrong expectations in my fixture, e.g. a non-recallable seed legitimately has recallable neighbours) before commit.
- **Mention counts** use one row per mention counted in Python instead of `reduce ... groupby` (plan interfaces suggested reduce). Exact counts, no semantics difference; avoids reduce-under-given edge cases.

## Verification

- `uv run pytest -q`: 599 passed.
- `uv run pytest --load-brain-env -m integration -rA`: 188 passed, 1 xfailed (#8061 canary), 2 failed: `test_safe_wire.py::test_driver_errors_leak_nothing[CNT9]` and `[GVN7]`, the known worktree-path artifact (4-gram match in the `agent-...` path); no other failure.
- `ruff check .` and `ruff format --check .` clean. `scripts/brain-up` not run (container already up, per instructions).

## Known Stubs

None.

## Threat Flags

None.

## Self-Check: PASSED
