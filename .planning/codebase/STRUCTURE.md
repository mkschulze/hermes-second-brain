---
last_mapped_commit: 78cc0b68496b20383c02efcb9c7be8a368dfcc48
last_mapped_at: 2026-12-16
---
# Codebase Structure

**Analysis Date:** 2026-12-16

## Directory Layout

```
hermes-second-brain/
├── src/typedb_brain/      # The package; also the Hermes plugin directory (installed as $HERMES_HOME/plugins/typedb_brain/)
│   ├── adapters/          # Concrete I/O: typedb driver access, fastembed embedder
│   ├── cli/               # `brain` command
│   ├── core/              # Pure domain logic (no I/O, no Hermes)
│   ├── extraction/        # Spool-based extraction pipeline and worker
│   └── infra/             # Settings, provisioning, pin checks
├── tests/                 # pytest tiers: unit, integration, hermes_contract, hermes_e2e, rehearsal
├── eval/                  # Dev and heldout evaluation harness (not shipped)
├── scripts/               # Shell entry points (brain-up, hermes-ref-up, hermes-install-rehearsal)
├── docs/                  # Driver facts and runbooks (purge, RC bump)
├── .planning/             # GSD planning artifacts (codebase maps, phases, milestones)
├── .claude/               # Claude Code settings and project CLAUDE.md
├── docker-compose.yml     # Dev TypeDB 3.16.0-rc1 service
├── pyproject.toml         # Package metadata, pytest markers, ruff config
├── uv.lock                # Locked dependency set
├── versions.toml          # Pinned version manifest (checked by infra/pins.py)
└── README.md              # Install, configure, operate
```

## Directory Purposes

**`src/typedb_brain/`:**
- Purpose: The installable package and Hermes plugin.
- Contains: `__init__.py` (plugin `register`), `hermes_plugin.py` (provider), `backend.py` (project DB facade), `plugin.yaml` (plugin manifest), and the subpackages below.
- Key files: `src/typedb_brain/__init__.py`, `src/typedb_brain/hermes_plugin.py`, `src/typedb_brain/backend.py`, `src/typedb_brain/plugin.yaml`.

**`src/typedb_brain/adapters/typedb/`:**
- Purpose: Every TypeDB interaction.
- Contains: `connection.py`, `repository.py`, `recall_read.py`, `queries.py`, `lifecycle.py`, `migrate.py`, `export.py`, `incident.py`, `values.py`, `errors.py`, `schema/`.
- Key files: `queries.py` (only home of TypeQL text), `repository.py` (writes), `lifecycle.py` (only DB create/delete).
- Subdirectory `schema/`: `0001_initial.tql`, `0002_recall_policy.tql` (functions only), `0003_extraction.tql` (additive). Applied in order by `migrate.py`.

**`src/typedb_brain/adapters/embedder/`:**
- Purpose: Embedding providers.
- Contains: `__init__.py` (`select_embedder`, `PROVIDERS = ("fastembed",)`), `fastembed_embedder.py`.

**`src/typedb_brain/core/`:**
- Purpose: Pure logic: recall, ranking, reconcile, secrets, identifiers.
- Contains: `recall.py`, `rank.py`, `budget.py`, `render.py`, `reconcile.py`, `secrets.py`, `canon.py`, `project.py`, `identifiers.py`, `ports.py`, `extraction_model.py`, `review.py`, `tools.py`, `trace.py`, `breaker.py`, `boundary.py`, `identifiers.py`.

**`src/typedb_brain/extraction/`:**
- Purpose: Background extraction of notes from conversation.
- Contains: `pipeline.py`, `worker.py`, `spool.py`, `window.py`, `schema.py`.

**`src/typedb_brain/cli/`:**
- Purpose: The `brain` operator command.
- Contains: `__init__.py` (argparse tree; `main`), `notes.py`, `purge.py`, `spool.py`.

**`src/typedb_brain/infra/`:**
- Purpose: Environment, bootstrap and version pins.
- Contains: `settings.py`, `provision.py`, `pins.py`.

**`tests/unit/`:** 43 Python files. No services. Includes structure rules (`test_structural.py`, `test_relative_imports.py`, `test_repository_guards.py`), plugin manifest checks (`test_plugin_manifest.py`), and per-module tests named `test_<module>.py`.

**`tests/integration/`:** 31 files. Need the brain TypeDB server (`scripts/brain-up`). Examples: `test_recall_read.py`, `test_writes.py`, `test_migrate.py`, `test_export_restore.py`, `test_bound_params.py`, `test_server.py`.

