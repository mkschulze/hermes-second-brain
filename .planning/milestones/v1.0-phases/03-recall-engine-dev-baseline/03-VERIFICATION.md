---
phase: 03-recall-engine-dev-baseline
verified: 2026-12-15T09:00:00Z
status: passed
score: 5/5 must-haves verified
covered_files:
  - ".planning/phases/03-recall-engine-dev-baseline/03-01-PLAN.md"
  - ".planning/phases/03-recall-engine-dev-baseline/03-01-SUMMARY.md"
  - ".planning/phases/03-recall-engine-dev-baseline/03-02-PLAN.md"
  - ".planning/phases/03-recall-engine-dev-baseline/03-02-SUMMARY.md"
  - ".planning/phases/03-recall-engine-dev-baseline/03-03-PLAN.md"
  - ".planning/phases/03-recall-engine-dev-baseline/03-03-SUMMARY.md"
  - ".planning/phases/03-recall-engine-dev-baseline/03-04-PLAN.md"
  - ".planning/phases/03-recall-engine-dev-baseline/03-04-SUMMARY.md"
  - ".planning/phases/03-recall-engine-dev-baseline/03-05-PLAN.md"
  - ".planning/phases/03-recall-engine-dev-baseline/03-05-SUMMARY.md"
  - ".planning/phases/03-recall-engine-dev-baseline/03-06-PLAN.md"
  - ".planning/phases/03-recall-engine-dev-baseline/03-06-SUMMARY.md"
  - ".planning/phases/03-recall-engine-dev-baseline/03-07-PLAN.md"
  - ".planning/phases/03-recall-engine-dev-baseline/03-07-SUMMARY.md"
  - ".planning/phases/03-recall-engine-dev-baseline/03-08-PLAN.md"
  - ".planning/phases/03-recall-engine-dev-baseline/03-08-SUMMARY.md"
  - ".planning/phases/03-recall-engine-dev-baseline/03-09-PLAN.md"
  - ".planning/phases/03-recall-engine-dev-baseline/03-09-SUMMARY.md"
  - ".planning/phases/03-recall-engine-dev-baseline/03-10-PLAN.md"
  - ".planning/phases/03-recall-engine-dev-baseline/03-10-SUMMARY.md"
  - ".planning/phases/03-recall-engine-dev-baseline/03-11-PLAN.md"
  - ".planning/phases/03-recall-engine-dev-baseline/03-11-SUMMARY.md"
  - ".planning/phases/03-recall-engine-dev-baseline/03-12-PLAN.md"
  - ".planning/phases/03-recall-engine-dev-baseline/03-12-SUMMARY.md"
  - ".planning/phases/03-recall-engine-dev-baseline/03-13-PLAN.md"
  - ".planning/phases/03-recall-engine-dev-baseline/03-13-SUMMARY.md"
  - "eval/background.py"
  - "eval/canary.py"
  - "eval/heldout.py"
  - "eval/heldout/MANIFEST.json"
  - "eval/metrics.py"
  - "eval/results/dev-baseline-gemma.json"
  - "eval/results/dev-calibrated.json"
  - "eval/results/embedder-comparison.md"
  - "eval/results/trials.md"
  - "eval/runner.py"
  - "eval/target.toml"
  - "src/typedb_brain/adapters/embedder/__init__.py"
  - "src/typedb_brain/adapters/embedder/fastembed_embedder.py"
  - "src/typedb_brain/adapters/typedb/queries.py"
  - "src/typedb_brain/adapters/typedb/recall_read.py"
  - "src/typedb_brain/adapters/typedb/schema/0002_recall_policy.tql"
  - "src/typedb_brain/cli/__init__.py"
  - "src/typedb_brain/core/budget.py"
  - "src/typedb_brain/core/ports.py"
  - "src/typedb_brain/core/rank.py"
  - "src/typedb_brain/core/recall.py"
  - "src/typedb_brain/core/trace.py"
covered_digest: "v4:sha256:778179f0d8dfdd11b07e1bcedd893c9315455691e356465ab5d85e32add66db9"
behavior_unverified: 0
overrides_applied: 0
---

