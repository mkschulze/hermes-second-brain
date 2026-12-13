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
  warning: 3
  info: 6
  total: 9
status: issues_found
---

# Phase 1: Code Review Report

**Reviewed:** 2026-12-14
**Depth:** standard
**Files Reviewed:** 24
**Status:** issues_found

## Summary

Reviewed the Phase 1 infrastructure, boundary helper, provisioning, and test suite. `uv run pytest` passes (54 passed, 49 deselected), `ruff check` and `ruff format --check` are clean. I did not run the integration suite; the integration findings below are from reading the code.

No Critical issues. The security-relevant pieces hold up. Passwords are generated with `secrets.token_urlsafe`. `.env` is created `O_EXCL` with mode 0600. `.env` is gitignored. Settings hides the password in `repr`. Ports are loopback-only and the compose test pins that. All data goes through `given_rows`, and the one query-text value (the threshold) is validated.

The defects are in the edges of provisioning and connection handling:
- the plaintext-credential posture is not enforced in code;
- `.env` parsing differs from what `uv --env-file` does, so tests and provisioning can disagree on the password;
- `brain-up` dumps a traceback on common failures.

The necessity pass was not performed. I did not load `necessity-review.md`, so there are no `necessity:` findings.

## Warnings

### WR-01: TLS is disabled for any address, so credentials (including the default admin password) can go out in plaintext

**File:** `src/typedb_brain/infra/settings.py:30-36` (also `src/typedb_brain/infra/provision.py:55-68`)
**Issue:** The comment says "TLS is off because the ports are bound to 127.0.0.1 only", but nothing enforces it. `TYPEDB_BRAIN_ADDRESS` is read from the environment or `.env` and passed straight to `DriverTlsConfig.disabled()`. If it points at any non-loopback host, which is plausible for a later TaxOn deployment or a typo, every connection sends the brain password unencrypted. `provision` also sends the well-known `admin`/`password` pair to that address first. This breaks the project's "loopback-only" rule, and the safety lives in a comment instead of in code.
**Fix:** Reject a non-loopback host in `Settings.from_env`, or in `connect` unless an explicit opt-in is set.
```python
_LOOPBACK = {"127.0.0.1", "localhost", "::1"}

host = address.rsplit(":", 1)[0].strip("[]")
if host not in _LOOPBACK:
    raise SettingsError(f"TYPEDB_BRAIN_ADDRESS host {host!r} is not loopback; TLS is disabled")
```
Add a unit test for it.

### WR-02: `brain-up` shows a raw traceback for ordinary failures; the error handling covers only two exception types

**File:** `src/typedb_brain/infra/provision.py:116-141`
**Issue:** `main()` catches `ProvisionError`, `SettingsError` and `PinMismatch`. Several other failures escape and print a Python traceback under `set -e`:
- `driver.users.get(...).update_password(...)` and `driver.users.create(...)` raise `TypeDBDriverException` (for example on a server-side password policy or a permission error).
- `connect(settings)` at line 130 raises `TypeDBDriverException`.
- `pins.load(Path("versions.toml"))` raises `FileNotFoundError` when the cwd is wrong (see IN-03).
- `ensure_env_file` raises `OSError` (unwritable directory).

On a failure at line 93, the pre-rotation admin driver is also never closed; the `try/finally` starts only at line 99.
**Fix:** Catch `(TypeDBDriverException, OSError)` in `main()` and print `brain-up: <type>: <msg>` with exit code 1. Wrap line 93 in `try/finally: driver.close()`.

### WR-03: `read_env_file` parses `.env` differently from `uv run --env-file`, so provisioning and the tests can use different passwords

**File:** `src/typedb_brain/infra/provision.py:45-52` (consumers: `tests/conftest.py:64`, `provision.py:121`)
**Issue:** The project documents `uv run --env-file .env pytest -m integration` as the primary way to run tests. That path uses dotenv semantics: quotes are stripped, `export KEY=...` is accepted, and whitespace around `=` is trimmed. `read_env_file` does only `strip()` and `partition("=")`. A hand-edited entry such as `TYPEDB_BRAIN_PASSWORD="abc..."` or `KEY = value` is therefore provisioned onto the server with the quote characters or a wrong key. The tests and the later plugin, which read through dotenv, then use the unquoted value and get `Invalid credential`. A line with no `=` produces a junk key with an empty value. The generated `.env` (`token_urlsafe`) is unaffected, so this only bites hand edits, but it fails confusingly and can lock the brain user out until the file is fixed.
**Fix:** Use a real dotenv parser, or reject any value containing `"`, `'` or surrounding whitespace, and any non-comment line without `=`, with a clear `ProvisionError`.

