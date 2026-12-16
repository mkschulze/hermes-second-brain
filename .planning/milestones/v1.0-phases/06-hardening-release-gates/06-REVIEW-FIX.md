---
phase: 06-hardening-release-gates
fixed_at: 2026-12-16T00:00:00Z
review_path: .planning/phases/06-hardening-release-gates/06-REVIEW.md
iteration: 2
findings_in_scope: 2
fixed: 2
skipped: 0
status: all_fixed
---

# Phase 6: Code Review Fix Report (iteration 2)

**Fixed at:** 2026-12-16
**Source review:** .planning/phases/06-hardening-release-gates/06-REVIEW.md
**Iteration:** 2

**Summary:**
- Findings in scope: 2 (WR-05, WR-06; fix_scope critical_warning)
- Fixed: 2 (one shared commit)
- Skipped: 0
- Also fixed, out of the scope filter at the caller's request: IN-05

Verification ran in the main checkout, not an isolated worktree: the integration gate needs the project venv and the untracked profile env, which a fresh worktree does not have, and the previous iteration committed on `main` the same way. No worktree, temp branch or recovery sentinel was created.

## Fixed Issues

### WR-05: Work queued before a slug-changing re-initialize is written to the NEW project

**Files modified:** `src/typedb_brain/hermes_plugin.py`, `tests/hermes_contract/test_reinitialize.py`
**Commit:** 33c3396
**Applied fix:** Fail-closed latch (the review's suggested rule). `initialize()` now resolves the slug first. If a slug was already bound and the resolved one differs (including "lost": `None`), `_latch()` runs:
- sets `_latched` and `_disabled` under the backend lock; the old `_slug`/`_settings` are left untouched, so a racing open can only ever target the old project, and `_get_backend` refuses to open or cache anything once latched;
- closes and clears the cached backends, drops the cached `ExtractionWorker`, clears the pending `last_used` map;
- discards `_queue`, `_xqueue` and `_cqueue` contents without writing them anywhere (`task_done` per item);
- posts exactly one notice (`typedb_brain.restart`: restart Hermes to switch projects); other notice keys are suppressed once latched, so a racing warm-up cannot add a "recall paused" notice.
Every later `initialize()` returns at once, so even a return to the first slug does not lift the latch. The writer checks `_latched` before every attempt and again in its failure handler: an in-flight retry is dropped and counted (`dropped`, reason `project_switch`) instead of reopening a backend. Logic-level fix, see the human verification note below.

### WR-06: A stale `ExtractionWorker` keeps the OLD project after re-initialize

**Files modified:** `src/typedb_brain/hermes_plugin.py`, `tests/hermes_contract/test_reinitialize.py`
**Commit:** 33c3396 (same change as WR-05)
**Applied fix:** `_latch()` sets `_worker = None` and empties `_xqueue`/`_cqueue`; `_extract_one` and `_enqueue_pending` return at once when latched, so the worker is never rebuilt for the new slug and old spooled jobs are not re-queued by the 30 s rescan.

### IN-05 (requested): vacuous assertion in `test_reinitialize.py`

**Files modified:** `tests/hermes_contract/test_reinitialize.py`
**Commit:** 33c3396
**Applied fix:** The `assert old and opened == [] or opened` line is gone. The old "changed slug writes to the new project" test is replaced, because that behaviour is now the bug. New `-m hermes` tests, each with a per-slug fake so a write to the wrong project is visible:
1. latch: backends closed, one notice, no backend opened for the new slug, repeat and return-to-original initialize change nothing;
2. a turn queued behind a blocked in-flight write is never written to the new project (nor anywhere);
3. a write retrying through an outage is dropped after the switch even though a retry would now succeed;
4. the extraction worker is dropped, `_cqueue`/`_xqueue` emptied, and the worker is not rebuilt; the queued capture is never extracted.
Run against the pre-fix `hermes_plugin.py`, 4 of the 5 tests in the file fail (the fifth, the pre-existing failed re-resolve test, still passes). Five repeated runs of the file were green.

## Verification

All run in the main checkout:
- `uv run pytest -q`: 1089 passed
- `uv run pytest -m hermes -q tests/hermes_contract`: 331 passed
- `uv run ruff check .` and `uv run ruff format --check .`: clean
- `uv run pytest --load-brain-env -m "integration and not slow" -q`: 266 passed, 1 xfailed (`slow` tests not run)

## Needs human verification

This is a logic fix (state machine and threading), so Tier 1/2 checks only prove it parses and the new tests pass. Points to confirm:
- A transient config or secret read failure on a second `initialize()` (slug resolves to `None`) now latches memory off until Hermes restarts. That is the "previous slug lost" rule requested, but it is stricter than the old WR-03 behaviour, which recovered on the next good `initialize()`.
- A write already executing on the old project's backend at the moment of the switch may complete into the OLD project (correct project, so allowed); only new-project writes are excluded.
- The review's `_settings`-only change (same slug) is unchanged: backends are closed and reopened, the worker is kept.

---

_Fixed: 2026-12-16_
_Fixer: Claude (gsd-code-fixer)_
_Iteration: 2_
