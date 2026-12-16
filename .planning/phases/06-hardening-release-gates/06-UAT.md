---
status: testing
phase: 06-hardening-release-gates
source: [06-VERIFICATION.md]
started: 2026-12-16T11:32:11Z
updated: 2026-12-16T11:32:11Z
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

### 2. Decide on WR-02 (purge --export-root/--spool-root replace the default roots)
expected: Either a v0.1.1 tag makes the flags additive (or the runbook is corrected to say they replace the defaults), or the residual is accepted for v0.1.0
result: [pending]

## Summary

total: 2
passed: 0
issues: 0
pending: 2
skipped: 0
blocked: 0

## Gaps
