---
phase: 01-typedb-infrastructure-driver-facts
reviewed: 2026-12-14T00:00:00Z
depth: standard
files_reviewed: 24
files_reviewed_list:
  - .env.example
  - .gitignore
  - .python-version
  - docker-compose.yml
  - pyproject.toml
  - scripts/brain-up
  - versions.toml
  - src/typedb_brain/__init__.py
  - src/typedb_brain/core/__init__.py
  - src/typedb_brain/core/boundary.py
  - src/typedb_brain/infra/__init__.py
  - src/typedb_brain/infra/pins.py
  - src/typedb_brain/infra/provision.py
  - src/typedb_brain/infra/settings.py
  - tests/conftest.py
  - tests/integration/test_bound_params.py
  - tests/integration/test_negation_shapes.py
  - tests/integration/test_server.py
  - tests/integration/test_transactions.py
  - tests/integration/test_vectors.py
  - tests/unit/test_boundary.py
  - tests/unit/test_infra.py
  - tests/unit/test_provision.py
  - tests/unit/test_relative_imports.py
findings:
  critical: 0
  warning: 1
  info: 4
  total: 5
status: issues_found
---

# Phase 1: Code Review Report (re-review after WR-01..WR-03 fixes)

**Reviewed:** 2026-12-14
**Depth:** standard
**Files Reviewed:** 24
**Status:** issues_found

## Summary

I re-read the three fix commits (917dcd9, 67cdf44, cc06863) and the files around them. I ran `uv run pytest` (73 passed, 49 deselected) and `ruff check` (clean). I did not run the integration suite. The necessity pass was not performed: I did not load `necessity-review.md`, so there are no `necessity:` findings.

**Fix verification**
- **WR-01 (loopback check): holds.** `_host` handles `host:port`, `[::1]:port`, bare `::1`, and a bare hostname. I traced `127.0.0.1.evil.com`, `evil.com:1760@127.0.0.1`, `http://127.0.0.1:1760`, `127.0.0.1,evil.com:1760` and `0.0.0.0`. All are rejected, and malformed input fails closed. The check runs only in `Settings.from_env`. That limit is deliberate and is listed as IN-02.
- **WR-02 (error handling): holds.**
  - `TypeDBDriverException` and `OSError` are now reported without a traceback.
  - The pre-rotation admin driver is closed in `finally`.
  - The `except` order is safe, because `PinMismatch` and `ProvisionError` do not subclass the earlier types.
  - Two exception types still escape (see IN-01).
- **WR-03 (`read_env_file`): mostly holds, with one remaining gap.**
  - I fed uv's real `--env-file` loader a scratch file with `#` inside a value, backtick, `;`, `=`, `!`, `()`, `{}`, `~`, `%`, a non-ASCII character, a BOM and an empty value. It read each of them exactly as `read_env_file` does, so the rejected set is not over-broad for the characters that matter.
  - The docstring says "anything dotenv would read differently is rejected", but that is not fully true. Duplicate keys resolve differently (WR-01).
  - The generated `.env` passes the parser.

No Critical issues. The fixes introduced no regressions.

## Warnings

### WR-01: duplicate keys in `.env` are read differently by `read_env_file` and by `uv run --env-file`

**File:** `src/typedb_brain/infra/provision.py:49-63`
**Issue:** `read_env_file` assigns `env[key] = value`, so the last duplicate wins. I ran uv's loader on a scratch file containing `A=first` then `A=second`: it gave `first`. This is the same failure mode WR-03 was meant to close, and a hand-edit makes it likely. For example, a user appends `TYPEDB_BRAIN_PASSWORD=...` to an existing `.env`. `brain-up` then syncs the brain user to the later password, while `uv run --env-file .env pytest -m integration` (the documented test path) and later consumers that read via dotenv use the earlier one. The result is `Invalid credential` with a valid-looking file. The docstring's claim of full dotenv parity is wrong.
**Fix:** Reject duplicates, which is the fail-closed behavior the rest of the function uses. Add a parametrized case to the existing unit test.
```python
if key in env:
    raise ProvisionError(f"{path} line {n}: duplicate key {key}")
env[key] = value
```

## Info

### IN-01: `brain-up` can still print a traceback for decode and TOML errors

**File:** `src/typedb_brain/infra/provision.py:52,145-157`; `src/typedb_brain/infra/pins.py:14`
**Issue:** WR-02 added `OSError`, but two `ValueError` subclasses still escape `main()`:
- `UnicodeDecodeError` from `path.read_text()` on a non-UTF-8 `.env`. A BOM-prefixed UTF-16 file saved by a Windows editor is a plausible cause.
- `tomllib.TOMLDecodeError` from `pins.load` on a hand-edited `versions.toml`.

Both print a raw traceback under `set -e`.
**Fix:** Catch `ValueError` in the second `except` clause with `OSError`, or convert it to `ProvisionError` inside `read_env_file`.

### IN-02: the loopback guard lives only in `Settings.from_env`

**File:** `src/typedb_brain/infra/settings.py:28-44,47-53`; `src/typedb_brain/infra/provision.py:82`
**Issue:** `Settings(...)`, `connect(...)` and `provision(address, ...)` accept any address, and `provision` sends the well-known `admin`/`password` pair to it. Today the only production caller of `provision` is `main()`, which goes through `from_env`, so this is a defense-in-depth gap, not a live hole. The fix report states it was left deliberate. It will matter when the plugin builds `Settings` directly. Moving the check to `Settings.__post_init__` would be the stronger fix, but `test_settings_repr_hides_password` constructs `Settings("a", ...)` and would need a loopback address.
**Fix:** Move the check to `__post_init__` and update that test. Alternatively, add a one-line comment on `connect` naming the `from_env` precondition.

### IN-03: a process environment variable overrides `.env` under `uv --env-file`, but not in `brain-up` or `--load-brain-env`

**File:** `src/typedb_brain/infra/provision.py:134`; `tests/conftest.py:64`
**Issue:** I checked `A=preset uv run --env-file f ...`: the shell value wins over the file. A stale exported `TYPEDB_BRAIN_PASSWORD` in the user's shell therefore makes `uv run --env-file .env pytest -m integration` fail while `brain-up` and `--load-brain-env` succeed. Failure is loud (`Invalid credential`), so this is a documentation matter.
**Fix:** Note it next to the test hint in `scripts/brain-up` or `docs/driver-facts.md`.

### IN-04: new test and `main()` messaging nits

**File:** `tests/unit/test_provision.py` (`test_main_reports_driver_and_os_errors_without_traceback`); `src/typedb_brain/infra/provision.py:158-159`
**Issue:**
- The test comment says the `OSError` comes from a missing `versions.toml`. In fact it comes from the patched `_login`, so the `versions.toml` path is never exercised and the comment misleads.
- When `.env` was just created and a later step fails, `.env created (mode 600)` is never printed, because it is printed only on success. The user is not told a new file with new secrets exists.
- Open from the previous review and unchanged in code: IN-02 (`"Invalid credential"` text match), IN-03 (cwd-relative `.env` and `versions.toml`), IN-04 (non-atomic `ensure_env_file`). None of these is a regression.

**Fix:**
- Correct the test comment, or add a real case with `_login` patched to a good driver stub.
- Print `.env created` before provisioning starts, or in a `finally`.

---

_Reviewed: 2026-12-14_
_Reviewer: Claude (gsd-code-reviewer)_
_Depth: standard_