# Phase 3: Recall Engine & Dev Baseline Verification Report

**Phase Goal:** For a project database seeded with fixture notes, the recall engine returns the current, approved notes that match a query, within budget. The dev eval measures how well it does this.
**Verified:** 2026-12-15
**Status:** passed
**Re-verification:** No (initial verification)

## Goal Achievement

### Observable Truths (the 5 ROADMAP success criteria)

| # | Truth | Status | Evidence |
|---|-------|--------|----------|
| 1 | Three-leg recall (cosine, concept keyword, 1-2 hop expansion), RRF fusion, recency/link/staleness ranking, char budget, no writes, local fastembed, hosted refused | VERIFIED | `core/recall.py` runs vector leg (`snap.vector_candidates`), concept leg (`_concept_matches`, word-boundary re-check, hub cap), `_expand` (hop 1, hop 2 from top 3, shared concept). `rank.rrf` fuses with k=60. `recency_factor`, `links_factor`, `staleness_factor` are clamped to [0.5, 1.2]. `budget.fill` greedy-fills 3000 chars / 8 notes. `test_recall_snapshot_is_read_only` gets TSV9 on a write through the recall transaction. `test_recall_never_touches_last_used_at` passes. `fastembed==0.9.1` in pyproject; `adapters/embedder/__init__.py` refuses any provider but `fastembed`; `test_hosted_provider_is_refused` and `test_load_is_offline_and_fetch_is_not` pass. `-m model` 3 passed. |
| 2 | Superseded, retracted, unapproved never appear; supersession counts only if the newer note is approved; below the floor returns nothing; no re-injection | VERIFIED | `0002_recall_policy.tql`: `is_approved` (project_fact / learned_workflow auto, others need accepted review; rejected and retracted excluded) and `is_recallable` (not superseded by an approved newer note). `test_policy_truth_table` and `test_policy_parity_after_stats_wait` (64-300 pairs, against Python mirror) pass. Dev run `stale_leak` 0/112. Engine returns `no_seed` below the floor (`test_rows_all_below_floor_is_no_seed`, `test_neighbours_alone_never_make_a_result`). `already_injected` is excluded before the budget (`test_already_injected_is_excluded_before_the_budget`). The off-domain negatives are empty-correct 7/7. |
| 3 | Developer can get a per-candidate recall trace | VERIFIED | `RecallRequest(trace=True)` yields `RecallTrace` with one `CandidateTrace` per candidate (legs, factors, final, decision, reason, `by`); policy-filtered rows get `filtered:<reason>`; diagnostics run only when tracing. `brain recall SLUG "q" --trace` exists in `cli/__init__.py`. `test_trace_json_has_the_documented_shape_and_order`, `test_diagnostics_run_only_when_tracing`, `test_brain_recall_returns_the_approved_note` pass. |
| 4 | Eval harness runs the dev set (>=100 queries) and reports per-category hit@k, MRR, injected-irrelevant, empty-correct, stale-leak, cross-project leaks, chars, latency; canary reports 0 leaks | VERIFIED | `eval.fixtures check eval/fixtures/dev/*.jsonl` reports no problems (112 queries, 14 per category). `dev-baseline-gemma.json` and `dev-calibrated.json` carry per-category metrics for all eight categories plus negative sub-lines and `overall` with hit@1/3/5, mrr, empty_correct, injected_irrelevant, stale_leak, chars, latency per stage. Canary block: `leaks: 0, queries: 114, control_ok: true`. `test_canary_finds_no_leak_with_control`, `test_canary_detects_a_leak` (counter is proven) and `test_run_eval_raises_on_a_canary_failure` pass. |
| 5 | First dev baseline recorded, target set from it; heldout exists, sealed, never run; >=60 queries, split by cluster, >=10 per category | VERIFIED | `eval/target.toml`: hit@5 0.7163 = baseline 0.8163 minus 0.10; invariants stale_leak 0 and cross_project_leaks 0; committed alone in 824b2f4 before the calibration (d099046) and trials (f112f55). `test_eval_target` recomputes it from the baseline file. `eval/heldout/MANIFEST.json`: 80 queries, 10 per category, 5 off-domain and 5 near-domain negatives, clusters h01-h20 + h-off. `python -m eval.heldout check-manifest` printed `manifest ok: 80 queries, 21 clusters`. `test_heldout_clusters_are_disjoint_from_dev` and `test_no_repository_file_has_the_heldout_hash` pass. Nothing in `src` or `eval` calls `load_heldout` or `confirm=True` outside its definition; `test_runner_has_no_heldout_path` asserts the runner has no path. `eval/results/` holds dev files only. |

