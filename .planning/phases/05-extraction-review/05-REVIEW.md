---
phase: 05-extraction-review
reviewed: 2026-12-15T00:00:00Z
depth: standard
files_reviewed: 9
files_reviewed_list:
  - src/typedb_brain/hermes_plugin.py
  - src/typedb_brain/extraction/window.py
  - src/typedb_brain/extraction/schema.py
  - src/typedb_brain/extraction/worker.py
  - src/typedb_brain/extraction/spool.py
  - src/typedb_brain/core/tools.py
  - tests/hermes_contract/test_extraction_hooks.py
  - tests/hermes_contract/test_tools.py
  - tests/unit/test_extraction_window.py
findings:
  critical: 0
  warning: 0
  info: 13
  total: 13
  necessity: 0
status: issues_found
---

# Phase 5: Code Review Report (iteration 3, final)

**Reviewed:** 2026-12-15
**Depth:** standard
**Files Reviewed:** 9
**Status:** issues_found (Info only)

## Summary

I re-read the three iteration-2 fixes in context. I ran `uv run pytest -q`: **1018 passed, 568 deselected**. I ran `uv run pytest -m hermes -q`: **311 passed, 1275 deselected**. The fix report says 1017 for the first run. I did not run the integration or e2e tiers.

There are no Critical findings and no Warnings. Each of the three fixes holds when traced.

- **WR-01 (`core/tools.py:45-59`).** `names_decision` now needs all three conditions: `#<short>` named, a keyword for the requested decision, and no keyword of the opposite decision.
  - A bare `#id`, `"what is #id about?"` and `"why was #id flagged?"` authorise nothing.
  - A reply that mixes accept and reject words is refused for both decisions, which is the safe direction.
  - The documented shortcut about the question form `"should I accept #id?"` stands.
  - The id match has a negative lookahead, so a longer hex string cannot match a shorter id.
- **WR-02 (`hermes_plugin.py:717-746`, `:1328`).**
  - `on_session_switch` now only records `_parents[child] = parent` under `_cap_lock`, bounded by `_MAX_SESSIONS`.
  - `_covered` walks the chain for at most `_MAX_CHAIN` levels and so cannot loop on a cycle.
  - The ledger read (`_spool.covered`) runs outside the lock, so there is no lock-order problem.
  - `_covered` is called inside the `try` of `_capture_now`, so a failure cannot reach the host.
  - The parent's `sid` is fixed on the hook thread when the capture is queued (`_capture` resolves `self._session_id` before the switch can change it), and the queue is FIFO.
  - The parent's keys are therefore always remembered before the child's capture runs.
  - The new test blocks the extract thread inside an LLM call, queues the parent's pre-compress, switches, and captures the child. It asserts the tail goes out once and the new text once. It exercises the race it names.
- **WR-03 (`extraction/window.py:53-60, 148-150`; `hermes_plugin.py:1236-1262`).**
  - The cut lies at `TOOL_RAW - TOOL_MARGIN`, backs off to the last line break within the margin, and flags the row.
  - `eligible_turns` drops a flagged tool row whose filtered text is no longer than `TOOL_CAP + TOOL_MARGIN`.
  - A flagged row that survives the drop is stored only as its first 1,998 characters, which lie far from the cut.
  - The rebuilt `test_a_key_in_tool_output_never_reaches_the_spool` puts the key inside the stored 2 KB, so it depends on the filter.
  - The shrink test asserts that the fence was really stripped (`"x" * 50 not in stored`), that no 12-character key fragment is stored, and that the tool row is gone, so it can fail.
  - The unit test pins the drop rule in both directions (shrunk flagged rows dropped, long flagged rows and unflagged rows kept).
  - The constants have moved to `window.py` and are re-exported under the old private names. No stale import remains.

The earlier guarantees still hold: quarantine moves files and never deletes them, attempts are counted before the commit, hooks only copy and enqueue, and every hook body is wrapped.

I raised no Warning. WR-08 (accepted limitation) and the R-G heuristics (accepted risk) are not re-raised.

## Info

### Carried forward (all still present at this commit)

- **IN-01** (`extraction/schema.py:320-324`). `learned_workflow` notes from tool-only evidence are live at once. This is design decision D-22.
- **IN-02** (`extraction/pipeline.py:392-431`). After a mirror `remove`, re-adding the same line is ignored by the exact tier.
- **IN-03** (`extraction/spool.py`, `hermes_plugin.py`).
  - Orphan `.tmp` files are not cleaned.
  - Unreadable job files are never removed.
  - A job file stays when extraction is off.
  - A spool-creation failure is a log line only.
  - A failed spool write for a MEMORY.md change is lost to the mirror.
  - `failed/` has no retention and no replay path. The `Spool.quarantine` docstring says "kept for inspection", which a reader may take to mean a replay exists.
- **IN-04.** `hermes_plugin.py` imports the private `_VARS` from `infra.settings`. `core/tools.py` imports `extraction.schema.backed_by_user`, so `core` depends on `extraction`.
- **IN-05** (`extraction/window.py:161-173`). One oversized turn still becomes one unbounded LLM request.
- **IN-06.** `_enqueue_write` counts `dropped` and posts "turns are being dropped" for an extraction commit that stays spooled. `memory_remember` answers `"status": "live"` before the write has run.
- **IN-07** (`extraction/window.py:101-103`, `:156`). The `nth` drift in message keys is unchanged.
- **IN-08.** The `DROP_EMBEDDING` and HNSW garbage-collection question is unverified, and paraphrases of retracted notes are still re-added.
- **IN-09.** `sync_turn` runs `strip_fences` and `_session_key` outside any try. This is defensive only, because the host passes str.
- **IN-10** (`core/review.py`). Editing onto an already-rejected text still reports "edited".
- **IN-12.** A job with a valid header and a corrupt body is re-queued every `_RESCAN_S`. `process` returns "missing" or "deferred" without recording the id in `attempted`. The churn is harmless but silent.
- **IN-13.** The `_drain_captures()` call in `shutdown` (`hermes_plugin.py:1539`) has no time budget. It can exceed the other shutdown bounds when the extract thread is hung.
- **IN-14.** The cached `_pending` count is refreshed only by the warm-up and the extract thread. A chat accept or reject, or `brain review` in another process, leaves the nudge stale. Cosmetic.

### Resolved this iteration

- **IN-11** (the `_TOOL_MARGIN` necessity question) is closed. The margin is now documented with a defined drop rule and covered by a test that creates the shrinking case. It is no longer an unexplained guard.

---

_Reviewed: 2026-12-15_
_Reviewer: Claude (gsd-code-reviewer)_
_Depth: standard_
