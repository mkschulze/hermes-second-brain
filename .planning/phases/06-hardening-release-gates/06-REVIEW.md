---
phase: 06-hardening-release-gates
reviewed: 2026-12-16T00:00:00Z
depth: standard
files_reviewed: 7
files_reviewed_list:
  - src/typedb_brain/hermes_plugin.py
  - tests/hermes_contract/test_reinitialize.py
  - src/typedb_brain/extraction/spool.py
  - src/typedb_brain/cli/purge.py
  - src/typedb_brain/cli/__init__.py
  - eval/heldout_gate.py
  - docs/runbooks/purge.md
findings:
  critical: 0
  warning: 0
  info: 7
  total: 7
  necessity: 0
status: issues_found
---

# Phase 6: Code Review Report (iteration 3, final re-review of the WR-05 / WR-06 latch)

**Reviewed:** 2026-12-16
**Depth:** standard
**Files Reviewed:** 7
**Status:** issues_found (Info only; no Critical, no Warning)

## Summary

Scope: commit 33c3396 (the only change since c245a71), read as a diff and then against the whole of `hermes_plugin.py`: `initialize`, `_latch`, `_get_backend`, `_drop_backend`, the writer (`_drain`, `_write_loop`, `_pause`, `_flush_used`), the recall path (`prefetch`, `_warm`, `handle_tool_call`, `_read`), every capture hook (`_capture`, `_capture_now`, `on_memory_write`, `_submit`), the extraction thread (`_extract_loop`, `_extract_one`, `_enqueue_pending`, `_wait_embedder`) and `shutdown`. `tests/hermes_contract/test_reinitialize.py` was run: 5 passed. No `.env` file and no heldout data file was read. Files outside `hermes_plugin.py` and its test have not changed since the iteration-2 review (`git diff c245a71 HEAD --stat` lists only those two), so IN-01..IN-04 are carried forward unchanged.

### Disposition of every previously listed finding

| ID | Verdict | Why |
|----|---------|-----|
| WR-05 (queued / in-flight work written to the NEW project) | RESOLVED | A slug change, or a lost slug, after a project was bound now runs `_latch()`: `_latched` and `_disabled` are set under `_backend_lock`, the cached backends are closed and cleared, and `_queue`, `_xqueue` and `_cqueue` are emptied. `_get_backend` refuses to open or cache anything once latched, both before the open and again before `setdefault`. The writer checks `_latched` at the top of every attempt and again in its failure handler. `_slug` and `_settings` are deliberately left at the OLD values, so a racing open can only target the old project. I found no path left that writes old text into another project's database (traced below). |
| WR-06 (stale `ExtractionWorker`) | RESOLVED | `_latch` sets `_worker = None` and empties `_xqueue` and `_cqueue`. `_extract_one` and `_enqueue_pending` return at once when latched, so no job of either project is extracted or re-queued by the rescan. See IN-08 for a benign race that can rebuild a worker object after the latch; it is bound to the old slug and unreachable. |
| IN-05 (vacuous assertion, test blind to queued work) | RESOLVED | The `old and opened == [] or opened` line is gone. The four new tests queue a turn behind a blocked write, retry through an outage across the switch, and hold an extraction job on a gated LLM across the switch. Each uses a per-slug fake so a write to the wrong project is visible (`other.opens == 0`, `other.backend.episodes == []`). The retry test is the one that discriminates the writer's `_latched` check; the queued-turn test discriminates the queue drain. Run result: 5 passed. |
| IN-01 | STILL OPEN (unchanged) | See below. |
| IN-02 | STILL OPEN (unchanged) | See below. |
| IN-03 | STILL OPEN (unchanged) | See below. |
| IN-04 | STILL OPEN (unchanged) | See below. |

### The latch, checked as asked

