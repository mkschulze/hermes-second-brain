---
phase: 04-hermes-plugin-read-path
reviewed: 2026-12-15T00:00:00Z
depth: standard
files_reviewed: 15
files_reviewed_list:
  - src/typedb_brain/__init__.py
  - src/typedb_brain/adapters/typedb/errors.py
  - src/typedb_brain/backend.py
  - src/typedb_brain/core/breaker.py
  - src/typedb_brain/core/render.py
  - src/typedb_brain/hermes_plugin.py
  - tests/hermes_contract/conftest.py
  - tests/hermes_contract/fakes.py
  - tests/hermes_contract/test_backend_roles.py
  - tests/hermes_contract/test_prefetch.py
  - tests/hermes_contract/test_sync_turn.py
  - tests/hermes_contract/test_warmup.py
  - tests/hermes_e2e/drive_agent.py
  - tests/hermes_e2e/test_resilience.py
  - tests/integration/test_backend.py
findings:
  critical: 0
  warning: 0
  info: 9
  total: 9
  necessity: 0
status: issues_found
---

# Phase 4: Code Review Report (iteration 3, final)

**Reviewed:** 2026-12-15
**Depth:** standard
**Files Reviewed:** 15 (`test_prefetch.py`, `drive_agent.py`, `test_resilience.py` and `tests/integration/test_backend.py` are unchanged since the iteration 2 review and were not re-audited line by line; the iteration 2 commits touch only `errors.py`, `hermes_plugin.py`, `fakes.py`, `test_sync_turn.py` and `test_warmup.py`)
**Status:** issues_found (Info only)

## Summary

`uv run pytest -q` gives 706 passed. `uv run pytest -m hermes -q` gives 151 passed. The e2e and integration tiers need Docker and were not run.

**Iteration 2 fixes, verified:**

- **WR-01 (outage codes never drop a turn): fixed.** `is_outage_code` (`errors.py:18-21`) classifies by the code `error_code` already extracts: any `CXN*` and `STC2`. The writer (`hermes_plugin.py:592-608`) resets `poison` to 0 on an outage code, so `poison` now means consecutive deterministic failures. Open failures (`ReadFailed`, `ProjectMissing`) fall into neither branch, so they never count and never reset, which is correct. The fake now raises the production class (`WriteFailed("CXN04")`, `fakes.py:57-58, 84`). The new tests are not vacuous:
  - `test_a_turn_survives_more_than_the_poison_limit_of_outage_codes` (12 failures for each of CXN04, CXN39, STC2) fails against the old class-based split.
  - `test_an_outage_failure_resets_the_poison_count` interleaves 8 deterministic failures around one outage code, and the old cumulative count would have dropped the turn at the fifth.
  - `test_the_retry_delay_doubles_to_the_cap_and_resets_on_success` now runs on `WriteFailed("CXN04")` and still sees `[0.5, 1.0, 2.0, 2.0]`.
  - The deterministic case (`CNT9`, `attempts=5`) is still covered and still logs the code only.
- **WR-02 (warm-up retries a failed first open once): fixed.** `_warm` (`hermes_plugin.py:328-335`) retries only a `ReadFailed` whose code is not `CLOSED`, so shutdown is never retried against. `ProjectMissing`, `SchemaMismatch` and `EmbeddingMismatch` are not `ReadFailed`, so they still trip the breaker at once. Two failed opens still count as one failure and post one notice (`test_two_failed_opens_still_count_once_and_post_the_notice`, `opens == 2`). A slow first open leaves no notice and a closed breaker (`test_a_slow_first_open_is_retried_once_before_it_counts_as_a_failure`).
- **WR-03 (real no-reopen assertion): fixed.** `test_sync_turn.py:319-326` now calls `sync_turn` and `prefetch` after shutdown with `open_exc` cleared, then waits for any warm-up and compares `opens`. The warm-up in `make()` had already succeeded, so the embedder is ready and the `prefetch` really reaches `_get_backend("read")`. Removing the `_closed` gate there would raise the open count and fail the test.
- **IN-08 (writer and shutdown edges): fixed except one stale comment (IN-08 below).** `delay` resets after a poison drop (`hermes_plugin.py:604`). `sync_turn` returns early once `_closed` (`:505`). The shutdown bound is now `< 4.0` s (`test_sync_turn.py:269`) and `< 3.6` s for the TypeDB-down case.

No regressions found. Every log line still carries only a code, a class name or a count, including the drop line. `_get_backend` still refuses to reopen after shutdown. The final-drain accounting (`unfinished_tasks - sentinel`) is unchanged. No hook can raise into the host.

