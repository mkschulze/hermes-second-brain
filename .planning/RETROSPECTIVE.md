# Project Retrospective

*A living document updated after each milestone. Lessons feed forward into future planning.*

## Milestone: v1.0 — Second Brain v1

**Shipped:** 2026-12-16 (release tag `v0.1.0`)
**Phases:** 6 | **Plans:** 52 | **Sessions:** not tracked

### What Was Built
- Own digest-pinned TypeDB 3.16 RC container, with driver behaviour (binding, vectors, query shapes, conflict codes) pinned by tests in `docs/driver-facts.md`
- Safety kernel: one secret-filter choke point (fail closed), `given_rows` binding, one database per project, versioned never-overwrite schema, export/restore
- Hybrid recall (vector, concept and graph expansion, RRF, policy as schema functions) with an eval harness, a cross-project canary and a sealed heldout set
- Hermes MemoryProvider plugin: deadline-bounded prefetch, a background writer that never blocks a turn, extraction through the host LLM, category-gated review in chat and CLI
- Hardening: fault drills, 50k-note volume test, `brain audit-secrets`, `brain purge` with a residue rehearsal, single-use heldout gate, install by 40-char SHA

### What Worked
- Proving driver facts against the live RC server first (Phase 1) meant later phases built on measured behaviour, not docs
- Setting the heldout target from the dev baseline before any tuning, then running the heldout exactly once after an explicit confirmation
- Treating every new TypeQL shape as needing its own regression test caught planner and statistics-wait surprises early
- Security and code-review loops per phase (threat registers, REVIEW-FIX iterations) closed real defects before release, for example the purge preview containment check and the re-initialize latch

### What Was Inefficient
- Phase 6 edits to shared files left every earlier phase's verification report fingerprint-stale at milestone close
- `requirements_completed` frontmatter was missing for 14 requirements: bookkeeping drift that the audit had to reconcile by hand
- Timing assertions in tests flaked under load several times (secret-filter bound, contract latency, post-merge unit run)
- An explicit `-m integration` overrode the `addopts` marker filter and started the slow volume test, which overwrote result files and left a stray test database

### Patterns Established
- Hermes imported only in `hermes_plugin.py`; never raise into the host; logs carry codes and counts only
- Only `test_`-prefixed databases in tests; scratch HOME and HERMES_HOME for anything that installs
- One-way decisions (purge, release URL, tag) get a user checkpoint; the heldout gate prints its pre-run report and waits for confirmation
- Release tags stay product-only (`v0.1.x`); milestones are recorded in `.planning/milestones/` without a git tag

### Key Lessons
1. Always run integration tests as `-m "integration and not slow"`; a bare `-m` replaces the default marker filter.
2. Give timing assertions generous bounds, or run them serially, before they gate a merge.
3. Write `requirements_completed` in every plan summary at execution time; reconstructing it at the audit is error-prone.
4. Check an integration checker's blocker claims against the code before acting: one reported cross-project leak was a misread latch condition.

### Cost Observations
- Model mix: not measured (orchestrator Opus; executors, reviewers and verifiers per GSD profile; integration checker Haiku)
- Sessions: not tracked
- Notable: worktree-parallel waves kept phases short; serial reruns were needed for latency-sensitive gates (drills, volume)

---

## Cross-Milestone Trends

### Process Evolution

| Milestone | Sessions | Phases | Key Change |
|-----------|----------|--------|------------|
| v1.0 | n/a | 6 | Baseline: discuss, plan, execute and verify per phase, with security and review loops |

### Cumulative Quality

| Milestone | Tests | Coverage | Zero-Dep Additions |
|-----------|-------|----------|-------------------|
| v1.0 | 1089 unit, 331 contract, 266 integration | not measured | Runtime deps: typedb-driver, fastembed (Phase 3) |

### Top Lessons (Verified Across Milestones)

1. (needs a second milestone)
