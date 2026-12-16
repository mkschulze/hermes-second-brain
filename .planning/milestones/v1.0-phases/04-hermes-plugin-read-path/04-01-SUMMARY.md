---
phase: 04-hermes-plugin-read-path
plan: 01
subsystem: testing
tags: [hermes, memory-provider, plugin, contract-tests, uv]
requires:
  - phase: 02-write-path
    provides: parse_slug and the loopback-guarded Settings used by is_available()
provides:
  - Hermes' real loader loads typedb_brain from a scratch HERMES_HOME (PLUG-01 load half)
  - plugin.yaml and register(ctx) per D-01, with a literal register_memory_provider call
  - TypeDBBrainProvider with config-only is_available()/unavailable_reason() (ISOL-02, D-14)
  - scripts/hermes-ref-up and the hermes contract tier (D-02)
affects: [04-02, 04-03, 04-04, 04-05, 04-06, 04-07, 04-08]
actuals:
  tokens: 5700
  tasks: 3
  commits: 3
plan_head_before: b2f3e1b7c6b8e92ad13cfb26652b26f8a0b6c925
plan_head_after: be58180e92b2c9581598ab6e092b8ca38a750e83
tech-stack:
  added: [ruamel.yaml==0.18.16 (dev)]
  patterns:
    - "package dir is the Hermes plugin dir; hermes_plugin.py is the only module importing Hermes"
    - "contract tier: pinned clone appended to sys.path, scratch HOME/HERMES_HOME, fail-not-skip"
key-files:
  created:
    - scripts/hermes-ref-up
    - src/typedb_brain/plugin.yaml
    - src/typedb_brain/hermes_plugin.py
    - tests/hermes_ref.py
    - tests/hermes_contract/__init__.py
    - tests/hermes_contract/conftest.py
    - tests/hermes_contract/test_loader.py
    - tests/hermes_contract/test_availability.py
    - tests/unit/test_plugin_manifest.py
  modified:
    - pyproject.toml
    - uv.lock
    - versions.toml
    - .gitignore
    - src/typedb_brain/__init__.py
key-decisions:
  - "No sidecar JSON for memory.project: the save_config(load_config()) round-trip test pins that Hermes keeps the key"
  - "Config-reading and secret-reading failures both mean memory off with a fixed reason text, never a raised exception"
requirements-completed: [PLUG-01, ISOL-02, PLUG-05]
coverage:
  - id: D1
    description: "Hermes' real loader loads TypeDBBrainProvider from a scratch HERMES_HOME under the _hermes_user_memory. module name; _defines_memory_provider accepts the plugin dir; register() hands out a new instance each call"
    requirement: PLUG-01
    verification:
      - kind: integration
        ref: "uv run pytest -m hermes tests/hermes_contract/test_loader.py"
        status: pass
    human_judgment: false
  - id: D2
    description: "Missing, null, empty, whitespace or non-slug memory.project, missing or non-loopback TypeDB credentials, and unreadable secrets make is_available() False with a reason that never echoes a value; no socket is opened"
    requirement: ISOL-02
    verification:
      - kind: integration
        ref: "uv run pytest -m hermes tests/hermes_contract/test_availability.py"
        status: pass
    human_judgment: false
  - id: D3
    description: "plugin.yaml pip_dependencies equals pyproject dependencies; register() has the literal call and no module-level imports; only hermes_plugin.py imports Hermes; the built wheel ships plugin.yaml"
    requirement: PLUG-05
    verification:
      - kind: unit
        ref: "tests/unit/test_plugin_manifest.py"
        status: pass
    human_judgment: false
duration: 35min
completed: 2026-12-15
status: complete
---

# Phase 4 Plan 01: Hermes harness and plugin load route Summary

**Hermes' real loader loads TypeDBBrainProvider from a scratch HERMES_HOME symlinked to src/typedb_brain, with config-only availability checks and a pinned-clone contract tier.**

## Performance

- **Duration:** about 35 min (estimate; no start timestamp was recorded)
- **Tasks:** 3 of 3 (Task 1 was the package checkpoint, resolved before this run)
- **Files:** 14 touched, uv.lock included

## Accomplishments

- `scripts/hermes-ref-up [--venv] [COMMIT [DIR]]` clones Hermes at the pinned SHA from `versions.toml [hermes]` into a gitignored `.hermes-ref*` directory; `--venv` builds a Python 3.14 venv with Hermes editable plus this project's runtime pins (the project itself is not installed there).
- Contract tier (`-m hermes`): 26 tests pass against 750c82d: loader, install-time check, distinct instances per `register()`, MemoryManager initialize, availability matrix, `save_config` round trip. `hermes` and `hermes_e2e` are excluded from the default run, which stays green (636 passed).
- `plugin.yaml`, `register(ctx)` and `TypeDBBrainProvider`; `initialize()` stores `agent_context` as passed, None when absent (R-4).
- Availability reads `memory.project` through `cfg_get(load_config_readonly(), ...)` into `parse_slug` (no strip, no case folding) and the three credentials through `get_secret` into the Phase 2 `Settings` (loopback guard).

