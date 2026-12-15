---
phase: 04-hermes-plugin-read-path
reviewed: 2026-12-15T00:00:00Z
depth: standard
files_reviewed: 34
files_reviewed_list:
  - .gitignore
  - pyproject.toml
  - scripts/hermes-install-rehearsal
  - scripts/hermes-ref-up
  - src/typedb_brain/__init__.py
  - src/typedb_brain/adapters/typedb/errors.py
  - src/typedb_brain/backend.py
  - src/typedb_brain/core/breaker.py
  - src/typedb_brain/core/recall.py
  - src/typedb_brain/core/render.py
  - src/typedb_brain/hermes_plugin.py
  - src/typedb_brain/plugin.yaml
  - tests/fence_corpus.py
  - tests/hermes_contract/conftest.py
  - tests/hermes_contract/fakes.py
  - tests/hermes_contract/test_availability.py
  - tests/hermes_contract/test_contract.py
  - tests/hermes_contract/test_loader.py
  - tests/hermes_contract/test_prefetch.py
  - tests/hermes_contract/test_sanitize_parity.py
  - tests/hermes_contract/test_sync_turn.py
  - tests/hermes_contract/test_warmup.py
  - tests/hermes_e2e/conftest.py
  - tests/hermes_e2e/drive_agent.py
  - tests/hermes_e2e/fixture_llm.py
  - tests/hermes_e2e/test_e2e.py
  - tests/hermes_e2e/test_resilience.py
  - tests/hermes_ref.py
  - tests/integration/test_backend.py
  - tests/tcp_forwarder.py
  - tests/unit/test_breaker.py
  - tests/unit/test_plugin_manifest.py
  - tests/unit/test_render.py
findings:
  critical: 2
  warning: 8
  info: 6
  total: 16
  necessity: 0
status: issues_found
---

# Phase 4: Code Review Report

**Reviewed:** 2026-12-15
**Depth:** standard
**Files Reviewed:** 34 (`tests/unit/test_breaker.py` was read only as far as its subject, `core/breaker.py`)
**Status:** issues_found

## Summary

I read all in-scope source and test files. I also ran `uv run pytest -q tests/unit` (706 passed) and `uv run pytest -m hermes -q` (128 passed). The e2e and integration tiers were not run, because they need Docker and TypeDB.

The secrecy and inertness parts are solid:
- The `SecretFilter` choke point and the rolling tail work as intended.
- Logs and notices carry codes only.
- `render.py` strips fences and role tokens, and its parity with the host sanitizer is tested.
- Hermes is imported only in `hermes_plugin.py`, and the check is AST-enforced.
- No driver exception text reaches a log.

The concurrency design of the Backend and the writer is the weak part. It answers both open questions in `deferred-items.md`:

- **F-B is real, and it has two causes.**
  - One `Backend` (one driver) is shared by the recall, warm-up and writer threads. Any of them can close it under the others (CR-01).
  - The writer sleeps the full 30 s cool-off after every failure. Nothing in the tests overrides that sleep, which fully explains the "about 30 s" resume (CR-02).
- **F-A is inherent.** A call on a dead connection cannot fail faster than the driver's request timeout. The stall can only be bounded, so the recall request timeout should sit below the deadline (WR-04).

## Critical Issues

### CR-01: One shared Backend is closed by whichever thread fails first, killing in-flight work on the other roles

**File:** `src/typedb_brain/hermes_plugin.py:201-223, 239-241, 359-364, 484-495, 318-320`
**Issue:** `_get_backend()` hands the same `Backend`, and therefore the same TypeDB `Driver`, to the recall thread, the warm-up thread and the writer thread. `_backend_error()` calls `_drop_backend()`, which calls `backend.close()` and closes the driver unconditionally. Any failure in any role therefore closes the driver under the other two:

