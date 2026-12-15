---
phase: 05-extraction-review
plan: 04
subsystem: extraction
tags: [reconcile, dedup, supersede-gates, mini-eval, calibration, embeddinggemma]
requires: []
provides:
  - core.reconcile policy (ids, token guard, bands, index-only prompt, parser, supersede gates)
  - judged DE+EN reconcile mini-eval and gated scorer (python -m eval.reconcile score)
  - offline calibrated T_dup/T_rel for google/embeddinggemma-300m
affects: [05-06 extraction pipeline, 05-02 review CLI]
tech-stack:
  added: []
  patterns: [frozen-dataclass config with MappingProxyType calibrated table, recorded-response eval]
key-files:
  created:
    - src/typedb_brain/core/reconcile.py
    - eval/reconcile.py
    - eval/fixtures/reconcile/pairs-v1.jsonl
    - eval/fixtures/reconcile/responses-v1.jsonl
    - eval/results/reconcile-v1.json
    - tests/unit/test_reconcile.py
    - tests/unit/test_eval_reconcile.py
  modified: []
key-decisions:
  - "t_dup 0.97 and t_rel 0.50 for embeddinggemma-300m, from the D-07 rules on 96 judged pairs"
  - "second_opinion stays False: after the code gates it removes 0 false supersedes and adds 1 missed supersede on the fixture"
  - "gate_supersede also requires a quote of at least 6 characters (a 1-character quote is a substring of any turn)"
requirements-completed: [EXTR-03]
duration: ~40min
completed: 2026-12-15
status: complete
commits: 3
plan_head_before: 86278b50cf1b123db253861379ed360413ecc5c4
plan_head_after: d7f7755493f6d09f84261f5afa720c87c664407b
actuals:
  tokens: 27700
  tasks: 3
  commits: 3
---

# Phase 5 Plan 04: Dedup/reconcile policy and mini-eval Summary

**Pure, gated dedup/supersede policy (deterministic ids, number/date/negation token guard, index-only reconcile prompt, six gates that turn an unsafe "supersedes" into "contradicts") measured on 96 synthetic DE+EN pairs, with T_dup/T_rel calibrated offline with the cached embeddinggemma model.**

## What was built

- `src/typedb_brain/core/reconcile.py` (stdlib and `core.identifiers` only): `norm_text`, `note_id_for`, `category_ids`, `token_guard`, `ReconcileConfig` (+ `for_model`), `CALIBRATED_THRESHOLDS`, `band`, `RECONCILE_VERSION`, `RECONCILE_SCHEMA`, `RECONCILE_INSTRUCTIONS`, `ShownNeighbour` (no id field), `ReconcileItem`, `render_reconcile_input`, `ReconcileDecision`, `parse_reconcile`, `gate_supersede`. Interfaces match the plan verbatim for 05-06.
- `eval/reconcile.py`: `load_pairs`, `load_responses`, `validate`, `score`, `choose_thresholds`, `second_opinion_verdict`, CLI `score | calibrate`.
- Fixtures: 96 pairs (16 per class: duplicate, related, refines, contradicts, supersedes, new), 54% German or cross-lingual, 5 cross-lingual duplicates, 18 near-miss pairs; 96 recorded replies with 11 deliberately wrong supersedes (assistant-turn quotes, absent quotes, other category, older valid_from) and 5 other wrong decisions plus 1 missed supersede.
- `eval/results/reconcile-v1.json`: model id, prefix fingerprint, ONNX hashes, fixture sha256, histograms per class, chosen thresholds, band metrics, LLM-stage metrics (second opinion off and on), verdict.
- 15+ tests in `test_reconcile.py` (63 cases with structural tests), 13 in `test_eval_reconcile.py`.

## Results

| Metric | Second opinion off | Second opinion on |
|---|---|---|
| raw (model only) false supersedes | 11 of 80 non-supersedes (13.75%) | same |
| gated false_supersede_rate | 0.0 | 0.0 |
| supersede_precision | 1.0 | 1.0 |
| missed_supersede_rate | 0.0625 (1 of 16) | 0.125 (2 of 16) |

Thresholds (rule-derived, `precision_target_unmet` not set): t_dup = 0.97, t_rel = 0.50. Band metrics at those values: duplicate-band precision 1.0, duplicate-band recall only 0.0625, 96% of non-"new" pairs reach the reconcile band, 100% of "new" pairs stay in add. Cosine ranges per class (min/mean/max): duplicate 0.72/0.90/0.97, related 0.40/0.56/0.75, refines 0.58/0.80/0.94, contradicts 0.68/0.88/0.96, supersedes 0.77/0.86/0.97, new 0.17/0.29/0.45.

Second-opinion verdict: off. The code gates already stop all 11 wrong supersedes, so the extra call removes nothing and, on the one real supersede where the recorded second reply disagrees, costs a missed supersede.

## Findings for downstream plans

- Paraphrased duplicates rarely reach 0.97 with embeddinggemma (mean 0.90): most duplicates will reach the model through the reconcile band, and the exact-hash tier (D-12) carries the cheap cases. This is by design (precision over recall) and costs reconcile calls, not correctness.
- Near-miss contradictions (changed port, version, date, negation) score 0.93-0.96, as high as true duplicates. The token guard is what keeps them out of the duplicate band; do not drop it.
- The model's own `duplicate` decision is not gated here (D-14 gates only supersede). A model "duplicate" on a near-miss pair would drop a fact; Plan 05-06 may want to apply `token_guard` to the model's duplicate too. Not added: outside this plan's decisions.

## Deviations from Plan

### Auto-fixed / added

**1. [Rule 2 - Missing critical functionality] Minimum evidence-quote length**
- **Issue:** a verbatim-substring gate passes a 1-character quote against any user turn, which would defeat the T-05-16 mitigation.
- **Fix:** `gate_supersede` requires `len(quote.strip()) >= MIN_EVIDENCE_CHARS` (6); tested.
- **Files:** `src/typedb_brain/core/reconcile.py`, `tests/unit/test_reconcile.py`
- **Commit:** 3c14c56

**2. [Rule 2] Note text collapsed to one line in the reconcile prompt**
- **Issue:** note text containing a newline and "[2] ..." could forge a neighbour line.
- **Fix:** `render_reconcile_input` collapses whitespace per text; tested.
- **Commit:** 3c14c56

Otherwise the plan was executed as written. The `calibrate` subcommand landed in the Task 2 commit (same file as `score`), the calibrated result and pinned thresholds in the Task 3 commit.

## Deferred to orchestrator post-merge gate

None required for this plan: calibration ran in the worktree against the shared model cache (`~/.local/share/typedb_brain/models`, no download) and `uv run pytest -q` passes (766 passed, 376 deselected). The known worktree-only `test_safe_wire` failures did not appear. The `.eval-cache/` embedding cache created in the worktree is gitignored.

## Known Stubs

None.

## Threat Flags

None. No network, driver or Hermes import in `core/reconcile.py` (`tests/unit/test_structural.py` green); fixture texts pass `SecretFilter` unchanged and hold no note ids; the Phase 3 heldout and `~/.hermes` were not read.

## Commits

- 3c14c56 feat(05-04): pure reconcile policy with ids, bands, token guard and supersede gates
- ea53472 feat(05-04): judged DE+EN reconcile mini-eval with recorded replies and gated scorer
- d7f7755 feat(05-04): calibrate T_dup/T_rel offline with embeddinggemma and pin them

## Self-Check: PASSED

All seven created files exist; commits 3c14c56, ea53472, d7f7755 are ancestors of HEAD; ruff check and format clean; full unit suite green.
