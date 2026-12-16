---
phase: 04-hermes-plugin-read-path
plan: 06
subsystem: packaging
tags: [hermes, install, rehearsal, readme, plugin-layout]
requires:
  - phase: 04-hermes-plugin-read-path
    provides: plugin package with plugin.yaml, register(ctx), provider and model warm-up (04-01..04-05, 04-07)
provides:
  - scripts/hermes-install-rehearsal: the release install route run end to end in a scratch Hermes home
  - advisory contract runs against Hermes v1.0.3 and current main
  - README install, configuration, model and disk documentation
  - CLAUDE.md and PROJECT.md describing the verified layout (src/typedb_brain/)
affects: [04-08, phase-06-release]
requirements-completed: [PLUG-01, ISOL-02]
actuals:
  tokens: 14000
  tasks: 3
  commits: 2
plan_head_before: 99152cc338eede9380a1839295d1e27b372c1caa
plan_head_after: 35170b6614bcf66357e704326088e10b022ae596
tech-stack:
  added: []
  patterns:
    - "rehearsal runs under a mktemp HOME/HERMES_HOME assigned once, git and uv configured only through exported variables"
key-files:
  created:
    - scripts/hermes-install-rehearsal
    - README.md
  modified:
    - .claude/CLAUDE.md
    - .planning/PROJECT.md
key-decisions:
  - "The load check runs hermes_cli.env_loader.load_hermes_dotenv() first, as Hermes does at startup; a bare interpreter does not read the profile .env into os.environ, so is_available() was False without it"
  - "Slug rule in the README is ^[a-z][a-z0-9_]{0,47}$ (underscores, no hyphens), taken from parse_slug"
duration: about 40min
completed: 2026-12-15
status: complete
---

# Phase 4 Plan 06: Install rehearsal, advisory runs and docs Summary

**`scripts/hermes-install-rehearsal` installs the committed HEAD with the documented `file://...#src/typedb_brain --ref <sha> --enable --yes-deps` command into a scratch Hermes home, validates it and loads it on v1.0.2 and, without reinstalling, on v1.0.3; the contract suite also passes on v1.0.3 and current main.**

## Requirements

- **PLUG-01 (install route and v1.0.2 load): proven.** The install exits 0, installs `$HERMES_HOME/plugins/typedb_brain/plugin.yaml`, Hermes' package manager resolves `fastembed==0.9.1` and `typedb-driver==3.16.0rc0`, `memory.provider` becomes `typedb_brain`, `hermes plugins validate` passes ("Validation passed."), and Hermes v1.0.2's loader loads the installed provider with `is_available()` True.
- **PLUG-01 (upgrade half): proven only in this scope.** Hermes v1.0.3 (0d1146454c1f98757ec420f14ab480c29dc8367e) code, pointed at the same scratch `HERMES_HOME` and without any install command, loads the installed plugin directory and `is_available()` is True. The v1.0.3 venv received the plugin's pins from `pyproject.toml` (held equal to `plugin.yaml` `pip_dependencies` by `tests/unit/test_plugin_manifest.py`) in place of PM re-applying them. A real `hermes update` run, including PM re-applying the dependencies, was NOT executed and is deferred to Phase 6 (research A4).
- **ISOL-02:** with `memory.project` set through `hermes config set memory.project rehearsal --force` and loopback placeholders in the scratch `.env`, the installed provider is available; the README documents that without `memory.project` memory is off.

## Advisory results (verbatim)

```
advisory: v1.0.3 0d1146454c1f98757ec420f14ab480c29dc8367e PASS (128 passed, 1 warning in 10.30s)
advisory: main 4bc73b8827f4b39545197f9ab421311d75ee30a0 PASS (128 passed in 10.58s)
```

Main was resolved at run time (the research tested ea9b257). The gate (`uv run pytest -m hermes -q` against 750c82d) also passes: 128 passed.

## Accomplishments

