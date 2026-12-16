---
phase: 01-typedb-infrastructure-driver-facts
fixed_at: 2026-12-14T00:00:00Z
review_path: /Users/cell/dev_local/hermes-second-brain/.planning/phases/01-typedb-infrastructure-driver-facts/01-REVIEW.md
iteration: 2
findings_in_scope: 4
fixed: 4
skipped: 0
status: all_fixed
---

# Phase 1: Code Review Fix Report

**Fixed at:** 2026-12-14
**Source review:** 01-REVIEW.md
**Iteration:** 1

**Summary:**
- Findings in scope: 3 (critical_warning; IN-01..IN-06 out of scope)
- Fixed: 3
- Skipped: 0

**Verification:** run in the main checkout, no worktree. The orchestrator asked for commits on main, and the integration suite needs the real `.env` and venv, which a worktree lacks. Final state: `uv run pytest` gave 73 passed (unit); `uv run pytest --load-brain-env -m integration` gave 48 passed, 1 xfailed; `ruff check` and `ruff format --check` clean.

## Fixed Issues

### WR-01: TLS disabled for any address

**Files modified:** `src/typedb_brain/infra/settings.py`, `tests/unit/test_provision.py`
**Commit:** 917dcd9
**Applied fix:** `Settings.from_env` raises `SettingsError` ("not loopback") unless the host is 127.0.0.1, localhost or ::1. It handles `[::1]:port`, bare `::1` and host:port forms. Tests cover accepted loopback forms and rejected 10.x, 0.0.0.0, a public name and the spoof `127.0.0.1.evil.com`. The check sits in `from_env` only, as the review suggested. `Settings(...)` built directly, and `connect`, are not checked.

### WR-02: brain-up traceback on ordinary failures

**Files modified:** `src/typedb_brain/infra/provision.py`, `tests/unit/test_provision.py`
**Commit:** 67cdf44
**Applied fix:** `main()` also catches `(TypeDBDriverException, OSError)` and prints `brain-up: <Type>: <msg>`, exit 1. The pre-rotation admin driver is now closed in `try/finally` around `update_password`. Tests cover both.

### WR-03: read_env_file diverges from uv's dotenv parser

**Files modified:** `src/typedb_brain/infra/provision.py`, `tests/unit/test_provision.py`
**Commit:** cc06863
**Applied fix:** `read_env_file` now fails closed with `ProvisionError("<path> line N: expected KEY=value ...")` on lines without `=`, non-identifier keys (`KEY = v`, `export K=v`), and values containing quotes, whitespace, `$` or backslash. Errors name the line number and never the value. Tests parametrize 8 bad lines and assert the value is not echoed. Generated `.env` files (token_urlsafe) and the existing real `.env` are accepted (integration suite loads it).

**Status note:** WR-02 and WR-03 are behavior and parsing changes. Their tests pin the intended behavior, but the choice of what counts as "unsafe" in WR-03 (the `$` and backslash rejection goes beyond the review's list) is a judgment call. Worth a glance.

---

_Fixed: 2026-12-14_
_Fixer: Claude (gsd-code-fixer)_
_Iteration: 1_


## Iteration 2

Re-review (standard depth) confirmed WR-01..WR-03 hold and found one new warning:

- **WR-01 (re-review) — duplicate keys in .env resolve differently** — fixed in `ee09399`: `read_env_file` raises `ProvisionError("<path> line N: duplicate key K")` (value never echoed). Test: `tests/unit/test_provision.py::test_read_env_file_rejects_duplicate_keys` (fails without the fix).

No in-scope (critical/warning) findings remain. Info findings IN-01..IN-04 stay open in 01-REVIEW.md.
