---
last_mapped_commit: 78cc0b68496b20383c02efcb9c7be8a368dfcc48
last_mapped_at: 2026-12-16
---
# Technology Stack

**Analysis Date:** 2026-12-16

## Languages

**Primary:**
- Python 3.11 to 3.14 (declared `requires-python = ">=3.11,<3.15"` in `pyproject.toml`; `uv.lock` also `>=3.11, <3.15`). Development interpreter is pinned to 3.14 in `.python-version`.
- All source: `src/typedb_brain/` (plugin package), `eval/` (dev evaluation harness), `scripts/` (bash wrappers), `tests/` (pytest).

**Secondary:**
- TypeQL (TypeDB query language) schema files in `src/typedb_brain/adapters/typedb/schema/` (`0001_initial.tql`, `0002_recall_policy.tql`, `0003_extraction.tql`) and inline query strings in `src/typedb_brain/adapters/typedb/queries.py`.
- Bash in `scripts/brain-up`, `scripts/hermes-ref-up`, `scripts/hermes-install-rehearsal`.
- YAML/TOML/JSON for manifests and config: `src/typedb_brain/plugin.yaml`, `docker-compose.yml`, `versions.toml`, `eval/target.toml`, `.planning/config.json`.

## Runtime

**Environment:**
- Runs inside the Hermes Agent process (Hermes v1.0.2, commit `750c82d8c6ea29fe0d431cd71d4baef86692eb64`, pinned in `versions.toml` under `[hermes]`). The plugin does not run in its own process (`plugins.isolation: host` is not supported, per `README.md`).
- Local TypeDB server runs in Docker (see INTEGRATIONS.md).

**Package Manager:**
- `uv` (build backend `uv_build>=0.13.15,<0.14.0` from `[build-system]` in `pyproject.toml`).
- Lockfile: present, `uv.lock` (repo root).
- Hermes installs the plugin's dependencies through its own package manager into its shared venv (`hermes plugins install ... --yes-deps`, see `README.md`).

## Frameworks

**Core:**
- Hermes Agent `MemoryProvider` ABC (`agent.memory_provider`: `MemoryProvider`, `RecallStatus`, `spawn_context_thread`), imported only in `src/typedb_brain/hermes_plugin.py` (the single module that imports Hermes). Plugin manifest: `src/typedb_brain/plugin.yaml` (`requires_hermes: ">=1.0.2"`).
- TypeDB 3.16 (vector type with HNSW cosine index) as the graph and vector store, through `typedb-driver`.

**Testing:**
- `pytest==9.2.0` (dev group in `pyproject.toml`). Markers and default filter are in `[tool.pytest.ini_options]` in `pyproject.toml`: `integration`, `rehearsal`, `model`, `hermes`, `hermes_e2e`, `slow`. Default run excludes all of them.
- Hermes contract tests in `tests/hermes_contract/` run against a pinned Hermes checkout created by `scripts/hermes-ref-up` (`.hermes-ref*/` directories, gitignored).

**Build/Dev:**
- `ruff==0.17.7` (lint and format; `[tool.ruff]` in `pyproject.toml` excludes `.planning`, `.gsd`, `.claude`).
- `ruamel-yaml==0.18.16` (dev dependency, used by tests and tooling).
- Docker Compose (`docker-compose.yml`) for the local TypeDB container.

## Key Dependencies

**Runtime (declared in `pyproject.toml` `[project].dependencies`, mirrored in `src/typedb_brain/plugin.yaml` `pip_dependencies`; a test enforces equality per `plugin.yaml` comment):**
- `typedb-driver==3.16.0rc0` - TypeDB Python driver. Exact pin; `uv.lock` resolves it. Used in `src/typedb_brain/infra/settings.py`, `src/typedb_brain/adapters/typedb/*.py`.
- `fastembed==0.9.1` - ONNX-based local text embeddings (no torch). Used in `src/typedb_brain/adapters/embedder/fastembed_embedder.py`. Pulls `onnxruntime` (1.32.0), `numpy` (2.4.6 or 2.5.5 in lock), `tokenizers` (0.23.3), `huggingface-hub` (1.33.0), `httpx` (0.29.0 in lock).

**Dev/test:**
- `pytest==9.2.0`, `ruff==0.17.7`, `ruamel-yaml==0.18.16` (`[dependency-groups] dev` in `pyproject.toml`).

**Provided by Hermes at runtime (not declared by this project; imported lazily):**
- `agent.secret_scope.get_secret` - reads `TYPEDB_BRAIN_*` values and `TYPEDB_BRAIN_MODEL_DIR` from the active profile (`src/typedb_brain/hermes_plugin.py`, `src/typedb_brain/infra/settings.py`).
- `agent.redact.redact_for_egress` - Hermes secret redactor used before storage (`src/typedb_brain/hermes_plugin.py`).
- `agent.plugin_llm.PluginLlm` - host LLM route used for extraction (`src/typedb_brain/hermes_plugin.py`, `_default_make_llm`). The plugin holds no LLM API key.
- `hermes_cli.config` (`cfg_get`, `load_config_readonly`) - reads `memory.project`, `memory.extraction` config.
- `hermes_constants.get_hermes_home` / `HERMES_HOME` env var - profile home (`src/typedb_brain/infra/provision.py`).
- `plugins.plugin_storage.plugin_data_dir` - spool directory location (`src/typedb_brain/hermes_plugin.py`).
- `agent.credits_tracker.AgentNotice` - user notices (`src/typedb_brain/hermes_plugin.py`).

