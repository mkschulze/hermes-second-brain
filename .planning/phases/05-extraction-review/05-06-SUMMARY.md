---
phase: 05-extraction-review
plan: 06
subsystem: extraction
tags: [extraction, pipeline, worker, mirror, dedup, reconcile, safe-04]
requires: [05-02, 05-03, 05-04]
provides:
  - extraction.pipeline (ExtractionLlm, Ok, Retry, Disabled, run_job, run_mirror)
  - extraction.worker (ExtractionWorker.process)
  - tests/fake_graph.py (FakeGraph), tests/fake_llm.py (RecordedLlm)
affects: [05-07, 05-08, 05-09, 05-10]
tech-stack:
  added: []
  patterns: [pure orchestration over ports, one writer-bound enqueue per outcome, recorded LLM double]
key-files:
  created:
    - src/typedb_brain/extraction/pipeline.py
    - src/typedb_brain/extraction/worker.py
    - tests/fake_graph.py
    - tests/fake_llm.py
    - tests/unit/test_pipeline.py
    - tests/unit/test_extraction_worker.py
  modified:
    - src/typedb_brain/extraction/window.py
    - src/typedb_brain/extraction/schema.py
    - tests/unit/test_extraction_schema.py
key-decisions:
  - "run_job checks embedder readiness before the LLM call, so an unready model costs neither a call nor an attempt"
  - "A model 'duplicate' decision is accepted only when token_guard passes; otherwise the note is added with a related link"
  - "run_mirror skips the duplicate band for a replace that retires a mirror-created note (the near-duplicate of the old text is the point)"
requirements-completed: [EXTR-01, EXTR-02, EXTR-03, EXTR-04, EXTR-05, SAFE-04]
status: complete
commits: 8
plan_head_before: 3a2407609d42e45ba2d6a5098b3c52efe541bc5b
actuals:
  tokens: 35000
  tasks: 3
  commits: 8
---

# Phase 5 Plan 06: Extraction pipeline, mirror and worker Summary

A spooled window plus an LLM, an embedder and a read port becomes one CommitPlan (or a Retry / Disabled outcome); MEMORY.md mirror ops map add / replace / remove; the worker manages attempts, batch state and spool cleanup through the single writer. All pure and tested against in-memory doubles.

## What was built

- `extraction/pipeline.py`
  - `run_job`: subtracts covered keys, renumbers, `worth_extracting` gate, one extraction call, `validate_extraction`, draft texts re-cleaned (a draft holding `[REDACTED]` is dropped), concepts `canon_concept` then clean (masked or non-canonical names dropped), exact tier over the four category ids (retracted and rejected notes are never re-added), neighbours, bands with the token guard, one reconcile call for the middle band, decisions applied with `gate_supersede` (cap 3 per window, optional second opinion), derivations with `evidence_role`, `extract_v1` and the model id, a `BatchMark` over every job key. The only `PlannedSupersession(` construction sits behind `gate_supersede` (a test asserts it).
  - `run_mirror`: add (live project_fact, origin memory_write, assistant derivation, same id as extraction for the same text), replace (supersedes only a note whose origin is memory_write, else plain add; existing new text gives only the supersession), remove (soft retraction `redact=False`, `retracted_by` `mirror:<session>`, only for mirror-created notes; no `previous_content` gives an empty plan).
- `extraction/worker.py`: `ExtractionWorker.process` returns committed / skipped / deferred / failed / disabled / missing. One attempt per job per instance, `batch_state` first (done repairs the ledger, failed discards), Retry enqueues `mark_batch` pending or failed (fifth failure also discards the file), commit and `spool.done` run together inside the enqueued writer function, an unready embedder and a refused host consume no attempt, graph read errors propagate.
- `tests/fake_graph.py` (cosine neighbours, retracted/superseded excluded, status per `exclusion_reasons`, `is_recallable`, Repository-style `commit`/`mark_batch`), `tests/fake_llm.py` (`RecordedLlm`).
- `window.py` and `schema.py` use `core.reconcile.norm_text` (local `_norm` removed, keys unchanged).

## Verification

