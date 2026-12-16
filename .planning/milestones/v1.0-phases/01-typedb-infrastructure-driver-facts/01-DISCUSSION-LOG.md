# Phase 1: TypeDB Infrastructure & Driver Facts - Discussion Log

> **Audit trail only.** Do not use as input to planning, research, or execution agents.
> Decisions are captured in CONTEXT.md — this log preserves the alternatives considered.

**Date:** 2026-12-13
**Phase:** 1-TypeDB Infrastructure & Driver Facts
**Areas discussed:** Repo & tooling, Test infrastructure

---

## Repo & tooling

| Option | Description | Selected |
|--------|-------------|----------|
| `src/typedb_brain/` package, plugin as thin wrapper in Phase 4 | Testable without Hermes; only adapter imports Hermes | ✓ |
| Everything in `plugins/memory/typedb_brain/` from day one | Matches Hermes layout immediately | |
| uv + Python 3.14 + pytest + ruff, driver pinned 3.16.0rc0 | uv installed; matches Hermes Python | ✓ |
| pip + venv + requirements.txt | No uv dependency | |

**User's choice:** Accept all

---

## Test infrastructure

| Option | Description | Selected |
|--------|-------------|----------|
| Live server :1760, throwaway `test_<uuid>` databases | Matches roadmap "against the running server"; no new dependency | ✓ |
| testcontainers per run, random port | Fully isolated; new dependency, ~10 s startup | |
| Both (testcontainers in CI, live locally) | Two paths to maintain | |
| Spikes rewritten as pytest tests, not committed | Suite is the record | ✓ |
| Commit spikes under `spikes/` | Historical record | |

**User's choice:** Accept all

---

## Decided autonomously

[auto] [Container] — Q: "Names" → Selected: "container hermes-brain-typedb, volume hermes-brain-typedb-data, docker-compose.yml at repo root" (reversible technical — decided autonomously: names only, one file)
[auto] [Container] — Q: "Restart policy and readiness" → Selected: "restart: unless-stopped; readiness = log line Ready!" (reversible technical — decided autonomously: one line)
[auto] [Credentials] — Q: "Where the brain user's password lives" → Selected: "gitignored .env plus .env.example; default admin password changed on first start" (reversible technical — decided autonomously: local file, can move to Keychain later)
[auto] [Tests] — Q: "Test markers" → Selected: "@pytest.mark.integration for TypeDB tests; unit tests without Docker" (reversible technical — decided autonomously: markers only)
[auto] [Version pin] — Q: "Pin mechanism" → Selected: "versions.toml; smoke test compares server and driver versions" (reversible technical — decided autonomously: one file and one test)

## Claude's Discretion

- Integration-test file split and fixtures
- Init script mechanics for the brain user (depends on RC permission model)
- Recording format for the two open driver questions

## Deferred Ideas

None
