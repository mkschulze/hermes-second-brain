---
phase: 06-hardening-release-gates
plan: 07
subsystem: release
tags: [release, readme, hermes-install, rehearsal, pin]
requires:
  - phase: 06-11
    provides: docs/runbooks/purge.md, brain purge / audit-secrets / spool commands
provides:
  - install rehearsal that proves the pinned-update refusal and the pin move (A-2 proxy for the real hermes update)
  - README for the v0.1.0 release (file:// install, data flow, licenses, incident commands, upgrade)
affects: [06-09 release tag and final rehearsal]
tech-stack:
  added: []
  patterns: [pin state read from Hermes' install sidecar, lingering-process shutdown before rm]
key-files:
  created: [tests/unit/test_readme.py]
  modified: [scripts/hermes-install-rehearsal, README.md]
key-decisions:
  - "Pin state is asserted from $HERMES_HOME/plugins/.install-metadata.json (pinned true, revision == SHA), not from `plugins check-updates`"
  - "The rehearsal stops Hermes' lingering default-plugins runner and PM worker before the pin move, not only at cleanup"
requirements-completed: [EVAL-06]
status: complete
duration: ~50min
completed: 2026-12-16
commits: 4
plan_head_before: 8027b4c07b8dffb851e099e416db35ab6179977f
plan_head_after: b933e0579abe914f095bd6686d37cbadcfc024e1
actuals:
  tokens: 9000
  tasks: 2
  commits: 4
---

# Phase 6 Plan 07: Release route proven and documented Summary

The install rehearsal now proves that a pinned `hermes plugins update` is refused and that `plugins install --force --ref <new SHA>` moves the pin and the plugin still loads, with a cleanup that stops lingering Hermes processes; the README states the file:// install at v0.1.0, the data flow, the licenses and the incident commands.

## Accomplishments

- `scripts/hermes-install-rehearsal` steps 7b/7c: `plugins update typedb_brain` must exit non-zero with the "pinned to" message; the install sidecar must record the pin at the installed SHA; a scratch clone with one empty commit gives SHA2; `install --force --ref SHA2` must succeed, the sidecar must show SHA2, and the plugin loads again ("v1.0.2 after the pin moved"). The final line is `rehearsal: OK <sha>`.
- `stop_scratch_procs` (used in cleanup and before step 7c) kills processes naming the scratch dir and the detached default-plugins runner whose environment holds the scratch HERMES_HOME, then waits up to 5 s; rm retries after 1 s (H-8).
- README rewritten: Install (file:// at `v0.1.0^{commit}`, no remote), Moving a pin, Upgrading a project database (export, then migrate), What leaves this machine (host/auxiliary LLM, task `typedb_brain_extraction`, `claude-sonnet-5-5`, off switch `memory.extraction`), Licenses (Gemma Terms of Use, no license yet), Secret incidents (audit-secrets, purge as the only deleting command, spool and --retry).
- `tests/unit/test_readme.py`: three tests (required phrases, shared install-command parts between README and rehearsal, section order and off switch inside the data-flow section).

## Verification

- `scripts/hermes-install-rehearsal` at committed HEAD b933e05: `rehearsal: OK b933e0579abe914f095bd6686d37cbadcfc024e1`, with "pinned update refused", "pin moved to 1c197cf5... with --force --ref" and "v1.0.2 after the pin moved load check OK"; the scratch directory was gone afterwards; `git remote` is empty.
- `uv run pytest -q`: 1084 passed; `ruff check` and `ruff format --check` clean.

## Deviations from Plan

**1. [Rule 1 - Bug] `plugins check-updates` does not print "pinned @" for this plugin**
- **Found during:** Task 1 first run
- **Issue:** a `#src/typedb_brain` install has no `.git` in the plugin directory, so Hermes classifies it as provenance drift ("sidecar records ... but the dir has no .git") and `check-updates` shows "unknown", never "pinned @ <sha12>". The plan's assertion could not pass.
- **Fix:** `pin_check` reads `plugins/.install-metadata.json` (the row `plugins update` itself reads: `pinned: true`, `revision`) and requires the expected SHA. `plugins update` still refuses with the expected message; Hermes wraps it at terminal width, so the "pinned to" match collapses whitespace first.
- **Files:** scripts/hermes-install-rehearsal; **Commit:** 163eea0

**2. [Rule 3 - Blocking] Pin move hung on the package manager's install lock**
- **Found during:** Task 1 second run
- **Issue:** the detached `hermes_cli.default_plugins` runner left by the first install keeps an idle PM worker holding `installs/*/.install.lock`; `install --force` waited on it for 10+ minutes. The plan's cleanup-only `pkill -f "$SCRATCH"` would not have helped mid-run, and the runner's command line does not name the scratch dir.
- **Fix:** `stop_scratch_procs` also stops the runner found by its `HERMES_HOME` environment, and runs before step 7c as well as in cleanup.
- **Files:** scripts/hermes-install-rehearsal; **Commit:** d6c14f4

**Plan text note:** `hermes plugins check-updates` is not asserted anywhere (see deviation 1); the plan's acceptance grep `pinned to` is satisfied by the update-refusal check.

## Known Stubs

None.

## Threat Flags

None. No new network endpoint, auth path or schema; the rehearsal runs only in a mktemp HOME and HERMES_HOME, and no remote or tag was added.

## Task Commits

| Task | Commit | Notes |
| ---- | ------ | ----- |
| 1 | 6b31488, 163eea0, d6c14f4 | rehearsal steps, sidecar pin check, lingering-process stop |
| 2 | b933e05 | README + tests/unit/test_readme.py |

## Self-Check: PASSED

README.md, tests/unit/test_readme.py, scripts/hermes-install-rehearsal exist; commits 6b31488, 163eea0, d6c14f4, b933e05 are ancestors of HEAD.
