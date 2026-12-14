# Phase 3: Recall Engine & Dev Baseline - Research

**Researched:** 2026-12-13
**Domain:** Hybrid recall (local embeddings + TypeDB 3.16.0-rc1 vector search + concept keyword + graph expansion, RRF fusion) and a deterministic retrieval eval harness
**Confidence:** HIGH for TypeDB query shapes, vector-search behaviour and embedder measurements (run live this session); MEDIUM for ranking-weight defaults and calibration numbers (measured on a 44-query toy set, to be re-measured on the real dev set)

Tag convention: `[VERIFIED: live spike]` = run this session against a throwaway `typedb/typedb:3.16.0-rc1` on port 17620 with `typedb-driver==3.16.0rc0`, Python 3.14.8, Apple M5 Max, `fastembed==0.9.1`. Spike scripts live in `/private/tmp/claude-501/-Users-cell-dev-local-hermes-second-brain/9bad1cb4-4cea-46ca-b94f-a806f027b7a8/scratchpad/phase3/` (throwaway, not in the repo; useful as reference: `tdb.py` = schema + helpers, `exact.py`/`gpol.py` = the recommended query, `emb_bench.py`, `mini.py`). `[VERIFIED: rc1 source]` = read in the rc1 checkout at `.../scratchpad/typedb-src/repo` (HEAD `0aa4db0e`, "Prepare release 3.16.0-rc1"). The spike container `phase3-spike-typedb` was removed afterwards; no other container or port was touched.

<user_constraints>
## User Constraints (from CONTEXT.md)

No `03-CONTEXT.md` exists. Phase 3 has not been through `/gsd-discuss-phase`, so there are no locked decisions, no discretion list and no deferred-ideas list from the user. The binding inputs for this phase are the ROADMAP Phase 3 section, REQUIREMENTS.md, PROJECT.md constraints and the Phase 1 CONTEXT/RESEARCH decisions it builds on:

- Code layout (Phase 1 CONTEXT, locked): package `src/typedb_brain/` with `core/`, `adapters/`, `cli/`; only the Phase 4 wrapper imports Hermes. uv + Python 3.14 + pytest + ruff; `typedb-driver==3.16.0rc0` exact.
- Tests (Phase 1 CONTEXT, locked): integration tests run on the brain server 127.0.0.1:1760 inside throwaway `test_<uuid>` databases only; marker `@pytest.mark.integration`; unit tests need no Docker; no testcontainers.
- Process rule (PROJECT.md, CLAUDE.md global): the heldout eval is a single-use gate. **Phase 3 must not run it.** Phase 3 only creates the sealed heldout set.
- Roadmap success criteria for Phase 3 (see Phase Requirements below) are the acceptance contract.
</user_constraints>

<phase_requirements>
## Phase Requirements

| ID | Description | Research Support |
|----|-------------|------------------|
| RECL-02 | Hybrid recall: cosine + concept keyword, then 1-2 hop expansion, RRF | Query shapes S1 (exact vector scan), S2 (reverse `contains` concept match), S3 (1-hop `links ($a,$b)`), S4 (capped shared-concept hop), all timed; RRF parameters in Pattern 3 |
| RECL-03 | Exclude superseded, retracted, unapproved candidates; supersession counts only if the newer note is recallable | Policy functions `is_approved`/`is_recallable` verified exact against a Python mirror at 50k notes (0 mismatches); retraction relation is an interface assumption on Phase 2 (see A1) |
| RECL-04 | Rank adjusts for recency, link count, staleness (`last_used_at`, read only) | Pattern 3 factor design (all weights are dev-tuned defaults, `[ASSUMED]`) |
| RECL-05 | Empty result below an absolute floor; no re-injection within a session | Floor calibration data (Embedder section), `already_injected` argument, seed gate rule |
| RECL-06 | Recall trace per candidate | Trace format in Pattern 5, diagnostic-only policy-reason queries |
| RECL-07 | Local fastembed default, hosted opt-in | Embedder comparison; `query_embed`/`passage_embed` do NOT add Gemma prefixes (verified); embedder port |
| ISOL-03 | Cross-project canary: note in A never recalled in B | Canary design with control query (Pattern 7); structural isolation |
| EVAL-01 | Harness reports per-category hit@k, MRR, injected-irrelevant, empty-correct, stale-leak, cross-project leaks, injected chars, latency | Metric definitions, Wilson/bootstrap intervals, eval layout |
| EVAL-02 | Dev set >=100 queries; heldout >=60, split by session cluster, >=10 per category; target set after first dev baseline | Category plan (8 categories: dev 112, heldout 80), deterministic fixture strategy, sealing options |
</phase_requirements>

## Project Constraints (from CLAUDE.md)

Source: `/Users/cell/dev_local/hermes-second-brain/.claude/CLAUDE.md` (read this session) and `~/.claude/CLAUDE.md` (global).

- Global: before running a heldout or any other single-use gate, compare the dev result to the threshold, list the weakest query categories, say whether a pass is expected, and wait for user confirmation. Phase 3 never runs the heldout.
- TypeDB 3.16 RC pinned; `prefetch` runs before every model call (recall must be fast and read-only); secrets filtered before storage **or embedding** (the embedder only ever receives filtered text); never delete knowledge; one database per project; default embedder is local.
- CLAUDE.md's "TypeQL strings escaped (no bound parameters in driver)" is outdated: `given`/`given_rows` binds strings and vectors (Phase 1 RESEARCH F1, F4). The similarity **threshold** and `limit` still cannot be bound (F5, F8): they are validated numeric literals.
- Layout: CONTEXT.md (Phase 1) wins over CLAUDE.md's "plugin under plugins/memory/typedb_brain/".
- GSD workflow enforcement: repo edits go through a GSD command.
- Use the `typeql` and `modeling` skills for query/schema work (done here for the spike queries).

## Summary

The phase builds a pure-Python `RecallEngine` over a read-only repository and an eval harness. Four findings from live measurement shape the plan and override earlier assumptions in ARCHITECTURE.md/PITFALLS.md:

1. **TypeDB's vector search returns different row sets depending on the query plan.** `[VERIFIED: rc1 source]` The executor has two paths: if the planner binds the embedding attribute first (`attribute_bound`), it computes an exact cosine per row; otherwise it runs an approximate HNSW search (`INITIAL_ANN_COUNT = 16`, `k *= 4` while the k-th result is still above the threshold). The planner chooses by cost. Adding almost any predicate to the same `match` stage (`let $ok in is_recallable($n)`, even a trivially true `not { supersession (older: $n); }`) flips the plan to the approximate path. On a 50k-note corpus the approximate path **lost the gold note for 22 of 35 positive queries at floor 0.40** (found 13/35; 35/35 at 1k notes) `[VERIFIED: live spike]`. The recommended shape (S1 below) keeps the search in its own stage so the planner uses the exact path, then applies the policy in a second `match` stage. It was **exact against a numpy brute force with a Python policy mirror: 0 mismatches over 44 queries at floors 0.3/0.4/0.5 on 50k notes**, at about 190 ms median (50k), 55 ms (20k), 28 ms (10k), 4 ms (1k).
2. **No single cosine floor removes near-topic negatives** (on-domain questions the brain holds no answer to). With `google/embeddinggemma-300m` plus its prefixes, off-domain negatives top out at 0.27 and are cleanly removed by a floor of 0.30, but on-domain negatives reach 0.49 while 25 percent of true gold notes score below 0.485. The floor is a measured trade-off, to be chosen on the real dev set with the injected-irrelevant and near-negative metrics; expect it in the 0.40 to 0.45 range for this model.
3. **Embedder:** `google/embeddinggemma-300m` (768-d) remains the default: best measured separation, 7 ms per query, about 0.7 s load with a warm file cache, 944 MB peak RSS. `paraphrase-multilingual-MiniLM-L12-v2` (384-d) is 2x faster but weaker (hit@1 0.86 vs 1.00 on the toy set). `jinaai/jina-embeddings-v2-base-de` (German/English, Apache-2.0, 768-d) is a credible licence-clean alternative (hit@1 0.94) at 2 GB peak RSS. The toy set is too easy and too small to rank models; the real dev set decides.
4. **Keyword leg is cheap and works in TypeDB**: `$q contains $cn` (query text on the left, concept name on the right) matched the right concepts among 10k in about 6 ms; `like` regex took 687 ms and must not be used. Hub concepts (hundreds of mentions) must be capped. 1-hop expansion over `note_link` for 8 seeds took 2-3 ms.

