---
phase: 05-extraction-review
plan: 01
subsystem: hermes-plugin
tags: [hermes, plugin-llm, auxiliary-task, spike, extraction]
status: complete

requires:
  - phase: 04-hermes-plugin-read-path
    provides: TypeDBBrainProvider, writer thread, hermes_contract and hermes_e2e tiers
provides:
  - "auxiliary task typedb_brain_extraction registered by register(ctx), default model claude-sonnet-5-5"
  - "_HostLlm adapter (complete -> (parsed dict, model) | None; PermissionError propagates) and constructor seam make_llm"
  - "idempotent initialize() and primary-only sync_turn"
affects: [05-06, 05-07, 05-09]

actuals:
  tokens: 4900
  tasks: 3
  commits: 3
plan_head_before: 86278b50cf1b123db253861379ed360413ecc5c4
plan_head_after: ab69b88c61a46f4dd7106b58b85b1b7f78c3a250
commits: 3

tech-stack:
  added: []
  patterns:
    - "Host LLM through agent.plugin_llm.PluginLlm built by the provider itself, injected like make_embedder"

key-files:
  created:
    - tests/hermes_contract/test_llm_route.py
    - tests/hermes_e2e/drive_llm.py
    - tests/hermes_e2e/test_llm_route.py
  modified:
    - src/typedb_brain/__init__.py
    - src/typedb_brain/hermes_plugin.py
    - tests/hermes_contract/test_sync_turn.py
    - tests/hermes_e2e/fixture_llm.py

key-decisions:
  - "Text input goes to complete_structured as a plain dict block {type: text, text}, which PluginLlm accepts; no PluginLlmTextInput import needed"
  - "Any exception other than PermissionError (transport, schema mismatch, refusal) maps to None = keep pending; the log line carries error_code only"

requirements-completed: []
---

# Phase 5 Plan 01: Host-LLM route spike and initialize hygiene Summary

The host-LLM route works on Hermes 750c82d in both tiers, so extraction can use the user's own Hermes route (no SDK, no key, no new dependency), and a second `initialize()` no longer duplicates threads or keeps writing after a non-primary re-initialize.

## Spike verdict

**host route PASS** (both legs).

- Leg 1 (contract tier, real loader, injected caller): `load_memory_provider("typedb_brain")` returns a `TypeDBBrainProvider` and `get_plugin_auxiliary_tasks()` holds one entry with key `typedb_brain_extraction`, plugin `typedb_brain`, defaults model `claude-sonnet-5-5`. `PluginLlm(plugin_id="typedb_brain", sync_caller=fake)` passes the trust gate for that task; the adapter returns `({"notes": []}, "fixture-model")`, sees `extra_body.response_format.type == "json_schema"`, returns None for a non-JSON reply and for a raising caller, and raises `PermissionError` for `someone_elses_task`.
- Leg 2 (Hermes venv, real `call_llm`): the real route reached the fixture LLM and returned the fixture JSON parsed. The fixture recorded exactly one request with `response_format.type == "json_schema"` and the model configured for the task.
- Auxiliary config keys that route the task (in config.yaml, block `auxiliary.typedb_brain_extraction`): `provider: custom`, `base_url`, `api_key`, `model`. A user would normally set only `model` (and `provider`) there or use the `hermes model` picker.
- Plugin id observed: `typedb_brain` (collector `PluginManifest(name=..., key=...)`; the registry entry's `plugin` field).
- Note: a schema violation makes PluginLlm raise ValueError when the `jsonschema` package is present; the adapter maps that to None as well.

## Tasks

| Task | Commit | What |
|------|--------|------|
| 1 spike leg 1 | 4b967da | constants, `_HostLlm`, `_default_make_llm`, `make_llm` seam, `register()` registers the task; 7 contract tests |
| 2 spike leg 2 | e2f26f1 | `FixtureLLM(structured=)`, `drive_llm.py`, E2E test |
| 3 initialize | ab69b88 | writer started only when primary and none alive; `sync_turn` requires `_ctx == "primary"`; 4 tests |

## Verification

- `uv run pytest -m hermes -q`: 162 passed (against `.hermes-ref` at 750c82d, resolved from the main checkout)
- `uv run pytest -m hermes_e2e -q tests/hermes_e2e/test_llm_route.py`: 1 passed, no TypeDB, no `--load-brain-env`
- `uv run pytest -q`: 706 passed
- `uv run ruff check .` and `uv run ruff format --check .`: clean
- `git diff 86278b5 HEAD -- pyproject.toml uv.lock`: empty

## Deviations from Plan

**1. [Rule 1 - Bug] `register()` module-level import tripped a unit guard**
- **Found during:** Task 3 full-suite run
- **Issue:** Task 1 put `from contextlib import suppress` at module level in `__init__.py`; `tests/unit/test_plugin_manifest.py` requires no module-level imports there. Commit 4b967da therefore had one red unit test.
- **Fix:** the import moved inside `register()`.
- **Commit:** ab69b88

**2. [Adaptation] Text block passed as a dict**
- The plan names `PluginLlmTextInput`; `PluginLlm` accepts the equivalent dict, so the adapter needs no Hermes import at all except in `_default_make_llm`.

**3. [Adaptation] Thread-count tests use a baseline**
- Earlier tests in `test_sync_turn.py` leak a writer thread, so the new tests assert the count relative to a baseline instead of an absolute 1.

**4. [Environment] Plan commit ledger not persisted**
- The sandbox refused writing into the shared `.git` worktree directory; `commits` was measured against the known base 86278b5 instead (3).

## Known Stubs

None. `_make_llm` is built but not called by production code yet (Plan 05-07 does, by design).

## Threat Flags

None. No conversation text leaves the process in this plan: only tests call the adapter.

## Self-Check: PASSED

- Files exist: tests/hermes_contract/test_llm_route.py, tests/hermes_e2e/drive_llm.py, tests/hermes_e2e/test_llm_route.py
- Commits 4b967da, e2f26f1, ab69b88 are ancestors of HEAD
