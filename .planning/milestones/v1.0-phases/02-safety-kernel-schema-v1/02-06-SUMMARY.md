---
phase: 02-safety-kernel-schema-v1
plan: 06
subsystem: rehearsal-and-runbook
tags: [rehearsal, restore, runbook, rc-bump, docker]
requires:
  - phase: 02-05
    provides: brain export/restore, populate, count_instances
provides:
  - "tests/rehearsal/test_fresh_server.py: opt-in (-m rehearsal) fresh-server rehearsal through the real brain console script"
  - "docs/runbooks/rc-bump.md: RC-bump runbook, export first"
  - "tests/unit/test_runbook.py: keeps the runbook order"
affects: [phase-6-purge]
tech-stack:
  added: []
  patterns: ["throwaway docker containers named brain-rehearsal-HEX on OS-assigned loopback ports, removed by exact name in finally"]
key-files:
  created:
    - tests/rehearsal/__init__.py
    - tests/rehearsal/test_fresh_server.py
    - docs/runbooks/rc-bump.md
    - tests/unit/test_runbook.py
  modified:
    - pyproject.toml
    - docs/driver-facts.md
key-decisions:
  - "Default addopts is now -m 'not integration and not rehearsal'; -m rehearsal on the command line replaces it"
  - "Similarity check in the rehearsal uses threshold -1.0 (not 0.0) so the limit of 10 is what truncates; threshold 0.0 returns only 9 of 24 notes (same finding as 02-05)"
patterns-established:
  - "Rehearsal runs the installed console script (Path(sys.executable).with_name('brain')) with TYPEDB_BRAIN_* in the subprocess env and cwd=tmp_path"
duration: n/a
completed: 2026-12-14
status: complete
commits: 2
plan_head_before: eff116d6038026d82b7d94e31c1e38a9781279ef
plan_head_after: be9677fe87ee64188014320fce9d99125d2fa6e9
actuals:
  tokens: 9000
  tasks: 2
  commits: 2
---

# Phase 2 Plan 06: Rehearsal and RC-bump runbook Summary

A populated project is initialised, exported with `brain export --all` and restored on a second, fresh TypeDB server in both native and JSONL format through the real `brain` console script, with identical per-type counts and similarity ranking; the RC-bump runbook makes the export the first step of any version change and a unit test keeps that order.

## What was built

- `tests/rehearsal/test_fresh_server.py`: two throwaway containers (image@digest from `versions.toml`, `127.0.0.1:<OS port>:1729`, `--rm`, name `brain-rehearsal-<hex>`), readiness by connect plus `server_version()` (fails, never skips). The port is asserted not in {1760, 1761, 1734, 1740, 1741, 1750, 1751} before any call, and again inside the CLI helper. Flow: init `rehearsal` and `second` on A, populate through the repository, `export --all --out TMP` (exactly two `exported` lines), `restore rehearsal` (native) and `restore rehearsal_jsonl --format jsonl` on B, equal `count_instances` and equal ranking (ids, order, scores within 1e-9), `migrate rehearsal` prints "nothing to apply". Both containers are removed by exact name in `finally`; the test then asserts no `brain-rehearsal-` container remains.
- `pyproject.toml`: `rehearsal` marker, addopts `-m 'not integration and not rehearsal'`.
- `docs/runbooks/rc-bump.md`: steps 0-6 (quiesce, `uv run brain export --all`, pins, `uv run pytest -m rehearsal`, switch with a new volume name and never `-v`, restore, verify) plus rollback and notes. `docs/driver-facts.md` now points to it.
- `tests/unit/test_runbook.py`: export position before `versions.toml` and before `docker compose down`; `brain restore` after `docker compose down`; rehearsal command present.

## Verification

- `uv run pytest -m rehearsal tests/rehearsal -v -rA`: 1 passed, 0 skipped, rehearsal body 4.5 s. No `brain-rehearsal-` container left (`docker ps -a --filter name=brain-rehearsal- -q` empty).
- `uv run pytest`: 355 passed, 149 deselected (no integration or rehearsal test collected).
- `uv run pytest --load-brain-env -m integration -rA`: 147 passed, 1 xfailed (the #8061 canary), 0 skipped.
- `uv run ruff check .` and `uv run ruff format --check .` clean.
- `hermes-brain-typedb` health: `healthy` after the run (read with `docker inspect`; `scripts/brain-up` not run, see deviations).

Per-type counts of the rehearsal project (source and both restores equal): user_preference 7, project_fact 6, architectural_rule 6, learned_workflow 6, concept 5, session 2, episode 4, brain_meta 1, session_episode 4, mention 10, derivation 12, review 2, retraction 1, supports 1, refines 1, contradicts 1, related 1, supersession 3; note.embedding 24, note.external_ref 12, note.last_used_at 5.

Only containers named `brain-rehearsal-<hex>` were started or removed; no `docker compose` call, nothing touched hermes-brain-typedb, phase3-spike-typedb or the 1734/1740/1741/1750/1751 servers.

## Deviations from Plan

**1. [Rule 1 - Bug in plan] Similarity threshold 0.0 returns 9 of 24 notes**
- The plan's threshold_literal(0.0) with limit 10 cannot yield 10 rows on this data (same as 02-05). The rehearsal uses -1.0.
- Commit: 1cc7d04

**2. [Orchestrator instruction] brain-up not run in the verify**
- The plan's third verify command runs `scripts/brain-up` (docker compose up); the orchestrator forbids compose against the brain project. Health was read-only via `docker inspect` instead.

**3. Rehearsal was green on first real run after two test-code fixes** (a Value column read with `try_get_value` instead of `as_attribute`, and deviation 1); no product code changed.

## Known Stubs

None.

## Threat Flags

None beyond the plan's register (T-02-26, T-02-27 mitigated as described; T-02-30 accepted: default admin/password on loopback-only throwaway containers).

## Self-Check: PASSED

Files present: tests/rehearsal/test_fresh_server.py, tests/rehearsal/__init__.py, docs/runbooks/rc-bump.md, tests/unit/test_runbook.py. Commits 1cc7d04 and be9677f are ancestors of HEAD.
