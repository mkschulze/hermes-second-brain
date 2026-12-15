---
gsd_state_version: "1.0"
milestone: v1.0
milestone_name: Second Brain v1
current_phase: 5
current_phase_name: Extraction & Review
status: executing
stopped_at: Phase 4 complete, ready to plan Phase 05
last_updated: "2026-12-15T19:53:09.720Z"
last_activity: 2026-12-15
last_activity_desc: Phase 4 complete, transitioned to Phase 05
state_head: effe22407a105054ddb8549d2941de3c7308ec4b
progress:
  total_phases: 6
  completed_phases: 4
  total_plans: 41
  completed_plans: 31
  percent: 67
---

# Project State

## Project Reference

See: .planning/PROJECT.md (updated 2026-12-13)

**Core value:** Before every model call, Hermes gets the right prior knowledge for the current project. That knowledge is current and approved, never leaks from another project, and never contains a secret.
**Current focus:** Phase 5 — Extraction & Review

## Current Position

Phase: 5 (Extraction & Review) — READY TO EXECUTE
Plan: Not started
Status: Ready to execute
Last activity: 2026-12-15 — Phase 4 complete, transitioned to Phase 05

Progress: [███████░░░] 67%

## Performance Metrics

**Velocity:**
- Total plans completed: 31
- Average duration: -
- Total execution time: 0.0 hours

**By Phase:**

| Phase | Plans | Total | Avg/Plan |
|-------|-------|-------|----------|
| 1 | 4 | - | - |
| 2 | 6 | - | - |
| 3 | 13 | - | - |
| 4 | 8 | - | - |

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

- [Phase 5]: Extractor input must go through `ensure_clean`/`SecretFilter` (embedder input done in Phase 3). Before the extractor writes concept names: fold before cleaning (`canon_concept()` before `SecretFilter.clean`; 03-SECURITY AR-04).
- [Phase 6]: Heldout plaintext exists only at ~/.local/share/typedb_brain/heldout/heldout-v1.jsonl (no backup; loss means re-authoring v2). Dev recall weaknesses to watch: injected-irrelevant 0.84, near-domain negative leak 5/7, paraphrase hit@5 0.57.
- [Roadmap]: Phase 2 criterion 3 says NUL is stored "byte-exact"; the locked behaviour strips NUL from text and rejects it in keys — reword when convenient.
- [Phase 1]: TypeDB vectors exist only on unmerged PR #8014 (rc0/rc1). Re-run the Phase 1 suite on every RC bump (procedure in docs/driver-facts.md); also re-check the "Invalid credential" text match in provision._login (review IN-04).
- [Phase 5]: Hermes LLM access for extraction is unverified (OAuth-only profiles may leave no API key).
- [Phase 5]: extraction from `messages` must drop `api_content` and strip fences first (Phase 4 research Pitfall 2).
- [Phase 5]: Phase 5 touches the provider hooks: make `initialize()` idempotent / gate `sync_turn` on `_ctx == "primary"` (04-SECURITY follow-up 2, IN-06). Agent tools reuse the read Backend role; never share a Backend across roles (04-REVIEW CR-01).
- [Phase 6]: Writer: a turn whose write always times out (`CXN39`) blocks the queue head (IN-09); e2e scratch `.env` kept by pytest basetemp retention (IN-05); real `hermes update` over an installed plugin and a real container-stop latency check (F-A accepted, SC4/PLUG-03 amended); re-run `scripts/hermes-install-rehearsal` at the release HEAD.

## Deferred Items

Items acknowledged and deferred at milestone close, most recent first:

| Category | Item | Status | Deferred At | Milestone |
|----------|------|--------|-------------|-----------|
| *(none)* | | | | |

## Session Continuity

Last session: 2026-12-15T09:00:45.259Z
Stopped at: Phase 4 complete, ready to plan Phase 05
Resume file: None