No Critical and no Warning findings remain. The Info items below are carried forward or new, and none of them needs fixing before this phase ships.

## Info

### IN-01: `_download_failed` is written and never read (carried, unchanged)

**File:** `src/typedb_brain/hermes_plugin.py:111, 351`
**Issue:** Dead state; `_fetched` already gates the single download.
**Fix:** Delete it.

### IN-02: Provider state shared across threads is only partly synchronised (carried, unchanged)

**File:** `src/typedb_brain/hermes_plugin.py:128, 137, 476`
**Issue:** The notice set and counters are locked. `_injected` and `_tail` are unlocked, but only host threads touch them. `_final_by` is a plain float written by `shutdown` and read by the writer, which is safe under the GIL.
**Fix:** One comment stating the model (host thread owns `_injected` and `_tail`, `_counts_lock` owns the counters).

### IN-03: A write-side failure posts the "memory recall paused" notice (carried, unchanged)

**File:** `src/typedb_brain/hermes_plugin.py:587, 276-296`
**Issue:** The writer's `_backend_error` shares the recall `_DOWN` text, and it never clears because only a recall success calls `_recovered`. A write-only outage while recall is healthy tells the user recall is paused. A thread that hits `CLOSED` during shutdown posts the same notice.
**Fix:** Use a separate key and text for the write path ("new turns are queued, not yet stored"), and skip `_backend_error` notices for `CLOSED`.

### IN-04: A private name is imported across modules (carried, unchanged)

**File:** `src/typedb_brain/hermes_plugin.py:32`
**Issue:** `from .infra.settings import _VARS`.
**Fix:** Expose it as `SETTING_VARS`.

### IN-05: The e2e tier writes the real TypeDB password into pytest tmp, and nothing pins the test server to port 1760 (carried, unchanged)

**File:** `tests/hermes_e2e/conftest.py:111-136` (outside this iteration's file list); `tests/conftest.py`
**Issue:** `make_home` writes `settings.password` into a 0600 `.env` under `tmp_path`, which pytest keeps. Nothing asserts the address is `127.0.0.1:1760`.
**Fix:** Assert the address in the shared `settings` fixture, and delete the `.env` on teardown.

### IN-06: `initialize()` is not idempotent (carried, unchanged)

**File:** `src/typedb_brain/hermes_plugin.py:210-218`
**Issue:** A second call spawns a second writer on the same queue, which breaks "single writer, FIFO".
**Fix:** `if self._writer is not None: return` before spawning.

### IN-07: Recall drops a healthy Backend on any non-ValueError, including an embedder failure (carried, unchanged)

**File:** `src/typedb_brain/hermes_plugin.py:420-429`
**Issue:** Warm-up keeps the connection on a model-load error (`drop=isinstance(e, BrainError)`), but recall drops it on everything except `ValueError`, because `Backend.recall` converts an ONNX failure into `ReadFailed`. The breaker limits this to one reopen per window, so it is harmless but inconsistent.
**Fix:** Embed the query before `backend.recall`, or raise a distinct `EmbedFailed` that recall does not drop on.

### IN-08: Stale comment after the `sync_turn` early return (residual)

**File:** `tests/hermes_contract/test_backend_roles.py:107`
**Issue:** The comment says "queued, never stored: the writer is gone", but `sync_turn` now returns before queueing once `_closed`. The line still passes, and it now checks that the early return does not open a Backend.
**Fix:** Change the comment to "ignored after shutdown".

### IN-09: A turn that always times out is retried forever and blocks the queue behind it (new, judgment)

**File:** `src/typedb_brain/hermes_plugin.py:592-594`; `src/typedb_brain/core/secrets.py:29`
**Issue:** Since the WR-01 fix, `CXN39` (request timeout) never counts toward the poison drop. That is right for an outage. But a turn can be as large as `MAX_TEXT_CHARS` (1 MiB) and the write timeout is 5 s. A turn whose write always exceeds that timeout is retried forever, with a pause of up to `retry_max_s` (30 s) each time. The turns behind it fill the 256-slot queue and are then dropped, with the "turns are being dropped" notice. This needs a pathological turn and a slow server, and the notice tells the user, so it is a trade-off made on purpose and not a defect.
**Fix:** Optional. Cap the number of consecutive `CXN39` failures of one turn at a large number (for example 50, about 25 minutes at the 30 s cap), or give the write a size-scaled timeout. Keep the unbounded retry for `CXN04`.

---

_Reviewed: 2026-12-15_
_Reviewer: Claude (gsd-code-reviewer)_
_Depth: standard_