- One script, three modes: default (rehearsal), `--advisory` (rehearsal then advisory runs), `--advisory-only`. It refuses when `src/typedb_brain` has uncommitted changes (verified with an untracked file: "commit first"), only accepts a 40-hex HEAD SHA, and leaves the exit code unchanged on advisory failures.
- Scratch isolation: `HOME` is assigned exactly once (grep gate prints 1), no `~/.hermes` path appears in the script (grep prints 0), `HERMES_HOME`, `GIT_CONFIG_GLOBAL`, `GIT_CONFIG_NOSYSTEM`, `UV_CACHE_DIR` and `UV_PYTHON_INSTALL_DIR` are exported before any git, uv or hermes call, and the scratch directory is removed on exit. The real `.env` and real `~/.hermes` were never read or written; the scratch `.env` holds loopback placeholders only and nothing connected to TypeDB.
- Full rehearsal takes about 4.5 minutes (v1.0.3 venv build dominates; the plugin install itself about 30 s).
- README.md: SHA-only release install, `memory.project` and its slug rule, `TYPEDB_BRAIN_ADDRESS/_USERNAME/_PASSWORD` in the profile `.env`, first-session model download (about 1.2 GB, `TYPEDB_BRAIN_MODEL_DIR`), about 1.6 GB of environment generations (`hermes pm gc`), `plugins.isolation: host` unsupported, dev symlink loop and test tiers.
- CLAUDE.md and PROJECT.md: layout is `src/typedb_brain/`, installed to `$HERMES_HOME/plugins/typedb_brain/`; v1.0.3 named by commit 0d11464... with `be3ead9c...` noted as the tag object. No `plugins/memory/typedb_brain` reference remains.

## Task Commits

1. **Task 3 (docs)** - `7424f5a` (docs)
2. **Tasks 1 and 2 (script with install rehearsal and advisory runs)** - `35170b6` (feat). Both tasks live in one file and the advisory code was written with the rehearsal, so they share a commit.

## Deviations from Plan

**1. [Rule 1 - Bug] Load check needed the profile `.env` loaded first**
- **Found during:** Task 1 first run
- **Issue:** a bare `python -I` process does not copy `$HERMES_HOME/.env` into `os.environ`, so `get_secret` found nothing and `is_available()` said "missing settings".
- **Fix:** the load check calls `hermes_cli.env_loader.load_hermes_dotenv()` before loading, which is what Hermes does at startup.
- **Commit:** 35170b6

**2. [Rule 3 - Blocking] Scratch cleanup raced with a Hermes background process**
- **Found during:** Task 1 first run (`rm: Directory not empty`; PM's install lock is still held by a background process when the load check runs)
- **Fix:** cleanup `chmod`s then retries `rm -rf`; the second run left no scratch directory and no `rm:` errors.
- **Commit:** 35170b6

**3. [Rule 1 - Doc accuracy] Slug rule**: the README states `^[a-z][a-z0-9_]{0,47}$`, from `parse_slug`, not a hyphenated form.

The plan's two tasks were committed together (see Task Commits). The step-1 test of the acceptance criteria ran the rehearsal from the worktree, so `file://` points at the worktree path; the commit it installed (99152cc, the plan base) contains the full plugin.

## Verification

- `scripts/hermes-install-rehearsal` exit 0, last line `rehearsal: OK 99152cc338eede9380a1839295d1e27b372c1caa`, includes "v1.0.2 load check OK" and "v1.0.3 (no reinstall) load check OK", no "Could not prepare".
- `--advisory-only` prints the two advisory lines above and exits 0.
- `uv run pytest -q`: 706 passed; `uv run pytest -m hermes -q`: 128 passed; `ruff check` and `ruff format --check` clean.
- Docs verify command from the plan exits 0.

## Known Stubs

None. The README uses a placeholder `<owner>/<repo>` for the not-yet-existing remote, as the plan specifies.

## Threat Flags

None new. T-04-26..T-04-29 and T-04-SC mitigations are implemented as written (full-SHA only, scratch home, placeholders, `plugins validate`, no new package names).

## Notes for the orchestrator

- `.hermes-ref-v1.0.3/` (with `.venv`) and `.hermes-ref-main/` were created inside this worktree (gitignored). Rerun `scripts/hermes-install-rehearsal` after the merge so the rehearsal installs the merged HEAD (the run recorded here installed the plan base, 99152cc, the commit that already contained every Wave 1-4 file).
- The rehearsal installs from `git rev-parse --show-toplevel`, so it also works in the main checkout.

## Self-Check: PASSED

- FOUND: scripts/hermes-install-rehearsal, README.md, 04-06-SUMMARY.md
- FOUND commits: 7424f5a, 35170b6
