---
phase: 03-recall-engine-dev-baseline
plan: 07
subsystem: eval
tags: [eval, fixtures, dev-set, synthetic]
requires: [03-04]
provides:
  - eval/fixtures/dev/part-b.jsonl (clusters d15-d28 and d-off-b, 114 notes, 56 queries)
affects: [03-10, 03-11, 03-12]
key-files:
  created:
    - eval/fixtures/dev/part-b.jsonl
  modified: []
key-decisions:
  - "Fixture authored through a throwaway generator kept outside the repo; only the JSONL is committed"
  - "Paraphrase query for d16 (not d27) so the tracer subset covers all eight categories"
requirements-completed: [EVAL-02]
duration: 25min
completed: 2026-12-15
status: complete
commits: 2
plan_head_before: f2bf1b54c68e4d83a522d63cb200eefbb57b813d
plan_head_after: b844b0d24fd76c0f91f5a98642623b1ed8122d5b
actuals:
  tokens: 28000
  tasks: 2
  commits: 2
---

# Phase 3 Plan 07: Dev fixture part B Summary

Second half of the dev set: 14 software and agent-tooling project-memory clusters (d15-d28) plus the off-domain pseudo-cluster d-off-b, 114 hand-written synthetic notes and 56 queries, 7 per category, passing the plan 03-04 validator with exact counts.

## Tasks

| Task | Name | Commit |
|---|---|---|
| 1 | Tracer: d15, d16, d17, d-off-b, all eight categories | 6ff99a8 |
| 2 | Clusters d18-d28, exact counts, overlap review | b844b0d |

## Content

- Clusters: d15 schema conventions, d16 Python toolchain, d17 local ports, d18 test policy, d19 git workflow, d20 logging hygiene, d21 release tagging and pinning, d22 review and reply style, d23 embedding model and cache, d24 CI steps, d25 error handling, d26 plugin configuration, d27 backup and export, d28 extraction retry policy.
- Every cluster has at least two near-miss notes (same topic, different fact), concepts on every note, and at least one link. Notes are mostly English with one German note in most clusters.
- Queries: 7 each of direct, paraphrase, cross-lingual, anaphora, temporal-current, multihop, gated, negative. Negatives: 3 off-domain (d-off-b), 4 near-domain (d16, d17, d21, d23). Gated reasons: candidate 3, rejected 2, retracted 2.
- Temporal-current uses 7 real supersessions (d15, d16, d19, d21, d23, d26, d28). Review (accepted, rejected) and retraction records exercise the policy mirror.
- valid_from spans 2025-01 to 2026-09; every third note has a last_used_at, the early ones more than 90 days before the 2026-12-01 eval clock.

## Verification

`uv run python -m eval.fixtures check eval/fixtures/dev/part-b.jsonl --expect-per-category 7 --expect-offdomain 3 --expect-near 4 --expect-gated-reasons 2 --fail-on-flagged paraphrase,cross-lingual,anaphora,multihop` exits 0. The Jaccard report flags only three queries, all in categories that are report-only: d16-q1 (direct, 0.47), d18-q1 (direct, 0.60), d24-q4 (gated, 0.46). No secret-filter problems.

## Deviations from Plan

None - plan executed as written. The plan-commit ledger file under the git dir could not be written (worktree guard), so plan_head_before was taken from the dispatch base commit f2bf1b5.

## Known Stubs

None.

## Threat Flags

None. All text is invented (T-03-21); the lexical-overlap gate passed (T-03-22). The heldout directory was not touched.

## Self-Check: PASSED

- eval/fixtures/dev/part-b.jsonl exists; 56 query records, 15 cluster records.
- Commits 6ff99a8 and b844b0d are ancestors of HEAD.