- An abandoned recall (the 1.5 s deadline was missed) eventually fails with its 2 s request timeout. It closes the driver the writer is using, so the writer's in-flight `add_episode` fails. The writer then drops the backend again and sleeps 30 s (see CR-02).
- The reverse also happens. A writer failure closes the driver while a recall is mid-query. That recall fails and calls `_count_failure`, so a write-side problem trips the recall breaker.
- The warm-up thread drops the healthy backend on any exception, including ones that have nothing to do with TypeDB. Examples are a corrupt model file in `make_embedder` or `embedder.load()` (lines 288, 291, 318-320).
- The recall thread drops it on any `Exception`, including the `ValueError` that `Backend.recall` deliberately re-raises as "the caller's input" (`backend.py:79`). A malformed query therefore tears down the writer's connection.
- The one driver also carries `RECALL_TIMEOUT_MS = 2000` for every write, and for the open and schema inspection. A legitimately slow commit gets timed out at 2 s, and the whole connection is then dropped.

The contract fakes cannot see any of this. `backend_factory` returns one `FakeBackend` whose `close()` only increments a counter, so a close under a concurrent call is never exercised.

**Fix:** Give each role its own `Backend` and driver, and drop only your own.

```python
# recall + warm-up share a read Backend with a short timeout; the writer owns a write Backend.
def _get_backend(self, role: str):          # role: "read" | "write"
    with self._backend_lock:
        b = self._backends.get(role)
    if b is not None:
        return b
    timeout = RECALL_TIMEOUT_MS if role == "read" else WRITE_TIMEOUT_MS   # e.g. 700 / 10_000
    opened = self._open_backend(self._settings, self._naming, self._slug, timeout_ms=timeout)
    ...

def _drop_backend(self, role, backend): ...   # same compare-and-clear, per role
```

- `_backend_error` takes the role.
- `_warm` should drop the backend only when the exception is a `BrainError`. A model-load failure should not touch TypeDB.
- `shutdown` closes both backends.
- Alternative: reference-count the single Backend and close it when the count reaches zero. Separate drivers are simpler and also give each role its own timeout.
- Add a test with a fake backend that records `close()` while a `recall` or `add_episode` is blocked inside it, and asserts that the other role is unaffected.

### CR-02: The writer waits the full 30 s cool-off after every write failure, and the e2e knob does not reach it

**File:** `src/typedb_brain/hermes_plugin.py:494-497`; `tests/hermes_e2e/drive_agent.py:41-42`
**Issue:** After any failure other than `TypeError` or `ValueError`, the writer does `self._stop.wait(self._cooloff_s)`. In production that is 30 s, a breaker cool-off reused as the retry interval.

TypeDB can be back 100 ms after the failure and the writer still sleeps 30 s. There is no backoff, probe or wake-up.

This matches the "about 30 s after restart" that `deferred-items.md` F-B and `test_resilience.py` report. `drive_agent.py` shortens only `provider._breaker.cooloff_s`. It never sets `provider._cooloff_s`, which `register()` leaves at 30.0, so the writer sleeps 30 s in the e2e run too. The suspected `_drop_backend` race (CR-01) adds failures but is not needed to explain the delay.

Consequences:
- Recall recovers in about 1.5 s while writes lag by 30 s or more.
- A session that ends within that window loses everything that was queued (see WR-01).
- The test comment in `test_resilience.py` ("measured ... about 30 s") normalises the defect instead of failing on it.

**Fix:** Decouple the writer retry from the breaker cool-off and use short, capped exponential backoff:

```python
delay = 0.5
while True:
    ...
    except Exception as e:
        self._backend_error(..., "write", backend)
        if self._stop.wait(delay):
            return
        delay = min(delay * 2, self._cooloff_s)   # 0.5, 1, 2, 4 ... capped at 30
    else:
        break
```

- Reset `delay` after a success.
- Make the e2e knob set `_cooloff_s` too, or add a `writer_retry_s` constructor argument.
- Tighten the `test_resilience.py` poll from 90 s to a few seconds so a regression is visible.

## Warnings

### WR-01: `shutdown()` abandons queued turns, and the writer can reopen and leak a Backend after shutdown

