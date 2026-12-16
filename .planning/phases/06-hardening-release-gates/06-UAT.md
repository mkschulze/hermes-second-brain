---
status: testing
phase: 06-hardening-release-gates
source: [06-VERIFICATION.md]
started: 2026-12-16T11:32:11Z
updated: 2026-12-16T13:31:02Z
prev_updated: 2026-12-16T11:32:11Z
---

## Current Test

number: 1
name: EVAL-05 daily-driver period on the tagged release v0.1.0
expected: |
  In later sessions, facts, decisions and preferences from earlier sessions are recalled correctly, current (not superseded), never from another project, and turns are as fast as without memory
awaiting: user response

## Tests

### 1. EVAL-05 daily-driver period on the tagged release v0.1.0
Install the tagged release (README command, --ref cc584a9e6b5707c3df9a18478e61862729edbb54), run brain export then brain migrate on each existing project, set memory.project and TYPEDB_BRAIN_*, and use Hermes for real work over several days.
expected: In later sessions, facts, decisions and preferences from earlier sessions are recalled correctly, current (not superseded), never from another project, and turns are as fast as without memory
result: [pending]

### 2. Decide when to cut v0.1.1 and accept the fail-closed latch
main carries the code-review fixes WR-01..WR-06 beyond the v0.1.0 tag (spool separators, purge root flags documented as replacing defaults + warning, fail-closed latch on a slug-changing re-initialize, heldout dirty-tree provenance). A re-initialize that loses or changes memory.project now turns memory off until Hermes restarts (IN-07).
expected: Either cut v0.1.1 (rehearsal at the new HEAD, then tag) before or after the daily-driver period, and accept or reject the latch behaviour
result: [pending]

## Summary

total: 2
passed: 0
issues: 0
pending: 2
skipped: 0
blocked: 0

## Gaps