**Primary recommendation:** Implement recall as two read-only TypeDB stages (S1 exact vector scan in its own `match` stage, policy in the following stage), a Python-side RRF fusion with the cosine floor as a separate hard gate, expansion by seed id in a second read query, and a fixture-seeded eval with 8 query categories (dev 112 / heldout 80), Wilson and cluster-bootstrap intervals, and a sealed heldout file whose plaintext never sits in the working tree after authoring.

## Architectural Responsibility Map

| Capability | Primary Tier | Secondary Tier | Rationale |
|------------|-------------|----------------|-----------|
| Query embedding (prefix + normalise) | Embedder adapter (in-process fastembed) | core `Embedder` port | Local model, off the DB; port allows fake/hosted |
| Candidate retrieval (vector, concept, expansion) | TypeDB repository adapter (`adapters/typedb/queries/`) | -- | Only module composing TypeQL; plan-sensitive vector shapes live in one file |
| Policy filtering (superseded/candidate/rejected/retracted) | TypeDB schema functions, applied in a separate pipeline stage | Python mirror (test oracle only) | One policy definition; the mirror proves it |
| Fusion, ranking, floor gate, budget | core `rank.py`/`recall.py`/`budget.py` (pure Python) | -- | No DB or Hermes imports; unit-testable with fakes |
| Session de-duplication (`already_injected`) | Caller (Phase 4 plugin owns the per-session set) | core takes it as an argument | No module/class state allowed (PLUG-05) |
| Read-only guarantee | TypeDB READ transaction (server rejects writes with `TSV9`) | unit test | Structural, not by convention |
| Project isolation | One `Repository` per database, no project argument anywhere | eval canary | Same structural rule as ISOL-01 |
| Eval harness, metrics, intervals | `eval/` (not imported by Hermes) | core engine | Seeds throwaway DBs via the repository, bypassing extraction |
| Heldout sealing | `eval/` tooling + out-of-tree plaintext + manifest (03-CONTEXT; passphrase option not chosen) | manifest in repo | Process rule enforced by tooling that makes accidents hard |

## Standard Stack

### Core
| Library | Version | Purpose | Why Standard |
|---------|---------|---------|--------------|
| `typedb-driver` | `==3.16.0rc0` | Queries, `given_rows` | Pinned by Phase 1. Shared driver across threads worked in Phase 1 (F17). |
| `fastembed` | `==0.9.1` | Local ONNX embeddings | Installed and run on Python 3.14 this session; STACK.md pin. `[VERIFIED: live spike]` |
| `numpy` | resolved by uv (2.5.5 in the spike venv) | Normalisation, brute-force oracle in tests/eval | Already a fastembed dependency. `[VERIFIED: live spike]` |
| `pytest`, `ruff` | per Phase 1 pins | Tests, lint | Phase 1 |

No other runtime dependency is needed: RRF, Wilson interval, bootstrap, McNemar exact test, SHA-256 manifest and JSONL I/O are a few lines of stdlib each (`math`, `random`, `hashlib`, `json`, `statistics`, `datetime`). Do not add `scipy`, `pandas`, `ranx`, `rank-bm25`, `cryptography`.

### Embedder candidates (measured, toy set: 40 notes DE+EN, 36 positive queries, 8 off-domain and 8 on-domain negatives)
| Model (fastembed id) | Dim | Cold ctor / first embed | Peak RSS | Median / p95 per query | hit@1 / hit@3 / MRR | Licence |
|---|---|---|---|---|---|---|
| `google/embeddinggemma-300m` + Gemma prefixes | 768 | 0.54 s / 0.01 s (warm file cache) | 944 MB | 6.9 / 7.7 ms | 1.00 / 1.00 / 1.000 | `gemma` (listing) |
| `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` | 384 | 0.25 s / 0.00 s | 836 MB | 1.9 / 2.4 ms | 0.86 / 0.97 / 0.919 | apache-2.0 |
| `jinaai/jina-embeddings-v2-base-de` | 768 | 8.7 s incl. 0.64 GB first download | 1,977 MB | 6.1 / 6.6 ms | 0.94 / 1.00 / 0.972 | apache-2.0 |
| `sentence-transformers/paraphrase-multilingual-mpnet-base-v2` | 768 | 19 s incl. 1 GB first download | 3,896 MB | 5.0 / 5.4 ms | 0.89 / 1.00 / 0.935 | apache-2.0 |

`[VERIFIED: live spike]` (`emb_bench.py`; licences and descriptions from `TextEmbedding.list_supported_models()` `[VERIFIED: live spike]`). Notes on reading this table:
- Load times are with a warm OS file cache (the model had been used before). STACK.md reported 3-14 s for first loads `[CITED: .planning/research/STACK.md]`; I could not purge the page cache here, so true cold-disk load is not re-measured. The 1.24 GB model download (first run only) must happen in an explicit setup step (`brain init`/doctor), never on the recall path.
- Batch embedding throughput for gemma: 1,000 short sentences in 5.0 s and 50,000 in 231 s (about 200/s) `[VERIFIED: live spike]`: seeding a 20k-note fixture DB costs about 100 s of embedding unless cached.
- Embedding is deterministic: two batch runs identical; batch-vs-single differs by max 6.7e-07 per component `[VERIFIED: live spike]`. Index-time batch vs query-time single embedding is therefore safe.
- fastembed's `query_embed()` / `passage_embed()` **do not** add Gemma's prefixes: `cos(query_embed(t), embed(t)) = 1.0`, `cos(query_embed(t), embed("task: search result | query: "+t)) = 0.877` `[VERIFIED: live spike]`. The embedder adapter must prepend `task: search result | query: ` to queries and `title: none | text: ` to notes itself and store that prefix config in `brain_meta` (STOR-04). Prefix source: fastembed model description `[CITED: TextEmbedding.list_supported_models() description for google/embeddinggemma-300m]`.
- Gemma raw norms are about 1.0; still L2-normalise in the adapter so the score semantics never depend on the model.
- TypeDB's `$s` is true cosine in [-1, 1]: max |TypeDB - numpy| = 4.2e-07 over 120 comparisons, negative values occur (min -0.059) `[VERIFIED: live spike]`. Floors calibrated with numpy transfer 1:1.

### Alternatives Considered
| Instead of | Could Use | Tradeoff |
|------------|-----------|----------|
| embeddinggemma-300m | `jina-embeddings-v2-base-de` | Apache-2.0 (no Gemma Terms), German/English focus; 2 GB RSS, 8k-token input; ranks second on the toy set. Switch only if the dev eval says it is not worse and the Gemma licence matters to the user |
| embeddinggemma-300m | multilingual MiniLM (384-d) | 3.6x faster, half the vector size, but paraphrase-tuned and 128-token truncation; worse hit@1 here |
| Exact scan shape (S1) | ANN shape with low floor + Python floor | ANN is 3-47 ms but lossy (see Pitfall 1); only worth it above roughly 100k notes (not a v1 scale) |
| TypeDB `contains` concept leg | In-process concept-name cache | Faster (no round trip) but a second copy of state that must be invalidated; not needed at 10k concepts (6 ms) |

