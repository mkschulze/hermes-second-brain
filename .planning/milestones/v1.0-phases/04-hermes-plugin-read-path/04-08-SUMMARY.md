---
phase: 04-hermes-plugin-read-path
plan: 08
subsystem: hermes-plugin
tags: [hermes, e2e, resilience, latency, circuit-breaker, outage]
requires:
  - phase: 04-05
    provides: E2E harness (AgentRun, agent_run, forwarder, e2e_project, episodes)
  - phase: 04-02
    provides: tests/tcp_forwarder.py (stop/start/hang)
provides:
  - E2E proof of turn latency, stopped-TypeDB and hung-TypeDB behaviour in a real Hermes AIAgent (PLUG-02, PLUG-03, RECL-01)
affects: [04-06]
actuals:
  tokens: 6000
  tasks: 2
  commits: 1
plan_head_before: 99152cc338eede9380a1839295d1e27b372c1caa
plan_head_after: 26afdb2
tech-stack:
  added: []
  patterns:
    - "recovery is proven with a note no earlier turn recalled, because R-2 suppresses already-injected notes for the whole session"
key-files:
  created:
    - tests/hermes_e2e/test_resilience.py
  modified: []
key-decisions:
  - "Recovery signal is a third seeded note (billing region), not note B"
  - "First down turn after stop() is allowed one deadline stall (R-5); the following down turn must stay at baseline + 0.5 s"
  - "Episode drain after a restart is polled for up to 90 s because the writer needs about 30 s"
requirements-completed: [PLUG-02, PLUG-03, RECL-01]
status: complete
---

# Phase 4 Plan 08: Resilience E2E Summary

Three E2E scenarios in a real Hermes v1.0.2 AIAgent: memory adds no turn latency, a stopped TypeDB yields no recall and no exception and everything resumes after the restart, and a hung TypeDB costs one 1.5 s deadline stall per cool-off window and then recovers.

## What was built

`tests/hermes_e2e/test_resilience.py` (outages only through the in-process forwarder; no docker/compose reference):

- `test_memory_adds_no_turn_latency`: memory-off vs memory-on, three turns each, median(on) <= median(off) + 0.5 s. Passes (about 4 s).
- `test_stopped_typedb_costs_nothing_and_everything_resumes`: turn 1 recalls, `forwarder.stop()`, two down turns (no recall, "FIXTURE REPLY"), `forwarder.start()` plus cool-off, next turn recalls the unseen note, all four episodes stored for the session.
- `test_hung_typedb_stalls_once_per_cooloff_window_then_recovers`: `forwarder.hang()`, first turn waits the deadline (>= 1.4 s, <= baseline + 2.0 s), two further turns inside the 5 s cool-off at baseline + 0.5 s with no recall, restore, next turn recalls the unseen note.

## Verification

- `uv run pytest --load-brain-env -m hermes_e2e -q tests/hermes_e2e`: 7 passed (62 s), repeated 3 times for the resilience file with identical results.
- `uv run pytest -q`: 706 passed; `-m hermes`: 128 passed; ruff check and format clean.
- `-m integration`: 211 passed, 2 failed (`test_safe_wire` CNT9 and GVN7, the known worktree-path artifact already recorded in 04-05), 1 xfailed.
- `docker ps` for `hermes-brain-typedb`: "Up 35 hours (healthy)" before and after; nothing restarted it.

## Deviations from Plan

**1. [Rule 1 - Plan assertion] Recovery signal is not note B**
- **Found during:** Task 1. The deploy question recalls both seeded notes (recall_count 2), so R-2 suppresses B for the rest of the session and the plan's "turn 4 injects note B" can never pass.
- **Fix:** the tests seed a third note (billing region, `recovery_note` fixture, written into the test's own `test_` database) that the deploy question does not reach; the recovery turn asks about it.

**2. [Rule 1 - Plan assertion] First turn after a stop can stall one deadline**
- **Issue:** the plan asserts every down turn <= baseline + 0.5 s. Measured with an in-process probe (driver 3.16.0rc0): a call on an already-open connection after the server went away waits the full 2.0 s request timeout, while a new connection is refused in 1 ms. In the agent loop the first down turn took 1.53 s in 2 of 3 runs (baseline 0.25 s); the other 1 of 3 was 0.01 s.
- **Fix:** the first down turn is bounded by baseline + 1.5 s + 0.5 s (the R-5 bounded stall); the second down turn stays at baseline + 0.5 s. "No recall while down" is unchanged. This is a comment-documented margin with the measured numbers, not a silent widening.

**3. [Rule 1 - Plan assertion] Queued episodes take about 30 s to appear**
- **Issue:** after the restart the writer needs about 30 s to store turns 2 and 3 (and turn 4); a probe of consecutive writes against the stopped forwarder fails in 2 s each, so the 30 s is not the driver's request timeout alone. The agent loop never waits for it.
- **Fix:** the episode poll allows 90 s (typically 29 to 33 s); the four-episode assertion is not weakened. Turn 1's episode is awaited before `stop()` so the scenario is "turns queued while down", not "write cut mid-flight".

**4. Tasks 1 and 2 share one file** and were committed together (26afdb2), as in 04-05.

## Findings for follow-up (product, not fixed here: outside this plan's file)

- **F-A (04-03, R-5 wording):** a stopped TypeDB is not always free. The first recall after the stop, on a driver connection that was open, waits up to the 1.5 s deadline (then the breaker opens). It is within the amended "bounded stall" criterion 4 but not within the "stopped adds ~no latency" sentence; consider dropping the Backend (or the driver) when the forwarder-side close is detected, or note the sentence as "at most one stall".
- **F-B (04-03/04-04):** the writer takes about 30 s to resume after an outage while the recall path recovers in about 1.5 s. Suspected cause is the Backend shared by the recall and writer threads (the abandoned recall's `_drop_backend` closes the driver while the writer is mid-call), not verified. Episodes are never lost (the test proves all four land), but the lag lengthens the window in which `shutdown()` (2 s join) could leave turns unstored.

## Known Stubs

None.

## Threat Flags

None. Only the in-process forwarder was stopped or hung; the container was never touched; HOME and HERMES_HOME stay under tmp_path (Plan 04-05 harness unchanged); the new note is written to the test's own `test_` database.

## Self-Check: PASSED

- tests/hermes_e2e/test_resilience.py present; commit 26afdb2 is an ancestor of HEAD.