**Core shipped logic (no third-party deps):**
- `src/typedb_brain/core/` - pure domain logic (recall ranking, secrets filter, identifiers, reconcile, render, breaker, budget). Stdlib only (`re`, `hashlib`, `unicodedata`, `dataclasses`, `datetime`).

**Infrastructure libraries used in code:**
- `tomllib` (stdlib) - reads `versions.toml` and `eval/target.toml`.
- `importlib.metadata` - reads installed package versions.

## Embedding Model

- Default: `google/embeddinggemma-300m`, 768 dimensions, query prefix `task: search result | query: `, document prefix `title: none | text: `. Defined in `src/typedb_brain/core/project.py` (`EmbeddingConfig` default) and mirrored in `eval/models.py` (`MODELS`).
- Second model in the eval table: `jinaai/jina-embeddings-v2-base-de` (768-d, no prefixes), dev-only comparison (`eval/results/embedder-comparison.md`).
- Model files are cached under `~/.local/share/typedb_brain/models` by default (`default_model_dir()` in `src/typedb_brain/adapters/embedder/fastembed_embedder.py`), overridable by `TYPEDB_BRAIN_MODEL_DIR`. Plugin never downloads on the recall path; `python -m eval.models fetch` is the explicit download step. Model is about 1.2 GB.
- Embedding dimension and prefixes are stored in the database (`brain_meta`) and checked on open (`EmbeddingMismatch`).

## Dev Tooling and Evaluation

- `eval/` package: runner, metrics, stats (Wilson intervals, McNemar), reconcile fixtures, heldout gate (`eval/heldout_gate.py`), background seeding (`eval/background.py`, `eval/seed.py`), disk cache (`eval/cache.py`, cache dir `.eval-cache/`, gitignored).
- Heldout target is recorded in `eval/target.toml` (`metric = "hit@5"`, `value = 0.7163`, `baseline_file = "eval/results/dev-baseline-gemma.json"`). The heldout result file `eval/results/heldout-20261216T095828Z.json` exists; this analysis did not run or modify any eval gate.
- Results: `eval/results/*.json`, `eval/results/embedder-comparison.md`.

## Configuration

**Environment:**
- `.env` exists at the repo root (gitignored, mode 600, generated by `scripts/brain-up` when missing). Contents not read for this document.
- `.env.example` (committed) lists the expected keys by name only: `TYPEDB_BRAIN_ADDRESS`, `TYPEDB_BRAIN_USERNAME`, `TYPEDB_BRAIN_PASSWORD`, `TYPEDB_BRAIN_ADMIN_PASSWORD`.
- Other recognised keys (from `src/typedb_brain/infra/settings.py` and `src/typedb_brain/hermes_plugin.py`): `TYPEDB_BRAIN_MODEL_DIR`, `HERMES_HOME`, `HOME`.
- Hermes config keys read by the plugin: `memory.project` (required; memory is disabled without it), `memory.extraction` (on by default in primary sessions), `auxiliary.typedb_brain_extraction` (LLM route override, default Anthropic `claude-sonnet-5-5` through Hermes).
- Settings loading: `src/typedb_brain/infra/settings.py` (`Settings.from_env`), reads from the process environment or a private env file, never both.

**Build and pins:**
- `pyproject.toml` (project metadata, dependencies, pytest and ruff config).
- `uv.lock` (resolved dependencies).
- `versions.toml` (single source of truth for TypeDB image, digest, driver version, Hermes tag and commit; cross-checked by `tests/unit/test_infra.py` against `docker-compose.yml` and `pyproject.toml`).
- `.python-version` (`3.14`).
- `src/typedb_brain/plugin.yaml` (`version: 0.1.1`, hook list, `pip_dependencies`).

## Platform Requirements

**Development:**
- Python 3.14 via `uv` (`uv python install 3.14`), `uv sync` for the dev group.
- Docker (Docker Compose) for the TypeDB server and for `rehearsal`/`hermes_e2e` tests (testcontainers-style throwaway containers, per `pyproject.toml` markers).
- Hermes checkout at the pinned SHA for `hermes` and `hermes_e2e` test tiers (`scripts/hermes-ref-up`).
- macOS arm64 is the development host (paths in `README.md` and `scripts/`).

**Production (user machine):**
- Hermes Agent v1.0.2 or later, installed with `hermes plugins install "file://...#src/typedb_brain" --ref <40-char SHA> --enable --yes-deps` (`README.md`).
- A reachable TypeDB 3.16 server (local Docker container on `127.0.0.1:1760`/`1761` in the reference setup).
- About 1.6 GB of plugin environment generations under `$HERMES_HOME/installs/`, plus the embedding model (about 1.2 GB) (`README.md`).

---

*Stack analysis: 2026-12-16*