**Installation (executor):**
```bash
uv add "fastembed==0.9.1"        # numpy comes with it
```
**Version verification:** `fastembed 0.9.1` installed into a scratch Python 3.14 venv together with `numpy 2.5.5`, `onnxruntime 1.32.0`, `tokenizers 0.23.3`, `huggingface-hub 1.33.0` `[VERIFIED: live spike, uv pip install output]`. The legitimacy seam published-at for fastembed: `2026-10-24T18:23:45Z`, repo `https://github.com/qdrant/fastembed`.

## Package Legitimacy Audit

Run via `gsd_run query package-legitimacy check --ecosystem pypi fastembed numpy onnxruntime`.

| Package | Registry | Age | Downloads | Source Repo | Verdict | Disposition |
|---------|----------|-----|-----------|-------------|---------|-------------|
| fastembed | PyPI | latest release 2026-10-24 | unknown (seam could not read) | github.com/qdrant/fastembed | SUS (`unknown-downloads`) | Flagged: planner adds `checkpoint:human-verify` before first `uv add` |
| numpy | PyPI | latest release 2026-11-15 | unknown | none returned by seam | SUS (`too-new`, `unknown-downloads`, `no-repository`) | Flagged: same checkpoint (it arrives transitively via fastembed; no direct add needed) |
| onnxruntime | PyPI | n/a | unknown | n/a | SUS (reason `unknown-downloads`, output truncated at the third entry) | Flagged: transitive of fastembed |

**Packages removed due to SLOP:** none.
**Packages flagged SUS:** `fastembed` [WARNING: flagged as suspicious — verify before using.], `numpy` [WARNING: flagged as suspicious — verify before using.], `onnxruntime` [WARNING: flagged as suspicious — verify before using.]. Honest reading, same as Phase 1: the seam's download-count source returns null and two latest releases are days old; all three are well-known projects, `fastembed` is named in STACK.md and was installed and benchmarked here, and `fastembed`'s declared repo is the Qdrant one. The checkpoint is still required by protocol: confirm `uv.lock` resolves `fastembed==0.9.1` from PyPI before the first `uv add`. No other new package is recommended; the HF model repos used (`onnx-community/embeddinggemma-300m-ONNX` etc.) are downloaded by fastembed at runtime from Hugging Face (network access on first use only; unauthenticated downloads worked).

## Architecture Patterns

### System Architecture Diagram

```
            caller (Phase 4 plugin / eval runner / CLI "brain recall")
   RecallRequest(query, context?, already_injected, budget_chars, now, trace)
                                   |
                                   v
 +------------------------ RecallEngine (core, pure) -------------------------+
 | 1 normalise query (NFKC, cap 2k chars; context appended if given)          |
 | 2 embed_query() ------------------------------> Embedder port (fastembed)  |
 |       |                                         ~7 ms warm; cold => return  |
 |       v                                         empty (never block)         |
 | 3 ONE READ transaction (one snapshot) -------------------------------------+---> TypeDB (READ tx; writes rejected TSV9)
 |    a S1 vector leg: exact scan stage + policy stage, floor_low, limit 100   |        stage 1: search ($e bound => exact)
 |    b S2 concept leg: query contains concept-name, then notes, hub cap       |        stage 2: let $ok in is_recallable($n)
 |    c classify: vector hit (cos >= floor) | concept-confirmed (>= floor_c)   |
 |       seeds = top ~8 fused; none => EMPTY (RECL-05)                         |
 |    d S3/S4 expansion by seed ids (given rows): 1 hop note_link, 2nd hop     |
 |       from top-3, rare-concept hop; policy applied to every neighbour       |
 | 4 RRF fuse legs (rank only) -> x recency x staleness x links, hop decay     |
 | 5 drop already_injected, apply budget (greedy, skip-and-continue), cap N    |
 | 6 build RecallTrace (every candidate: legs, factors, decision, reason)      |
 +--------------------------------------+--------------------------------------+
                                        v
        RecallResult(notes[], trace?, stats{chars, timings_ms, rows_per_leg})
        (no writes; last_used_at touch is the caller's async job, Phase 6)

 eval/: fixtures (JSONL, clusters) --seed via Repository--> throwaway test_<uuid> DBs
        runner: for each query -> RecallEngine -> metrics (+Wilson / cluster bootstrap)
        sealed heldout: manifest + encrypted blob; never decrypted in this phase
```

### Recommended Project Structure
```
src/typedb_brain/
  core/
    recall.py        # RecallEngine: plan -> fetch -> classify -> fuse -> budget -> trace
    rank.py          # pure: rrf(), factors (recency, staleness, links, hop decay)
    budget.py        # pure: greedy fill with per-note char cost
    trace.py         # RecallTrace dataclasses + to_json()
    ports.py         # Embedder, NoteReader protocols (read side of Repository)
  adapters/
    embedder/fastembed_embedder.py   # prefixes, L2 normalise, warm-up, ready flag
    embedder/fake.py                 # deterministic hash vectors for unit tests
    typedb/queries/vector.py         # S1 and threshold literal (only plan-sensitive file)
    typedb/queries/recall.py         # S2-S4, policy-reason diagnostics
eval/
  fixtures/dev/*.jsonl               # clusters: notes, concepts, links, supersessions, reviews, queries
  fixtures/background.py             # deterministic seeded distractor generator
  heldout/heldout-v1.sealed          # encrypted blob (or out-of-tree), + MANIFEST.json
  runner.py metrics.py intervals.py seed.py cache.py
  results/dev-baseline-<date>.json   # includes model id, prefix hash, floors, versions, manifest hash
  target.toml                        # written after the first dev baseline
tests/unit/ (rank, budget, metrics, trace, fake-embedder engine), tests/integration/ (S1 parity, policy parity, canary, read-only)
```

### Pattern 1: S1 exact vector scan, policy in a later stage (the key query shape)
**What:** The search stands in its own `match` stage together with the joins that bind the owner, then the policy function runs in the next `match` stage over only the above-floor rows. The planner then executes the search as a bound-attribute exact cosine check; results equal brute force.
**When to use:** Every vector candidate query. Threshold and `limit` are validated literals (Phase 1 F5/F8); the query vector is a `given` variable.
```typeql
# Source: live spike (exact.py / gpol.py), Phase 1 RESEARCH F4-F8 for given/threshold rules
given $q: vector(768, "float32");
match
  let $e, $s in cosine_similarity_search(embedding, $q, 0.4);
  $n isa note, has embedding $e, has note_id $i;
  select $n, $i, $s;
match
  let $ok in is_recallable($n);
  select $i, $s;
  sort $s desc;
  limit 100;
```
Measured with policy (reviews on half the steering notes, 5 percent superseded) on 50,000 templated notes plus 40 hand notes: 0 mismatches against numpy+Python-policy over 3,111 / 1,354 / 477 expected rows at floors 0.3 / 0.4 / 0.5; latency median 209 / 189 / 188 ms, p95 431 / 235 / 215, max 575 / 263 / 235 `[VERIFIED: live spike gpol.py]`. At t=0 (no statistics wait) and after 2 s the shape was equally exact at 1k and 5k notes `[VERIFIED: live spike dbg6.py]`. Scaling of the same plan class: 4 ms (1k), 15 ms (5k), 28 ms (10k), 55 ms (20k), 170-180 ms (50k) `[VERIFIED: live spike]`; roughly 3.5 microseconds per note, so the 1.5 s deadline holds to about 300k notes by extrapolation `[ASSUMED]`.
**Guard:** the plan is cost-based, so the shape is a convention the server does not guarantee. Keep a regression test that compares S1 against a numpy brute force on a clustered 3-5k fixture and **fails** on any missing row (this also catches an RC bump that changes the planner), and report "exact-vs-ANN parity" in the eval card.

