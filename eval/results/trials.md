# Dev tuning trials (plan 03-13, D-10)

Four predeclared single-field trials on the dev set (112 queries, 98 with gold notes), embedder google/embeddinggemma-300m, each on top of the calibrated config (floor 0.42, floor_low 0.42; baseline file eval/results/dev-calibrated.json, A). Each trial changes one RecallConfig field (B). Verdicts are exact McNemar on per-query hit@5 (`python -m eval.compare A B --at default`). Adoption rule: only "B better" (p < 0.05) with stale-leak 0 and canary leaks 0; at most one change. The heldout was not touched.

Re-run on 2026-12-15 after the WR-01 background fix (all 2,000 background notes recallable): the four trials were repeated against the re-run dev-calibrated.json. Every table, p-value and invariant below came out identical to the first run, so the earlier outcome stands.

Invariants and the near-domain negative leak rate were identical in every trial, and equal to dev-calibrated: stale-leak 0 (n=112), canary leaks 0 over 114 probes with control_ok true, off-domain empty-correct 1.0 (7/7), near-domain empty-correct 0.2857 (2/7), so near-domain negative leak rate 0.7143 (5/7).

## hop_decay=0.4

| metric | A | B | b (A only) | c (B only) | McNemar p | verdict |
|---|---|---|---|---|---|---|
| hit@1 | 0.4796 [0.3833, 0.5774] 47/98 | 0.4796 [0.3833, 0.5774] 47/98 | 1 | 1 | 1.0 | tie |
| hit@3 | 0.7347 [0.6396, 0.812] 72/98 | 0.7551 [0.6614, 0.8296] 74/98 | 1 | 3 | 0.625 | tie |
| hit@5 | 0.8265 [0.7396, 0.8888] 81/98 | 0.8673 [0.7862, 0.9208] 85/98 | 0 | 4 | 0.125 | tie |

Trial: stale-leak 0, canary leaks 0 (control ok), near-domain leak rate 0.7143. Largest gain of the four (+4.1 points, 4 queries flipped to a hit, none lost) but p = 0.125, so not distinguishable from noise: not adopted.

## hop_decay=0.8

| metric | A | B | b (A only) | c (B only) | McNemar p | verdict |
|---|---|---|---|---|---|---|
| hit@1 | 0.4796 [0.3833, 0.5774] 47/98 | 0.4286 [0.3351, 0.5274] 42/98 | 7 | 2 | 0.1797 | tie |
| hit@3 | 0.7347 [0.6396, 0.812] 72/98 | 0.6837 [0.5862, 0.7673] 67/98 | 5 | 0 | 0.0625 | tie |
| hit@5 | 0.8265 [0.7396, 0.8888] 81/98 | 0.7959 [0.7057, 0.8638] 78/98 | 3 | 0 | 0.25 | tie |

Trial: stale-leak 0, canary leaks 0 (control ok), near-domain leak rate 0.7143. Lower hit@5 (-3.1 points), p = 0.25: not adopted.

## w_concept=0.5

| metric | A | B | b (A only) | c (B only) | McNemar p | verdict |
|---|---|---|---|---|---|---|
| hit@1 | 0.4796 [0.3833, 0.5774] 47/98 | 0.4694 [0.3736, 0.5675] 46/98 | 1 | 0 | 1.0 | tie |
| hit@3 | 0.7347 [0.6396, 0.812] 72/98 | 0.7551 [0.6614, 0.8296] 74/98 | 1 | 3 | 0.625 | tie |
| hit@5 | 0.8265 [0.7396, 0.8888] 81/98 | 0.8469 [0.7627, 0.905] 83/98 | 0 | 2 | 0.5 | tie |

Trial: stale-leak 0, canary leaks 0 (control ok), near-domain leak rate 0.7143. +2.0 points, p = 0.5: not adopted.

## w_concept=1.5

| metric | A | B | b (A only) | c (B only) | McNemar p | verdict |
|---|---|---|---|---|---|---|
| hit@1 | 0.4796 [0.3833, 0.5774] 47/98 | 0.4796 [0.3833, 0.5774] 47/98 | 0 | 0 | 1.0 | tie |
| hit@3 | 0.7347 [0.6396, 0.812] 72/98 | 0.7245 [0.6288, 0.8032] 71/98 | 1 | 0 | 1.0 | tie |
| hit@5 | 0.8265 [0.7396, 0.8888] 81/98 | 0.8163 [0.7282, 0.8805] 80/98 | 1 | 0 | 1.0 | tie |

Trial: stale-leak 0, canary leaks 0 (control ok), near-domain leak rate 0.7143. -1.0 point, p = 1.0: not adopted.

## Outcome

No trial reached p < 0.05 in its favour; every verdict is a tie. With 98 gold queries, fewer than about 7 flipped queries are not distinguishable from noise, and the best trial flipped 4. No RecallConfig default was changed and no dev-tuned.json was created.

Decision: no change adopted