## Info

### IN-01: Provisioning has a first-start window where the server runs with `admin`/`password`

**File:** `docker-compose.yml:3-14`, `src/typedb_brain/infra/provision.py:91-95`
**Issue:** The container is healthy and listening on loopback with the default admin password until `provision` rotates it. `restart: unless-stopped` means a recreated container with a fresh volume repeats this until someone runs `brain-up`. Loopback-only limits the exposure to local processes, so this is low risk, but it should be documented in `docs/driver-facts.md` rather than implied.
**Fix:** Document it. Nothing else is needed for a single-user machine.

### IN-02: `_login` classifies auth failure by matching English text in the exception

**File:** `src/typedb_brain/infra/provision.py:61-63`
**Issue:** `"Invalid credential" in str(e)` is the only thing separating "wrong password, return None" from "unreachable, retry for 30 s". If an RC bump changes the wording, a bad password becomes a 30 s retry followed by a misleading "not reachable: run scripts/brain-up". `test_default_admin_credentials_rejected` would catch the change only when someone runs the integration suite.
**Fix:** Match the stable error code instead (`CXN16`, already used in docs/driver-facts.md), for example `"CXN16" in str(e)`. Keep the text check as a fallback.

### IN-03: `provision.main()` uses cwd-relative paths

**File:** `src/typedb_brain/infra/provision.py:117,132`
**Issue:** `Path(".env")` and `Path("versions.toml")` resolve against the current directory. `scripts/brain-up` does `cd` to the repo root, so the supported path is fine. Running `python -m typedb_brain.infra.provision` from any other directory silently creates a new `.env` with fresh secrets there, then fails on `versions.toml`.
**Fix:** Anchor both to the repo root, as `tests/conftest.py` does with `_ROOT`, or accept `--root`.

### IN-04: `ensure_env_file` is not atomic

**File:** `src/typedb_brain/infra/provision.py:39-42`
**Issue:** If the process dies, or the disk fills, between `os.open(..., O_EXCL)` and the completed write, an empty or partial 0600 `.env` remains. Later runs treat it as existing and never regenerate it. The user sees "missing settings" and has to delete the file by hand.
**Fix:** Write to a temp file in the same directory with mode 0600, then `os.link` or `os.replace` it to `.env`. Alternatively, `unlink` the file on a write exception.

### IN-05: `threshold_literal` accepts more than a float and can raise an unexpected exception type

**File:** `src/typedb_brain/core/boundary.py:36-44`
**Issue:** `float(x)` coerces `True`, `"0.5"` and `"nan"` (the last is then caught by `isfinite`). A huge `int` raises `OverflowError`, not the documented `ValueError`. The output stays a safe numeric literal in every case, so this is not an injection risk, but the boundary function is less strict than `bindable_text` and `bindable_key`, which type-check.
**Fix:** `if not isinstance(x, (int, float)) or isinstance(x, bool): raise TypeError(...)` and catch `OverflowError`.

### IN-06: Test-harness robustness nits

**File:** `tests/conftest.py:64,73-80,89`; `tests/integration/test_transactions.py:60-66`
**Issue:**
- `--load-brain-env` with no `.env` raises a bare `FileNotFoundError` from `read_env_file`, not the `_START_HINT` failure the fixture gives for missing settings.
- In `driver`, if `d.server_version()` raises, `d` is never closed.
- `assert name.startswith(TEST_DB_PREFIX)` on line 89 is a tautology; the guard on line 94 is the real one, and its first operand is also always true.
- `run_threads` uses non-daemon threads. If one hangs, the assertion fails but the interpreter still waits on the thread at exit.
- The U+2028/U+2029 payload is written as invisible literal characters in the source (`test_boundary.py:19`, `test_bound_params.py:31`).

**Fix:**
- Catch `OSError` in the `settings` fixture and call `pytest.fail` with the hint.
- Wrap the `server_version()` probe in `try/except` that closes `d` before failing.
- Write the separator payload with explicit backslash-u escapes for U+2028 and U+2029.
- Pass `daemon=True` to the worker threads.

---

_Reviewed: 2026-12-14_
_Reviewer: Claude (gsd-code-reviewer)_
_Depth: standard_
