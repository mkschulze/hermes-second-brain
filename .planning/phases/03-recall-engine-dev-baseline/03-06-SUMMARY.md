---
phase: 03-recall-engine-dev-baseline
plan: 06
subsystem: eval
tags: [eval, fixtures, dev-set, german-tax, synthetic]
requires:
  - phase: 03-04
    provides: fixture format v1 and the eval.fixtures check CLI
provides:
  - eval/fixtures/dev/part-a.jsonl (dev set half A: 14 clusters, 56 queries)
affects: [03-07, 03-10, 03-12]
tech-stack:
  added: []
  patterns: [hand-authored synthetic fixtures validated by eval.fixtures check]
key-files:
  created:
    - eval/fixtures/dev/part-a.jsonl
  modified: []
key-decisions:
  - "Gated queries use candidate x3, rejected x2, retracted x2 (counted from records)"
  - "All seven temporal-current queries have a real supersession; all seven multihop queries have a bridge note via link and shared concept"
requirements-completed: [EVAL-02]
duration: ~25 min
completed: 2026-12-15
status: complete
commits: 2
plan_head_before: f2bf1b54c68e4d83a522d63cb200eefbb57b813d
plan_head_after: e6bc108ea57340f7fb5661c015432b5309a76888
actuals:
  tokens: 24000
  tasks: 2
  commits: 2
---

# Phase 3 Plan 06: Dev fixtures part A Summary

Half A of the dev set: 14 German tax and bookkeeping project-memory clusters (d01-d14) plus the off-domain pseudo-cluster d-off-a, 117 hand-written notes (mostly German, some English), and 56 synthetic queries, exactly 7 per category.

## What was built

- eval/fixtures/dev/part-a.jsonl, 233 records: 15 clusters, 117 notes, 56 queries, links in every cluster, 7 supersessions, 6 accepted and 2 rejected reviews, 2 retractions.
- Clusters: d01 Voranmeldung, d02 ELSTER-Zertifikat, d03 Belegablage, d04 Reisekosten, d05 AfA/GWG, d06 Kleinunternehmerregelung, d07 Rechnungspflichtangaben, d08 Steuerberaterin, d09 Homeoffice-Pauschale, d10 Bankabgleich/DATEV, d11 Antwortstil, d12 Fahrtenbuch, d13 Spenden, d14 ESt-Fristen, d-off-a off-domain.
- Every cluster carries at least two same-topic, different-fact near-miss notes (D-19). valid_from spans 2025-01 to 2026-09; about 20 notes have last_used_at, several more than 90 days before the 2026-12-01 eval clock.
- Negatives: 4 off-domain (d-off-a: cooking, football, travel, weather), 3 near-domain (d01, d06, d14).
- Gated: candidate 3 (d02, d07, d11), rejected 2 (d04, d08), retracted 2 (d06, d13).

## Verification

`uv run python -m eval.fixtures check eval/fixtures/dev/part-a.jsonl --expect-per-category 7 --expect-offdomain 4 --expect-near 3 --expect-gated-reasons 2 --fail-on-flagged paraphrase,cross-lingual,anaphora,multihop` exits 0, no problems. Median Jaccard: paraphrase 0.04, cross-lingual 0.0, anaphora 0.0, multihop 0.05 (all non-direct lexical categories under 0.30 with no flagged query). Report-only flags above 0.30: direct d02-q1, d04-q1, d05-q1; gated d06-q3, d13-q2; temporal-current d12-q1 (allowed by D-06).

Task 1 (tracer) passed the plain check on d01-d03 + d-off-a covering all eight categories before expansion.

## Deviations from Plan

None. The notes were generated through a scratch script (kept out of the repo) so ids and cross-references stay consistent; the committed artifact is the plain JSONL.

## Known Stubs

None.

## Threat Flags

None. All text is invented for this file; no real names, tax ids, account numbers or Hermes session text. The validator confirmed the secret filter leaves every text unchanged. Nothing under ~/.local/share/typedb_brain/heldout/ was touched.

## Self-Check: PASSED

- eval/fixtures/dev/part-a.jsonl exists; commits 21f1b2d and e6bc108 are ancestors of HEAD.
