---
phase: 04-hermes-plugin-read-path
fixed_at: 2026-12-15T00:00:00Z
review_path: .planning/phases/04-hermes-plugin-read-path/04-REVIEW.md
iteration: 2
findings_in_scope: 3
fixed: 3
skipped: 0
status: all_fixed
---

# Phase 4: Code Review Fix Report

**Fixed at:** 2026-12-15
**Source review:** .planning/phases/04-hermes-plugin-read-path/04-REVIEW.md
**Iteration:** 2

**Summary:**
- Findings in scope: 3
- Fixed: 3
- Skipped: 0

Verification ran in the main checkout (no worktree): `ruff check` and `ruff format --check` clean, `uv run pytest -q` 706 passed, `uv run pytest -m hermes -q` 151 passed (was 145), `uv run pytest --load-brain-env -m "integration or hermes_e2e" -q` 220 passed, 1 xfailed (the known typedb#8061 canary), against 127.0.0.1:1760.

## Fixed Issues

### WR-01: The outage-vs-poison split is by exception class (fixed: requires human verification)

**Files modified:** `src/typedb_brain/adapters/typedb/errors.py`, `src/typedb_brain/hermes_plugin.py`, `tests/hermes_contract/fakes.py`, `tests/hermes_contract/test_sync_turn.py`
**Commit:** 3660884 (formatting follow-up 3af883e)
**Applied fix:** New `is_outage_code(code)` in `errors.py` (`CXN*` or `STC2`). In the writer, an outage code resets `poison` to 0 and never drops; only other codes on a `WriteFailed` or non-Brain exception count, so `poison` now means consecutive deterministic failures. `FakeBackend.store_fail_n` now raises `WriteFailed(store_fail_code)` (default `CXN04`). New tests: a turn survives 12 failures with each of `CXN04`/`CXN39`/`STC2`, and an outage code in the middle of deterministic failures resets the count. The `CNT9` drop test is kept. Also done under IN-08: the retry delay resets after a poison drop, and `sync_turn` returns early once `_closed`. The drop log line still carries no episode id (not requested).

### WR-02: The 650 ms request timeout also covers the open handshake (fixed: requires human verification)

**Files modified:** `src/typedb_brain/hermes_plugin.py`, `tests/hermes_contract/test_warmup.py`
**Commit:** 02fe5c8
**Applied fix:** `_warm` retries `_get_backend("read")` once on a `ReadFailed` that is not `CLOSED`, so a first connection that times out while the server loads the database gets a second try before the failure counts, the notice posts and the breaker moves. The per-recall request timeout stays 650 ms, because the driver timeout is fixed at connect time and a longer one on the shared read Backend would lengthen how long an abandoned recall holds its guard. Tests: a slow first open then success leaves no notice and an open breaker; two failed opens still post the one notice. Not covered: a handshake that is persistently slower than 650 ms (a forwarder test against a real server was not added); the retry only covers the first-load case.

### WR-03: A test assertion is vacuous

**Files modified:** `tests/hermes_contract/test_sync_turn.py`
**Commit:** 00155b3
**Applied fix:** The TypeDB-down shutdown test now calls `sync_turn` and `prefetch` after shutdown, waits for any warm-up thread, and then asserts `opens` is unchanged and nothing was stored. Also loosened the shutdown bound for a never-returning store from 2.5 s to 4.0 s (IN-08).

---

_Fixed: 2026-12-15_
_Fixer: Claude (gsd-code-fixer)_
_Iteration: 2_
