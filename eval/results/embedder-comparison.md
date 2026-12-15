Measured before the WR-01 background fix (effective background ~1,000 notes); the user's gemma decision (2026-12-15) stands.

# Embedder comparison on the dev set (plan 03-12, D-02)

- Date: 2026-12-15
- A: `google/embeddinggemma-300m` (768-d, prefixes from EmbeddingConfig) - `eval/results/dev-baseline-gemma.json`
- B: `jinaai/jina-embeddings-v2-base-de` (768-d, no prefixes) - `eval/results/dev-baseline-jina.json`
- fastembed 0.9.1, onnxruntime 1.32.0, typedb-driver 3.16.0rc0, TypeDB 3.16.0-rc1
- Dev fixtures manifest sha256: `86f84f7ab08d22b794993f988b44b5a14993e039ee87f6fb52314b3ff92120a4` (112 queries, 98 with gold notes; background 2000 notes)
- Both runs: stale-leak 0, canary leaks 0 with a passing control.
- Median embed latency (single query, CPU): A 7.67 ms (p95 12.2), B 6.70 ms (p95 7.4). Total recall p50: A 20.5 ms, B 21.4 ms. Peak load time is not recorded in the result files.
- Statistics: Wilson intervals; b = queries only A hit, c = queries only B hit; exact McNemar on per-query hits (p >= 0.05 is a tie).

## Default floors (0.42 / 0.35 for both; start floors were set for gemma)

| metric | A | B | b (A only) | c (B only) | McNemar p | verdict |
|---|---|---|---|---|---|---|
| hit@1 | 0.4388 [0.3447, 0.5375] 43/98 | 0.3469 [0.2601, 0.4453] 34/98 | 12 | 3 | 0.0352 | A better |
| hit@3 | 0.6837 [0.5862, 0.7673] 67/98 | 0.6633 [0.5651, 0.7491] 65/98 | 9 | 7 | 0.8036 | tie |
| hit@5 | 0.8163 [0.7282, 0.8805] 80/98 | 0.7347 [0.6396, 0.812] 72/98 | 12 | 4 | 0.0768 | tie |

Verdict at default floors (hit@5): tie (A better on hit@1 only).

## Each model's own chosen floors (sweep: largest floor within 2 points of the maximum)

Chosen floors: A 0.42 / 0.42, B 0.51 / 0.43.

| metric | A | B | b (A only) | c (B only) | McNemar p | verdict |
|---|---|---|---|---|---|---|
| hit@1 | 0.4796 [0.3833, 0.5774] 47/98 | 0.449 [0.3543, 0.5475] 44/98 | 11 | 8 | 0.6476 | tie |
| hit@3 | 0.7347 [0.6396, 0.812] 72/98 | 0.6633 [0.5651, 0.7491] 65/98 | 12 | 5 | 0.1435 | tie |
| hit@5 | 0.8265 [0.7396, 0.8888] 81/98 | 0.7959 [0.7057, 0.8638] 78/98 | 11 | 8 | 0.6476 | tie |

Verdict at chosen floors (hit@5): tie. Gemma is not significantly better, so D-02 hands the choice to the user.

## hit@5 per category at chosen floors

| category | A gemma | B jina |
|---|---|---|
| direct | 1.0000 | 1.0000 |
| paraphrase | 0.5714 | 0.2857 |
| cross-lingual | 0.8571 | 0.7143 |
| anaphora | 0.7857 | 0.8571 |
| temporal-current | 1.0000 | 1.0000 |
| multihop | 0.8571 | 0.9286 |
| gated | 0.7143 | 0.7857 |
| overall | 0.8265 | 0.7959 |

Weakest categories (chosen floors): A paraphrase, gated, anaphora; B paraphrase, cross-lingual, gated. At default floors: A paraphrase 0.5714, gated 0.7143, cross-lingual 0.7857; B paraphrase 0.3571, cross-lingual 0.5714, multihop and gated 0.7143.

## Negatives at chosen floors (empty-correct)

| line | A gemma | B jina |
|---|---|---|
| negative (all, n=14) | 0.6429 | 0.7143 |
| off-domain (n=7) | 1.0000 | 1.0000 |
| near-domain (n=7) | 0.2857 | 0.4286 |