**`tests/hermes_contract/`:** 18 files. Contract tests against a pinned Hermes checkout created by `scripts/hermes-ref-up` (marker `hermes`). `conftest.py` and `fakes.py` provide the harness.

**`tests/hermes_e2e/`:** 9 files. Real Hermes `AIAgent` with a fixture LLM (`fixture_llm.py`, `drive_agent.py`), marker `hermes_e2e`.

**`tests/rehearsal/`:** `test_fresh_server.py` starts throwaway TypeDB containers (marker `rehearsal`).

**Shared test helpers (top of `tests/`):** `conftest.py`, `fake_embedder.py`, `fake_graph.py`, `fake_llm.py`, `fence_corpus.py`, `secret_corpus.py`, `past_filter.py`, `populate.py`, `tcp_forwarder.py`, `hermes_ref.py`, `data/eval_sample.jsonl`.

**`eval/`:** Dev and heldout evaluation.
- `runner.py` (dev run; `python -m eval.runner`), `heldout_gate.py` (single-use gate, `--confirm-heldout`), `heldout.py`, `seed.py`, `fixtures.py`, `metrics.py`, `stats.py`, `reconcile.py`, `background.py`, `canary.py`, `compare.py`, `cache.py`, `models.py`, `target.toml`.
- `fixtures/dev/`, `fixtures/reconcile/`: JSONL fixtures. `heldout/MANIFEST.json` lists the sealed heldout set (the plaintext is not in the repo).
- `results/`: committed result JSON files and `trials.md`, `embedder-comparison.md`.

**`scripts/`:** `brain-up` (compose up and provisioning), `hermes-ref-up` (clone pinned Hermes, optional `--venv`), `hermes-install-rehearsal` (release install route in a scratch home).

**`docs/`:** `driver-facts.md` (TypeDB driver behaviour notes), `runbooks/purge.md`, `runbooks/rc-bump.md`.

## Key File Locations

**Entry Points:**
- `src/typedb_brain/__init__.py`: Hermes `register(ctx)`.
- `src/typedb_brain/hermes_plugin.py`: `TypeDBBrainProvider`.
- `src/typedb_brain/cli/__init__.py`: `brain` console script (`typedb_brain.cli:main`).
- `src/typedb_brain/infra/provision.py`: `python -m typedb_brain.infra.provision`.
- `eval/runner.py`, `eval/heldout_gate.py`: eval entry points.

**Configuration:**
- `pyproject.toml`: dependencies (`fastembed==0.9.1`, `typedb-driver==3.16.0rc0`), pytest markers and default `addopts`, ruff config, `requires-python = ">=3.11,<3.15"`.
- `src/typedb_brain/plugin.yaml`: hooks list and `pip_dependencies`; must equal `pyproject.toml` dependencies (checked by `tests/unit/test_plugin_manifest.py`).
- `versions.toml`: pinned versions, read by `src/typedb_brain/infra/pins.py`.
- `docker-compose.yml`: TypeDB image pinned by tag and digest; ports `127.0.0.1:1760` (gRPC) and `127.0.0.1:1761` (HTTP).
- `.env.example`: template for connection variables. The real `.env` is gitignored and must never be read into docs.
- `src/typedb_brain/infra/settings.py`: reads `TYPEDB_BRAIN_*`.

**Core Logic:**
- `src/typedb_brain/core/recall.py`: recall engine and `CALIBRATED_FLOORS`.
- `src/typedb_brain/core/secrets.py`: `SecretFilter`, `CleanText`.
- `src/typedb_brain/extraction/pipeline.py`: `run_job`, `run_mirror`.
- `src/typedb_brain/adapters/typedb/repository.py`: writes.
- `src/typedb_brain/adapters/typedb/queries.py`: TypeQL.

**Testing:**
- `tests/unit/`, `tests/integration/`, `tests/hermes_contract/`, `tests/hermes_e2e/`: see directory purposes above.
- Test tier selection: `pyproject.toml` `[tool.pytest.ini_options]`; default run is unit only.

## Naming Conventions

**Files:**
- Python modules: `snake_case.py` (`fastembed_embedder.py`, `recall_read.py`).
- Tests: `test_<subject>.py` under the tier directory (`tests/unit/test_recall_engine.py`, `tests/integration/test_recall_read.py`). Test helpers have no prefix (`fake_graph.py`).
- Schema migrations: `NNNN_<name>.tql`, four digits, applied in order (`0001_initial.tql`).
- Shell scripts: kebab-case without extension in `scripts/` (`brain-up`, `hermes-ref-up`).

**Directories:**
- Lowercase, single word or `snake_case` for tiers (`hermes_contract`, `hermes_e2e`).