**Any path that still writes old-project text into a different project's database: none found.** Every write enters through `_get_backend` (writer, `_flush_used`, extraction, tools via `_read`, warm-up) or through a closure run by the writer. `_get_backend` raises `ReadFailed("CLOSED")` under the lock once latched; a backend opened before the latch but cached after it is closed and discarded (`winner is None`). The `_open_backend(self._settings, ..., self._slug)` call reads the OLD values because the latch never assigns them. Items enqueued after the drain (a `sync_turn` that passed its `_disabled` check just before the latch, `process(enqueue=...)` from an in-flight extraction) sit in `_queue` and are dropped by the writer's top-of-loop check. Captures finishing after the latch spool a job labelled with the OLD slug (correct project) and `_hooks_ready()` blocks new ones. `_enqueue_pending` no longer re-queues them.

**Races between `initialize()` and the writer / extraction threads:** the check-then-act windows (writer between the `_latched` check and `_get_backend`; extract thread between `_get_backend` and `self._worker.process`) all end in a raised `ReadFailed` or `AttributeError` that the existing handlers absorb, or in a closed backend. A write that is already executing on the old backend when it is closed raises, then hits `if self._latched: continue` and is dropped; one that finished first lands in the OLD project, which is correct. The only way a late `_used` flush survives is the writer having swapped `_used` out before the latch; `_flush_used` then fails on `_get_backend`, merges the old ids back, and retries (and logs) each interval without ever writing. Harmless, noisy.

**Deadlock / writer that never exits:** none. `_latch` holds `_backend_lock` only for flag and dict work, closes backends and drains queues outside it, and `_post_notice` calls the host callback outside `_counts_lock`. The writer's retry loop breaks to `task_done()` on the latch; its only wait, `_pause`, is woken by `_stop`, so it can lag a switch by at most `retry_max_s` and never blocks shutdown. If `_latch` swallows a shutdown sentinel from `_queue` or `_xqueue`, the writer and the extract thread still end on `_stop` plus an empty queue. After the latch the queue is empty, so `shutdown()`'s `unstored` is 0 and `join` returns promptly. The warm thread's failure after the latch cannot post `typedb_brain.down` (suppressed by `_post_notice`).

**Can recall still return the old project's notes in the new project's session:** no. `prefetch` returns `""` on `_disabled` (set by the latch), `handle_tool_call` refuses, `get_tool_schemas` returns `[]`, and any recall thread that is already running fails on a closed or refused backend. `_disabled` is never cleared after the latch (the only other assignment is in the early-returned part of `initialize`). The one residual is a recall that had already finished on the old backend a moment before `_latch` ran; its text goes to the old session that issued it, because the host cannot call the new session's `prefetch` before `initialize()` returns.

## Info

### IN-01: Verdict rounds to 4 places, prediction does not

**File:** `eval/heldout_gate.py:77-79 vs 215`
**Issue:** `predict` compares the raw point value to the target (`point < target` -> "fail"), while the gate passes when `round(hit5, 4) >= round(target, 4)`. A dev point of 0.71628 against 0.7163 is predicted "fail" but would pass on the heldout at the same value. Boundary only, but the pre-run report is what the user decides on.
**Fix:** apply the same rounding in `predict`.

### IN-02: `brain spool --retry` resets the batch before it knows the file can be moved

**File:** `src/typedb_brain/cli/spool.py:41-61`
**Issue:** `backend.mark_batch(... PENDING, attempts=0)` runs first; if `spool.requeue` then returns False (a job with that id is already pending) the graph state was reset but the failed file stays, and the output says "not moved". Harmless today (the pending job will process the same batch) but the order is the wrong way round for a retry that is meant to be idempotent.
**Fix:** check `not (spool_root/"jobs"/name).exists()` before the graph write, or requeue first and mark second.

### IN-03: Hard-coded personal absolute path in the README and pinned by a test

**File:** `README.md:16,28`, `tests/unit/test_readme.py:12`
**Issue:** The documented install command contains `/Users/cell/dev_local/hermes-second-brain`, and `test_readme_names_the_release_data_flow_licenses_and_commands` asserts that exact string, so the test cannot pass for any other checkout of the doc (and enshrines a user-specific path). Fine while there is no remote; it will have to be edited the day one exists.
**Fix:** use `"$(git rev-parse --show-toplevel)"` in the README and assert the `file://` prefix and `#src/typedb_brain` suffix instead of the full path.

