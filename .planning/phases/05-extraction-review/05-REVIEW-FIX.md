---
phase: 05-extraction-review
fixed_at: 2026-12-15T00:00:00Z
review_path: .planning/phases/05-extraction-review/05-REVIEW.md
iteration: 2
findings_in_scope: 3
fixed: 3
skipped: 0
status: all_fixed
---

# Phase 5: Code Review Fix Report

**Fixed at:** 2026-12-15
**Source review:** .planning/phases/05-extraction-review/05-REVIEW.md
**Iteration:** 2

**Summary:**
- Findings in scope: 3 (WR-01, WR-02, WR-03 of iteration 2)
- Fixed: 3
- Skipped: 0

Verification ran in the main checkout (no worktree), against the scratch HOME and only `test_` databases on 127.0.0.1:1760:

- `uv run ruff check .` and `uv run ruff format --check .`: clean.
- `uv run pytest -q`: 1017 passed, 568 deselected.
- `uv run pytest -m hermes -q`: **311 passed** (1274 deselected). The reviewer saw 298 and iteration 1 reported 299. This iteration added 12 net tests (new parametrized cases in `test_tools.py` and `test_extraction_hooks.py`) to iteration 1's 299; I cannot explain the reviewer's 298 from here.
- `uv run pytest --load-brain-env -m "integration or hermes_e2e" -q`: 252 passed, 1 xfailed.

## Fixed Issues

### WR-01: A reply that only names `#id` authorised accept and reject
**Files modified:** `src/typedb_brain/core/tools.py`, `tests/hermes_contract/test_tools.py`
**Commit:** 84e3b01
**Applied fix:** `names_decision` now needs the reply to name `#<short>`, to contain a keyword of the requested decision (accept word for accept, reject word for reject), and to contain none of the opposite. Tests cover a bare id, a question ("what is #id about?"), and the opposite-decision word in `test_names_decision`, plus a tool-level test where a question and a bare id decide nothing. Status: fixed, requires human verification (logic). The "should I accept #id?" question form still passes, as the documented shortcut says.

### WR-02: Coverage inheritance raced with the asynchronous capture
**Files modified:** `src/typedb_brain/hermes_plugin.py`, `tests/hermes_contract/test_extraction_hooks.py`
**Commit:** 9eaf164
**Applied fix:** `on_session_switch` now only records `parent[child]` under `_cap_lock` (bounded like `_spooled`). `_capture_now` resolves covered keys through `_covered(sid)`, which unions the ledger and spooled keys of the session and of up to 8 ancestors. Captures are FIFO on one queue, so the parent's keys are remembered before the child's capture runs. The new test blocks the extract thread inside an LLM call, queues the parent's `on_pre_compress`, switches the session, then captures the child with the preserved tail plus new messages. It asserts the tail goes out once and the new text once. It fails when the parent chain is ignored. Status: fixed, requires human verification (logic).

### WR-03: The tool-key secrecy test could not fail
**Files modified:** `src/typedb_brain/hermes_plugin.py`, `src/typedb_brain/extraction/window.py`, `tests/hermes_contract/test_extraction_hooks.py`, `tests/unit/test_extraction_window.py`
**Commits:** 615fb87 (test rebuilt, filter-dependent), 788cdce (margin restored per the coordinator's correction)
**Applied fix:**
- `test_a_key_in_tool_output_never_reaches_the_spool` places the key (and a PEM block) inside the stored 2 KB, including a key straddling the 2 KB cut. I ran it with the secret filter stubbed to a pass-through, and 5 of 6 cases failed, so it now depends on the filter. The pem-1980 case passes either way because the PEM body lies past the 2 KB cut. The stub was not committed.
- Per the coordinator's correction I did not delete the margin; I restored it.
  - A tool message longer than `TOOL_RAW` (32,000) is cut to `TOOL_RAW - TOOL_MARGIN` and flagged `_raw_cut`. The margin is 4096.
  - The cut falls back to the last line break within that margin when one exists.
  - After filtering, `eligible_turns` drops a flagged tool row whose filtered text is no longer than `TOOL_CAP + TOOL_MARGIN`, so no text next to the cut is stored.
- `test_a_key_split_by_the_raw_cut_is_never_stored_even_when_fences_shrink_the_text` covers the shrinking case (one-line and newline variants, key and PEM). A fence of about 27 KB is stripped, the key straddles the cut, and no 12-character key substring may be stored. It fails with the cut-back, the flag and the drop disabled (4 of 4 failed in my local run). A unit test pins the drop rule: shrunk flagged rows are dropped, long flagged rows and unflagged rows are kept.
- The constants now live in `extraction/window.py` and are re-exported under the old private names in `hermes_plugin.py`.

## Skipped Issues

None. WR-08 of iteration 1 stays an accepted known limitation, as recorded by the coordinator.

---

_Fixed: 2026-12-15_
_Fixer: Claude (gsd-code-fixer)_
_Iteration: 2_
