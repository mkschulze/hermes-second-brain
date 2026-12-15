---
phase: 04-hermes-plugin-read-path
fixed_at: 2026-12-15T00:00:00Z
review_path: .planning/phases/04-hermes-plugin-read-path/04-REVIEW.md
iteration: 1
findings_in_scope: 10
fixed: 10
skipped: 0
status: all_fixed
---

# Phase 4: Code Review Fix Report

**Fixed at:** 2026-12-15
**Source review:** .planning/phases/04-hermes-plugin-read-path/04-REVIEW.md
**Iteration:** 1

**Summary:**
- Findings in scope: 10 (CR-01, CR-02, WR-01 to WR-08)
- Fixed: 10
- Skipped: 0
- Out of scope (fix_scope critical_warning): IN-01 to IN-06, untouched

**Where verification ran:** the main checkout, not an isolated worktree. A worktree has no `.venv`, `.hermes-ref` or model cache, so the gates and the e2e tier cannot run in it. The orchestrator's instructions also asked for those runs. All fixes are direct commits on `main` (7 commits, `ef3cf81..db8142b`).

**Final gates (main checkout):**
- `uv run ruff check . && uv run ruff format --check .`: clean
- `uv run pytest -q` (unit): 706 passed
- `uv run pytest -m hermes -q`: 145 passed (was 128)
- `uv run pytest --load-brain-env -m "integration or hermes_e2e" -q`: 220 passed, 1 xfailed (the pre-existing canary)

## Fixed Issues

### CR-01: One shared Backend closed by whichever thread fails first

**Files modified:** `src/typedb_brain/hermes_plugin.py`, `src/typedb_brain/backend.py`, `tests/hermes_contract/fakes.py`, `tests/hermes_contract/test_prefetch.py`, `tests/hermes_contract/test_sync_turn.py`, `tests/hermes_contract/test_backend_roles.py` (new)
**Commit:** ef3cf81
**Applied fix:** One Backend per role. The read Backend is shared by recall and warm-up and has a 650 ms request timeout. The write Backend belongs to the writer and has a 5 s timeout. `_get_backend(role)` and `_drop_backend(role, backend)` are per role, so each role drops only its own Backend. Warm-up drops the read Backend only on a `BrainError` (a model-load error leaves it). Recall does not drop it on a caller `ValueError`. `shutdown` closes both. `Backend.open` already took `timeout_ms`, so the provider passes it through.
Status: fixed (concurrency change; the tests below cover the isolation, but the interleavings are worth a human look).

### CR-02: The writer waited the full 30 s cool-off after every failure

**Files modified:** `src/typedb_brain/hermes_plugin.py`, `tests/hermes_e2e/drive_agent.py`, `tests/hermes_e2e/test_resilience.py`, `tests/hermes_contract/test_sync_turn.py`, `tests/hermes_contract/test_backend_roles.py`
**Commit:** e7eb193
**Applied fix:** The writer retries with a delay of 0.5 s, doubling up to `retry_max_s` (constructor argument, default 30 s), and resets on success. It no longer uses the breaker's cool-off. `drive_agent.py` sets `provider._retry_max_s = cfg["cooloff_s"]`. In `test_resilience.py`, `_wait_episodes` polls 10 s instead of 90 s, and the comment no longer excuses a 30 s resume. The e2e run showed the writer resuming about 2.6 s after the restart (3 runs, all about 8 s in total). A unit test records the waits and asserts 0.5, 1.0, 2.0, 2.0, then 0.5 again after a success.
Status: fixed.

### WR-01: `shutdown()` abandoned queued turns and could reopen and leak a Backend

**Files modified:** `src/typedb_brain/hermes_plugin.py`, `tests/hermes_contract/test_sync_turn.py`
**Commit:** fa09606
**Applied fix:** `shutdown` sets `_final_by` (now + 1.5 s) before `_stop`. While stopping, the writer skips its backoff and retries in 0.1 s steps until the budget is spent, so queued turns get one last attempt. The writer closes its own Backend when it ends. `_closed` is set after the 2 s join, and `_get_backend` raises `ReadFailed("CLOSED")` from then on. A Backend that was opening while `shutdown` ran is closed and never registered. Tests cover the final attempt, a bounded shutdown with TypeDB down, and a stuck writer that never reopens after shutdown.
Status: fixed.

### WR-02: Dropped and refused turns counted but never surfaced

**Files modified:** `src/typedb_brain/hermes_plugin.py`, `tests/hermes_contract/test_sync_turn.py`
**Commit:** fa09606
**Applied fix:** A `_count()` helper takes a lock and logs `typedb_brain turns <dropped|refused> reason=<why> total=<n>` on the 1st, 2nd, 4th, 8th occurrence (counts and a fixed reason only). The first queue overflow posts one `typedb_brain.dropped` notice. Shutdown logs one line, `typedb_brain shutdown dropped=%d refused=%d unstored=%d`, when any count is non-zero. `_noticed` is also guarded by the lock (IN-02, partly).
Status: fixed.

### WR-03: A deterministic write failure blocked the writer indefinitely

**Files modified:** `src/typedb_brain/hermes_plugin.py`, `tests/hermes_contract/test_sync_turn.py`
**Commit:** e7eb193
**Applied fix:** Open and read failures (`BrainError` that is not `WriteFailed`) are retried without limit. A `WriteFailed` or a non-`BrainError` exception counts toward 5 attempts. After the fifth the turn is dropped, counted, and logged by code and attempt count only. Tests cover the poison turn followed by a good turn, and an outage of 12 failures that is still stored.
Status: fixed: requires human verification. The split between "outage" and "poison" is by exception class. A driver connection error on an already open connection arrives as `WriteFailed`, so five such errors in a row on flapping connections would drop that turn. This was not observed in the e2e outage test.

