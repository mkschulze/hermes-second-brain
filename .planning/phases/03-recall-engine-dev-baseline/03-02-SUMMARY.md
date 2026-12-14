---
phase: 03-recall-engine-dev-baseline
plan: 02
subsystem: embedder
tags: [fastembed, embeddings, recall, secrets]
requires:
  - core.secrets (CleanText, ensure_clean)
  - core.project (EmbeddingConfig)
provides:
  - adapters/embedder (FastembedEmbedder, select_embedder, fetch_model, default_model_dir, prefix_fingerprint, EmbedderNotReady, PROVIDERS)
  - tests/fake_embedder.py (FakeEmbedder)
  - eval/models.py (MODELS, explicit fetch command)
affects: [03-03, 03-05, 03-08, 03-10, 03-11]
tech-stack:
  added: [fastembed==0.9.1 (onnxruntime 1.32.0, numpy 2.5.5, tokenizers 0.23.3, huggingface-hub 1.33.0 transitive)]
  patterns: [offline-only load with a separate explicit download, CleanText-only input]
key-files:
  created:
    - src/typedb_brain/adapters/embedder/__init__.py
    - src/typedb_brain/adapters/embedder/fastembed_embedder.py
    - tests/unit/test_embedder.py
    - tests/fake_embedder.py
    - eval/models.py
  modified:
    - pyproject.toml
    - uv.lock
decisions:
  - "fetch_model, default_model_dir, prefix_fingerprint and EmbedderNotReady live in fastembed_embedder.py and are re-exported from the package, so one monkeypatch point (fastembed_embedder.TextEmbedding) covers load and fetch"
  - "Query cap applies to context+query, then the prefix is prepended (prefix is not counted in the 2,000 code points)"
metrics:
  tasks: 3
  completed: 2026-12-15
status: complete
actuals:
  tasks: 3
  commits: 2
plan_head_before: 04b1e0cfde70672c40eb7c3a7e2f0ab267e32209
plan_head_after: a6499da
---

# Phase 3 Plan 02: Local embedder Summary

Local fastembed embedder (embeddinggemma-300m, 768-d) with config prefixes, unit vectors, CleanText-only input, offline-only load, and a provider switch that refuses everything but "fastembed".

## Checkpoint

Task 1 (package legitimacy for fastembed 0.9.1 and its onnxruntime/numpy/tokenizers/huggingface-hub dependencies) was presented by the orchestrator to the user, who answered "Approve" on 2026-12-15. Treated as resolved before any `uv add` ran. `uv.lock` resolves fastembed 0.9.1 from `https://pypi.org/simple` (verified; no other registry in the lock).

## What was built

- `uv add "fastembed==0.9.1"`; pytest gets `pythonpath = ["."]`, the `model` marker, and addopts excludes `model`.
- `FastembedEmbedder(config, cache_dir, *, max_chars=2000)`: `load()` uses `local_files_only=True` and returns False (ready stays False, no exception) when the model is missing. `embed_query` / `embed_documents` call `ensure_clean` first, prepend the config's prefixes, and L2-normalise. Non-finite or zero output raises ValueError, wrong length raises EmbeddingMismatch. Empty document list returns `[]` without a readiness check; empty query raises ValueError.
- `select_embedder` defaults to the local provider; any other name (voyage, openai, "", "FASTEMBED ") raises ValueError naming the provider. Nothing is constructed before the refusal.
- Default model fetched once with the explicit step into `~/.local/share/typedb_brain/models` (out of tree, not committed). Real-model tests (`-m model`): 2 passed (prefix equivalence cosine above 0.9999 and below 0.99 against bare text; deterministic; German ELSTER query ranks the ELSTER note above the Docker note).
- `tests/fake_embedder.py`: `FakeEmbedder` (hash-seeded vectors, prefixes ignored so identical text has cosine 1.0, `ready=False` supported).
- `eval/models.py`: `MODELS` (gemma, jina-de) and `uv run python -m eval.models fetch [--model] [--model-dir]`. No `eval/__init__.py` created (plan 03-04 owns it); `python -m eval.models` works as a namespace package.

## Verification

- `uv run pytest` : 466 passed (model, integration, rehearsal deselected); `-m model` : 2 passed.
- test_structural and test_relative_imports pass (no network module, broad-except rule).
- `ruff check` and `ruff format --check` clean; built wheel contains the embedder module and no `eval/` files.

## Deviations from Plan

None - plan executed as written. The test's `real` fixture reads the private `_model` attribute to compute the raw (prefix-free) embedding for the prefix comparison; this is test-only.

## Deferred

RECL-07 hosted opt-in: Phase 3 ships the select_embedder switch and the refusal only (D-04). A hosted adapter (Voyage/OpenAI) is deferred to Phase 6 or a later milestone and is used only when explicitly configured.

## Known Stubs

None.

## Threat Flags

None. The one network path is `fetch_model` (HTTPS to Hugging Face, explicit step only), as in the plan's threat model (T-03-05, T-03-07).

## Self-Check: PASSED

Files and commits (2d3d4bd, a6499da) verified present.