### Pattern 2: Concept keyword leg and expansion by seed ids
```typeql
# S2 reverse contains: query text on the left, concept name on the right. 6 ms at 10k concepts.
given $q: string;
match $c isa concept, has concept_name $cn; $q contains $cn;
select $cn;
# then notes for the chosen concept names (given rows), policy applied; cap hub concepts first (below)
given $cn: string;
match $c isa concept, has concept_name == $cn; mention (concept: $c, note: $n);
  let $ok in is_recallable($n); $n has note_id $i;
select $cn, $i;

# S3 one hop over note_link in both directions, excluding supersession; 8 seeds in 2-3 ms
given $s: string;
match $a isa note, has note_id == $s;
  $l isa note_link, links ($a, $b);
  not { $b is $a; }; not { $l isa supersession; };
  let $ok in is_recallable($b); $b has note_id $bi;
select $s, $bi;

# S4 shared-concept hop, only through rare concepts. Count first (18 ms for 8 seeds), then fetch members (2 ms)
given $s: string;
match $a isa note, has note_id == $s; mention (note: $a, concept: $c); $c has concept_name $cn;
  mention (concept: $c, note: $m);
reduce $k = count($m) groupby $cn;
```
Timings `[VERIFIED: live spike kw.py, exp.py]`: equality lookup of 12 tokens + mention join + policy 22 ms (490 rows); reverse `contains` 6.3 ms (returned exactly `elster, köln, umsatzsteuer, voranmeldung`); `contains` + mentions + policy 27 ms; forward `contains` 2.7 ms; `like "^kunde-0001.*"` **687 ms** (never use `like` in the hot path); listing all 10k names 119 ms. Uncapped shared-concept hop returned **8,069 rows in 477 ms** for 8 seeds because hub concepts have hundreds to 1,600 mentions (`bug` 1639, `decision` 1618). Capped to concepts with at most 20 mentions it is 18 + 2 ms. 2-hop chain from 3 seeds: 1.5 ms.
Rules: (1) `contains` is case-sensitive substring: lowercase + NFKC both when writing concepts (Phase 5) and when querying, and re-check word boundaries in Python (a concept `uv` would otherwise match inside other words). (2) Never use `or` inside these queries (#8062/#8065 duplicates): expansion is two directions in one `links ($a, $b)` pattern or separate queries; de-duplicate by `note_id` in Python regardless. (3) The `$l isa supersession` exclusion works because `supersession` is a `note_link` subtype with `newer as source, older as target`. (4) Expansion neighbours go through `is_recallable` too, so a superseded neighbour never enters through a link.

### Pattern 3: Fusion, floor gate, ranking factors, budget
- **Legs:** vector (rank by cosine desc), concept (rank by number of matched distinct concepts, then rarity `1/ln(2+mentions)`), expansion (rank = seed's fused rank, hop decay 0.6 per hop, only one entry per neighbour = best path).
- **RRF:** `score = sum_leg w_leg / (60 + rank_leg)`, `w = 1.0` for vector and concept, expansion entries carry `0.6^hop` of their seed's RRF share. k = 60 is the usual RRF constant `[ASSUMED: training knowledge, Cormack et al.]`; RRF is rank-only, so the cosine floor stays a separate hard gate (ARCHITECTURE Pattern 3).
- **Floor gate (RECL-05):** run S1 at `floor_low` (concept-confirmed floor), classify rows with cosine >= `floor` as vector hits and rows in `[floor_low, floor)` as eligible only when concept-matched. **Seeds = vector hits plus concept-confirmed notes. No seeds means return nothing** (expansion alone can never create a result). `floor` and `floor_low` come from calibration (below) and are stored with the embedder id; defaults to start from for gemma: `floor = 0.42`, `floor_low = 0.35` `[ASSUMED, derived from the toy-set sweep, to be replaced by dev calibration]`.
- **Factors (multiplicative, each clamped to [0.5, 1.2] so they reorder but cannot override RRF; Pitfall 23 says decay orders, never hides):** recency = `0.5 + 0.5 * 0.5^(age_days / half_life)` with half-life by category (project_fact 180 d, learned_workflow 365 d, user_preference and architectural_rule no decay) ; staleness from `last_used_at` (never-used or recently used = 1.0, unused for > 90 d = 0.9) ; links = `1 + 0.1 * ln(1 + link_count)` capped at 1.2. All numbers are `[ASSUMED]` starting values; tune on dev only, one change at a time, judged with the paired exact (McNemar) test below.
- **Budget (RECL-01 groundwork):** per-note cost = `len(content) + 80` chars of rendering overhead (the fence itself is Phase 4); greedy by final score, skip a note that does not fit and continue, hard cap of 8 notes `[ASSUMED]`; budget default 3,000 chars. Drop exact-duplicate content (normalised hash). `already_injected` ids are removed before the budget step with trace reason `already_injected`.
- **Read-only:** a READ transaction rejects writes: `[TSV9] Data modification queries require either write or schema transactions.` and the probe note did not exist afterwards `[VERIFIED: live spike gpol.py]`. Open `TransactionType.READ` only in the recall repository and assert `TSV9` in an integration test.

### Pattern 4: Embedder adapter
`FastembedEmbedder(model_id, cache_dir, query_prefix, doc_prefix)`: `embed_query(text)`, `embed_documents(texts)` (batch 64), `dim`, `model_id`, `prefix_fingerprint`, `ready` (constructed in a warm-up thread, `lazy_load=True` exists in the constructor signature `[VERIFIED: live spike, inspect.signature]`). Until `ready`, `RecallEngine` returns empty. Normalise to unit L2. Reject non-finite or all-zero vectors before sending (server also rejects: Phase 1 F10; an all-zero embedding must be a surfaced error, not "no result"). The model cache directory is a parameter (Phase 4 passes `$HERMES_HOME/typedb_brain/models`). Whether fastembed can be forced offline after first download (`local_files_only` through `**kwargs`) was not tested `[ASSUMED]`; make the first download an explicit command and test the offline path in the plan.

### Pattern 5: Recall trace (RECL-06)
JSON-serialisable dataclass, one object per recall, one entry per candidate considered:
```json
{"trace_version": 1, "query": "...", "db": "test_ab12", "embedder": {"model_id": "google/embeddinggemma-300m", "dim": 768, "prefix_fp": "..."},
 "config": {"floor": 0.42, "floor_low": 0.35, "rrf_k": 60, "weights": {"vector": 1.0, "concept": 1.0}, "budget_chars": 3000, "max_notes": 8},
 "timings_ms": {"embed": 7, "vector": 38, "concept": 9, "expand": 4, "rank": 1, "total": 62},
 "empty_reason": null,
 "candidates": [{"note_id": "n01", "category": "project_fact",
   "legs": {"vector": {"rank": 1, "cosine": 0.502}, "concept": {"rank": 2, "concepts": ["umsatzsteuer"]}, "expansion": null},
   "rrf": 0.0325, "factors": {"recency": 0.97, "staleness": 1.0, "links": 1.05, "hop": 1.0}, "final": 0.033,
   "decision": "injected", "reason": null, "chars": 164}]}
```
`decision` is `injected` or `excluded`; `reason` is one of `below_floor`, `budget`, `max_notes`, `already_injected`, `duplicate`, `no_seed`, `filtered:superseded` (with `by` = newer note id), `filtered:candidate`, `filtered:rejected`, `filtered:retracted`. Policy-excluded notes are invisible to the production query (they are filtered in stage 2), so the filter reasons come from a **diagnostic-only** path that runs only when `trace=True`: take the rows S1 returned before the policy stage and look each one up with four separate simple matches (superseded-by, review decision, retraction, category). Those four queries are untested `[ASSUMED]` shapes made of known-good patterns (`supersession (older: $n, newer: $m)`, `review (note: $n) has decision $d`); verify them in the plan's first task. The production path must stay free of them.

### Pattern 6: Deterministic fixtures without an LLM at run time
- **Static authored clusters.** A "session cluster" is a JSONL file describing one story: notes (id, category, language, text, `valid_from`, `recorded_at`, `last_used_at`), concepts with mentions, typed links, supersession pairs, review decisions, retractions, and the queries that target it with `gold` ids, `acceptable` ids (relevant neighbours, so injected-irrelevant is not over-penalised), `forbidden` ids (superseded/candidate/rejected/retracted notes that must never appear), `category`, optional `context`. Authoring happens once, in the plan (by Claude, then frozen and hashed); nothing is generated at eval time.
- **Seeded background.** Padding with distractors uses a seeded template generator committed with the repo (spike version: `gen.py`, 9 template families DE and EN, `random.Random(7)`, de-duplicated). Output must be hashed in a unit test. It is adversarial for HNSW (very dense near-duplicate clusters), which is useful for volume tests but **not** a realistic hit-rate distractor: for the dev baseline add a hand-written near-miss layer (same topic, different fact) per cluster.
- **Embeddings are not committed.** They are computed at seed time with the real model and cached in a gitignored `.eval-cache/` keyed by `sha256(model_id | prefix_fp | text)`; determinism was verified above. Record `fastembed`/`onnxruntime` versions in each result.
- **Guard against query/note vocabulary overlap** (Pitfall 11, when the same author writes both): a unit test computes token Jaccard between each query and its gold notes and reports the median per category in the dataset card; flag, do not fail, above 0.30 `[ASSUMED threshold]`. Include a real-phrasing source: `~/.hermes` holds real session state; mining it for vague phrasing is possible but its contents are private TaxOn work, so do not commit raw text (user decision, see Open Questions).

### Pattern 7: Cross-project canary (ISOL-03)
Create `test_<uuid>` databases A and B with the same schema through the Phase 2 migration path. Seed A with a note containing a unique marker (`CANARY-<uuid4>`) whose topic text also appears as a query, and seed B with unrelated notes carrying a different id prefix. Run (i) the exact marker text, (ii) a topic paraphrase, and (iii) the full dev query set against B; assert zero returned ids that belong to A. **Control:** the same queries against A must return the marker note, otherwise the test is vacuous. Isolation is structural: the engine and repository take no project argument; any recall-level cache must be keyed by the database name (a cache keyed only by query/session text is the realistic leak path in Phase 4). Add a unit test that constructing two engines on two repositories shares no state (no module/class attributes holding results).

### Anti-Patterns to Avoid
- **Putting `is_recallable` in the same `match` stage as the search.** Flips the plan to the lossy ANN path. Use S1.
- **Treating `limit` as the candidate count.** Rows above the threshold are all materialised first (Pitfall 9); the `limit 100` bounds only what returns to Python. At floor 0.30 on 50k notes, 575 ms worst case was measured.
- **`like` for concept matching** (687 ms at 10k concepts). Use reverse `contains` plus a Python word-boundary check.
- **Uncapped shared-concept expansion** (8k rows, 477 ms).
- **Running the #8063 shape** (Phase 1 F16): the recall query set must stay within the shapes verified here and in Phase 1 F12-F14.
- **Counting concept-only or expansion-only hits as seeds without a cosine check**: lets common concepts inject unrelated notes.
- **Mutating anything in the recall path**, including `last_used_at`.
- **Reading the heldout files while tuning**, or putting dev and heldout queries about the same cluster in both sets.

## Don't Hand-Roll

| Problem | Don't Build | Use Instead | Why |
|---------|-------------|-------------|-----|
| Cosine search over notes | numpy matrix cache in process | TypeDB S1 (exact plan) | Keeps one store, no cache invalidation; 190 ms at 50k notes. A numpy brute force is only the **test oracle** |
| Policy (superseded/candidate/rejected/retracted) | Python filtering of rows | `is_recallable` schema function in the second stage | One definition; proven equal to the Python mirror |
| Escaping query text | string building | `given` + `given_rows`; validated literals for threshold/limit only | Phase 1 F1/F5/F8 |
| Model download/caching | custom downloader | fastembed `cache_dir` | Works; explicit setup step avoids hot-path download |
| Proportion intervals | normal approximation | Wilson score interval (few lines) | Correct at n=10..112 and p near 1 |
| Significance of config changes | eyeballing | exact McNemar (binomial) on paired per-query hit/miss | With 0 discordant against, 7 discordant wins give p = 0.016 (table below) |
| Encryption of the heldout blob | custom crypto | `openssl enc -aes-256-cbc -pbkdf2 -salt` via subprocess (OpenSSL 4.1.1 at `/opt/homebrew/bin/openssl`; `/usr/bin/openssl` LibreSSL 3.3.6 also accepted `-pbkdf2`) `[VERIFIED: live]` | No new dependency; `age` is not installed |
| Rank fusion libraries | `ranx` etc. | 15-line RRF | Trivial and fully testable |

**Key insight:** the only genuinely subtle piece is that TypeDB's vector search is plan-dependent. Everything else is plain Python over small result sets.

## Runtime State Inventory

Not applicable: greenfield phase (no rename/refactor/migration). The phase adds read-side code and eval assets only. Phase 2's schema is consumed, not changed (apart from interface needs listed in Open Questions).

## Common Pitfalls

### Pitfall 1: Lossy HNSW path hides the best notes (the biggest finding)
**What goes wrong:** Same query, same data, different rows depending on the planner's choice. With a policy predicate in the same stage as the search, gold notes vanish as the DB grows.
**Evidence** `[VERIFIED: live spike ann.py]` (floor 0.40, 35 positive queries, gold = any gold note returned; 40 hand notes inserted first among N templated distractors):

| N notes | Planner-joined/ANN shape C and standalone ANN shape A | ANN with floor 0.25 then Python floor (shape B) | Exact S1 |
|---|---|---|---|
| 1,000 | 35/35 | 35/35 (3 ms) | exact by construction (gold-oracle run only at 50k) |
| 10,000 | 22/35 | 33/35 (13 ms) | not run on this corpus (set-parity vs numpy at 1k and 5k: 0 missed) |
| 20,000 | 17/35 | 28/35 (25 ms) | not run on this corpus |
| 50,000 | 13/35 | 29/35 (47 ms) | 35/35 (180 ms; 0 set mismatches over 1,369 rows) |

A trivially true filter (`not { supersession (older: $n); }`, nothing superseded) lost 1/212 rows at 500 notes and 31/2,563 at 10,000 `[VERIFIED: live spike dbg5.py]`. On a natural (non-templated) corpus of 4,377 sentences from this project's planning docs, the standalone ANN shape recalled 0.993 of the exact rows at floor 0.4 (min 0.71) and 1.000 at floors 0.5/0.6 `[VERIFIED: live spike natural.py]`. So the loss is severe on dense near-duplicate clusters and mild on diverse text; real notes are somewhere in between and the eval must not depend on luck.
**Why:** `[VERIFIED: rc1 source executor/instruction/vector_search_executor.rs:48,163,195-208]` ANN path starts at `INITIAL_ANN_COUNT = 16`, multiplies `k` by 4 only while the last returned result is still above the threshold, and the index uses usearch defaults (`connectivity: 0, expansion_add: 0, expansion_search: 0` in `concept/index/per_type_vector_index.rs:47-49`; usearch's defaults are about 16/128/64 `[ASSUMED]`). The bound-attribute branch (`if self.attribute_bound`, line 163) is an exact cosine per row; the planner prices a bound attribute at cost 0.0 versus a scan estimate otherwise (`compiler/.../planner/vertex/constraint.rs:549-553`).
**How to avoid:** S1 shape only; parity regression test against brute force; no policy in the search stage.
**Warning signs:** latency that is flat and tiny (2 ms at 50k) for a query that should scan; gold notes missing only at larger N; different results for the "same" query after adding a predicate.

### Pitfall 2: One cosine floor cannot separate near-topic negatives
**What goes wrong:** Tuning the floor to make empty-correct 100 percent on obvious off-topic queries leaves on-domain unanswerable questions injecting plausible but wrong notes.
**Evidence** `[VERIFIED: live spike, toy set, gemma with prefixes; 36 positive, 8 off-domain, 8 on-domain negatives]`:

| floor | gold kept | off-domain negatives leaking | on-domain negatives leaking |
|---|---|---|---|
| 0.30 | 36/36 | 0/8 | 7/8 |
| 0.35 | 35/36 | 0/8 | 7/8 |
| 0.40 | 35/36 | 0/8 | 6/8 |
| 0.45 | 31/36 | 0/8 | 3/8 |
| 0.50 | 25/36 | 0/8 | 0/8 |
| 0.55 | 17/36 | 0/8 | 0/8 |

Score distributions (gemma + prefixes): gold-note cosine min 0.331, 10th pct 0.434, median 0.533, max 0.701; off-domain negative top-1 max 0.27; on-domain negative top-1 up to 0.49; non-gold pairs 99th percentile 0.397. For comparison MiniLM: gold median 0.474, on-domain negatives up to 0.73 (worse separation).
**How to avoid:** calibrate on the real dev set with a sweep; choose the floor by an explicit rule, e.g. the largest floor that keeps dev gold-recall (hit@5) within a tolerance of its maximum, then report the on-domain-negative leak rate as its own line; consider a second guard (injected only if within a margin of the top-1 score) as a dev-tunable option `[ASSUMED, untested]`. Store floor with the model id; re-calibrate after any model, prefix or schema change (Pitfall 8 in PITFALLS).
**Warning signs:** injected-irrelevant rate rising as hit@k rises.

### Pitfall 3: Eval that measures the wrong thing
Hit rate at k is not answer quality; tiny categories make intervals huge (n=10 at p=0.8 gives a 95 percent Wilson interval of [0.49, 0.94], half-width 0.23). Report per-category counts and intervals, never a bare percentage; compare configurations with paired tests; keep dev tuning to one change at a time. Do not claim a target with false precision (PITFALLS 11).

### Pitfall 4: Heldout contamination
Dev and heldout sharing a cluster (the same facts) leaks. Split by whole cluster. The authoring agent has seen the plaintext; the barrier is aimed at accidental reads and a burned gate, not an adversary (see Heldout sealing).

### Pitfall 5: Cold embedder or missing model on the hot path
First download is 1.24 GB; ONNX session creation takes up to seconds when the file cache is cold. The engine returns empty when `ready` is false and never triggers a download; surface a one-time notice instead (Phase 4).

### Pitfall 6: Recall-level caches keyed without the database
A cache keyed by `(session_id, hash(query))` (ARCHITECTURE read path step 7) is shared across projects in a multiplexed host. Key it by `(db_name, session_id, hash)`.

### Pitfall 7: Query shape drift on an RC bump
S1's exactness is a planner outcome. The parity test and the Phase 1 shape tests must be in the "re-run on every RC bump" list in the runbook.

### Pitfall 8: Eval bias from templated distractors
Dense template clusters inflate HNSW loss and also make near-duplicate cosines unrealistically high. Use them for volume tests (EVAL-07, Phase 6) and for the parity test; build the dev baseline's distractors from hand-written near-miss notes plus a modest generated background (for example 2,000 notes) and report the background size in the result file.

## Code Examples

### Threshold and limit literals (Phase 1 Pattern 3, reused)
```python
import math
def threshold_literal(x: float) -> str:
    x = float(x)
    if not math.isfinite(x) or not -1.0 <= x <= 1.0:
        raise ValueError(f"cosine threshold must be finite and within [-1, 1], got {x!r}")
    return repr(x)
def limit_literal(n: int) -> str:
    n = int(n)
    if not 1 <= n <= 1000:
        raise ValueError("limit out of range")
    return str(n)
```

### S1 call with the shared driver (read transaction)
```python
# Source: spike tdb.py/exact.py, driver API as in Phase 1 RESEARCH
S1 = (
    'given $q: vector({dim}, "float32");\n'
    "match let $e, $s in cosine_similarity_search(embedding, $q, {thr}); "
    "$n isa note, has embedding $e, has note_id $i; select $n, $i, $s;\n"
    "match let $ok in is_recallable($n); select $i, $s; sort $s desc; limit {lim};"
)
def vector_candidates(driver, db, qvec, floor, limit, dim):
    q = S1.format(dim=int(dim), thr=threshold_literal(floor), lim=limit_literal(limit))
    with driver.transaction(db, TransactionType.READ) as tx:
        res = tx.query(q, given_rows=[{"q": [float(x) for x in qvec]}]).resolve()
        return [(r.get("i").as_attribute().get_value(), r.get("s").try_get_value()) for r in res.as_concept_rows()]
```
(`dim` comes from the embedder/`brain_meta`, never from user text.)

### RRF + Wilson interval + exact McNemar (stdlib only)
```python
from math import sqrt, comb
def rrf(rank_lists: dict[str, list[str]], weights: dict[str, float], k: int = 60) -> dict[str, float]:
    out: dict[str, float] = {}
    for leg, ids in rank_lists.items():
        for r, nid in enumerate(ids, 1):
            out[nid] = out.get(nid, 0.0) + weights[leg] / (k + r)
    return out

def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    p = k / n; d = 1 + z*z/n; c = p + z*z/(2*n); h = z*sqrt(p*(1-p)/n + z*z/(4*n*n))
    return (c - h) / d, (c + h) / d

def mcnemar_exact(b: int, c: int) -> float:       # b = A hit/B miss, c = A miss/B hit
    n, k = b + c, min(b, c)
    return min(1.0, 2 * sum(comb(n, i) for i in range(k + 1)) / 2**n)
```
Cluster bootstrap for MRR/hit@k: resample whole clusters with `random.Random(seed)` (2,000 resamples, percentile interval); queries within a cluster are not independent, so plain Wilson on queries is optimistic for dev-set totals; report both.

### Interval and power numbers (computed this session)
| n | observed p | Wilson 95% | half-width |
|---|---|---|---|
| 10 | 0.80 | [0.49, 0.94] | 0.23 |
| 14 | 0.79 | [0.52, 0.92] | 0.20 |
| 60 | 0.80 | [0.68, 0.88] | 0.10 |
| 80 | 0.80 | [0.70, 0.87] | 0.09 |
| 100 | 0.80 | [0.71, 0.87] | 0.08 |
| 112 | 0.80 | [0.72, 0.87] | 0.07 |

Exact McNemar: with zero discordant pairs against, 7 wins give p = 0.0156, 8 give 0.0078, 12 give 0.0005. With n=112 dev queries a change that flips fewer than about 7 queries is not distinguishable from noise: state this as the minimum detectable effect (roughly 6 percentage points at best) in the dataset card.

## Eval Design

**Categories (8) and counts.** Per category: dev 14 (112 total, >= 100), heldout 10 (80 total, >= 60 and >= 10 each). All counts are plan-level decisions, adjustable if the user prefers fewer categories.
1. `direct` (query shares key terms with the gold note)
2. `paraphrase` (same fact, different wording; DE and EN)
3. `cross-lingual` (German query for English note and the reverse; the user's corpus is German tax content plus English dev talk)
4. `anaphora` (vague follow-ups such as "what did we decide about that?"; evaluated with the `context` field the caller supplies; query formation itself is Phase 4)
5. `temporal-current` (query matches a superseded note and its newer replacement; gold = the newer, forbidden = the older)
6. `multihop` (gold reachable only through `note_link` or rare-concept expansion; run with expansion on and off for the ablation)
7. `gated` (candidate, rejected or retracted notes that match textually; gold = nothing or an accepted alternative; forbidden ids listed) 
8. `negative` split into `negative-offdomain` and `negative-near` as reporting sub-lines (both count as empty-correct; near-domain is the hard one). Make each sub-line >= 5 per set and the pair >= 10.
The cross-project canary (ISOL-03) is separate, not a scored category.

**Metrics (definitions the planner should copy).**
- `hit@k` (k = 1, 3, 5): any gold id among the first k *injected* notes after floor, dedup and budget. `MRR`: reciprocal rank of the first gold id in the injected order, 0 when absent. Computed on positive categories only.
- `injected-irrelevant rate`: injected notes not in `gold ∪ acceptable`, divided by injected notes; also the share of queries with at least one such note.
- `empty-correct rate`: share of negative queries with zero injected notes.
- `stale-leak rate`: share of queries where any `forbidden` id was injected. Hard invariant: must be 0; any nonzero value is a bug, not a score.
- `cross-project leaks`: canary count, must be 0.
- `injected chars`: mean and p95 per query; `latency`: embed, vector, concept, expand, total; p50/p95/max; record N notes in the DB and background size.
- Report each as `value [95% interval] (k/n)` per category and overall; overall dev numbers get both Wilson and cluster-bootstrap intervals.

**Baseline and target.** Dev baseline = default config, no tuning, recorded in `eval/results/dev-baseline-<date>.json` with: embedder id + prefix fingerprint + dimension, floors, weights, schema version, TypeDB image digest, driver, fastembed and onnxruntime versions, fixture manifest hash, background size. `eval/target.toml` is written after that result, in a separate commit, containing the target hit@5 (and the 0-leak invariants) and the metric definitions' version. Suggested rule for the user to confirm: target = Wilson lower bound of the baseline dev hit@5 rounded down to the nearest 5 points `[ASSUMED]`, because the heldout will score below a tuned dev set.

**Heldout sealing options.**
- Option A (recommended): author the heldout clusters and queries as `eval/heldout/heldout-v1.jsonl`, then immediately run a seal script: `openssl enc -aes-256-cbc -pbkdf2 -salt -in ... -out heldout-v1.sealed -pass stdin`, compute SHA-256 of the plaintext and the sealed file, write `MANIFEST.json` (counts per category and cluster ids, hashes, authoring date), delete the plaintext. The passphrase is chosen by the user and not stored in the repo; Phase 6's gate asks the user for it, which also enforces the confirmation. A unit test verifies the sealed file hash against the manifest without decrypting.
- Option B: plaintext outside the working tree (for example under the user's home), manifest with hashes in the repo. Simpler, no passphrase, weaker (any process with file access can read it).
- Both need the heldout authored by a step that is not the tuning step, and a loader that refuses heldout fixtures without an explicit `--confirm-heldout` flag (superseded by the 03-CONTEXT W4 amendment: the Phase 3 loader takes `confirm=True`, and `--confirm-heldout` belongs to the Phase 6 gate command); the run ledger itself is EVAL-03 in Phase 6, but the refusing loader and manifest belong in Phase 3 (the roadmap criterion is "exists, sealed, never run").
- Dev fixture files also get a manifest hash recorded in each result so a quietly edited dev set shows up.

## State of the Art

| Old Approach | Current Approach | When Changed | Impact |
|--------------|------------------|--------------|--------|
| ARCHITECTURE: "recall query built with vector as literal, policy function in the same query" | `given` vector, S1 two-stage shape | this research | The old shape returns approximate results; also vector binds (Phase 1 F4) |
| ARCHITECTURE: filtered vector search 2-96 ms at 5k | Filtered search in the same stage is fast because it is lossy | this research | Latency was measured on the ANN path; the exact path costs about 3.5 microseconds per note |
| PITFALLS 9: "k=16, x4" implies a threshold query is exact | It is approximate, with an exact fallback only when the planner binds the attribute first | rc1 source | Calibrate floors with exact scores; parity-test the shape |

**Deprecated/outdated:** ARCHITECTURE's single-pipeline `limit 30` vector query; the assumption that `is_recallable` can sit beside the search.

## Assumptions Log

| # | Claim | Section | Risk if Wrong |
|---|-------|---------|---------------|
| A1 | Phase 2 schema provides a way to mark retraction (`retraction` relation or equivalent) and the policy functions `is_approved`/`is_recallable` in the shape used in the spike (policy functions take the note as argument; `is_approved` includes `not` rejected and `not` retracted; supersession counts only when the newer note is approved) | RECL-03, Pattern 1 | Phase 3 fixtures and the policy mirror need the final Phase 2 names; the planner must read the Phase 2 schema first. The spike schema (`tdb.py`) is a stand-in. ARCHITECTURE's schema has no retraction relation (STOR-07 is Phase 5) |
| A2 | Recall ranking defaults (RRF k=60, weights 1.0, hop decay 0.6, factor shapes and ranges, half-lives, 8-note cap, 80-char overhead) | Pattern 3 | Wrong defaults only lower the baseline; tuning on dev fixes them. Not measured on real data |
| A3 | Calibrated floors for gemma (`floor` 0.42, `floor_low` 0.35) | Pattern 3, Pitfall 2 | Derived from a 44-query toy set; the real dev sweep replaces them |
| A4 | usearch default HNSW parameters (about 16/128/64) | Pitfall 1 | Only explanatory; the measured loss does not depend on it |
| A5 | S1 stays exact up to roughly 300k notes (linear extrapolation) | Pattern 1 | Irrelevant below 50k (tested); revisit only for much larger projects |
| A6 | Offline use of fastembed after first download (`local_files_only`) works | Pattern 4 | A recall path that tries to download would block; test in plan |
| A7 | The four diagnostic policy-reason queries behave as simple matches | Pattern 5 | Trace reasons for filtered notes would need another query shape; non-hot path |
| A8 | Target rule "Wilson lower bound of dev hit@5, rounded down to 5 points" | Eval Design | A user decision; changes only the number |
| A9 | Category plan (8 categories, 14 dev / 10 heldout each) and query-vocabulary overlap threshold 0.30 | Eval Design | User may want other categories; planner can rebalance as long as >= 100 / >= 60 / >= 10 per category hold |
| A10 | RRF constant and 15-line implementation suffice (no library) | Don't Hand-Roll | Low |
| A11 | Gemma Terms of Use are acceptable for a personal local tool (README line only) | Standard Stack | Licence note is already planned for Phase 6; jina-v2-base-de is the Apache-2.0 fallback |

## Open Questions (RESOLVED)

1. **Heldout sealing mode: encrypted blob with a user-held passphrase (A) or out-of-tree plaintext (B)?**
   - Known: both fit the roadmap wording; A enforces confirmation at Phase 6 by construction.
   - Unclear: whether the user wants to manage a passphrase.
   - Recommendation: A, decided at planning time with the user. Needs `/gsd-discuss-phase 3` or an explicit checkpoint.
   - RESOLVED: Option B, plaintext out of tree (`~/.local/share/typedb_brain/heldout/heldout-v1.jsonl`, dir 0700, file 0600), only `eval/heldout/MANIFEST.json` in the repo. The loader needs `confirm=True` and a hash match; `--confirm-heldout` belongs to the Phase 6 gate command (03-CONTEXT.md Claude's Discretion "Heldout sealing" plus the 2026-12-14 amendment, D-21; plans 03-04 and 03-09).
2. **Which eval query phrasing sources are allowed?** Real vague phrasing from the user's own Hermes sessions (`~/.hermes`) would make the dev set more realistic but is private TaxOn content.
   - Recommendation: author queries synthetically in the repo; optionally the user supplies 10-20 paraphrased real queries privately. Real-session queries get their proper test in the Phase 6 daily-driver period.
   - RESOLVED: synthetic only, authored by Claude in the repo, no private Hermes session text; real-session phrasings are deferred to the Phase 6 daily-driver period (03-CONTEXT.md Eval sets, D-06, and Deferred Ideas; plans 03-06, 03-07, 03-09).
3. **Final Phase 2 schema names and policy functions** (A1): the Phase 3 plan must start from the Phase 2 output. If Phase 2 changes `review`/supersession/retraction shapes, rerun `gpol.py`-style parity (policy mirror vs TypeQL) before building the eval.
   - RESOLVED: the names were read from Phase 2's migration 0001 (kinds user_preference, project_fact, architectural_rule, learned_workflow; `review` owns `decision`; `retraction` and `supersession` exist). The policy ships as `is_approved` / `is_recallable` in migration 0002 and is checked against a Python mirror at 64-300 links after the statistics wait (03-CONTEXT.md Embedding & policy schema, D-03; plan 03-01).
4. **Does the user want the anaphora category evaluated in Phase 3?** It requires the engine API to accept `context`; query formation (rolling topic summary) is Phase 4. Recommendation: keep `context` as an optional string in `RecallRequest` and test it with fixtures now; implement formation later.
   - RESOLVED: yes. Anaphora is one of the eight categories and is evaluated with an optional `context` string on the request; query formation stays in Phase 4 (03-CONTEXT.md Eval sets, D-05; plan 03-03 `RecallRequest.context`, fixtures in plans 03-06 and 03-07).
5. **Embedder default after the dev baseline.** Gemma is the default now. If dev shows jina-v2-base-de or MiniLM ties or wins within intervals, the user must choose between licence, footprint and quality. Plan a task that runs the same dev set across candidates (the harness makes this one command) and records the table.
   - RESOLVED: `google/embeddinggemma-300m` stays the default. A dev comparison against `jinaai/jina-embeddings-v2-base-de` is recorded, and the user chooses at a checkpoint if jina ties or wins within the intervals (03-CONTEXT.md Embedding & policy schema, D-02; plan 03-12, applied in plan 03-13).
6. **Concept leg depends on concepts existing.** Phase 5 creates concepts via extraction; in Phase 3 fixtures supply them by hand. If the real extractor produces sparse or noisy concepts the concept leg will help less than measured. Ablate (vector only vs +concept vs +expansion) in the baseline.
   - RESOLVED: the baseline includes the ablation vector / vector+concept / full (03-CONTEXT.md Specific Ideas; `--ablation` in plan 03-11, recorded in the first baseline in plan 03-12).

## Environment Availability

| Dependency | Required By | Available | Version | Fallback |
|------------|------------|-----------|---------|----------|
| Docker + `typedb/typedb:3.16.0-rc1` | integration/eval tests | yes | image present locally; throwaway container on 17620 worked and was removed | brain server on 1760 per Phase 1 |
| uv / Python 3.14 | toolchain | yes | uv 0.13.15, Python 3.14.8 | none needed |
| fastembed 0.9.1 + ONNX CPU | embedder | yes | installed in a scratch venv; M5 Max, 64 GB | `fake` embedder for unit tests |
| Embedding models | eval, runtime | yes (cached in scratchpad `emb/models`: gemma, MiniLM, BGE-small, Qwen3) | gemma 1.2 GB | explicit download step |
| Hugging Face network (first download) | model install | yes (unauthenticated downloads succeeded; a `HF_TOKEN` warning is printed) | n/a | pre-download once |
| OpenSSL | heldout sealing (Option A) | yes | `/opt/homebrew/bin/openssl` 4.1.1; `/usr/bin/openssl` LibreSSL 3.3.6; both did `enc -pbkdf2` | Option B |
| `age` | alternative sealing | no | n/a | OpenSSL |
| Ports 1760/1761 (brain server) | tests | not used by me | n/a | per Phase 1 |

**Missing dependencies with no fallback:** none.

## Validation Architecture

Skipped: `workflow.nyquist_validation` is explicitly `false` in `.planning/config.json` (read this session). Suggested commands for the planner: unit `uv run pytest` (default excludes `integration`); integration `uv run --env-file .env pytest -m integration`; eval `uv run python -m eval.runner --set dev --out eval/results/...` (no `--set heldout` code path may decrypt anything in this phase).

## Security Domain

`security_enforcement` is enabled (absent/true), ASVS level 1, block on high.

### Applicable ASVS Categories

| ASVS Category | Applies | Standard Control |
|---------------|---------|-----------------|
| V2 Authentication | no (no new auth surface) | brain user from Phase 1 |
| V3 Session Management | no | -- |
| V4 Access Control | yes | One repository per database, no project parameter, canary test; READ-only transactions for recall (`TSV9` on writes) |
| V5 Input Validation | yes | `given` for query text/vectors; threshold/limit/dimension as validated literals; reject non-finite/zero vectors; strip NUL / reject unencodable text at the boundary (Phase 1 F2/F3); concept `contains` input normalised |
| V6 Cryptography | partial | Heldout seal uses OpenSSL AES-256-CBC with PBKDF2, no hand-rolled crypto; hosted embedder opt-in must receive only secret-filtered text |
| V8 Data protection | yes | Embedder input must be post-secret-filter text (eval fixtures contain no real secrets; add a unit test that a fake secret in a fixture is rejected by the seeding path once the Phase 2 filter exists) |

### Known Threat Patterns

| Pattern | STRIDE | Standard Mitigation |
|---------|--------|---------------------|
| Cross-project recall leak (shared cache, wrong DB) | Information disclosure | DB-bound repository, db-keyed caches, canary with control |
| Prompt injection stored in a note and recalled | Tampering | Rendering fence is Phase 4 (SAFE-03); Phase 3 returns raw content only and must expose category/status for the fence |
| Stale/rejected/retracted note injected | Integrity | Policy stage, `forbidden` ids in every fixture, stale-leak invariant 0 |
| Query that crashes the shared server (#8063) | Denial of service | Only verified shapes; no `or`/unverified negation shapes in recall |
| Heldout read during tuning | Integrity of the gate | Sealing, manifest hash, refusing loader, process rule |
| Downloaded model tampering | Tampering | Model fetched from Hugging Face by fastembed; record model file hash in the eval result (not verified against a publisher signature) `[ASSUMED]` |
| Unbounded rows (low floor) causing latency | Denial of service | `limit`, `floor_low` bounded below, row-count metric in trace |

## Sources

### Primary (HIGH confidence)
- Live spikes this session (TypeDB 3.16.0-rc1, driver 3.16.0rc0, Python 3.14.8, fastembed 0.9.1): embedder benchmark `emb_bench.py` and score sweeps; schema/policy/vector shapes `tdb.py`, `p3a.py`, `p3vol.py`, `ann.py`, `dbg1-6.py`, `exact.py`, `gpol.py`, `kw.py`, `exp.py`, `graph_seed.py`, `natural.py`; query-vs-numpy cosine check; READ-transaction write rejection; batch/single and repeat determinism; `query_embed` prefix check.
- rc1 source checkout: `executor/instruction/vector_search_executor.rs` (lines 48-49, 163, 195-208), `concept/index/per_type_vector_index.rs` (lines 38-56), `compiler/executable/match_/planner/vertex/constraint.rs` (lines 541-557).
- Project files read: ROADMAP.md, REQUIREMENTS.md, PROJECT.md, STATE.md, config.json, `research/SUMMARY.md`, `research/ARCHITECTURE.md` (schema, policy, recall path), `research/STACK.md` (embedder rows), `research/PITFALLS.md` (9, 11, 21-23), `01-CONTEXT.md`, `01-RESEARCH.md`, `.claude/CLAUDE.md`.
- `TextEmbedding.list_supported_models()` (model ids, dims, sizes, licences, prefix guidance).

### Secondary (MEDIUM confidence)
- ARCHITECTURE.md and PITFALLS.md claims about Graphiti-style RRF and LongMemEval-style metrics (not re-checked here).

### Tertiary (LOW confidence)
- Training-knowledge items marked `[ASSUMED]` (RRF constant, usearch defaults, defaults for ranking factors).

## Metadata

**Confidence breakdown:**
- Standard stack: HIGH, installed and run; legitimacy seam SUS for non-slop reasons (documented)
- Query shapes and TypeDB vector behaviour: HIGH, measured live and read in source; valid for rc1 and these shapes
- Embedder choice: MEDIUM, 36 toy queries, one machine, warm file cache
- Calibration numbers and ranking defaults: MEDIUM-LOW until the real dev set exists
- Eval design: MEDIUM-HIGH (standard statistics; categories are a proposal)

**Research date:** 2026-12-13
**Valid until:** 7 days for TypeDB-specific facts (RC line moves; re-run the parity and shape tests on every bump); 30 days for the eval design.