**File:** `src/typedb_brain/hermes_plugin.py:500-518` (interacts with `:487-497`)
**Issue:**
1. `_stop.set()` makes a writer that is waiting out a retry return immediately. It does not make one last attempt. A session that ends shortly after a transient failure therefore drops the failed turn and every queued turn, even when TypeDB is healthy again. The only trace is one log count at WARNING. The host's own drain (`_SYNC_DRAIN_TIMEOUT_S = 5`) does not cover this private queue.
2. `join(timeout=2.0)` can time out while the writer is still draining. `shutdown` then sets `_backend = None` and closes the driver. The writer's next loop iteration calls `_get_backend()`, which sees `None` and opens a new Backend. Nothing closes it, so a driver connection leaks and writes continue after `shutdown()` has returned. The same happens to an abandoned recall thread or a warm-up thread that finishes late.
3. `shutdown()` never updates `self.dropped`, and there is no closed flag.

**Fix:**
- Add a `_closed` flag and make `_get_backend` raise when it is set.
- On stop, give the writer a bounded final flush: one attempt per remaining item within a fixed time budget, against a fresh connection, before it gives up.
- Join the writer with the budget (about 2-4 s). If items remain, `log.warning` once with the count and add the count to `self.dropped`.

### WR-02: Dropped and refused turns are counted and never surfaced

**File:** `src/typedb_brain/hermes_plugin.py:116-117, 455, 466, 492`
**Issue:** `dropped` and `refused` are plain public attributes. Nothing reads them, nothing logs the first occurrence, and no notice is posted. A queue overflow (256 turns during a long outage, per CR-02) or a stream of filter refusals is therefore invisible to the user. Only the test sees it. The `refused` counter is also incremented without a lock, as is `dropped`, and `dropped` is written from two threads.

**Fix:** Log once per episode, with a count and no text, for example `log.warning("typedb_brain turns dropped queue_full total=%d", n)` on the first drop and then on every 2^k. Post one `_post_notice` for the first overflow. Guard the counters with a small lock, or use `itertools.count`.

### WR-03: A deterministic write failure blocks the writer indefinitely (head-of-line poison)

**File:** `src/typedb_brain/hermes_plugin.py:487-497`
**Issue:** Only `TypeError` and `ValueError` drop a turn. Anything else is retried forever. `run_write` converts every driver error, including non-transient ones, into `WriteFailed(code)`. Examples are a schema violation, an oversized value, a permission error, and a missing transaction rule.

Such a turn is retried every 30 s and blocks all later turns. The queue then fills and `sync_turn` silently drops everything (WR-02). Transient errors (connection, timeout) should be retried. Others should be bounded.

**Fix:** Retry only connection-class errors without limit, for example when `isinstance(e, (ReadFailed, ProjectMissing))` or the code is in a known transient set. For `WriteFailed` with any other code, allow a small number of attempts (for example 3), then drop the turn, count it and log the code.

### WR-04: F-A assessment: the recall request timeout (2.0 s) exceeds the recall deadline (1.5 s)

**File:** `src/typedb_brain/backend.py:21-23, 48`; `src/typedb_brain/hermes_plugin.py:77, 374-379`
**Issue:** On an open connection the driver waits up to 2.0 s. `backend.py:21-22` itself says an open connection can take about twice the timeout. The deadline therefore always fires first. The result is a stalled `prefetch` for the full 1.5 s, `breaker.trip()`, and an abandoned thread that holds `_inflight` for up to about 4 s and then drops the Backend late (CR-01).

Opening the breaker on the first connection error does not help. No error arrives before the deadline, and `trip()` already opens the breaker at once on the deadline miss. The only way to shorten the stall is a driver timeout below the deadline.

**Fix:**
- Open the read Backend (CR-01) with `timeout_ms` of about 600-700 ms. That is below `deadline_s * 1000 / 2`, because a read costs about two round trips. Then the driver errors out inside the deadline.
- Count it as a normal `ReadFailed` that opens the breaker through `_count_failure`.
- Add the cheap guard that a timeout-class `ReadFailed` should `trip()` (open the breaker at once) instead of `fail()`.
- Keep the deadline as a backstop.
- Re-measure the stall in `test_resilience.py`. It should drop from about 1.5 s to about 0.7 s, and then be bounded at the timeout.