### IN-04: Runbook step 4 tells the user to `brain restore` in a case where it must refuse

**File:** `docs/runbooks/purge.md:36-40`
**Issue:** "restore failed, or the process died after `clean export: DIR`: restore from that directory" is only right when the database was already dropped. If the process died between the clean export and the drop (or the drop failed), the database still exists and `restore_project_db` raises `ProjectExists`; the right action is `brain purge SLUG --rebuild` (the next bullet). The purge command's own failure messages do distinguish the cases; the runbook merges them.
**Fix:** split the bullet: "database gone -> `brain restore`; database present -> `brain purge SLUG --rebuild`".

### IN-06: The latch discards queued work without counting or logging it

**File:** `src/typedb_brain/hermes_plugin.py:424-430` (drain), `:431` and `:542` (notice)
**Issue:** The drain loop calls `get_nowait()` and `task_done()` but never `self._count("dropped", ...)`, so up to `queue_max` queued episodes plus queued tool writes (`remember`, `review`, `link`) and captures vanish with no log line and no entry in the `dropped` total that `shutdown()` reports. The only trace is the user notice, and `_post_notice` returns early when `self._notice is None`. Note `initialize()` has already replaced `self._notice` with the SECOND call's `notice_callback` before the latch runs, so a second `initialize()` that passes none leaves the whole latch silent. This is data the user believes was stored (an accepted `remember` returned `queued: true`).
**Fix:** count what was drained (`self._count("dropped", "project_switch")` once per item, or one `log.warning("typedb_brain latched project_switch dropped=%d", n)`), and log the latch itself unconditionally so it does not depend on the UI callback.

### IN-07: A lost slug latches as hard as a changed slug, so one transient config or secret read failure ends memory for the session and discards the queue

**File:** `src/typedb_brain/hermes_plugin.py:443-446`
**Issue:** `_resolve()` returns `slug = None` for every problem (`_CONFIG_UNREADABLE`, `_SECRETS_UNREADABLE`, a missing password), so `slug != self._slug` is true and the latch fires. The cross-project hazard exists only when the slug resolves to a DIFFERENT non-None value; a lost slug cannot write anywhere, and the old WR-03 behaviour recovered on the next good `initialize()`. The fixer flagged this as a deliberate, stricter rule (06-REVIEW-FIX.md, "Needs human verification"); it is a robustness trade-off, not a bug, and the trigger (a live instance re-initialized after a failed read) is outside the documented per-load-instance contract. Rated Info for that reason.
**Fix:** if kept simple, leave as is and document it. If recovery is wanted: on a lost slug set `_disabled = True` and close backends but do not latch; latch only when a non-None slug differs from the bound one, and let a return to the same slug re-enable. Keep the queue (it is still the old project's, bound to the old `_slug`) rather than draining it.

### IN-08: Two benign check-then-act races leave the latch's invariants slightly weaker than the commit message states

**File:** `src/typedb_brain/hermes_plugin.py:1640-1648` (worker rebuild), `:448` (`_disabled` assignment)
**Issue:** (a) `_extract_one` can pass `_get_backend("extract")` just before the latch, then see `self._worker is None` after `_latch` cleared it and assign a new `ExtractionWorker(project=self._slug, ...)` outside any lock, contradicting "never rebuilt". The worker is bound to the OLD slug, its backend is closed, and every later entry returns on `_latched`, so nothing can use it. (b) A second `initialize()` running concurrently with the one that latches could execute `self._disabled = problem is not None` after the latch and clear `_disabled`; `_latched` (checked in `_get_backend`, the writer and `_extract_one`) still blocks every database access, but `sync_turn`, `_hooks_ready` and `prefetch` gate on `_disabled` only and would then do filter and spool work for nothing. Neither is reachable in the documented contract (one `initialize` at a time per instance).
**Fix:** in `_extract_one`, re-check `self._latched` after `_get_backend` and before assigning the worker; in `initialize`, make the `_disabled` assignment `self._disabled = problem is not None or self._latched`. Optional.

---

_Reviewed: 2026-12-16_
_Reviewer: Claude (gsd-code-reviewer)_
_Depth: standard_
