# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

Project context, stack research and the GSD workflow rules live in `.claude/CLAUDE.md` (GSD-generated; do not hand-edit its marked sections). This file covers commands and architecture.

## Commands

```bash
uv run ruff check                       # lint (excludes .planning, .gsd, .claude)
uv run pytest                           # unit tier only: addopts deselects every service-backed marker
uv run pytest tests/unit/test_rank.py::test_name   # a single test
scripts/brain-up                        # start/provision the brain TypeDB (127.0.0.1:1760), write .env once
uv run pytest --load-brain-env -m "integration and not slow"   # needs brain-up
scripts/hermes-ref-up && uv run pytest -m hermes               # contract tier vs the pinned Hermes checkout
scripts/hermes-ref-up --venv && uv run pytest --load-brain-env -m hermes_e2e
uv run pytest -m rehearsal              # throwaway TypeDB containers (Docker)
uv run python -m eval.models fetch      # embedding model for the `model` marker and eval
uv run python -m eval.runner --set dev --out PATH --load-brain-env   # dev recall eval
scripts/hermes-install-rehearsal        # release install route in a scratch HERMES_HOME, at committed HEAD
```

- Any explicit `-m` replaces the `addopts` filter. Plain `-m integration` also pulls in the `slow` volume tests (15-25 min, they rewrite `eval/results/volume-*.json`), so always add `and not slow`.
- `--load-brain-env` (tests/conftest.py) reads `TYPEDB_BRAIN_*` from the repo `.env` inside pytest. Use it instead of `uv run --env-file .env`; never print or read `.env` yourself.
- Tests may only create databases named `test_*` on the brain server.
- `eval.heldout_gate` is a single-use gate: run it without flags for the pre-run report only. `--confirm-heldout` needs the user's explicit confirmation first (see the global rule).
- Pins live in `versions.toml` (TypeDB image + digest, driver, Hermes SHA); `tests/unit/test_infra.py` checks compose and pyproject agree with it.

## Architecture

`src/typedb_brain/` is both the Python package and the Hermes plugin directory (installed as `$HERMES_HOME/plugins/typedb_brain/`, by 40-char SHA from a `file://` URL; release tags `v0.1.x`). Hermes loads it under another module name, so imports inside the package are relative only (`tests/unit/test_relative_imports.py`).

Layers (ports and adapters):
- `core/`: pure logic, stdlib only. Recall engine (`recall.py`: vector + concept + graph-expansion legs, RRF fusion, `rank.py` factors, budget, trace), reconcile/dedup policy, review service, rendering of the inert recall block, the secret filter (`secrets.py`, the one choke point for free text), identifier allow-lists.
- `adapters/typedb/`: the only driver users. `queries.py` holds all TypeQL text; schema lives in `schema/000N_*.tql` migrations applied by `migrate.py`; `repository.py` is the only write path, `recall_read.py` the READ-only side, `lifecycle.py` the only place that creates/deletes databases, `incident.py` (audit-secrets, purge) the only purge mutations, `connection.py` opens a project DB only if it exists and matches (never creates).
- `adapters/embedder/`: local fastembed (embeddinggemma-300m, query/document prefixes applied in the wrapper); hosted providers are refused by name.
- `extraction/`: Hermes- and driver-free. Messages become filtered windows (`window.py`), are spooled as owner-only JSONL jobs (`spool.py`), and a worker turns a job + LLM + embedder into one commit plan (`pipeline.py`, versioned prompt/schema in `schema.py`).
- `hermes_plugin.py`: the MemoryProvider and the only module importing Hermes. `prefetch` runs recall in a deadline thread behind a circuit breaker; `sync_turn` filters and enqueues to one background writer thread; extraction runs on its own thread via Hermes' host LLM. Never raises into the host; memory is off without `memory.project`, and a re-initialize that changes or loses the project latches memory off until restart.
- `backend.py`: one TypeDB Backend per role (read/write/extract), never shared across threads.
- `cli/`: the `brain` command (init, migrate, export, restore, recall, status, review, notes, audit-secrets, purge, spool).
- `infra/`: settings (loopback-only, TLS off), provisioning, version pins.
- `eval/`: dev-only harness (never shipped): fixtures, seeded background, cross-project canary, sealed heldout manifest, results in `eval/results/`.

Invariants enforced by `tests/unit/test_structural.py` (extend it when adding a query shape or mutation):
- TypeQL only in `queries.py`; all conversation text and vectors bound via `given_rows`, never formatted into query text. Similarity threshold and limit cannot be bound and go through validated literals (`core/boundary.py`).
- Only allow-listed queries mutate; nothing is overwritten or deleted except retraction (redact, keep node) and `brain purge`. Contradictions add a `supersedes` link.
- One database per project (`hermes_memory_<slug>`); nothing crosses projects.
- Driver error text is never formatted or logged; logs carry codes and counts only. The package imports no network module.
- Every new TypeQL shape gets its own regression test (statistics-wait and planner behaviour on the RC differ by shape; see `docs/driver-facts.md`).

Runbooks: `docs/runbooks/rc-bump.md` (export before every TypeDB RC bump), `docs/runbooks/purge.md`.
