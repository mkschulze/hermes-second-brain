---
phase: 03-recall-engine-dev-baseline
plan: 13
subsystem: testing
tags: [eval, target, calibration, floors, mcnemar, tuning, embeddinggemma]
status: complete

requires:
  - phase: 03-recall-engine-dev-baseline
    provides: first dev baseline and embedder choice (03-12), runner --set-config and compare (03-10, 03-11, 03-04)
provides:
  - "eval/target.toml: heldout target hit@5 0.7163 (baseline 0.8163 minus 0.10), invariants stale_leak 0 and cross_project_leaks 0"
  - "tests/unit/test_eval_target.py: recomputes the target and invariants from the cited baseline file"
  - "CALIBRATED_FLOORS[google/embeddinggemma-300m] = (0.42, 0.42) from the dev sweep"
  - "eval/results/dev-calibrated.json: dev run at the calibrated floors"
  - "eval/results/trials.md: four single-field trials, decision: no change adopted"
affects: [phase-6-heldout-gate]

requirements-completed: [EVAL-02, RECL-05, RECL-04]

actuals:
  tokens: 40000
  tasks: 3
  commits: 3

plan_head_before: 8749dc2f3c89fe2dc2638d7c06fa12185513e277
plan_head_after: f112f55f3b5dbf4fdfe53554315d2d98425da6e6

key-files:
  created:
    - eval/target.toml
    - tests/unit/test_eval_target.py
    - eval/results/dev-calibrated.json
    - eval/results/trials.md
  modified:
    - src/typedb_brain/core/recall.py

key-decisions:
  - "Target is 0.7163 from the untuned gemma baseline (D-07), committed alone before any calibration or trial; the heldout passes at hit@5 >= 0.7163 with both invariants at 0"
  - "Gemma stays the default embedder (user choice in 03-12), so core/project.py is untouched"
  - "No tuning change adopted: all four trials are McNemar ties, so RecallConfig defaults are unchanged and there is no dev-tuned.json"
---

# Phase 3 Plan 13: Target, calibrated floors and bounded tuning Summary

**Heldout target fixed at hit@5 0.7163 (untuned gemma baseline 0.8163 minus 0.10) in its own commit, gemma floors calibrated to 0.42/0.42 from the dev sweep (dev hit@5 0.8265), and four single-field trials all McNemar ties, so no recall default changed.**

## What was done

1. **Target (824b2f4, own commit, before anything else).** eval/target.toml: metric hit@5, value 0.7163, baseline 0.8163, baseline_file eval/results/dev-baseline-gemma.json, embedder google/embeddinggemma-300m, set_on 2026-12-15, invariants stale_leak 0 and cross_project_leaks 0. The unit test recomputes value from the baseline file, checks the embedder id, `set == "dev"`, stale_leak and canary leaks against the same file (all 0, control_ok true), and the ">=" pass rule. The commit holds exactly those two files. RED was observed (collection error, file absent) before target.toml was written.
2. **Calibration (d099046).** CALIBRATED_FLOORS for gemma changed from (0.42, 0.35) to (0.42, 0.42), the baseline's sweep.chosen pair. Full dev run at those floors, results below. project.py unchanged (gemma kept).
3. **Trials (f112f55).** hop_decay 0.4 and 0.8, w_concept 0.5 and 1.5, each on top of the calibrated config, compared to dev-calibrated.json with exact McNemar on hit@5. All four are ties; decision line "Decision: no change adopted".

## Dev run at calibrated floors (dev-calibrated.json, config 0.42 / 0.42)

- hit@5 0.8265 [0.7396, 0.8888] (81/98) against the baseline 0.8163 at default floors (+1.0 point); hit@1 0.4796, hit@3 0.7347, MRR 0.6283.
- hit@5 per category: direct 1.0, paraphrase 0.5714, cross-lingual 0.8571, anaphora 0.7857, temporal-current 1.0, multihop 0.8571, gated 0.7143. Weakest: paraphrase, gated, anaphora.
- Off-domain negatives empty-correct 1.0 (7/7).
- Near-domain negative leak rate 0.7143 (5/7 leak; empty-correct 0.2857, 2/7), on its own line as D-11 requires. The floor does not fix this: the sweep only reaches 0.4286 at floor 0.50 and above, where hit@5 drops to 0.7347.
- Injected-irrelevant 0.8401 of injected notes (520/619), 0.8661 of queries.
- Stale-leak 0 (n=112), canary leaks 0 over 114 probes, control_ok true.

## Trials (eval/results/trials.md)

| trial | hit@5 | b / c | McNemar p | verdict |
|---|---|---|---|---|
| hop_decay=0.4 | 0.8673 | 0 / 4 | 0.125 | tie |
| hop_decay=0.8 | 0.7959 | 3 / 0 | 0.25 | tie |
| w_concept=0.5 | 0.8469 | 0 / 2 | 0.5 | tie |
| w_concept=1.5 | 0.8163 | 1 / 0 | 1.0 | tie |