### WR-05: Prefetch-triggered warm-up ignores `agent_context` and is not rate limited when no failure is counted

**File:** `src/typedb_brain/hermes_plugin.py:336-340, 278-320`
**Issue:**
- (a) `initialize` starts a warm-up only for `primary` and `cron` (R-4: "unknown or missing contexts start nothing"). `prefetch` has no such gate. For `flush`, `weird`, `None` or `subagent`, a direct `prefetch` starts a warm-up thread, opens a TypeDB connection, and loads the model. Once the embedder is ready it recalls as well. `test_only_the_exact_primary_context_downloads` and `test_prefetch.py` exercise exactly this path ("a prefetch-triggered warm-up") and assert only that nothing is fetched.
- (b) When the model is not cached and no download happens (any ctx other than primary, or a primary after a failed download whose first `fail()` did not reach the threshold of 2), `_warm` neither fails nor trips. The breaker stays closed, so every user prompt starts another warm-up thread. There is no backoff, which contradicts D-03's "never a tight loop" intent.

**Fix:** Gate `_start_warm()` from `prefetch` on `self._ctx in ("primary", "cron")`. In `_warm`, when `embedder.load()` is false and no download is attempted, call `self._breaker.fail()` or a dedicated `trip()`. `_download_failed` (IN-01) could do this job.

### WR-06: Hermes imports in `_resolve()` are outside the try block, so `is_available()` and `initialize()` can raise into the host

**File:** `src/typedb_brain/hermes_plugin.py:129-130`
**Issue:** `from agent.secret_scope import get_secret` and `from hermes_cli.config import ...` sit before the `try`. If a Hermes upgrade moves either module (v1.0.3 and `main` are run only as advisory), `ImportError` escapes from `is_available()`, `unavailable_reason()` and `initialize()`. All other failures in `_resolve` are absorbed ("memory off, never a crash in agent init"). `initialize()` has the same problem with `self._writer.start()` (a `RuntimeError` when no thread can be created), and `sync_turn` and `prefetch` have no outer catch-all. The host wraps most hooks in `_each_provider`, so this is defence in depth, but it is the stated contract.

**Fix:** Move both imports inside the `try` in `_resolve` and return `_CONFIG_UNREADABLE` or a fixed "Hermes API changed" string. Wrap thread starts in `initialize` in `except RuntimeError`. Optionally give each public hook a top-level `try/except Exception` that logs the class name.

### WR-07: Wall-clock and thread-count assertions in the contract tier are flaky under load

**File:** `tests/hermes_contract/test_prefetch.py:121-127, 164-168, 205, 286-293`; `tests/hermes_contract/test_sync_turn.py:154-160`; `tests/hermes_contract/test_contract.py:46-50`; `tests/hermes_contract/test_prefetch.py:85-91`
**Issue:**
- Hard 50 ms bounds around operations that start a thread and run regex plus Hermes redaction: `took < 0.05`, and 50 `sync_turn` calls in `< 0.05` s, which is about 1 ms per call including `redact_for_egress`.
- Exact thread-count equality: `threading.active_count() == before`. Daemon threads left by earlier tests (abandoned recalls, retry-waiting writers) can end between the two reads and break it.
- `time.sleep(0.15)` or `time.sleep(0.25)` against a 0.05 s or 0.2 s cool-off.
- Fixed sleeps for negative assertions (`time.sleep(0.05)` then "nothing stored").

They pass here, but they are a CI-load hazard.

