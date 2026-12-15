---
phase: 04-hermes-plugin-read-path
reviewed: 2026-12-15T00:00:00Z
depth: standard
files_reviewed: 26
files_reviewed_list:
  - src/typedb_brain/__init__.py
  - src/typedb_brain/adapters/typedb/errors.py
  - src/typedb_brain/backend.py
  - src/typedb_brain/core/breaker.py
  - src/typedb_brain/core/recall.py
  - src/typedb_brain/core/render.py
  - src/typedb_brain/hermes_plugin.py
  - src/typedb_brain/plugin.yaml
  - scripts/hermes-install-rehearsal
  - scripts/hermes-ref-up
  - tests/hermes_contract/conftest.py
  - tests/hermes_contract/fakes.py
  - tests/hermes_contract/test_availability.py
  - tests/hermes_contract/test_backend_roles.py
  - tests/hermes_contract/test_contract.py
  - tests/hermes_contract/test_loader.py
  - tests/hermes_contract/test_prefetch.py
  - tests/hermes_contract/test_sync_turn.py
  - tests/hermes_contract/test_warmup.py
  - tests/hermes_e2e/conftest.py
  - tests/hermes_e2e/drive_agent.py
  - tests/hermes_e2e/test_e2e.py
  - tests/hermes_e2e/test_resilience.py
  - tests/integration/test_backend.py
  - tests/tcp_forwarder.py
  - tests/unit/test_breaker.py
findings:
  critical: 0
  warning: 3
  info: 8
  total: 11
  necessity: 0
status: issues_found
---

# Phase 4: Code Review Report (iteration 2 re-review)

**Reviewed:** 2026-12-15
**Depth:** standard
**Files Reviewed:** 26 (`core/recall.py`, `tests/hermes_e2e/test_e2e.py` and `tests/hermes_e2e/conftest.py` beyond the `.env` writer were skimmed, not line-audited; both are unchanged by the fixes)
**Status:** issues_found

## Summary

Iteration 1 fixes were checked against the code. `uv run pytest -q` gives 706 passed and `uv run pytest -m hermes -q` gives 145 passed. The e2e and integration tiers were not run because they need Docker, and the rules forbid touching it.

**Verified fixed, no regression found:** CR-01 (one Backend per role, drop only your own, `_closed` gate), CR-02 (writer backoff separate from the breaker cool-off), WR-01 (final drain, writer closes its own Backend, no reopen after shutdown), WR-02 (counts logged and locked), WR-04 (timing model corrected), WR-05 (warm-up gated on `primary`/`cron` and rate limited by `trip()`), WR-06 (Hermes imports inside the try), WR-07 and WR-08 (test determinism and fidelity).

**WR-03 is only partly fixed.** The outage-vs-poison split can still drop a turn during a connection outage (new WR-01 below, reproduced). There are two further warnings: the 650 ms read timeout also covers the open handshake, and one test assertion is vacuous.

No Critical findings. The contract rules hold:
- Hermes is imported only in `hermes_plugin.py` (grep over `src/` finds nothing else, and `__init__.py` imports it lazily inside `register`).
- There is no module-level or class-level mutable state.
- Every log line carries only a leading code, a class name or a count. This includes the `reason=` strings and the drop line, which carries `code=` and `attempts=`.
- No hook can raise into the host except through the unguarded tails of `prefetch`/`sync_turn` (`render_recall`, `strip_fences`), which are pure and which Hermes' `MemoryManager` also wraps.

Thread-safety of the two-Backend design:
- `_get_backend` opens outside the lock and registers with `setdefault`. The loser closes its own Backend, and a shutdown during an open closes it and raises `CLOSED`.
- `_drop_backend` removes only if the Backend is still current, and `Backend.close` is idempotent, so a double close from shutdown plus a failing in-flight call is harmless.
- Warm-up and recall cannot overlap on the read Backend: recall needs `_embedder.ready`, which is set only at the end of warm-up, and the in-flight guard serialises recalls.
- The abandoned-recall thread cannot overlap a newer recall either, because it holds `_inflight` until it ends.
- `_counts_lock` covers `dropped`, `refused` and `_noticed`. `_tail` and `_injected` are touched only from host threads.

Shutdown ordering is sound. `_final_by` is set before `_stop`. The writer's `finally` closes its own Backend. `_closed` is set after the 2 s join, so a stuck writer that later retries gets `CLOSED` and `_pause` returns True, and no Backend leaks.

## Warnings

### WR-01: The outage-vs-poison split is by exception class, so a connection outage can still drop a turn (WR-03 only partly fixed)

