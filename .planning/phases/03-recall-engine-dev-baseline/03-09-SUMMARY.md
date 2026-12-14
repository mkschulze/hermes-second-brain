---
phase: 03-recall-engine-dev-baseline
plan: 09
subsystem: eval
tags: [eval, heldout, manifest, single-use-gate]
requires: [03-04, 03-06, 03-07]
provides:
  - sealed heldout manifest (eval/heldout/MANIFEST.json)
affects: [phase-6-heldout-gate]
key-files:
  created:
    - eval/heldout/MANIFEST.json
    - tests/unit/test_eval_heldout_manifest.py
decisions:
  - "Heldout plaintext authored straight to the out-of-tree path by a throwaway generator kept in the scratchpad and deleted afterwards; the repo holds only the manifest."
metrics:
  tasks: 2
  completed: 2026-12-15
status: complete
actuals:
  tasks: 2
  commits: 1
plan_head_before: 278d10d68592cb67e44caa2ae8f98592927a8a70
plan_head_after: 73ca40b
---

# Phase 3 Plan 09: Sealed heldout set Summary

The heldout set (80 synthetic queries, 21 clusters) exists only at `~/.local/share/typedb_brain/heldout/heldout-v1.jsonl` (directory 0700, file 0600). The repository holds only its manifest and a test. Nothing was embedded, seeded, recalled or scored over it.

## Seal

- sha256: `906fdbc70399a80681e4989d54722bd872f5be69c25be967b2dcfb88b11b619b`
- Authored: 2026-12-14 (manifest date, UTC)
- Queries: 80, exactly 10 per category (direct, paraphrase, cross-lingual, anaphora, temporal-current, multihop, gated, negative)
- Negative sub-lines: 5 offdomain, 5 near
- Gated reasons: candidate 4, rejected 3, retracted 3 (minimum 2 each)
- Clusters: h01-h20 plus pseudo-cluster h-off (21); 136 notes
- Records: 289 JSONL lines
- Jaccard ceiling 0.30: no paraphrase, cross-lingual, anaphora or multihop query flagged
- Disjoint from eval/fixtures/dev on cluster ids, note ids, query ids and note text

## Tasks

| Task | Result | Commit |
|------|--------|--------|
| 1 (tracer) Two clusters plus h-off out of tree, modes 0700/0600, `eval.fixtures check --disjoint-from` exit 0 | Passed; no repo file changed, so no commit (per plan) | none |
| 2 Complete 80 queries, validate with exact counts, seal, manifest test | All three verify commands pass | 73ca40b |

Verification run: `pytest tests/unit/test_eval_heldout_manifest.py` 4 passed; `eval.heldout check-manifest` ok; `ruff check` and `ruff format --check` clean; file mode 600 and sha256 equal to the manifest.

## Deviations from Plan

None in substance. Two notes:

- TDD ordering: the plan seals before the test, so the manifest tests passed on first run; there was no separate RED commit. The tests were checked for non-vacuity by design (the dev set is asserted non-empty before the disjointness check).
- The tracer gate for Task 1 was satisfied by re-running the validator on the out-of-tree file (structural check only, counts and rule names).

## Heldout discipline

- No runner, engine, `brain recall`, `load_heldout` or embedder touched the heldout file. Only `eval.fixtures check` (structural validation) and `eval.heldout seal` / `check-manifest` ran on it.
- Dev fixtures were read only for cluster topic labels, to choose different topics.
- The generator script and its output files lived in the session scratchpad (outside the repo) and were deleted after sealing. The heldout file must not be edited; a new version needs a new file and manifest.
- No heldout text appears in this SUMMARY, the commit message or any repo file.

## Known Stubs

None.

## Threat Flags

None.

## Self-Check: PASSED

- eval/heldout/MANIFEST.json present; tests/unit/test_eval_heldout_manifest.py present; commit 73ca40b on HEAD.
