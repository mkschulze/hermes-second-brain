---
phase: 05-extraction-review
reviewed: 2026-12-15T00:00:00Z
depth: standard
files_reviewed: 15
files_reviewed_list:
  - src/typedb_brain/hermes_plugin.py
  - src/typedb_brain/backend.py
  - src/typedb_brain/extraction/pipeline.py
  - src/typedb_brain/extraction/schema.py
  - src/typedb_brain/extraction/spool.py
  - src/typedb_brain/extraction/window.py
  - src/typedb_brain/extraction/worker.py
  - src/typedb_brain/core/tools.py
  - src/typedb_brain/core/render.py
  - src/typedb_brain/core/reconcile.py
  - src/typedb_brain/core/review.py
  - src/typedb_brain/adapters/typedb/repository.py
  - src/typedb_brain/adapters/typedb/queries.py
  - src/typedb_brain/cli/notes.py
  - eval/reconcile.py
findings:
  critical: 0
  warning: 3
  info: 14
  total: 17
  necessity: 1
status: issues_found
---

# Phase 5: Code Review Report (iteration 2)

**Reviewed:** 2026-12-15
**Depth:** standard
**Files Reviewed:** 15
**Status:** issues_found

## Summary

I re-read the iteration-1 fixes in context and ran `uv run pytest -q` (1017 passed) and `uv run pytest -m hermes -q` (298 passed). I did not run the integration or e2e tiers.

Nothing from iteration 1 regressed into lost data, a raise into the host, a hang, or a secrecy leak. These hold when traced:

- **Quarantine.** `Spool.quarantine` is an `os.replace` into `failed/`. No code path unlinks an unprocessed job. The only `unlink` is in `Spool.done`, which runs after the commit and the ledger write. The `discard` method and its callers are gone.
- **Attempt accounting.** `process` computes `attempts = recorded + 1`.
  - A `Retry` below the maximum is marked PENDING with the new count.
  - A `Retry` at the maximum goes to FAILED.
  - A failing commit marks PENDING best-effort, then re-raises.
  - The next session sees `attempts > max` and goes to FAILED with no LLM call.
  - `mark_batch` refuses to touch a DONE batch.
  - `attempts` is 0 for mirror jobs, so they never mark.
- **Hook handoff.**
  - Hooks only copy role and content, then `put_nowait`.
  - A full queue runs the capture inline, so nothing is lost.
  - Every hook body is wrapped, and `_hooks_ready` only reads attributes.
  - `_cap_lock` guards `_spooled`, `_periodic` and `_tail` for dictionary work only. No lock is held around the filter or file I/O, so there is no lock-order problem.
  - Shutdown joins the extract thread, then drains `_cqueue`, and only then sets `_closed`.
- **Pending cache.** `_refresh_pending` never raises and never touches the breaker. `prefetch` only reads an int.
- **Rescan.** `pending(project)` skips foreign and unreadable files without deleting them. `attempted` stops a re-queue within one instance.
- **WR-06.** The tool cut happens before the size count and before the filter. The 2 KB cut stays after the filter in `eligible_turns`.
- **WR-09.** `second_opinion` is gone from src. The eval harness reproduces the old gate, and `eval/results/reconcile-v1.json` is unchanged.

Findings: no Critical. Three Warnings:

- WR-01: the CR-01 reply binding still lets a bare `#id` authorise either decision.
- WR-02: the WR-01 coverage inheritance races with the new asynchronous capture.
- WR-03: the WR-06 secrecy test cannot fail.

The Info items from iteration 1 are carried forward with a status line. Four new Info items follow them.

## Warnings

### WR-01: CR-01 binding is incomplete: a reply that only names `#id` authorises accept and reject alike

**File:** `src/typedb_brain/core/tools.py:45-53` (used at `src/typedb_brain/hermes_plugin.py:1099-1101`)
**Issue:** `names_decision` returns True when the reply contains `#<short>` and has no keyword of the *opposite* decision. It never requires a keyword for the *requested* decision.
- A reply such as `"what is #1a2b3c4d about?"`, `"why was #1a2b3c4d flagged?"` or a bare `"#1a2b3c4d"` therefore authorises `memory_review_accept` and `memory_review_reject`.
- `test_names_decision` has no case without a keyword, so this is untested.
- The CR-01 attack therefore survives in a narrower form: the user asks about a listed note, and an injected instruction in the agent's context turns that question into a reject. A reject is irreversible, because rejected notes sit in the exact tier and are never re-added. The tool descriptions promise "naming its #id **and saying so**".
- The question form `"should I accept #1a2b3c4d?"` also passes. The `shortcut:` comment documents that limit, but the bare-id case is not covered by it.

