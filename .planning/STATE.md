---
gsd_state_version: "1.0"
milestone: v1.0
status: completed
stopped_at: Milestone v1.0 complete and archived
last_updated: "2026-12-17T00:08:12.934Z"
last_activity: 2026-12-16
last_activity_desc: "Quick task 261216-x2h: released v0.1.1"
state_head: 83e3e0da5b820b5e93b0e631a1c2a88d3bfdba4e
progress:
  total_phases: 6
  completed_phases: 6
  total_plans: 52
  completed_plans: 52
  percent: 100
milestone_name: Second Brain v1
current_phase: 6
---

# Project State

## Project Reference

See: .planning/PROJECT.md (updated 2026-12-16)

**Core value:** Before every model call, Hermes gets the right prior knowledge for the current project. That knowledge is current and approved, never leaks from another project, and never contains a secret.
**Current focus:** Planning next milestone (v0.1.1 cut and v1.0 audit debt are the candidates)

## Current Position

Phase: Milestone v1.0 complete
Plan: —
Status: Awaiting next milestone
Last activity: 2026-12-16 — Released v0.1.1 (quick task 261216-x2h)

## Performance Metrics

**Velocity:**
- Total plans completed: 52
- Average duration: -
- Total execution time: 0.0 hours

**By Phase:**

| Phase | Plans | Total | Avg/Plan |
|-------|-------|-------|----------|
| 1 | 4 | - | - |
| 2 | 6 | - | - |
| 3 | 13 | - | - |
| 4 | 8 | - | - |
| 5 | 10 | - | - |
| 6 | 11 | - | - |

**Recent Trend:**
- Last 5 plans: -
- Trend: -

*Updated after each plan completion*
**Per-Plan Metrics:**

| Plan | Duration | Tasks | Files |
|------|----------|-------|-------|
| Phase 01 P01 | 25min | 3 tasks | 12 files |
| Phase 1 P02 | 20min | 2 tasks | 6 files |
| Phase 01-typedb-infrastructure-driver-facts P03 | 15min | 2 tasks | 5 files |
| Phase 01 P04 | 20min | 3 tasks | 4 files |

## Accumulated Context

### Decisions

Decisions are logged in PROJECT.md Key Decisions table.
Recent decisions affecting current work:

- [Roadmap]: Research build order kept. Its hardening step is merged into the release phase, giving 6 phases. This is above coarse granularity (2-4) because every other boundary is a hard dependency.
- [Roadmap]: Heldout eval (EVAL-03) is a single-use gate in Phase 6. It runs only after the dev result vs threshold, the weakest categories and a predicted pass/fail are reported, and the user confirms.
- [Roadmap]: Recall is built and baselined on fixtures (Phase 3) before Hermes is wired (Phase 4) and before extraction (Phase 5).
- [Phase 01]: Plan commits measured from aeeb694 (config commit), ruff excludes .planning/.gsd/.claude
- [Phase 01]: provision.py: guards before connect, fresh admin driver after rotation, .env via O_EXCL mode 0600, brain user synced on every brain-up
- [Phase 1]: 01-02: --load-brain-env pytest option reads TYPEDB_BRAIN_* from the repo env file in Python; env-var-only default still errors, never skips
- [Phase 01-typedb-infrastructure-driver-facts]: 01-03: bindable_text strips NUL, bindable_key rejects NUL, both reject lone surrogates; threshold_literal limits to finite [-1,1]; threshold and limit cannot be bound (REP257/TQL03)
- [Phase 01]: not{} exclusion stays in TypeQL for the five tested shapes (64-300 links, after 1.5 s stats wait); any new shape needs its own regression test; Python set logic is the fallback
- [Phase 01]: Writer retries STC2 only; CNT9 key violations are not retryable

### Pending Todos

None yet.

### Blockers/Concerns

- [Phase 6]: A stray empty test database `test_eval0530b8f2a37a` is left on the brain server from an aborted orchestrator run (no test failed on it). Drop it via the project driver when convenient.
- [Phase 6]: Heldout plaintext exists only at ~/.local/share/typedb_brain/heldout/heldout-v1.jsonl (no backup; loss means re-authoring v2). Dev recall weaknesses to watch: injected-irrelevant 0.84, near-domain negative leak 5/7, paraphrase hit@5 0.57.
- [Roadmap]: Phase 2 criterion 3 says NUL is stored "byte-exact"; the locked behaviour strips NUL from text and rejects it in keys — reword when convenient.
- [Phase 1]: TypeDB vectors exist only on unmerged PR #8014 (rc0/rc1). Re-run the Phase 1 suite on every RC bump (procedure in docs/driver-facts.md); also re-check the "Invalid credential" text match in provision._login (review IN-04).
- [v0.1.1]: Released 2026-12-16 as tag v0.1.1 (a284c8f, rehearsed). Still open: review info findings IN-01..IN-04, IN-06..IN-08; security residuals R-1 (mask_preview whitespace + casefold) and R-2 (repeat heldout after a failed/killed run). TaxOn moves its pin with `--force --ref` when ready.
- [Deploy]: schema v3 — export, then `brain migrate <slug>` on every existing project database before using the Phase 5 plugin (memory stays off with a notice until then).

### Quick Tasks Completed

| # | Description | Date | Commit | Directory |
|---|-------------|------|--------|-----------|
| 261216-x2h | Cut release v0.1.1 (rehearsed, tagged a284c8f) | 2026-12-16 | a284c8f | [261216-x2h-cut-release-v0-1-1](./quick/261216-x2h-cut-release-v0-1-1/) |
| 2 | README install instructions from public GitHub repo | 2026-12-17 | 109862c | — |
| 3 | Public README: banner, badges, informal rewrite | 2026-12-17 | cf51530 | — |
| 4 | License under Apache-2.0 | 2026-12-17 | f9de8a2 | — |
| 5 | Release v0.1.2 (Apache-2.0) and point README at it | 2026-12-17 | 3986ae7 | — |
| 6 | README: using the brain day to day | 2026-12-17 | a77a75f | — |
| 261217-1jf | Release v0.1.3: extraction follows the main route model (Codex fix) | 2026-12-17 | 83e3e0d | [261217-1jf-release-v0-1-3-extraction-follows-the-ma](./quick/261217-1jf-release-v0-1-3-extraction-follows-the-ma/) |

## Deferred Items

Items acknowledged and deferred at milestone close, most recent first:

| Category | Item | Status | Deferred At | Milestone |
|----------|------|--------|-------------|-----------|
| deferred_items | 03/deferred-items.md: test_safe_wire leak check trips on worktree directory names | acknowledged | 2026-12-16 | v1.0 |
| deferred_items | 03/deferred-items.md: post-merge unit flake (wave 3), timing-sensitive test | acknowledged | 2026-12-16 | v1.0 |
| deferred_items | 04/deferred-items.md: F-A recall stall on stopped TypeDB, F-B writer resume delay, rehearsal re-run (done in Phase 6) | acknowledged | 2026-12-16 | v1.0 |
| deferred_items | 05/deferred-items.md: residuals R-A..R-I, WR-08, rehearsal cleanup race | acknowledged | 2026-12-16 | v1.0 |

## Session Continuity

Last session: 2026-12-16
Stopped at: Milestone v1.0 complete and archived; next: /gsd-new-milestone
Resume file: None

## Operator Next Steps

- Start the next milestone with /gsd-new-milestone