- `pytest -q` (whole non-marked suite, worktree sources with the main checkout's `.venv` and `PYTHONPATH=src`): 898 passed, 399 deselected. `ruff check .` and `ruff format --check .` clean.
- New tests: 45 in `test_pipeline.py` (acceptance asks 16+), 11 in `test_extraction_worker.py` (asks 9+); `test_extraction_schema.py` grew by the hardening cases.
- The mirror-remove test asserts all three facts: not recallable, excluded from `neighbours`, content and vector unchanged (the real-graph proof of the same plan shape is Plan 05-02's integration test).
- Nothing here needed the server, Hermes or the model cache. The known worktree-only `test_safe_wire` failures are in the integration tier and were not run.

## Deviations from Plan

### Orchestrator additions (scope extension to `schema.py` and `test_extraction_schema.py`)

**1. [Security review] Steering note must be covered by a word-bounded user quote** (commit 06a859c)
- `MIN_TEXT_SUPPORT` replaced by `MAX_UNSUPPORTED_TOKENS = 1`; quote must be a contiguous word run of the cited turn (mid-word matches rejected, draft dropped). Test updated: the old "paraphrase with overlap stays steering" case added two words and now correctly downgrades, so it was replaced by restatements with at most one added word.

**2. [Security review, 4 MEDIUM] polarity, overlap, verbatim span, length on span** (commit 2616816)
- Negation words are content words; note and quote must agree on negation; 1-2 content-word notes need full coverage, otherwise at least one supported word and at most one unsupported; the stored `evidence_quote` is the cited turn's own character span (not the model's string); `MIN_QUOTE_CHARS`/`MIN_QUOTE_TOKENS` apply to that span. Downgrade to project_fact, never drop.

**3. [Security review] Polarity on the clause; Unicode apostrophes** (commit ec286cc)
- Polarity is judged on the clause around the located span (split on `. ! ? ; ,` newline and aber/but/jedoch); apostrophe variants are mapped to `'` and in-word apostrophes dropped before tokenising; more contraction negations. Consequence: a user turn like "run X, and never Y" is split at the comma, but "run X and never Y" in one clause makes a positive note about X downgrade to project_fact (safe side).

**4. [Security review] Contraction regex kept; negation must be in the quote** (commit e345fcc)
- `_negated` also matches `n't\b` after normalisation; a note negation must appear in the quote span itself and is never the one allowed unsupported word.

Residual risk, accepted by the orchestrator: the gate is lexical (no stemming, no semantics), so user review of candidates stays the real boundary.

**5. [05-04 finding] `token_guard` on model `duplicate`** (in commit a278eb3)
- A model "duplicate" whose pair fails the number/date/negation guard is treated as `related` (note plus related link). Test with a port-number near-miss (1750 vs 1760) and one for a guard-passing duplicate.

**6. [05-03 note] MirrorOp content is CleanText**: `run_mirror` re-cleans content and previous_content; tests build `MirrorOp` from `SecretFilter.clean`.

### Plan-level notes

- The per-commit sentinel/ledger files in the shared git dir were not written (the sandbox refuses git-dir writes from this worktree); `commits` and `plan_head_before` come from `git rev-list --count 3a24076..HEAD` before this SUMMARY commit (7 code commits; the SUMMARY commit makes 8).
- `Turn.text` is a plain str after a spool reload (05-03 design); `run_job` re-cleans every draft text, and the worker passes spooled turns straight to the LLM as stored (the file only holds cleaned text).

## Known Stubs

None.

## Threat Flags

None. `extraction/` still imports no driver, Hermes or network module (structural tests green). T-05-23 (secrets in drafts or concept names), T-05-24 (echo loop), T-05-25 (mass false supersede), T-05-26 (mirror touching foreign notes) and T-05-27 (late replay) each have a test; the plan's only graph write path is the CommitPlan handed to `enqueue`.

## Deferred to orchestrator post-merge gate

None. This plan is pure; `uv run pytest -q` and `uv run ruff check . && uv run ruff format --check .` were run here.

## Commits

- 06a859c fix(05-06): steering note must be covered by a word-bounded user quote (security review)
- 2616816 fix(05-06): steering gate polarity, overlap, verbatim span, length on span (security review)
- 1e6212c feat(05-06): run_job turns one spooled window into a validated, filtered CommitPlan
- ec286cc fix(05-06): polarity checked on the clause; Unicode apostrophes (security review)
- a278eb3 feat(05-06): exact tier, duplicate band, one gated reconcile call in run_job
- e345fcc fix(05-06): keep contraction check; negation must be in the quote (security review)
- 34ae7ce feat(05-06): MEMORY.md mirror mapping and the extraction worker lifecycle

## Self-Check: PASSED

All six created files exist; commits 06a859c, 2616816, 1e6212c, ec286cc, a278eb3, e345fcc, 34ae7ce are ancestors of HEAD; ruff check and format clean; full unit suite green.