**Fix:** require the positive keyword for the requested decision as well:
```python
named = re.search(rf"#{re.escape(short)}(?![0-9a-f])", reply, re.IGNORECASE)
want, other = (_ACCEPT_WORDS, _REJECT_WORDS) if accept else (_REJECT_WORDS, _ACCEPT_WORDS)
return named is not None and want.search(reply) is not None and other.search(reply) is None
```
Add `("#1a2b3c4d", True, False)`, `("#1a2b3c4d", False, False)` and `("what is #1a2b3c4d?", False, False)` to `test_names_decision`.

### WR-02: Coverage inheritance on session switch races with the new asynchronous capture (EXTR-02)

**File:** `src/typedb_brain/hermes_plugin.py:715-725` (with `:1256-1277`, `:1481-1488`)
**Issue:** WR-07 moved capture to the extract thread, and WR-01 copies `self._spooled[parent]` at `on_session_switch` time. The two interact badly.
- `on_pre_compress` only queues a `_Capture`. The keys reach `_spooled[parent]` later, when the extract thread runs `_capture_now`.
- That thread is often busy in an LLM job (up to the 120 s timeout) or waiting up to 0.25 s in `_xqueue.get`.
- Compression then calls `on_session_switch(child, parent, reset=False)`. If the parent's capture has not run yet, `_inherit_coverage` copies an incomplete set. The ledger is only written by finished jobs, so it adds nothing.
- The child's later capture then sees the preserved head and tail as uncovered. They go to the LLM a second time, which is the original WR-01 symptom: re-billing and near-duplicate notes.
- The new test passes only because it waits for a finished extraction before switching, so the race is not covered.

**Fix:** resolve inheritance at capture time instead of at switch time. In `on_session_switch`, record `self._parent[c] = p` under `_cap_lock`, bounded like `_spooled`. In `_capture_now`, compute `done = covered(sid) | spooled(sid)`, then union `covered(parent) | spooled(parent)` when a parent is recorded, recursing a few levels because compression can chain. Captures are FIFO on one queue, so the parent's keys are always remembered before the child's capture runs. Add a test that blocks the extract thread behind a long LLM job, calls `on_pre_compress`, switches the session, and then asserts that the child's capture spools no job containing the tail keys.

### WR-03: `test_a_key_split_by_the_raw_tool_cut_never_reaches_the_spool` cannot fail

**File:** `tests/hermes_contract/test_extraction_hooks.py:474-485`
**Issue:** The key is placed at about `_TOOL_RAW - offset - len(secret)//2`, so near character 27,900 of the tool message. After filtering, `eligible_turns` stores only the first 1,998 characters of a tool message. The spooled body is therefore `"t" * 1998 + " …"` whether the filter, the margin or the raw cut is working or absent. The assertion `not any(secret[i:i+12] in body ...)` holds trivially, and `assert _TOOL_MARGIN >= 4096` only checks a constant. WR-06's promise that a key split by the raw cut never reaches the spool is not tested.

**Fix:**
- Test the property that can fail: put the key where it lands inside the stored 2 KB, with `tool = "t" * 1990 + secret + ...`.
- Or call `eligible_turns` on the output of `_rows` with `tool_cap` large, to prove the raw-cut fragment is masked.
- Or delete the test together with `_TOOL_MARGIN` (see IN-11) and keep only the cap test.

## Info

### Carried forward from iteration 1 (present at the commit reviewed)

- **IN-01** (`extraction/schema.py:320-324`). `learned_workflow` notes from tool-only evidence are live at once. This is design decision D-22, unchanged.
- **IN-02** (`extraction/pipeline.py:392-431`). After a mirror `remove`, re-adding the same line is ignored by the exact tier. Unchanged.
- **IN-03** (`extraction/spool.py`, `hermes_plugin.py`).
  - Orphan `.tmp` files are not cleaned.
  - Unreadable job files are never removed.
  - A job file stays when extraction is off.
  - A spool-creation failure is a log line only.
  - A failed spool write for a MEMORY.md change is lost to the mirror.

  The `failed/` directory is new and has no retention. It keeps filtered transcripts indefinitely, and no CLI or code can replay them. The comment in `Spool.quarantine` says "kept for inspection", and a reader may take that to mean there is a replay path.