**Code:**
- Private helpers: leading underscore (`_close`, `_write_loop`, `_HostLlm`).
- Constants: `UPPER_SNAKE` (`RECALL_TIMEOUT_MS`, `EXTRACTION_VERSION`).
- Decision identifiers in comments (`D-13`, `R-5`, `WR-03`) refer to planning docs in `.planning/`.

## Where to Add New Code

**New recall or ranking behaviour:**
- Primary code: `src/typedb_brain/core/recall.py` or `core/rank.py` (pure; no imports from `adapters/`).
- Read query needed: add the TypeQL function in `src/typedb_brain/adapters/typedb/queries.py`, call it from `recall_read.py`.
- Tests: `tests/unit/test_recall_engine.py` or `test_rank.py`; integration shape tests in `tests/integration/test_recall_shapes.py`.

**New write operation or note field:**
- Schema: new additive file `src/typedb_brain/adapters/typedb/schema/000N_<name>.tql` (never edit an applied migration). If it adds a vector attribute, update `SCHEMA_EMBEDDING_ATTRIBUTES` in `core/project.py`.
- Mutation query: `src/typedb_brain/adapters/typedb/queries.py` (only allowed mutators, see `test_only_allowed_queries_mutate`).
- Repository method: `src/typedb_brain/adapters/typedb/repository.py`, taking `CleanText` for free text.
- Tests: `tests/integration/test_writes.py`, `tests/unit/test_repository_guards.py`.

**New Hermes hook or tool:**
- Hook logic: `src/typedb_brain/hermes_plugin.py` (keep it to translation and scheduling; put domain logic in `core/`).
- Tool name and schema: `src/typedb_brain/core/tools.py`.
- Hook list: `src/typedb_brain/plugin.yaml` `hooks`.
- Tests: `tests/hermes_contract/test_tools.py`, `test_sync_turn.py`, or a new file in that directory with the `hermes` marker.

**New extraction step or prompt:**
- Code: `src/typedb_brain/extraction/` (`pipeline.py` for the steps, `schema.py` for versioned LLM schema). Bump `EXTRACTION_VERSION` when output changes.
- Tests: `tests/unit/test_pipeline.py`, `test_extraction_schema.py`, `test_extraction_worker.py`.

**New embedding provider:**
- Implementation: `src/typedb_brain/adapters/embedder/<name>_embedder.py`, then register in `PROVIDERS` and `select_embedder` in `adapters/embedder/__init__.py`.
- Tests: `tests/unit/test_embedder.py`. Note that `select_embedder` currently refuses hosted providers by name.

**New CLI command:**
- Implementation: `src/typedb_brain/cli/__init__.py` (add the parser in `_parser` and a `_<name>` handler), or a new module in `cli/` for groups (see `notes.py`, `purge.py`, `spool.py`).
- Tests: `tests/unit/test_cli*.py`, `tests/integration/test_cli.py`.

**New utility or shared helper:**
- Pure helpers: `src/typedb_brain/core/` (stdlib only).
- Adapter helpers: `src/typedb_brain/adapters/typedb/values.py` (value conversion) or `errors.py` (driver error codes).

**New eval set or metric:**
- Fixtures: `eval/fixtures/<set>/`. Metrics: `eval/metrics.py`. Do not touch `eval/heldout/` plaintext; the heldout gate is single-use.

## Special Directories

**`.planning/`:**
- Purpose: GSD planning state: `PROJECT.md`, `MILESTONES.md`, `config.json`, `phases/`, `milestones/`, `quick/`, `codebase/` (these documents).
- Generated: Partly (by GSD commands).
- Committed: Yes, except `.planning/state.json` (gitignored).

**`eval/results/`:**
- Purpose: Recorded eval runs (`dev-*.json`, `heldout-*.json`, `volume-*.json`, `reconcile-v1.json`).
- Generated: Yes, by `eval/runner.py` and `eval/heldout_gate.py`.
- Committed: Yes.

**`eval/heldout/`:**
- Purpose: Sealed heldout set; `MANIFEST.json` committed, plaintext is not.
- Generated: No.
- Committed: Manifest only.

**`.eval-cache/`, `.hermes-ref*/`, `.venv/`, `__pycache__/`:**
- Purpose: Embedding cache, pinned Hermes checkouts, virtualenv, bytecode.
- Generated: Yes.
- Committed: No (gitignored).

**`.claude/worktrees/`:**
- Purpose: Agent worktrees for parallel GSD executors.
- Generated: Yes.
- Committed: No (gitignored).

---

*Structure analysis: 2026-12-16*
