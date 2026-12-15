---
phase: 03-recall-engine-dev-baseline
plan: 12
subsystem: testing
tags: [eval, baseline, embeddinggemma, jina, mcnemar, floor-sweep, ablation]
status: complete

requires:
  - phase: 03-recall-engine-dev-baseline
    provides: eval runner, canary, ablation and sweep flags (03-10, 03-11), compare and stats (03-04), model fetch (03-02)
provides:
  - "eval/results/dev-baseline-gemma.json: first dev baseline (default config, 112 dev queries), ablation and floor sweep"
  - "eval/results/dev-baseline-jina.json: same run with jinaai/jina-embeddings-v2-base-de"
  - "eval/results/embedder-comparison.md: gemma vs jina at default and chosen floors with exact McNemar"
  - "Default embedder settled: google/embeddinggemma-300m kept by user decision"
affects: [03-13]

requirements-completed: [EVAL-01, EVAL-02, RECL-07]

actuals:
  tokens: 882000
  tasks: 3
  commits: 3

plan_head_before: a394772bef2664489f00b8ffa73cca76802e8097
plan_head_after: 9d65b5ccfd7a617feb086d3c719073e17b01b83b

key-files:
  created:
    - eval/results/dev-baseline-gemma.json
    - eval/results/dev-baseline-jina.json
    - eval/results/embedder-comparison.md
  modified:
    - eval/runner.py

key-decisions:
  - "Default embedder stays google/embeddinggemma-300m: gemma kept by user decision at checkpoint; chosen-floors verdict was a tie, McNemar p=0.6476"
  - "The 03-13 target derives from the gemma baseline file (overall hit@5 0.8163 at default floors; 0.8265 at the chosen floors 0.42/0.42)"
---

# Phase 3 Plan 12: First dev baseline and embedder comparison Summary

**First dev baseline recorded on the real stack with embeddinggemma-300m (hit@5 0.8163 [0.7282, 0.8805] over 98 gold queries, stale-leak 0, canary 0 leaks with passing control); jina-v2-base-de tied at its own chosen floors (p = 0.6476) and the user kept gemma.**

## Baseline (gemma, default config 0.42 / 0.35, untuned)

- hit@1 0.4388 [0.3447, 0.5375], hit@3 0.6837 [0.5862, 0.7673], hit@5 0.8163 [0.7282, 0.8805] (80/98), MRR 0.5896 [0.4977, 0.6794].
- hit@5 per category: direct 0.9286, paraphrase 0.5714, cross-lingual 0.7857, anaphora 0.8571, temporal-current 1.0, multihop 0.8571, gated 0.7143. Three weakest: paraphrase, gated, cross-lingual.
- Empty-correct: overall 0.6429 (9/14); off-domain 1.0 (7/7); near-domain 0.2857 (2/7), on its own line.
- Injected-irrelevant 0.8454 of injected notes (536/634), 0.8661 of queries; mean chars 521 (p95 815).
- Latency: embed p50 7.67 ms, total p50 20.5 ms, p95 29.2 ms.
- Ablation hit@5: vector 0.7653, vector+concept 0.8061, full 0.8163 (concept +4.1 points, expansion +1.0 point).
- Sweep chosen floors: 0.42 / 0.42, hit@5 0.8265. The sweep peaks at 0.8265 at floor 0.40 (low 0.35) and at floor 0.42 with floor_low 0.41. Near-domain empty-correct reaches 0.4286 only at floor 0.50 and above, where hit@5 falls to 0.7347.
- Jaccard: per-category medians all below 0.30; 9 queries flagged above 0.30 (d02-q1, d04-q1, d05-q1, d06-q3, d12-q1, d13-q2, d16-q1, d18-q1 at 0.60, d24-q4).
- Invariants: stale-leak 0 (n=112), canary leaks 0 over 114 probes, control_ok true. Fixtures manifest sha256 86f84f7ab08d22b794993f988b44b5a14993e039ee87f6fb52314b3ff92120a4. Minimum detectable effect is about 6 points.

## Embedder comparison (full tables in eval/results/embedder-comparison.md)

| floors | gemma hit@5 | jina hit@5 | b / c | McNemar p | verdict |
|---|---|---|---|---|---|
| default 0.42/0.35 | 0.8163 | 0.7347 | 12 / 4 | 0.0768 | tie |
| own chosen (gemma 0.42/0.42, jina 0.51/0.43) | 0.8265 | 0.7959 | 11 / 8 | 0.6476 | tie |

At default floors gemma is better on hit@1 only (p = 0.0352). Jina weakest categories at chosen floors: paraphrase 0.2857, cross-lingual 0.7143, gated 0.7857. Near-domain empty-correct: gemma 0.2857, jina 0.4286. Embed latency p50: gemma 7.67 ms, jina 6.70 ms.

## Task 3 decision

Gemma kept by user decision at checkpoint; chosen-floors verdict was a tie, McNemar p=0.6476. The user saw both tables, weakest categories, RAM (about 0.9 GB vs about 2 GB in research) and licence (Gemma Terms of Use vs Apache-2.0) and chose google/embeddinggemma-300m on 2026-12-15. No recall config value was changed in source; plan 03-13 sets the target from the gemma baseline.

## Deviations from Plan

**1. [Rule 3 - Blocking] The runner did not create the --out parent directory.** The first full gemma run (about 4 minutes) finished and then failed with FileNotFoundError because eval/results did not exist. Fix: `args.out.parent.mkdir(parents=True, exist_ok=True)` in eval/runner.py. Commit 2a41a61. The reported runs are the re-runs.

**2. [Rule 1 - Plan verify bug] Task 1 verify asserts hit@5 `n >= 100`.** hit@5 is computed over the 98 queries with gold notes; the 14 negatives are scored by empty-correct, and stale_leak has n = 112. I checked n = 98 plus the other invariants (stale_leak 0, canary leaks 0 and control_ok, variants, sweep) instead.

**3. [Note] onnx_sha256 lists every model file in the shared model dir.** The gemma result file also contains the jina hashes because jina was fetched while the gemma run was in progress. Gemma model.onnx ea91fd31..., model.onnx_data ef835ae5...; jina model.onnx 51654b74.... Harmless, but a later cleanup could limit the hash list to the model in use.

**4. [Note] Nine Jaccard-flagged queries in the gemma baseline** (listed above); category medians are below 0.30.

**5. [Note] Sweep floors differ from the start floors.** choose_floor picked floor 0.42 and floor_low 0.42 for gemma (start was 0.42 / 0.35) and 0.51 / 0.43 for jina. Jina's start floors (0.42 / 0.35) were set for gemma, so its default-floor numbers understate it.

## Known Stubs

None.

## Threat Flags

None. Only test_ databases on 127.0.0.1:1760 were used, no run downloaded anything (models fetched with `uv run python -m eval.models fetch`), the heldout set was not read, loaded or run, and `.eval-cache/` was not committed.

## Self-Check: PASSED

- FOUND: eval/results/dev-baseline-gemma.json, eval/results/dev-baseline-jina.json, eval/results/embedder-comparison.md
- FOUND commits 2a41a61, 616dd71, 9d65b5c