Every trial kept stale-leak 0, canary leaks 0 with a passing control, off-domain empty-correct 1.0 and near-domain empty-correct 0.2857. The best candidate, hop_decay=0.4 (+4.1 points, 4 queries flipped, none lost), is not significant at 98 gold queries; it is recorded, not adopted.

## Deviations from Plan

None - plan executed exactly as written. Notes:

- **[Note] RecallConfig dataclass defaults still read floor 0.42 / floor_low 0.35.** Only CALIBRATED_FLOORS changed, as the plan specifies; `RecallConfig.for_model` returns 0.42 / 0.42 for gemma, so the runner and `brain recall` use the calibrated pair. A model id not in the mapping still falls back to the dataclass defaults.
- **[Note] Known worktree-path failures.** `uv run pytest --load-brain-env -m integration -rA` shows 203 passed, 1 xfailed and exactly the two known failures test_driver_errors_leak_nothing[CNT9] and [GVN7] (worktree path matches the 4-gram leak check); they pass in the main checkout. `uv run pytest -q` shows 622 passed.
- **[Note] Task 1 RED and GREEN in one commit.** The plan requires target.toml and its test in one commit; RED was run before writing target.toml but not committed separately.

## Known Stubs

None.

## Threat Flags

None. Only test_ databases on 127.0.0.1:1760 were used; no run downloaded anything; the heldout set was not read, loaded or run; `.eval-cache/` (trial result files) is gitignored and not committed. This summary makes no claim about heldout performance; the Phase 6 gate still requires the dev result vs target report, weakest categories, a prediction and user confirmation first.

## Self-Check: PASSED

- FOUND: eval/target.toml, tests/unit/test_eval_target.py, eval/results/dev-calibrated.json, eval/results/trials.md
- FOUND commits 824b2f4, d099046, f112f55 (target commit precedes calibration commit)

## WR-01 re-baseline (2026-12-15)

Code review finding WR-01 (commit d608269): half of the 2,000 background notes were never-accepted steering notes that the recall policy hides, so the original runs saw about 1,000 effective distractors. After the generator fix (all 2,000 recallable) the baseline, calibrated run and the four trials were re-run on the same stack (gemma, 112 dev queries, same fixtures manifest 86f84f7a..., TypeDB test_ databases on 127.0.0.1:1760). The baseline re-run used the original start floors 0.42 / 0.35 (`--set-config floor_low=0.35`), because `RecallConfig.for_model` now returns the calibrated 0.42 / 0.42. The heldout was not touched; nothing here says anything about heldout performance.

| quantity | old (1,000 effective distractors) | new (2,000 recallable) |
|---|---|---|
| baseline hit@5 (default floors 0.42 / 0.35) | 0.8163 (80/98) | 0.8163 (80/98) |
| baseline hit@1 / hit@3 | 0.4388 / 0.6837 | 0.4388 / 0.6837 |
| ablation hit@5 (vector / vector+concept / full) | 0.7653 / 0.8061 / 0.8163 | 0.7653 / 0.8061 / 0.8163 |
| target (baseline minus 0.10) | 0.7163 | 0.7163 (unchanged; test_eval_target passes) |
| sweep.chosen floors | 0.42 / 0.42 | 0.42 / 0.42 (CALIBRATED_FLOORS unchanged) |
| calibrated hit@5 (0.42 / 0.42) | 0.8265 (81/98) | 0.8265 (81/98) |
| calibrated MRR | 0.6283 | 0.6266 |
| off-domain empty-correct | 1.0 (7/7) | 1.0 (7/7) |
| near-domain negative leak rate | 0.7143 (5/7) | 0.7143 (5/7) |
| injected-irrelevant (calibrated, of injected notes) | 0.8401 (520/619) | 0.8406 (522/621) |
| injected-irrelevant (baseline) | 0.8454 (536/634) | 0.8459 (538/636) |
| stale-leak / canary leaks | 0 (n=112) / 0 with control ok | 0 (n=112) / 0 over 114 probes, control ok |
| trials (b/c, McNemar p, hit@5) | hop_decay 0.4: 0/4, 0.125; 0.8: 3/0, 0.25; w_concept 0.5: 0/2, 0.5; 1.5: 1/0, 1.0 | identical, all ties |
| decision | no change adopted | no change adopted |

What moved: the only changes are in injected-irrelevant (a few extra distractors injected), calibrated MRR (-0.0017), and the floor-sweep rows at floor_low below about 0.37 (hit@5 about 1 to 2 points lower at floors 0.30 to 0.36, for example floor 0.34: 0.8163 to 0.7959). The sweep maximum, the chosen pair and every hit@5 at floors of 0.37 and above are unchanged. The doubled distractor density therefore did not change any recorded conclusion, target or default. The gemma vs jina result (`dev-baseline-jina.json`, `embedder-comparison.md`) was not re-run and is annotated as measured before the fix. The hard-coded numbers in `MDE_NOTE` in eval/runner.py (IN-05) were not revisited.

Commits: 5770531 (baseline), 77f244e (target re-derivation, empty commit because the value is unchanged), 90fd7da (calibrated run, floors unchanged), 79a0cae (trials and comparison note).