- **IN-04.** `hermes_plugin.py:75` still imports the private `_VARS` from `infra.settings`. `core/tools.py:9` now imports the public `backed_by_user`, which is better, but `core` still depends on `extraction`.
- **IN-05** (`extraction/window.py:148-160`). One oversized turn still becomes one unbounded LLM request.
- **IN-06.** `_enqueue_write` still counts `dropped` and posts "turns are being dropped" for an extraction commit that stays spooled. `memory_remember` still answers `"status": "live"` before the write has run.
- **IN-07** (`extraction/window.py:136-144`). The `nth` drift in message keys is unchanged.
- **IN-08.** The `DROP_EMBEDDING` and HNSW garbage-collection question is still unverified, and paraphrases of retracted notes are still re-added.
- **IN-09** (`hermes_plugin.py:762-787`). `sync_turn` still runs `strip_fences` and `_session_key` outside any try. This is defensive only, because the host passes str.
- **IN-10** (`core/review.py:73-98`). Editing onto an already-rejected text still reports "edited".

### IN-11: `_TOOL_MARGIN` guards a state that cannot reach the store (necessity: impossible-state guard)

**Category:** necessity
**File:** `src/typedb_brain/hermes_plugin.py:103-107, 1221`
**Issue:** The 4 KB margin exists so that a key split by the raw tool cut never reaches the spool. The stored tool text is the first 1,998 characters of the cleaned message (`window.py:139-141`), and the raw cut sits at 27,904. A fragment at the cut can only be stored if filtering shrinks the text by more than 25 KB. Masks replace long tokens with shorter ones, but I know of no pattern that collapses 25 KB. This is judgment, not proof, so Info. The margin therefore adds nothing; a plain cut at `_TOOL_RAW` would do.
**Fix:** drop `_TOOL_MARGIN` and cut at `_TOOL_RAW`, or keep it and say in the comment that it covers filter shrinkage. WR-03 depends on this decision.

### IN-12: A job with a valid header and a corrupt body is re-queued every 30 s forever

**File:** `src/typedb_brain/hermes_plugin.py:1405-1414, 1428-1431`; `src/typedb_brain/extraction/worker.py:70-74`
**Issue:** `Spool.pending(project)` only checks the header line. If the body is corrupt, `load` returns None and `process` returns "missing" without adding the id to `attempted`. The idle rescan re-queues it every `_RESCAN_S`, and each cycle opens or reuses the extract backend and runs `pending_count` through `_refresh_pending`. A mirror job whose embedder keeps raising behaves the same way: `Retry` returns "deferred" with no `attempted` entry. Nothing is lost, but the churn never ends and nothing surfaces it.
**Fix:** add `"missing"` and the mirror `Retry` result to `_attempted`, or quarantine files that fail to load.

### IN-13: The shutdown capture drain has no time budget

**File:** `src/typedb_brain/hermes_plugin.py:1509`
**Issue:** `shutdown` budgets the writer (1.5 s), the extract join (1 s) and the writer join (2 s). It then calls `_drain_captures()` with no limit. Up to 8 queued captures, each up to 512 KiB through the egress redactor and the spool, run on the shutdown thread. If the extract thread is hung in an LLM call, this is the only drain, and it can exceed every other shutdown bound.
**Fix:** check a monotonic deadline between items, for example 2 s. Leave the rest queued, since `_hooks_ready` is still true and the next session recaptures from history.

### IN-14: The cached pending count is only refreshed by the warm-up and the extract thread

**File:** `src/typedb_brain/hermes_plugin.py:592-597, 676`
**Issue:** In a long-lived gateway, a chat accept or reject, or `brain review` in another process, does not update `_pending` until the next extraction job. The once-per-session nudge can then report candidates that were already decided. Cosmetic.
**Fix:** call `_refresh_pending` from the writer after a "review" item succeeds. Alternatively, accept the staleness and say so in the nudge wording.

---

_Reviewed: 2026-12-15_
_Reviewer: Claude (gsd-code-reviewer)_
_Depth: standard_
