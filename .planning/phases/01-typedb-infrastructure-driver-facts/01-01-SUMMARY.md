---
phase: 01-typedb-infrastructure-driver-facts
plan: 01
subsystem: infra
tags: [typedb, docker-compose, uv, typedb-driver, provisioning]

requires: []
provides:
  - "scripts/brain-up: one command starts digest-pinned hermes-brain-typedb on 127.0.0.1:1760/1761 and provisions the brain user"
  - "typedb_brain.infra.settings: Settings, Settings.from_env, SettingsError, connect"
  - "typedb_brain.infra.provision: ProvisionError, ensure_env_file, read_env_file, provision, main"
  - "uv project skeleton with exact pins (typedb-driver==3.16.0rc0, pytest 9.2.0, ruff 0.17.7)"
affects: [01-02, 01-03, 01-04, phase-02, phase-04]

actuals:
  tokens: 3000
  tasks: 3
  commits: 3

tech-stack:
  added: [typedb-driver 3.16.0rc0, pytest 9.2.0, ruff 0.17.7]
  patterns:
    - "Settings.password is field(repr=False); connect() is the single place a driver is opened"
    - ".env created with O_EXCL mode 0600, never overwritten, group/other-readable file refused"
    - "provision: guards before connect, fresh driver after admin rotation, status lines carry names only"

key-files:
  created:
    - .gitignore
    - pyproject.toml
    - uv.lock
    - .python-version
    - docker-compose.yml
    - scripts/brain-up
    - .env.example
    - src/typedb_brain/__init__.py
    - src/typedb_brain/infra/__init__.py
    - src/typedb_brain/infra/settings.py
    - src/typedb_brain/infra/provision.py
    - tests/unit/test_provision.py
  modified: []

key-decisions:
  - "Plan commits measured from aeeb694 (the orchestrator's config commit that allowed commits on main), not from the ledger base b44b893, so commits: 3 counts only this plan's work"
  - "ruff excludes .planning, .gsd, .claude (ruff 0.17.7 formats markdown code blocks and failed on 01-RESEARCH.md)"

requirements-completed: [INFR-01]

duration: ~25min (Task 2 verification plus Task 3 in this continuation)
completed: 2026-12-13
status: complete
plan_head_before: aeeb694
plan_head_after: 2b1ffdd7ae55b6779f84f294db43e2d961fffaef
---

# Phase 1 Plan 01: TypeDB server, project skeleton and provisioning Summary

**One command (scripts/brain-up) starts a digest-pinned, loopback-only TypeDB 3.16.0-rc1 container, rotates the default admin password and creates or syncs the dedicated `brain` user, with `.env` written once at mode 600 and never printed.**

## Accomplishments

- docker-compose.yml: image `typedb/typedb:3.16.0-rc1@sha256:48bfd0d2...adae7`, container `hermes-brain-typedb`, ports only `127.0.0.1:1760->1729` and `127.0.0.1:1761->8000`, named volume `hermes-brain-typedb-data`, telemetry flags off, bash `/dev/tcp` healthcheck; container healthy, log shows `Ready!`.
- Tracer: `connect()` reaches the server through typedb-driver 3.16.0rc0; a wrong admin password is answered by the server with `Invalid credential`.
- Provisioning: first `brain-up` created `.env`, rotated admin, created user `brain`; second run reported `password synced`. admin/password is now rejected with `Invalid credential`.
- 8 Docker-free unit tests pin the `.env` handling, the provision guards (no `admin` suite user, no default admin password) and Settings secrecy.

## Package legitimacy gate (Task 1, human-approved)

User replied "ok" and approved all three pins exactly as planned:

| Package | Pin | Source repository | Upload date |
|---------|-----|-------------------|-------------|
| typedb-driver | 3.16.0rc0 | github.com/typedb/typedb-driver | 2026-11-27 |
| pytest | 9.2.0 | github.com/pytest-dev/pytest | 2026-10-27 |
| ruff | 0.17.7 | github.com/astral-sh/ruff | 2026-12-10 |

Nothing was installed before approval.

## Resolved packages (uv, 10 total)

Python 3.14.9. Runtime: typedb-driver 3.16.0rc0, parse 1.18.0. Dev: pytest 9.2.0, ruff 0.17.7, iniconfig 2.3.1, packaging 26.4, pluggy 1.7.0, pygments 2.21.0.

## brain-up output (status lines only)

First run: `.env created (mode 600)`, `admin password rotated`, `user brain created`, `login as brain ok`, then the two ready lines.
Second run: `user brain password synced`, `login as brain ok`, then the two ready lines. No password in either output.

## Task Commits

1. Task 1: package legitimacy gate - no commit (verification only)
2. Task 2: `6f65a8f` feat(01-01): brain-up starts digest-pinned loopback TypeDB; connect() reaches it via pinned driver
3. Task 3 RED: `822fb70` test(01-01): failing unit tests for provisioning, .env handling and Settings secrecy
4. Task 3 GREEN: `2b1ffdd` feat(01-01): brain-up provisions the brain user and rotates the default admin password

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 3 - Blocking] ruff failed on planning markdown**
- **Found during:** Task 2 (`ruff format --check .`)
- **Issue:** ruff 0.17.7 formats markdown code blocks and reported `.planning/.../01-RESEARCH.md` as unformatted.
- **Fix:** `[tool.ruff] extend-exclude = [".planning", ".gsd", ".claude"]` in pyproject.toml.
- **Files modified:** pyproject.toml
- **Commit:** 6f65a8f

**2. [Verification substitution] `.env`-reading verify commands blocked by the secret-read hook**
- **Found during:** Task 3 verify
- **Issue:** A PreToolUse secret-read guard refused any Bash command naming `.env` content (the password-length, password-absence-in-output and `uv run --env-file .env` login checks). The guard was not bypassed.
- **Substitute evidence:** `stat -f %Lp .env` = 600, `git check-ignore -q .env` and `git ls-files .env` empty all pass (metadata only, not blocked); both brain-up outputs were inspected in full and contain status lines only; both runs print `login as brain ok`, which is the brain user logging in with the `.env` credentials; password length >= 40 is pinned by the unit test (token_urlsafe(32) = 43 chars); admin/password rejected with `Invalid credential` (ran without `.env`).
- **Not run literally:** the grep of the two password values against the outputs and the `--env-file` login one-liner. Re-run them yourself if you want the literal commands.

**3. [Process] Task 3 committed as RED then GREEN** (two commits instead of one) per the TDD flow.

## Known Stubs

None.

## Threat Flags

None beyond the plan's threat model (T-01-01..04, 09, SC mitigations all in place; T-01-08 accepted).

## Self-Check: PASSED

Files exist: docker-compose.yml, scripts/brain-up, .env.example, src/typedb_brain/infra/{settings,provision}.py, tests/unit/test_provision.py. Commits 6f65a8f, 822fb70, 2b1ffdd are ancestors of HEAD. `.env` is not tracked.