## Task Commits

1. **Task 1: package legitimacy checkpoint** - resolved by the user ("Approve", 2026-12-15) for `ruamel.yaml==0.18.16` and the `.hermes-ref` venv; no commit. The lock resolves ruamel-yaml from pypi.org.
2. **Task 2: harness, manifest, register, first provider** - `3c191cb` (feat)
3. **Task 3 RED: availability contract tests** - `17d81c6` (test)
4. **Task 3 GREEN: availability implementation and manifest guards** - `be58180` (feat)

## Deviations from Plan

**1. [Rule 3 - Blocking] `uv pip install -e .hermes-ref` cannot resolve without Hermes' overrides**
- **Found during:** Task 2 (`scripts/hermes-ref-up --venv`)
- **Issue:** uv pip ignores the `[tool.uv] override-dependencies` of an editable; Hermes pins `Pillow==13.0.0` while `browser-harness==0.1.13` pins `pillow==12.3.0`, so resolution failed.
- **Fix:** the script passes `--overrides` with the three entries from Hermes' own pyproject at 750c82d (`pynacl>=1.6,<1.7`, `cryptography==50.0.2`, `Pillow==13.0.0`). No package outside Hermes' declared set was added.
- **Files modified:** scripts/hermes-ref-up
- **Commit:** 3c191cb

**2. [Rule 3 - Blocking] `hermes_cli.config.load_config()` imports `dotenv`, which the plan's "only ruamel.yaml" premise missed**
- **Found during:** Task 3 (the `save_config(load_config())` round-trip test)
- **Issue:** the migration path reaches `hermes_cli.env_loader`, whose module-level `import dotenv` is only an install sentinel (Hermes parses `.env` with its own parser). Adding python-dotenv would be an unapproved package.
- **Fix:** the contract `hermes_src` fixture registers an empty `dotenv` stub in `sys.modules` only when the real one is not importable. No dependency added. The round trip then passes: `memory.project` survives Hermes' rewrite.
- **Files modified:** tests/hermes_contract/conftest.py
- **Commit:** 17d81c6

Both are test-harness-only; no runtime behavior of the plugin depends on them.

## Verification

- `uv run pytest -q`: 636 passed, 236 deselected (default tier, no clone needed).
- `uv run pytest -m hermes -q`: 26 passed against `.hermes-ref` at 750c82d8c6ea29fe0d431cd71d4baef86692eb64.
- `HERMES_REF=/nonexistent uv run pytest -m hermes ...` exits non-zero with "scripts/hermes-ref-up" in the output (error, not skip).
- Changing `fastembed==0.9.1` in a scratch edit of plugin.yaml fails `test_manifest_agrees_with_pyproject`; reverted.
- `.hermes-ref/.venv/bin/python -I -c "import run_agent, typedb.driver, fastembed"` exits 0; `import typedb_brain` there fails.
- `ruff check` and `ruff format --check` clean; the wheel lists `typedb_brain/plugin.yaml` and `typedb_brain/hermes_plugin.py`.
- No test touched the real `~/.hermes`: every hermes-tier test pins HOME and HERMES_HOME under `tmp_path`.

## Notes for the orchestrator

- `.hermes-ref/` and `.hermes-ref/.venv/` were created inside this worktree (gitignored). `tests/hermes_ref.py` falls back to the main checkout's `.hermes-ref`, so run `scripts/hermes-ref-up` there (or rerun it in the merged tree) before `uv run pytest -m hermes`.
- `hermes_plugin.py` is a package-root module; Plan 04-02 Task 3 extends `tests/unit/test_structural.py` to scan it. The two broad `except Exception` handlers there carry `# noqa: BLE001`, never bind or log the exception, so they fit the existing "driver errors are never formatted" rule. Re-run the full suite after the wave merge.
- `_VARS` is imported from `infra.settings` as the plan specified; it is underscore-private.

## Known Stubs

None. `get_tool_schemas()` returning `[]` is the planned Phase 4 behavior (agent tools are PLUG-06, Phase 5), not a stub.

## Threat Flags

None. The package-install surface is the one in the plan's threat model (T-04-SC), handled by the Task 1 checkpoint.

## Self-Check: PASSED

- FOUND: scripts/hermes-ref-up, src/typedb_brain/plugin.yaml, src/typedb_brain/hermes_plugin.py, tests/hermes_ref.py, tests/hermes_contract/{__init__,conftest,test_loader,test_availability}.py, tests/unit/test_plugin_manifest.py
- FOUND commits: 3c191cb, 17d81c6, be58180