**Score:** 5/5 truths verified (0 present, behavior-unverified).

### Required Artifacts

| Artifact | Expected | Status | Details |
|----------|----------|--------|---------|
| `src/typedb_brain/core/recall.py` | Engine, config, request/result | VERIFIED | 484 lines, substantive, used by `cli` and `eval.runner`; `RecallConfig` fully validated (WR-04). |
| `core/rank.py`, `budget.py`, `trace.py`, `ports.py` | Fusion, factors, budget, trace, ports | VERIFIED | Substantive and imported by the engine. |
| `adapters/typedb/recall_read.py`, `queries.py` | READ-only TypeDB reader | VERIFIED | Single READ tx per snapshot; errors carry code only (`test_read_errors_carry_the_code_only`). |
| `schema/0002_recall_policy.tql` | `is_approved`, `is_recallable` | VERIFIED | Both take the note as argument; `test_create_project_db_reaches_schema_2_with_policy` passes. |
| `adapters/embedder/*` | fastembed local, hosted refused | VERIFIED | Offline load, explicit fetch. |
| `eval/` (runner, canary, metrics, fixtures, background, heldout, seed, stats, compare) | Dev-only harness | VERIFIED | Wired and exercised by integration tests. |
| `eval/results/*`, `eval/target.toml`, `eval/heldout/MANIFEST.json` | Baseline, calibrated run, trials, target, seal | VERIFIED | Present; baseline and calibrated re-run after WR-01 (commits 5770531, 90fd7da, 79a0cae). |

### Key Link Verification

| From | To | Via | Status | Details |
|------|----|-----|--------|---------|
| `cli recall` | `RecallEngine` / `RecallReader` | `open_project` gate, embedder, engine | WIRED | `test_recall_cli` passes against the live server. |
| `eval.runner` | `create_project_db`, `Repository`, `RecallEngine` | seed then query | WIRED | `test_run_eval_on_the_sample` passes. |
| `eval.canary` | project A and B databases | `create_project_db` | WIRED | Control query must return the marker or the run fails. |
| `RecallConfig.for_model` | `CALIBRATED_FLOORS` | gemma (0.42, 0.42) | WIRED | `test_for_model_uses_the_calibrated_floors`. |
| `eval/target.toml` | `dev-baseline-gemma.json` | unit test recomputation | WIRED | `test_eval_target`. |

### Data-Flow Trace (Level 4)

| Artifact | Data variable | Source | Real data | Status |
|----------|---------------|--------|-----------|--------|
| `RecallResult.notes` | `details` | TypeDB `NOTE_DETAILS` + `LINK_COUNTS` via `given_rows` | Yes (integration tests show non-empty results) | FLOWING |
| Result metrics | `per_query` outcomes | Real engine runs on seeded DB (112 dev + 2000 background) | Yes | FLOWING |

### Behavioral Spot-Checks

