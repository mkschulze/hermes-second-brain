---
phase: 05-extraction-review
fixed_at: 2026-12-15T00:00:00Z
review_path: .planning/phases/05-extraction-review/05-REVIEW.md
iteration: 1
findings_in_scope: 11
fixed: 10
skipped: 1
status: partial
---

# Phase 5: Code Review Fix Report

**Fixed at:** 2026-12-15
**Source review:** .planning/phases/05-extraction-review/05-REVIEW.md
**Iteration:** 1

**Summary:**
- Findings in scope: 11 (CR-01, WR-01..WR-09, plus the orchestrator's R-D must-fix from deferred-items.md)
- Fixed: 10
- Skipped: 1 (WR-08, reverted)

Verification ran in the main checkout (no worktree), against the scratch HOME and only `test_` databases on 127.0.0.1:1760:

- `uv run ruff check . && uv run ruff format --check .` clean.
- `uv run pytest -q`: 1017 passed.
- `uv run pytest -m hermes -q`: 299 passed.
- `uv run pytest --load-brain-env -m "integration or hermes_e2e" -q`: 252 passed, 1 xfailed.
- `uv run pytest -m model -q`: 3 passed.

## Fixed Issues

### CR-01: Chat accept/reject can be driven by an injected instruction
**Files modified:** `src/typedb_brain/core/tools.py`, `src/typedb_brain/hermes_plugin.py`, `tests/hermes_contract/test_tools.py`
**Commits:** 179c718, c46046b
**Applied fix:** `memory_review_accept/reject` now need the user's latest reply, made after the list, to contain `#<short>` for that note, with no keyword of the opposite decision (DE and EN keyword test, `names_decision`). Otherwise the tool refuses and tells the agent to ask the user to reply naming the id. `st.turns` now stores `(turn_no, text)`. A reply counts only if `turn_no > listed_at`, and each `(turn_no, note_id)` is consumed once, so one reply authorises each named id once and can never flip the decision. A reply naming two ids authorises both. Tests cover an unrelated later turn, a reply made before the list, reuse of a reply, and a two-id reply. Status: fixed, requires human verification (logic).

### R-D (orchestrator must-fix): memory_remember steering support
**Files modified:** `src/typedb_brain/extraction/schema.py`, `src/typedb_brain/core/tools.py`, `tests/hermes_contract/test_tools.py`
**Commits:** 26c56ff, efeeca1
**Applied fix:** `core/tools.supported_by` now delegates to a new public `schema.backed_by_user`, which reuses `_quote_supports`. It requires at most one unsupported content word, a word-bounded contiguous run inside one clause, and matching polarity. It also returns False when any clause of any recent user turn with two shared content words has the opposite polarity. The private-name imports in `core/tools.py` are gone, which partly addresses IN-04. Status: fixed, requires human verification (logic).
Note: the old test case that matched a run across a comma is now expected False (the run must stay in one clause, as the coordinator asked).

### WR-01: Compression rotates the session id
**Files modified:** `src/typedb_brain/hermes_plugin.py`, `tests/hermes_contract/test_extraction_hooks.py`
**Commit:** 1c93d96
**Applied fix:** `on_session_switch(parent_session_id=p, reset=False)` seeds the child's spooled-key set from the parent's in-memory set and ledger. The test (fails without the fix) checks that a second extraction after a switch makes 0 LLM calls and adds 0 notes.

### WR-02: Catch-up scan
**Files modified:** `src/typedb_brain/extraction/spool.py`, `src/typedb_brain/extraction/worker.py`, `src/typedb_brain/hermes_plugin.py`, tests
**Commit:** a510502
**Applied fix:** `Spool.pending(project)` reads the header line and skips other projects' and unreadable files. They stay on disk and never use the queue. The extract thread rescans when idle every 30 s (`_RESCAN_S`) and queues jobs this instance has not handled (`ExtractionWorker.attempted`). Tests cover foreign and corrupt files with `xqueue_max=2`, and a job that only the rescan finds.

### WR-03: Deterministic failures are re-billed every session
**Files modified:** same set as WR-02 plus `extraction/pipeline.py`
**Commit:** a510502
**Applied fix:**
- A commit that raises (malformed, poison, outage) first records `mark_batch(PENDING, attempts)` best-effort inside the writer function, then re-raises. The attempt counter therefore advances.
- When the recorded attempts exceed `max_attempts`, the next session goes straight to `failed` with no LLM call.
- An embedder that raises returns `Retry("embed_failed")` and counts as an attempt. Only "model not ready" is still not an attempt.
- Not covered: mirror jobs (no batch marker, no LLM cost). A poison mirror write is still re-run each session.

### WR-04: Terminal `failed` discards the window
**Files modified:** same set as WR-02/03
**Commit:** a510502
**Applied fix (the conservative option):** I did NOT commit plain adds when reconcile fails. Committing them would mark the batch done and permanently lose the mid-band candidates. Instead a failed job's spool file moves to `<spool>/failed/` via `Spool.quarantine`, so it is kept for inspection and replay and never deleted unprocessed. The reason is logged as a fixed code (`typedb_brain extraction job failed reason=... attempts=...`). The batch row has no reason column, because that would need a migration. The `discard` method is removed.

### WR-05: Pending nudge inside the recall deadline
**Files modified:** `src/typedb_brain/hermes_plugin.py`, `tests/hermes_contract/test_prefetch.py`, `tests/hermes_contract/test_extraction_hooks.py`
**Commit:** ef0e3fe
**Applied fix:** `pending_count()` runs on the warm-up thread (before the embedder is published) and after each processed extract job, and is cached in `self._pending`. `prefetch` only reads the cache once per session. A failure is logged and never touches the breaker. A test shows a 3 s `pending_count` does not delay recall.
Not done: tool reads still share the "read" Backend and breaker with recall (the second half of the review item). That is outside the stated scope.

### WR-06: Tool output counted raw against the capture cap
**Files modified:** `src/typedb_brain/hermes_plugin.py`, `tests/hermes_contract/test_extraction_hooks.py`
**Commits:** 64a07b0, 0121833
**Applied fix:** I did NOT cut tool output to 2 KB before the filter, because a key split by that cut would leave a fragment no pattern matches (the 05-03 class). Per the coordinator, a tool message longer than `_TOOL_RAW = TOOL_CAP * 16` (32,000 characters) is cut to `_TOOL_RAW - 4096` before it counts and before filtering. The 2 KB cut stays after filtering in `eligible_turns`. Tests cover a user turn staying inside the cap under 1 MB of tool output, and `sk-ant-` and PEM-header keys straddling the cut, with no 12-character key substring in the spool.
Residual: if `strip_fences` removed most of a tool message, the retained end could move inside the stored 2 KB. That is a very unlikely shape and is not handled.

### WR-07: Capture on the hook thread and unlocked state
**Files modified:** `src/typedb_brain/hermes_plugin.py`, `tests/hermes_contract/test_extraction_hooks.py`
**Commit:** 0121833
**Applied fix:**
- `on_pre_compress`, `on_session_end` and the periodic capture only copy `role` and `content` and put a `_Capture` on a bounded `_cqueue` (8 items). The extract thread filters and spools it, including while it waits for the embedder. A full queue runs the capture inline, so one is never lost.
- `shutdown()` drains the queue after joining the extract thread.
- `_spooled`, `_periodic` and `_tail` are guarded by `_cap_lock`, held for dictionary work only.
- Hooks never raise.
- Tests: hooks return in under 0.1 s behind a busy LLM job, and the shutdown spools the queued capture. A 4-thread stress test records no capture failures.
- Side effect: the spool file now appears slightly after the hook returns (up to about 0.25 s). Three tests were changed to wait.

### WR-09 (necessity): second-opinion branch
**Files modified:** `src/typedb_brain/core/reconcile.py`, `src/typedb_brain/extraction/pipeline.py`, `eval/reconcile.py`, tests
**Commit:** e5038da
**Applied fix:** Removed the second LLM call and `confirmed` from the pipeline, `ReconcileConfig.second_opinion` and the `gate_supersede` parameter. The eval harness keeps measuring "second opinion on/off" itself. It now downgrades an unconfirmed supersede after the gates, so `eval/results/reconcile-v1.json` is unchanged and still passes its provenance test. Status: fixed, requires human verification (necessity removal).

## Skipped Issues

### WR-08: R-A, job id ignores the session
**File:** `src/typedb_brain/extraction/window.py:96-99`, `src/typedb_brain/extraction/spool.py:85-88`
**Reason:** I applied "session in `job_id_for`" (commit 637af6f), then reverted it (commit 1e882a0). It breaks the shipped e2e contract `tests/hermes_e2e/test_extraction.py::test_a_session_end_becomes_a_note_and_the_same_conversation_adds_nothing`. That test says replaying the same conversation in a new session makes no model call, and with per-session job ids the second session re-bills one extraction. The other option, `Spool.write` adding the second session's provenance, needs multi-session derivations in `run_job` and the done-skip path. That is more than the smallest change and needs a decision. The impact is unchanged: notes are unaffected, and the second session gets no derivation or `restated` user evidence.
**Original issue:** A second session's identical window is merged into the first session's job.

## Not in scope (unchanged)

IN-01 to IN-10 (Info) were not attempted under `fix_scope: critical_warning`.

---

_Fixed: 2026-12-15_
_Fixer: Claude (gsd-code-fixer)_
_Iteration: 1_
