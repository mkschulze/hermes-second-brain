---
phase: 03-recall-engine-dev-baseline
plan: 10
subsystem: testing
tags: [eval, recall, typedb, fastembed, result-schema]
status: complete

requires:
  - phase: 03-recall-engine-dev-baseline
    provides: eval fixtures/metrics/models (03-02, 03-04), RecallEngine (03-03), RecallReader (03-05), dev fixtures (03-06, 03-07)
provides:
  - "python -m eval.runner --set dev: seed a throwaway test_ database, recall every dev query at a fixed clock, write one JSON result"
  - "Result schema typedb-brain-eval/1 (RESULT_KEYS, OPTIONAL_RESULT_KEYS) read by plans 03-11, 03-12, 03-13"
  - "EmbeddingCache and seed() for eval seeding"
  - "Proof that the dev set is balanced (112 queries, 14 per category) and that the runner has no heldout path"
affects: [03-11, 03-12, 03-13]

actuals:
  tokens: 7000
  tasks: 2
  commits: 2

plan_head_before: 278d10d68592cb67e44caa2ae8f98592927a8a70
plan_head_after: d5f3c69ce3c726165428d206c8b816e30689bdb7

tech-stack:
  added: []
  patterns:
    - "Eval database named test_eval<12 hex>, deleted in finally after asserting the test_ prefix"
    - "Fixed eval clock EVAL_NOW = 2026-12-01T00:00:00Z"
    - "Document embeddings cached in gitignored .eval-cache/ keyed by sha256(model_id|prefix_fp|text)"

key-files:
  created:
    - eval/runner.py
    - eval/seed.py
    - eval/cache.py
    - tests/integration/test_eval_runner.py
    - tests/unit/test_eval_dev_set.py
    - tests/unit/test_eval_runner_cli.py
  modified:
    - .gitignore

key-decisions:
  - "run_eval takes a required embedding: EmbeddingConfig keyword (the Embedder port carries no prefixes, FakeEmbedder keeps no config), checked against the embedder's model id and dim"
  - "SecretFilter(exact_values=tuple) in the runner so a result never depends on the machine's environment values"
  - "The model is loaded before settings and connection, so a missing model exits 1 without a server"
  - "Fixture paths in the result and manifest_sha256 are repo-relative; the CLI must run from the repo root"

requirements-completed: [EVAL-01, EVAL-02]
---

# Phase 3 Plan 10: Eval runner end to end Summary

**Dev-only eval runner that seeds a throwaway test_ TypeDB database from fixtures plus a seeded background, recalls every dev query through the real engine at a fixed clock, and writes a result file under the pinned `typedb-brain-eval/1` schema.**

## Accomplishments

- `eval/runner.py`: `run_eval(...)`, `EVAL_NOW`, `RESULT_KEYS`, `OPTIONAL_RESULT_KEYS`, CLI. Creates the database through `create_project_db`, seeds, recalls queries sorted by id (context and query cleaned together with `clean_window`), computes `metrics()`, deletes the database in `finally` after asserting the `test_` prefix. Result schema is documented in the module docstring and asserted by `test_result_schema_is_pinned`.
- `eval/seed.py`: `check_clean` refuses (ids only, no text) any note text or concept the secret filter would change, before any database exists; `seed` writes notes, mentions, links, supersessions, reviews, retractions with `Origin.IMPORT`, and applies fixture `last_used_at` through `touch_last_used`.
- `eval/cache.py`: `EmbeddingCache`, one JSON-lines file per (model, prefix fingerprint); a second run embeds nothing. `.eval-cache/` is in `.gitignore` and was not committed.
- Dev set proven balanced by `tests/unit/test_eval_dev_set.py`: 112 queries, 14 per category, at least 5 off-domain and 5 near negatives, parts A and B disjoint.
- Dev-only gate: `--set` choices are `("dev",)`; `heldout`, `test`, `Dev` and `""` exit 2 with `connect` never called; an ast scan finds no heldout import or `load_heldout` in the runner.
- A missing model exits 1 and prints `uv run python -m eval.models fetch --model ID --model-dir DIR`; nothing is downloaded.

## Verification

- `uv run pytest`: 607 passed.
- `uv run pytest --load-brain-env -m integration -rA`: 191 passed, 1 xfailed (typedb#8061 canary), 2 failed: `test_safe_wire.py::test_driver_errors_leak_nothing[CNT9]` and `[GVN7]`. These are the known worktree-path artifact (the 4-gram leak check matches `nt-a` in `.../agent-...`) and pass in the main checkout. No other failure.
- `uv run ruff check .` and `uv run ruff format --check .` clean.
- Smoke run of the real CLI with the gemma model, `--background 200`, 12.6 s, output written outside the repo (scratchpad). It shows the pipeline works end to end (431 notes in the database, all result keys, ONNX hashes, TypeDB 3.16.0-rc1 and driver 3.16.0rc0 recorded). Its numbers are a smoke check only, not the dev baseline (plan 03-12 produces that), and no heldout path was involved.

## Deviations from Plan

**1. [Rule 3 - Blocking] `run_eval` has a required `embedding` keyword.**
- **Issue:** the plan builds the project from "the embedder's EmbeddingConfig", but the Embedder port exposes only model id, dim and prefix fingerprint, and `FakeEmbedder` keeps no config.
- **Fix:** `run_eval(..., embedding=EmbeddingConfig, ...)`, validated against the embedder's model id and dim. Also added an optional `model_dir` keyword for the ONNX hashes.

**2. [Process] No separate RED commit for TDD.** Tests and implementation of each task were committed together (two commits for the plan); the tests were written against the behavior list and run green before commit.

## Known Limitations

- `_onnx_hashes` hashes every `*.onnx*` file under the model directory, not just the run's model (marked `shortcut:` in the code). With two models in one cache the result would list both. It also lists both `snapshots/` and `onnx_snapshots/` links (same hashes).
- The result's `date` is the run date, so two runs on different days differ in that one field.
- `canary` is `None` here; plan 03-11 fills it.

## Known Stubs

None.

## Threat Flags

None. The runner touches only `test_` databases (asserted before every delete), never prints settings, and reads the env file in Python through `read_env_file`.

## Commits

- a2820f9: feat(03-10): eval runner end to end on a throwaway test_ database
- d5f3c69: test(03-10): dev set balance and dev-only runner gate

## Self-Check: PASSED

- FOUND: eval/runner.py, eval/seed.py, eval/cache.py, tests/integration/test_eval_runner.py, tests/unit/test_eval_dev_set.py, tests/unit/test_eval_runner_cli.py
- FOUND commits a2820f9 and d5f3c69
