---
phase: 03-recall-engine-dev-baseline
plan: 05
subsystem: recall
tags: [recall, typedb, vector-search, read-only, cli]
requires:
  - "03-01 recall policy functions (is_recallable)"
  - "03-02 embedder adapter and FakeEmbedder"
  - "03-03 RecallEngine and ports"
provides:
  - "adapters/typedb/recall_read.py: RecallReader(driver, project), snapshot() = one READ transaction"
  - "adapters/typedb/queries.py: vector_candidates (shape S1), vector_unfiltered, NOTE_DETAILS, LINK_COUNTS"
  - "adapters/typedb/errors.py: ReadFailed(code)"
  - "brain recall SLUG QUERY [--trace] [--model-dir PATH]; main(..., embedder=None)"
affects: [03-08, 03-12, 03-13]
tech-stack:
  added: []
  patterns:
    - "S1: cosine_similarity_search alone in match stage 1, is_recallable in stage 2"
    - "read errors: log 'read failed code=CODE', raise ReadFailed carrying the code only"
    - "fastembed imported lazily inside _recall so other brain subcommands stay light"
key-files:
  created:
    - src/typedb_brain/adapters/typedb/recall_read.py
    - tests/integration/test_recall_cli.py
    - tests/integration/test_recall_shapes.py
    - tests/integration/test_recall_read.py
  modified:
    - src/typedb_brain/adapters/typedb/queries.py
    - src/typedb_brain/adapters/typedb/errors.py
    - src/typedb_brain/cli/__init__.py
    - tests/unit/test_cli.py
key-decisions:
  - "Link count includes supersession (it is a note_link subtype), so a superseding note gets the small links_factor boost; the CLI test therefore uses far-apart fake vectors so ranking cannot depend on that"
  - "Datetimes from the driver are converted with parse_server_datetime(value.isoformat()); given variables come back as Values, so a small _value helper handles both attribute and value columns"
  - "brain recall imports the embedder package lazily (fastembed import cost) rather than at CLI module load"
status: complete
metrics:
  tasks: 2
  commits: 2
plan_head_before: f2bf1b54c68e4d83a522d63cb200eefbb57b813d
plan_head_after: d182fb6
commits: 2
actuals:
  tokens: 32000
  tasks: 2
  commits: 2
---

# Phase 3 Plan 05: Recall CLI, S1 vector leg and READ-only reader Summary

`brain recall SLUG "query" [--trace]` now runs the whole vertical path (CLI, secret filter, embedder, RecallEngine, TypeDB through shape S1, JSON), and S1 is proven exact against a numpy brute force on a 4,000-note 768-d fixture.

## What was built

- **S1 query** (`queries.vector_candidates`): `cosine_similarity_search` alone in the first match stage, vector bound as a given row, threshold via `threshold_literal`, limit a validated int (1..1000); `is_recallable($n)` in the second stage. `vector_unfiltered` is stage one alone (trace only). `NOTE_DETAILS` (kind label, content, valid_from, optional last_used_at, never the embedding) and `LINK_COUNTS` use given rows for all ids in one query each.
- **RecallReader / snapshot**: one `TransactionType.READ` transaction per `with` block, never committed. Any `TypeDBDriverException` becomes `ReadFailed(code)` after `log.warning("read failed code=%s")`. Cosine rows are re-filtered to `>= floor` and de-duplicated by note id in Python. The concept, neighbour and exclusion-reason methods return empty results until plan 03-08.
- **CLI**: `recall` subcommand, dispatched before the final `else` (restore). It inspects the project for its embedding config, opens through the `open_project` version gate, loads the embedder (refuses with a message naming the model id and directory, stating that recall never downloads, if the model is not cached), cleans the query with `SecretFilter`, and prints one JSON object (`db`, `notes`, `empty_reason`, `timings_ms`, and `trace` only with `--trace`).

## Measurements (S1, 4,000 notes x 768-d, local TypeDB 3.16.0-rc1)

- Expected rows per query: 0..98 (median 42) across floors 0.3, 0.4, 0.5; every expected set was below the 1000 limit.
- S1 latency (120 queries, one READ transaction per floor): median 13.5 to 14.6 ms, p95 16.3 to 17.3 ms across runs.
- S1 parity: 0 missing and 0 extra rows over 120 query/floor pairs (rows within 1e-5 of the floor excluded).
- Same-stage variant (is_recallable in the search stage), sampled on 15 of the 120 pairs: missed 3 expected rows. This shows the fixture is hard enough that the lossy shape is detectable and why `is_recallable` stays in stage 2.

## Verification

- `uv run pytest -q`: 598 passed. `uv run ruff check .` and `ruff format --check .` clean.
- `uv run pytest --load-brain-env -m integration`: 184 passed, 1 xfailed, 2 failed. The two failures are exactly `test_safe_wire.py::test_driver_errors_leak_nothing[CNT9]` and `[GVN7]`, the known worktree-path artifact (the worktree path contains `nt-a`, a 4-gram of the test key). They pass in the main checkout. No other failure.
- `uv run brain --help` lists recall; `brain recall --help` lists `--trace`.

## Deviations from Plan

1. **[Process] No separate RED commit for Task 1.** The S1, details and link-count shapes had to be probed against the live server first (given variables return as Values, not attributes; datetime conversion), so the implementation existed before the test file was committed. Tests and implementation share one `feat` commit. Task 2 is `test`-only (its tests pass against the Task 1 code; no code fix was needed).
2. **[Rule 1 - test design] CLI approved-note test.** With 8-d fake vectors, unrelated notes correlate above the 0.42 floor by chance, and the supersession link adds a links_factor boost, so the superseding note outranked "a". The test now picks texts whose fake vectors are far from the query (deterministic, hash-based).
3. **`scripts/brain-up` not run.** The `hermes-brain-typedb` container was already up on 127.0.0.1:1760; running `docker compose up` from a worktree path risks a conflicting compose project. Integration tests ran against that server (only `test_` databases touched).
4. **Failure message names `eval.models fetch`** as the plan specifies; that module belongs to a later plan and may not exist yet in this wave.

## Known Stubs

The snapshot methods `concepts_in`, `mention_counts`, `concept_notes`, `note_concepts`, `neighbours`, `exclusion_reasons` in `recall_read.py` return empty results by design. Plan 03-08 implements them behind the same signatures (no engine, port or CLI change needed). Until then `--trace` shows no policy-filtered rows (empty reasons) and recall uses the vector leg only.

## Threat Flags

None. No new network, auth or schema surface; the recall path opens only READ transactions.

## Self-Check: PASSED

- Files exist: recall_read.py, test_recall_cli.py, test_recall_shapes.py, test_recall_read.py.
- Commits exist: 69a6679 (feat), d182fb6 (test).