**Fix:**
- Use generous bounds (at least 250 ms) where the point is "not blocked on the store", or assert on the outcome (the call returned while the fake's event was still unset) rather than on elapsed time.
- Compare thread names (`{t.name for t in threading.enumerate()}`) instead of counts.
- Replace sleeps with `wait_for(...)` plus an `Event`.

### WR-08: The tests give false assurance about the F-B and cool-off behaviour

**File:** `tests/hermes_contract/fakes.py:104-117`; `tests/hermes_e2e/drive_agent.py:41-42`; `tests/hermes_e2e/test_resilience.py:100-117`
**Issue:**
- `backend_factory` returns the same `FakeBackend` for every open, and `close()` is a counter. No test can detect "closed while another thread is inside a call" (CR-01).
- The e2e harness shortens only the breaker cool-off. The test then encodes the symptom ("the writer needs about 30 s", 90 s poll) as expected (CR-02).
- The stopped-server tests use a fake that raises at once. They cannot show the 1.5 s stall of F-A, so only the e2e assertions bound it (`baseline + DEADLINE_S + MARGIN_S`).

**Fix:** Make the fake raise `ReadFailed("CLOSED")` from any call made after `close()`. Add a test where the recall thread and the writer overlap and one of them fails. Set `_cooloff_s` in `drive_agent` and tighten the poll once CR-02 is fixed.

## Info

### IN-01: `_download_failed` is written and never read

**File:** `src/typedb_brain/hermes_plugin.py:96, 301`
**Issue:** The attribute is dead state. It looks like it was meant to gate re-warm-ups (see WR-05).
**Fix:** Use it as that gate, or delete it.

### IN-02: Provider state is mutated from several threads without synchronisation

**File:** `src/typedb_brain/hermes_plugin.py:229-231, 266, 448, 407-411`
**Issue:**
- `_noticed` is mutated by the warm-up, recall and writer threads, and the check-then-add in `_post_notice` can double-post a notice.
- `_tail` is replaced in `sync_turn` and reset in `on_session_switch`.
- `dropped` and `refused` do `+= 1`.
- Each is individually benign under the GIL, but together they are an undocumented model.

**Fix:** One small `threading.Lock` for the notice set and counters, or a comment stating that these races are accepted.

### IN-03: A write-side failure posts the "memory recall paused" notice

**File:** `src/typedb_brain/hermes_plugin.py:45-48, 495`
**Issue:** The writer's `_backend_error` shares the recall notice text. A write failure, for example while recall is healthy, tells the user that recall is paused.
**Fix:** Use a separate notice key and text for the write path, such as "new turns are queued and not yet stored".

### IN-04: A private name is imported across modules

**File:** `src/typedb_brain/hermes_plugin.py:27`
**Issue:** `from .infra.settings import _VARS, ...` imports a private name.
**Fix:** Expose it as `SETTING_VARS` or similar.

### IN-05: The e2e tier writes the real TypeDB password into pytest tmp, and nothing pins the test server to port 1760

**File:** `tests/hermes_e2e/conftest.py:111-136`; `tests/conftest.py:98-110`
**Issue:**
- `make_home` writes `TYPEDB_BRAIN_PASSWORD=<real password>` into a 0600 `.env` under `tmp_path`. pytest keeps recent tmp dirs on disk after the run.
- The integration and e2e fixtures accept any loopback address from the environment. Nothing asserts that the port is 1760, so a mis-set `TYPEDB_BRAIN_ADDRESS` would create and delete `test_` databases on another instance, for example the neighbouring 1750.
- `test_backend.py::test_closed_port_fails_fast_with_a_code` also connects with credentials to a freshly released ephemeral loopback port.

**Fix:**
- Add an autouse guard, `assert settings.address == "127.0.0.1:1760"` (or an allowlist), in the shared `settings` fixture.
- Clean the e2e `.env` in the fixture teardown.
- Use a documented dummy password if the server allows it.

### IN-06: `initialize()` is not idempotent

**File:** `src/typedb_brain/hermes_plugin.py:160-194`
**Issue:** A second `initialize()` on the same instance spawns a second writer thread over the same queue and clears `_stop` semantics. This breaks the "single writer, FIFO" claim. Hermes creates one instance per load, and `test_a_second_manager_refuses...` covers the cross-home case, so the risk is low.
**Fix:** `if self._writer is not None: return` before spawning, or document the single-call contract.

---

_Reviewed: 2026-12-15_
_Reviewer: Claude (gsd-code-reviewer)_
_Depth: standard_