**File:** `src/typedb_brain/hermes_plugin.py:578-595` (with `src/typedb_brain/adapters/typedb/repository.py:65-71`)
**Issue:** The writer treats `WriteFailed` and any non-`BrainError` as "poison" and drops the turn at the 5th such failure. But `run_write` turns every `TypeDBDriverException` into `WriteFailed(code)`, including connection errors on an already-open connection. I measured the driver codes: connection refused is `CXN04` and a request timeout is `CXN39`. So a write that fails because the connection died or timed out is classified as deterministic. Two details make it worse than the fix report states:
- `poison` is cumulative per turn, not consecutive. `ReadFailed` from a failed reopen neither counts nor resets it, so a flapping connection accumulates.
- The reopen after a drop often succeeds against an overloaded or half-up server (the open handshake is fast, the write then times out at 5 s). That gives `WriteFailed("CXN39")` every cycle, and five of them take about 7.5 s of pauses plus up to 5 x 5 s of timeouts.

I reproduced it with the contract fixtures: a write that raises `WriteFailed("CXN39")` five times and then works. The turn is dropped (`dropped == 1`, nothing stored) and the sixth attempt never happens. That violates "never lose knowledge" during an outage.

The tests miss it because `FakeBackend.store_fail_n` raises `ReadFailed("CONN")` for a write failure (`tests/hermes_contract/fakes.py:83-85`). The production exception on that path (`WriteFailed`) is exercised only with the deterministic code `CNT9`.

**Fix:** Split by the leading code, which the plugin already extracts. Connection and timeout codes, and the isolation-conflict code, never count toward the drop:
```python
_TRANSIENT_PREFIXES = ("CXN",)  # driver connection family: CXN04 refused, CXN39 timeout (measured)

def _counts_as_poison(e: BaseException) -> bool:
    if isinstance(e, BrainError) and not isinstance(e, WriteFailed):
        return False  # open and read failures: an outage or an absent database
    code = error_code(e)
    return not (code.startswith(_TRANSIENT_PREFIXES) or code == "STC2")
```
Use it at line 583 (`if _counts_as_poison(e): poison += 1 ...`). Also reset `poison = 0` on any transient failure so the count means consecutive deterministic failures. Add a test where `store_exc` raises `WriteFailed("CXN39")` 12 times and the turn is still stored. Make `FakeBackend.store_fail_n` raise `WriteFailed("CXN04")` so the outage tests cover the real class. Other CXN codes (connection closed, broken pipe) were not enumerated; only CXN04 and CXN39 were observed. The same project rule says a dropped poison turn should at least keep the episode id in the log line.

### WR-02: The 650 ms request timeout also covers the open handshake, so a slow first connection can make warm-up fail repeatedly

**File:** `src/typedb_brain/backend.py:26, 54-66`; `src/typedb_brain/hermes_plugin.py:236, 327, 362-365`
**Issue:** `Backend.open(..., timeout_ms=650)` passes the timeout to the driver, which applies it to every request. The open performs the connection handshake, `databases.contains`, a read transaction and query for `inspect_project`, and then the same three requests again inside `open_project`. Each must finish within 650 ms. The first read transaction on a freshly started server can load the database and its HNSW index, and that can exceed 650 ms on a real corpus. I confirmed that a stalled handshake fails in 0.65 s with `CXN39`.

The effect is limited by the breaker but real. Warm-up fails with `ReadFailed`, the `typedb_brain.down` notice ("recall paused") is shown, and `fail()` counts once. The next prompt restarts warm-up immediately and the second failure opens the breaker for 30 s. If the database load takes longer than one attempt, it recovers on the second try. If a read transaction legitimately takes more than 650 ms on a large database, warm-up never succeeds. The same timeout also fails any recall whose single request takes 0.65 to 1.5 s, which the 1.5 s deadline alone would have allowed. The warm-up runs off the hot path and has no reason to use the hot-path timeout.

**Fix:** Make warm-up tolerant of a slow open. Either open the read Backend with a longer timeout during warm-up (a `timeout_ms` argument on `_get_backend`, using `WRITE_TIMEOUT_MS`) and let a later reopen on the recall path use 650 ms, or retry the open once inside `_warm` before counting a failure. At minimum, document that warm-up needs each handshake request under 650 ms and add an integration test against a forwarder that delays the first response by about 1 s.

### WR-03: A test assertion is vacuous, so "never reopens after shutdown" is not checked in the TypeDB-down case