### WR-04: Recall request timeout (2.0 s) exceeded the recall deadline (1.5 s)

**Files modified:** `src/typedb_brain/backend.py`, `tests/integration/test_backend.py`, `tests/hermes_contract/test_backend_roles.py`
**Commit:** ef3cf81 (timeout), db8142b (timing model)
**Applied fix:** The read Backend uses 650 ms. Measured against the forwarder: a call on a hung open connection takes the request timeout plus a fixed ~2 s (0.65 s gives 2.65 s, 1 s gives 3.0 s, 2 s gives 4.0 s), not twice the timeout as the review and `backend.py` assumed. So a hung open connection still exceeds the 1.5 s deadline, and the deadline stays the bound on the caller's stall (F-A is inherent, as the reviewer suspected). The shorter timeout does end an abandoned recall at 2.65 s instead of 4 s. `test_hung_server_raises_within_the_deadlines` is changed to `budget + 2 + 1` and the `backend.py` comment is corrected. The optional "timeout-class `ReadFailed` trips the breaker" guard was not added, because the deadline miss already trips it.
Status: fixed, with the premise corrected (see above).

### WR-05: Prefetch-triggered warm-up ignored `agent_context` and was not rate limited

**Files modified:** `src/typedb_brain/hermes_plugin.py`, `tests/hermes_contract/test_prefetch.py`, `tests/hermes_contract/test_warmup.py`
**Commit:** 3032e95
**Applied fix:** `prefetch` starts a warm-up only when `_ctx` is `primary` or `cron`. A warm-up that ends with no usable embedder calls `breaker.trip()`, so a missing model costs one thread per cool-off window. Two tests changed meaning on purpose: the "prefetch is empty until ready" test now needs the window to end before a restart, and the non-primary download test asserts that only `cron` runs a warm-up. A new test shows 10 prompts start one warm-up.
Status: fixed: requires human verification. Whether `trip()` (open at once) or two `fail()` calls is right for "model not cached yet" is a design choice.

### WR-06: Hermes imports in `_resolve()` were outside the try block

**Files modified:** `src/typedb_brain/hermes_plugin.py`, `tests/hermes_contract/test_availability.py`
**Commit:** 3032e95
**Applied fix:** Both imports moved inside the existing try, so an `ImportError` gives `_CONFIG_UNREADABLE`. The writer thread start in `initialize()` and the warm-up thread start are wrapped in `except RuntimeError`. The review's optional catch-all in every hook was not added. A test removes each module from `sys.modules` and checks that `is_available()`, `unavailable_reason()` and `initialize()` do not raise.
Status: fixed.

### WR-07: Wall-clock and thread-count assertions were flaky under load

**Files modified:** `tests/hermes_contract/conftest.py`, `test_prefetch.py`, `test_sync_turn.py`, `test_contract.py`, `test_warmup.py`, `test_backend_roles.py`
**Commits:** 1d06609, 82cd8f9
**Applied fix:** The `make` fixture swaps the breaker's clock for one the test advances (`h.advance(s)`), which removes the cool-off sleeps. The recall deadline in the tests is 0.6 s, with "not blocked" at 0.3 s and "bounded" at 1.6 s. The 50 ms and 50-calls-in-50 ms bounds became 1 s (the store is blocked for good, so a real wait would hang). Exact thread-count equality became "no new Thread objects". Fixed negative-assertion sleeps became `queue.join()`. The only sleeps left are 5 to 10 ms polling loops inside `wait_for`.
Status: fixed.

### WR-08: The tests gave false assurance about F-B and cool-off behaviour

**Files modified:** `tests/hermes_contract/fakes.py`, `tests/hermes_contract/test_backend_roles.py`, `tests/hermes_e2e/drive_agent.py`, `tests/hermes_e2e/test_resilience.py`
**Commits:** ef3cf81, e7eb193
**Applied fix:** `backend_factory` now returns a `FakeHandle` per open, with its own `close()`. A call on a closed handle, or one closed while the call was in flight, raises `ReadFailed("CLOSED")`. New tests show that a recall failure does not close the writer's Backend, including while a write is blocked inside it. A write failure does not close the read Backend, and a model-load error or a caller `ValueError` does not drop it. The e2e harness sets the writer's retry cap and the poll is tightened (see CR-02). The review's third bullet (the fakes cannot show the 1.5 s stall) is still covered only by the e2e assertions.
Status: fixed.

## Skipped Issues

None.

## Notes for the orchestrator

- IN-01 to IN-06 are out of scope and untouched. IN-02 is partly covered by the counter and notice lock. IN-03 (write failure posts the "recall paused" notice) is unchanged. IN-05 is unchanged: the e2e conftest still writes the real password into pytest tmp.
- Two constants changed meaning: `RECALL_TIMEOUT_MS` is 650 (was 2000) and `WRITE_TIMEOUT_MS` is 5000 (new). The 650 ms read timeout also applies to `Backend.open`'s schema inspection on the read side. A slow first connection to a loaded server could now fail warm-up, and the breaker then retries it.
- The write Backend's 5 s timeout means one write in flight on a cut connection stalls the writer up to about 5 s before it fails. The e2e outage test avoids that case by letting turn 1 commit first, as before.

---

_Fixed: 2026-12-15_
_Fixer: Claude (gsd-code-fixer)_
_Iteration: 1_