| Behavior | Command | Result | Status |
|----------|---------|--------|--------|
| Unit suite | `uv run pytest -q` | 633 passed | PASS |
| Integration suite | `uv run pytest --load-brain-env -m integration -q` | 205 passed, 1 xfailed (#8061 canary) | PASS |
| Real-model tests | `uv run pytest -m model -q` | 3 passed | PASS |
| Lint and format | `ruff check .`, `ruff format --check .` | clean | PASS |
| Dev fixture check | `python -m eval.fixtures check eval/fixtures/dev/*.jsonl` | `problems: []`, each gated reason has at least 4 queries | PASS |
| Heldout manifest | `python -m eval.heldout check-manifest` | `manifest ok: 80 queries, 21 clusters` | PASS |

I did not re-run the eval runner itself and did not touch the heldout set. The recorded result files were checked for shape and values only.

### Probe Execution

Step 7c: SKIPPED (no probe scripts declared by the phase).

### Requirements Coverage

| Requirement | Source Plan | Status | Evidence |
|-------------|-------------|--------|----------|
| RECL-02 | 03-03, 03-05, 03-08 | SATISFIED | Truth 1: three legs, RRF. |
| RECL-03 | 03-01, 03-03, 03-05, 03-08 | SATISFIED | Truth 2: policy functions and parity tests; stale-leak 0. |
| RECL-04 | 03-03, 03-13 | SATISFIED | Recency, link and staleness factors in `rank.py`; no `last_used_at` write on the recall path (touch is Phase 6 by design). |
| RECL-05 | 03-03, 03-05, 03-13 | SATISFIED | Seed gate with `no_seed`, calibrated floors, `already_injected`. |
| RECL-06 | 03-03, 03-05, 03-08 | SATISFIED | Truth 3. |
| RECL-07 | 03-02 | SATISFIED | Local fastembed default; hosted provider refused (adapter deferred per 03-CONTEXT). |
| ISOL-03 | 03-11 | SATISFIED | Canary: 0 leaks over 114 probes with control. |
| EVAL-01 | 03-04, 03-10 | SATISFIED | Truth 4. |
| EVAL-02 | 03-04, 03-06, 03-07, 03-09, 03-10, 03-12, 03-13 | SATISFIED | Truths 4 and 5. |

All 9 phase IDs appear in PLAN frontmatter and are marked Complete in REQUIREMENTS.md. No orphaned requirements: REQUIREMENTS.md maps no other ID to Phase 3.

### Anti-Patterns Found

None blocking. `TBD`, `FIXME` and `XXX` markers: none in `src`, `eval` or `tests`. `TODO`, `HACK` and `PLACEHOLDER` markers: none in `src` or `eval`.

### Advisory (not gaps; for later phases)

- **Recall quality is modest and the baseline says so.** dev hit@5 0.8265 [0.74, 0.89] at calibrated floors. Weakest categories: paraphrase 0.57, gated 0.71, anaphora 0.79. Near-domain negative leak rate is 0.7143 (5/7 inject something). The floor does not fix it (the sweep reaches only 0.4286, at a hit@5 cost). Injected-irrelevant is 0.84 of injected notes (the engine fills up to 8 notes while gold is 1-3 notes). The phase goal is to measure, which it does. Phase 4 and later should weigh this when deciding what reaches the model.
- **Heldout plaintext was deliberately not re-checked.** Per the run rules I verified "sealed, never run" through the manifest, `check-manifest`, unit tests and code inspection only. I did not stat or hash the out-of-tree file, so its present-on-disk state rests on the 03-09 summary.
- **jina comparison is pre-WR-01.** `embedder-comparison.md` is annotated as measured before the background fix and was not re-run. The user's gemma decision stands and the gemma numbers were re-run.
- **Open info items from review** (03-REVIEW-DISPOSITION.md): IN-05 (`MDE_NOTE` hard-coded numbers in `eval/runner.py`), IN-07 (Phase 4 prefetch must absorb embedder and `ReadFailed` exceptions), IN-08 (stored concept names are not migrated to the folded form), IN-09. WR-02 and WR-04 are recorded as "fixed, requires human verification" (behaviour change; judgement-call rules). They are review judgement calls, not phase success criteria.
- **Worktree-path test failures** (`test_driver_errors_leak_nothing[CNT9|GVN7]`) are an environment artefact in worktrees; they passed in the main checkout (205 passed).

### Human Verification Required

None.

### Gaps Summary

No gaps. All five success criteria hold in the codebase, the test evidence reproduces independently (633 unit, 205 integration plus 1 expected xfail, 3 model), and all nine requirement IDs are covered. The WR-01 re-baseline is consistent: the baseline and calibrated files were regenerated after the generator fix (d608269), and the target, floors and trial decisions were unchanged.

---

_Verified: 2026-12-15_
_Verifier: Claude (gsd-verifier)_
