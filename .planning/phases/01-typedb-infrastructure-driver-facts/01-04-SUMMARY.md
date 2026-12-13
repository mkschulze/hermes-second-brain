---
phase: 01-typedb-infrastructure-driver-facts
plan: 04
subsystem: testing
tags: [typedb, concurrency, negation, driver-facts, docs]

requires:
  - phase: 01-02
    provides: "scratch/driver fixtures, --load-brain-env"
  - phase: 01-03
    provides: "threshold_literal, F1-F11 tests"
provides:
  - "tests/integration/test_transactions.py: F17-F21 (shared driver, STC2 vs CNT9, database management)"
  - "tests/integration/test_negation_shapes.py: F12-F14 shapes at 64-300 links, F15 #8061 strict-xfail canary"
  - "docs/driver-facts.md: F1-F24 with proving test ids, open-question outcomes, NUL handling, RC-bump procedure"
affects: [phase-02, phase-03, phase-04]

actuals:
  tokens: 14000
  tasks: 3
  commits: 3

tech-stack:
  added: []
  patterns:
    - "Racing commits: two write transactions meet at a Barrier, then commit; loser error asserted by code (STC2)"
    - "Shape tests compare against Python-computed expected id sets before and after a 1.5 s statistics wait"

key-files:
  created:
    - tests/integration/test_transactions.py
    - tests/integration/test_negation_shapes.py
    - docs/driver-facts.md
  modified:
    - .planning/PROJECT.md

key-decisions:
  - "not{} exclusion may stay in TypeQL for the five tested shapes (plain, RECL-03, positive-or, fn_call, fn_join); any new shape needs its own regression test; Python set logic is the named fallback"
  - "Writer wrapper retries STC2 only; CNT9 is a real key violation"

requirements-completed: [INFR-02]

duration: ~20min
completed: 2026-12-13
status: complete
plan_head_before: f0c9769f716d76e8bb2d0880b0261f59bf5ce0c6
plan_head_after: 02fa75f4806e21099e12dbbd6689fd5512107302
---

# Phase 1 Plan 04: Concurrency, exclusion shapes and the driver-facts record Summary

**Shared-driver concurrency and conflict semantics (STC2 retryable, CNT9 not), five `not{}` exclusion shapes exact at 64-300 links before and after the statistics wait, the #8061 canary as strict xfail, and the committed `docs/driver-facts.md` that Phases 2-3 build on.**

## Accomplishments

- F17: 8 readers + 1 writer on one `Driver`, no errors, every search returns 10 rows, 530 notes.
- F18-F20: losing concurrent commit fails with `[STC2]`, retried `put` keeps one concept; duplicate key after commit is `[CNT9]`; disjoint inserts both commit; same-attribute update conflicts with STC2.
- F21: `databases.create` on an existing name returns `None`; missing database raises `[SRV3]`.
- F12-F14 (open question 2): plain, RECL-03, positive-or, `fn_call`, `fn_join` return exactly the expected ids, no duplicates, at 64/100/200/300 links, after commit and after `time.sleep(1.5)`.
- F15: `test_8061_canary_negation_over_65_instances` XFAILs (strict, `raises=AssertionError`) on rc1, as expected.
- `docs/driver-facts.md` has 24 fact rows, 25 distinct cited test ids (all collected), both open-question outcomes, the NUL section ROADMAP criterion 2 points to, the user/permission model and the RC-bump procedure. PROJECT.md lines 33, 53, 87, 91 corrected.

## Final run

- `uv run pytest`: 54 passed, 49 deselected.
- `uv run pytest --load-brain-env -m integration -rA`: **48 passed, 1 xfailed** (no XPASS, no skips, no errors).
- ruff check and format clean. Negative grep for `isa actor|usage (` over tests/ and src/: absent.
- Latency (Pitfall 10 input for Phase 3): slowest single query per size was 22 ms (64 links), 15 ms (100), 33 ms (200), 64 ms (300). None exceeded 1 s, so no cold-query latency flag.

## Task Commits

1. Task 1: `df54c14` test(01-04): shared-driver concurrency and conflict facts F17-F21
2. Task 2: `c5669ed` test(01-04): not{} exclusion shapes at 64-300 links and #8061 canary
3. Task 3: `02fa75f` docs(01-04): driver facts F1-F24 record and PROJECT.md binding corrections

## Deviations from Plan

**1. [Verification substitution]** `uv run --env-file .env pytest` replaced by `uv run pytest --load-brain-env` in all verify steps (orchestrator note: the secret-read hook blocks commands naming the env file). `scripts/brain-up` was not re-run because the container was already healthy; every integration run connected and passed.

**2. [Rule 1 - Bug, in my own test code]** Two first-draft errors fixed before commit: a `reduce $c = count` variable clash with `$c` in the match (REP48), and `str.format` choking on TypeQL braces in the shape queries (switched to a `THR` placeholder replace). No behaviour of the server was involved.

**3. [Documentation gap] #8063 query text is a reconstruction.** The plan asks to quote the query verbatim from RESEARCH. RESEARCH preserves only the added fragment (`$a isa actor; usage (user: $a, used: $t);` before the negation), not the full query or the actor/usage schema. docs/driver-facts.md says so and shows the reconstruction; it was not executed.

**4. [Minor] Racing helper** takes the `Barrier` as an argument instead of a function attribute; F22 and F23 rows are research-only as planned.

## Known Stubs

None.

## Threat Flags

None. T-01-14 (#8063 text-only in docs, guard grep clean, no xfail for it), T-01-15 (shapes asserted against Python sets, canary strict), T-01-16 (STC2 vs CNT9 pinned) mitigated. All scratch databases `test_`-prefixed via the fixture; the brain container was not paused, killed or restarted.

## Self-Check: PASSED

Files exist: tests/integration/test_transactions.py, tests/integration/test_negation_shapes.py, docs/driver-facts.md. Commits df54c14, c5669ed, 02fa75f are ancestors of HEAD.