**File:** `tests/hermes_contract/test_sync_turn.py:292-294`
**Issue:** The test sets `open_exc = None`, reads `opens = h.factory.opens`, and asserts `h.factory.opens == opens` with nothing in between. This is always true. It also asserts `h.fake.episodes == []`, but no turn is submitted after shutdown, so the pair does not show that a closed provider stays closed. A regression that reopened a Backend after shutdown while TypeDB is down would pass.
**Fix:** Do something that would reopen, then compare:
```python
h.factory.open_exc = None
opens = h.factory.opens
h.provider.sync_turn("late", "turn")
h.provider.prefetch("deploy the brain", session_id="s1")
h.provider._queue.join()  # or a short wait_for on the writer being gone
assert h.factory.opens == opens and h.fake.episodes == []
```
`test_shutdown_closes_both_backends_and_never_reopens` already does this for the healthy case; mirror it here.

## Info

### IN-01: `_download_failed` is written and never read (carried, unchanged)

**File:** `src/typedb_brain/hermes_plugin.py:110, 343`
**Issue:** Dead state; `_fetched` already gates the single download.
**Fix:** Delete it.

### IN-02: Provider state shared across threads is only partly synchronised (carried, reduced)

**File:** `src/typedb_brain/hermes_plugin.py:127, 136, 468`
**Issue:** The notice set and the counters are now locked. `_injected` and `_tail` are still unlocked, but only host threads touch them. `_final_by` is a plain float written by `shutdown` and read by the writer, which is safe under the GIL.
**Fix:** One comment stating the model (host thread owns `_injected`/`_tail`, `_counts_lock` owns the counters).

### IN-03: A write-side failure posts the "memory recall paused" notice (carried, unchanged)

**File:** `src/typedb_brain/hermes_plugin.py:579, 275-295`
**Issue:** The writer's `_backend_error` shares the recall `_DOWN` text. It also never clears, because only a recall success calls `_recovered`. A write-only outage while recall is healthy tells the user recall is paused. At shutdown, a warm-up or recall thread that hits `CLOSED` posts the same notice.
**Fix:** Separate key and text for the write path ("new turns are queued, not yet stored"), and skip `_backend_error` notices for `CLOSED`.

### IN-04: A private name is imported across modules (carried, unchanged)

**File:** `src/typedb_brain/hermes_plugin.py:31`
**Issue:** `from .infra.settings import _VARS`.
**Fix:** Expose it as `SETTING_VARS`.

### IN-05: The e2e tier writes the real TypeDB password into pytest tmp, and nothing pins the test server to port 1760 (carried, unchanged)

**File:** `tests/hermes_e2e/conftest.py:111-136`; `tests/conftest.py`
**Issue:** `make_home` writes `settings.password` into a 0600 `.env` under `tmp_path`, which pytest keeps. Nothing asserts the address is `127.0.0.1:1760`.
**Fix:** Assert the address in the shared `settings` fixture, and delete the `.env` on teardown.

### IN-06: `initialize()` is not idempotent (carried, unchanged)

**File:** `src/typedb_brain/hermes_plugin.py:209-217`
**Issue:** A second call spawns a second writer on the same queue, which breaks "single writer, FIFO".
**Fix:** `if self._writer is not None: return` before spawning.

### IN-07: Recall drops a healthy Backend on any non-ValueError, including an embedder failure

**File:** `src/typedb_brain/hermes_plugin.py:412-421`
**Issue:** Warm-up now keeps the connection on a model-load error (`drop=isinstance(e, BrainError)`), but recall drops it on everything except `ValueError`. `Backend.recall` converts every non-Brain exception, including an ONNX failure while embedding the query, into `ReadFailed`. A broken embedder therefore makes each probe reopen a healthy connection. This is harmless (the breaker limits it to one per window) but inconsistent.
**Fix:** Embed the query before calling `backend.recall`, or have the engine raise a distinct `EmbedFailed` that recall does not drop on.

### IN-08: Small writer and shutdown edges

**File:** `src/typedb_brain/hermes_plugin.py:564-596, 485-528`
**Issue:**
- `delay` is not reset after a poison drop, so the next turn's first retry waits up to the last (doubled) delay.
- `sync_turn` after `shutdown()` queues into a dead writer with no count. `test_shutdown_closes_both_backends_and_never_reopens` does this on purpose.
- `test_shutdown_is_bounded_with_a_store_that_never_returns` asserts `< 2.5 s` against a 2.0 s join, which is thin under load.

**Fix:** Reset `delay` after a drop. Return early in `sync_turn` when `_closed`. Loosen that bound to about 4 s.

---

_Reviewed: 2026-12-15_
_Reviewer: Claude (gsd-code-reviewer)_
_Depth: standard_
