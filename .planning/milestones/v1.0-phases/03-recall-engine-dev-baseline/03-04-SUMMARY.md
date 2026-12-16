---
phase: 03-recall-engine-dev-baseline
plan: 04
subsystem: eval
tags: [eval, fixtures, metrics, statistics, heldout, stdlib]
requires: []
provides:
  - eval.fixtures (format v1 loader, validator, Jaccard report, gated_reasons, check CLI)
  - eval.metrics (QueryOutcome, metrics, METRIC_LINES, choose_floor)
  - eval.stats (wilson, mcnemar_exact, cluster_bootstrap, percentile)
  - eval.compare (paired hit@k comparison and markdown CLI)
  - eval.background (generate, json_lines)
  - eval.heldout (seal, check_manifest, load_heldout, HeldoutRefused, CLI)
affects: [03-06, 03-07, 03-09, 03-10, 03-11, 03-12, 03-13]
tech-stack:
  added: []
  patterns: [stdlib-only statistics, problems carry ids and rules never text, refusing loader]
key-files:
  created:
    - eval/__init__.py
    - eval/fixtures.py
    - eval/metrics.py
    - eval/stats.py
    - eval/compare.py
    - eval/background.py
    - eval/heldout.py
    - tests/data/eval_sample.jsonl
    - tests/unit/test_eval_fixtures.py
    - tests/unit/test_eval_metrics.py
    - tests/unit/test_eval_stats.py
    - tests/unit/test_eval_background.py
    - tests/unit/test_eval_heldout.py
  modified: []
key-decisions:
  - "tokens() lower-cases after NFKC instead of casefolding, so the sharp s stays one token (the plan's own test expects it); documented as a shortcut in the docstring"
  - "choose_floor accepts (value, hits, n) tuples, {floor, hits, n} dicts and 03-11 sweep rows ({floor, floor_low, metrics}); key= selects floor or floor_low for the second sweep"
  - "overall line: hit@k and MRR over positives, empty_correct over negatives, injected-irrelevant, stale-leak, chars and latency over all queries"
  - "compare reads per_query as QueryOutcome dicts (query_id, gold, injected) and derives hit@k itself, matching the 03-10 result schema"
  - "seal refuses a heldout file that fails fixtures.validate (structure only), in addition to the mode check"
requirements-completed: [EVAL-01, EVAL-02]
duration: 40min
completed: 2026-12-14
status: complete
commits: 3
plan_head_before: 04b1e0cfde70672c40eb7c3a7e2f0ab267e32209
plan_head_after: 029ded671ec9422bf77225eb23f000445f975648
actuals:
  tokens: 21000
  tasks: 3
  commits: 3
---

# Phase 3 Plan 04: Eval foundation Summary

Stdlib-only eval package: fixture format v1 with an executable validator and check CLI, metrics with Wilson and cluster-bootstrap intervals, a paired McNemar comparison, the floor-choice rule, a hash-pinned seeded background, and a heldout seal whose loader refuses without `confirm=True`, strict modes and a manifest hash match.

## Tasks

| Task | Name | Commit |
|---|---|---|
| 1 | Fixture format, validator, Jaccard report, check CLI (tracer) | c312d21 |
| 2 | Metrics, statistics, paired comparison, floor rule | 04a7aa9 |
| 3 | Seeded background and heldout seal with refusing loader | 029ded6 |

## What was verified

- 68 eval unit tests pass; the full default suite (516 tests) passes; `ruff check` and `ruff format --check` clean.
- `uv run python -m eval.fixtures check tests/data/eval_sample.jsonl` exits 0 and prints counts, Jaccard report (flagged: s01-q1 direct 0.3333, s01-q4 temporal-current 0.5) and `gated_reasons` with exactly candidate/rejected/retracted (1 each).
- Every structural rule has a failing single-line edit of the sample (15 mutations, parametrized), plus exact counts, disjointness, `--fail-on-flagged` (exit 1 on flagged, exit 2 on `cross_lingual`), `--expect-gated-reasons` (3 problems at 2, exit 0 at 0), and a test that no note or query text reaches stdout or stderr.
- `generate(2000, seed=7)` JSON-lines sha256 pinned: `b7b349ffd6e51fb562e6644d5896780b831523607f878255e045f83f41cdab80`; `generate(10)` equals the first 10 of the 2,000.
- Heldout tests use only tmp_path files; nothing reads or runs the real heldout. `eval/` is outside `src/` so it is not in the wheel; no `src` module imports it.

## Deviations from Plan

**1. [Rule 1 - Spec inconsistency] Token normalisation uses `lower()`, not `casefold()`**
- **Found during:** Task 1
- **Issue:** the truth says "casefolded" but the behavior test pins `tokens("Die ELSTER-Frist, ß") == {"die", "elster", "frist", "ß"}`; `"ß".casefold()` is `"ss"`.
- **Fix:** NFKC then `lower()`, with a `shortcut:` note in the docstring. Upgrade only if a fixture needs "STRASSE" to match "Straße".
- **Files modified:** eval/fixtures.py
- **Commit:** c312d21

**2. [Rule 2 - Missing interface detail] `choose_floor` row shapes and `key` parameter**
- **Issue:** the plan pins `choose_floor(rows, tolerance=0.02)` but plan 03-11 produces rows as `{floor, floor_low, metrics}` and sweeps `floor_low` second.
- **Fix:** rows may be tuples, `{floor, hits, n}` dicts or sweep rows; an optional `key` argument selects `floor` (default) or `floor_low`. Comparison uses `Fraction` so the 2-point boundary is exact.
- **Files modified:** eval/metrics.py
- **Commit:** 04a7aa9

No other deviations. Out-of-scope items: none logged.

## Notes for downstream plans

- Fixture authoring (03-06, 03-07, 03-09): the sample shows one query per category; off-domain negatives use a pseudo-cluster record with no notes (`s-off`). `check` flags rather than fails on Jaccard unless `--fail-on-flagged` is given.
- Runner (03-10, 03-11): build `QueryOutcome` per query; `metrics()` returns the 11 line keys in `METRIC_LINES`; `compare` and `choose_floor` read the 03-10 result shapes.
- `eval.heldout.HELDOUT_PATH` is computed at import; `heldout_path()` recomputes per call.

## Known Stubs

None.

## Threat Flags

None. T-03-11 (heldout gate), T-03-12 (fixture secrets, text-free problems) and T-03-13 (manifest hash over dev files) are implemented as specified.

## Self-Check: PASSED

- Files exist: eval/{__init__,fixtures,metrics,stats,compare,background,heldout}.py, tests/data/eval_sample.jsonl, tests/unit/test_eval_{fixtures,metrics,stats,background,heldout}.py
- Commits c312d21, 04a7aa9, 029ded6 are ancestors of HEAD.
