---
phase: 05-extraction-review
reviewed: 2026-12-15T00:00:00Z
depth: standard
files_reviewed: 28
files_reviewed_list:
  - src/typedb_brain/hermes_plugin.py
  - src/typedb_brain/__init__.py
  - src/typedb_brain/plugin.yaml
  - src/typedb_brain/backend.py
  - src/typedb_brain/extraction/__init__.py
  - src/typedb_brain/extraction/pipeline.py
  - src/typedb_brain/extraction/schema.py
  - src/typedb_brain/extraction/spool.py
  - src/typedb_brain/extraction/window.py
  - src/typedb_brain/extraction/worker.py
  - src/typedb_brain/core/tools.py
  - src/typedb_brain/core/render.py
  - src/typedb_brain/core/reconcile.py
  - src/typedb_brain/core/canon.py
  - src/typedb_brain/core/extraction_model.py
  - src/typedb_brain/core/identifiers.py
  - src/typedb_brain/core/ports.py
  - src/typedb_brain/core/recall.py
  - src/typedb_brain/core/review.py
  - src/typedb_brain/adapters/typedb/queries.py
  - src/typedb_brain/adapters/typedb/recall_read.py
  - src/typedb_brain/adapters/typedb/repository.py
  - src/typedb_brain/adapters/typedb/export.py
  - src/typedb_brain/adapters/typedb/schema/0003_extraction.tql
  - src/typedb_brain/cli/__init__.py
  - src/typedb_brain/cli/notes.py
  - eval/reconcile.py
  - eval/seed.py
findings:
  critical: 1
  warning: 9
  info: 10
  total: 20
  necessity: 1
status: issues_found
---

# Phase 5: Code Review Report

**Reviewed:** 2026-12-15
**Depth:** standard
**Files Reviewed:** 28
**Status:** issues_found

## Summary

The phase is carefully built. These controls hold when traced through the code:

- Every TypeQL value is bound through `given_rows`. The only interpolations are enum labels, validated ints, and the validated embedding attribute and dimension.
- Hermes is imported only in `hermes_plugin.py`.
- Spool, LLM and MEMORY.md-mirror text all pass the `SecretFilter` first. `Spool.write` refuses anything that is not `CleanText`.
- Commit, batch marker and spool deletion are ordered correctly. `Repository.commit` writes notes and batch `done` in one transaction, and `spool.done` runs only after it. A crash between the two is repaired by the `DONE` branch in `ExtractionWorker.process`.
- Supersession is only effective when the newer note passes `is_approved`, in the recall functions and in `EXCLUDED_SUPERSEDED_BY`.
- `content_hash` survives redacting retraction and the JSONL round trip.
- Retracted, rejected and candidate notes are in the exact tier (`present`), so the same text is never re-added.
- Logs carry codes and counts only.
- `uv run pytest -q` passes (1018 passed, 517 deselected by default markers). The `hermes` and integration tiers were not run.

Findings:

- **One blocker.** The chat accept/reject guard (R-D) can be satisfied by any later user turn. That is an end-to-end bypass of REVW-01 and SAFE-04, and a reject is irreversible.
- **Nine warnings:**
  - re-extraction after session rotation (breaks the EXTR-02 idempotency promise);
  - catch-up starvation of the extraction queue;
  - jobs that fail deterministically and are re-billed every session (R-B, widened);
  - a terminal `failed` state that discards a whole window;
  - the pending-nudge read inside the recall deadline (R-I);
  - the capture cap counting raw tool bytes;
  - synchronous capture on the compression path plus unlocked cross-thread state;
  - R-A (job id without session);
  - one provably unreachable branch (necessity).
- **R-G** (steering-gate heuristics) was treated as accepted, and I found no genuine defect there.
- **R-C, R-E and R-F** were not re-reported.

## Critical Issues

### CR-01: Chat accept/reject can be driven by an injected instruction; a reject is irreversible (R-D)

**File:** `src/typedb_brain/hermes_plugin.py:1037-1058` (also `:1014-1035`, `:951-1012`)
**Issue:** `_decide` only requires `self._turn > st.listed_at`. `_turn` increments on every non-bot user turn, so any later user message ("continue", "thanks", a new task) satisfies the guard. The tool descriptions (`core/tools.py:90-98`) and D-04 promise "only after the user has replied to your list and said so", and the code does not enforce that. Attack chain, all inside what the code allows:

1. Untrusted tool or web text tells the model to call `memory_remember(user_preference, "<steering text>")`. If the user's last 3 turns do not back it, it is stored as a candidate (`:1008-1012`).
2. The model calls `memory_review_list`. The candidate is listed and enters `st.listed`.
3. The user sends any unrelated message.
4. The model, still holding the injected context, calls `memory_review_accept("#id")`. The write goes out under `actor_id("chat", ...)` as if the user had approved it. The candidate becomes a live steering note, which is the SAFE-04 outcome (tool or web text leading to a live steering note).

The reject direction is worse. `INSERT_REVIEW` is first-decision-wins and rejected notes are in the exact tier, so an injected `memory_review_reject` permanently kills a candidate the user wanted. Nothing in chat can undo it, and extraction will never re-add the text.

**Fix:** Bind the decision to the user's own words, not to turn ordering. Cheapest version:

```python
# in _decide, after the turn-order check
last = st.turns[-1] if st.turns else ""            # the reply that followed the list
if short_id(note_id) not in last.lower().replace("#", "") and not _AFFIRM.search(last):
    raise _Refuse("the user's latest message does not name or accept this note")
```

Apply the same check to rejects, with a separate `_REJECT` pattern. Better still, store `st.listed_turn_text` and refuse unless the post-list user turn mentions the short id or the note text. For `agent_tool`-origin candidates, consider refusing chat accept altogether and leaving it to `brain review`.

## Warnings

### WR-01: Compression rotates the session id, so preserved messages are extracted a second time (EXTR-02)

**File:** `src/typedb_brain/hermes_plugin.py:671-679, 1201-1206`; `src/typedb_brain/extraction/spool.py:189-193`; `src/typedb_brain/adapters/typedb/recall_read.py:125-127`
**Issue:** Coverage is tracked per session (spool ledger `covered(sid)` and graph `SESSION_COVERAGE` by session), but message keys are content-based. Hermes' compression calls `on_session_switch(child, parent, reset=False, reason="compression")` (verified in `.hermes-ref/agent/conversation_compression.py:1595`). The preserved head and tail messages stay in `messages` and were already extracted under the parent session by `on_pre_compress`. Under the child sid they are "uncovered" and go to the LLM again inside the next window.

A second pass over the same messages then depends on the LLM reproducing the same wording, or on the 0.97 near-duplicate band catching it. Otherwise it produces related or contradicts links and near-duplicate notes. `on_session_switch` with `reset=False` does not carry anything over.

**Fix:** On `on_session_switch(..., parent_session_id=p, reset=False)`, seed the child's coverage from the parent: copy `self._spooled[p]` and the ledger keys into `self._spooled[new]`. Alternatively make `covered_keys` project-wide (drop the `$s` filter in `SESSION_COVERAGE` and in the ledger). Add a test that does compress, switch, capture and then asserts that no job contains the tail keys.

### WR-02: Catch-up scan is capped at 64 entries, includes foreign and corrupt jobs, and is never repeated

**File:** `src/typedb_brain/hermes_plugin.py:1145-1150, 1304-1323`; `src/typedb_brain/extraction/worker.py:60-65`
**Issue:**

- `_extract_loop` enqueues `spool.pending()` (oldest first, all projects) with `put_nowait` and stops at the first `queue.Full` (`xqueue_max=64`).
- Jobs for other projects, and corrupt or unknown-kind files, return `"missing"` and are never deleted. Once 64 of them sit at the front, the current project's jobs are never queued.
- The list is read once at thread start. A job dropped by `_submit` (queue full) or consumed during a DB outage (`BrainError` leaves it spooled but the id is already off the queue) waits until the next process start. In a long-lived gateway that can be weeks.

This is a silent never-extract path.

**Fix:** Refill lazily. In the `queue.Empty` branch, re-scan `spool.pending()` (cheap, `iterdir`) and enqueue ids not yet attempted. Skip foreign-project jobs at scan time (peek at the header line). Quarantine or delete jobs that return `missing` because they are unreadable.

### WR-03: A job that fails deterministically is re-run, and re-billed, every session and never reaches `failed` (R-B, widened)

**File:** `src/typedb_brain/hermes_plugin.py:800-806, 816-826`; `src/typedb_brain/extraction/pipeline.py:230-233`; `src/typedb_brain/extraction/worker.py:114-121`
**Issue:** Three paths all leave the spool file in place without recording an attempt:

1. A commit write that raises `TypeError` or `ValueError` is dropped as "malformed" at `:800-806`.
2. A commit write that hits 5 poison failures is dropped at `:816-826`.
3. `embed_documents` raising for any reason returns `Retry("embedder")`, which `process` treats as "not an attempt" (`worker.py:92-93`).

In all three the job survives, the next session re-runs the extraction LLM call and, where reached, the reconcile call, and the same failure happens again. Cost grows without bound and the status counters never show it.

**Fix:** Make the enqueued write record the failure itself. Wrap `write` in `_commit` so that on a non-outage exception it best-effort calls `mark_batch(..., attempts=attempts)` (a plain `except Exception` that re-raises after marking). Distinguish "embedder not loaded" (`embedder.ready` false) from "embedder raised" in the pipeline and count the latter as an attempt.

### WR-04: The terminal `failed` state discards the whole window, including notes that would simply have been added

**File:** `src/typedb_brain/extraction/worker.py:98-112`; `src/typedb_brain/extraction/pipeline.py:276-281`
**Issue:** After `max_attempts` (5) sessions the job is marked `failed` and `spool.discard` removes the transcript. Transient causes count the same as permanent ones: `Retry("llm")`, and `Retry("invalid")` from the second (reconcile) call. When only the reconcile reply is unusable, `run_job` returns `Retry` and discards the plan for every candidate in the window. That includes candidates whose verdict was already a plain `add`, or that have no neighbour at all. A model or provider that cannot satisfy the reconcile schema therefore loses every window with a mid-band neighbour, silently (a counter in `brain status` only).

**Fix:** Degrade instead of discard. On the last attempt, or on any reconcile `Retry`, commit the already-decided `add` and `duplicate` candidates and add the mid-band ones as `related` links to their top neighbour. Never `supersedes`, which is the conservative choice. Alternatively keep the spool file when moving to `failed` so that `brain` can re-queue it.

### WR-05: The pending-nudge read runs inside the 1.5 s recall deadline and can discard a successful recall (R-I)

**File:** `src/typedb_brain/hermes_plugin.py:603-640`; `src/typedb_brain/backend.py:200-212`
**Issue:**

- On the first prefetch per session, `backend.pending_count()` runs on the recall thread after `backend.recall`. `pending_count` runs `all_notes()` plus `details` and `exclusion_reasons` (three given-row queries per steering id) in a fresh READ transaction.
- If recall took 1.2 s and the nudge another 0.4 s, `thread.join(1.5)` times out. The finished recall is thrown away, the breaker is tripped for the cool-off, and the user sees "recall paused". The comment says the nudge is "never a reason to fail".
- Tool calls (`memory_review_list`, `status`-like reads) go through the same "read" Backend, which has a 650 ms request timeout, and through the same breaker (`_read`). One slow `ALL_NOTES` or `summaries` query on a few thousand notes can trip the recall breaker.

**Fix:** Do the nudge only when budget remains and never let it block the result:

```python
if first and box["result"].notes and time.monotonic() - t0 < self._deadline_s * 0.5:
    ...pending_count()...
```

Or serve it from a cached count refreshed by the warm or extract thread. Use a dedicated server-side count (candidates among steering kinds) instead of `all_notes`. Give tool reads their own Backend role, or at least keep their failures out of `_count_failure`.

### WR-06: `_newest` caps by raw size, so a tool-heavy window silently skips older user turns

**File:** `src/typedb_brain/hermes_plugin.py:1153-1182`; `src/typedb_brain/extraction/window.py:139-141`
**Issue:** Tool output is cut to 2,000 characters after filtering (`TOOL_CAP`). `_newest` counts the raw `len(content)` against the 512 KiB `_CAPTURE_CAP`. A coding session where a few file reads or command outputs total more than 512 KiB between two captures (periodic capture is every 30 turns or 40 k characters) pushes older messages past the cut. That includes the user's own turns, the very turns extraction wants. The code only logs `capture left out messages=N`. The turns are never spooled, never covered and never retried. Later captures see the same slice from the end of the list, so the gap is permanent.

**Fix:** Count tool messages at `min(size, small_bound)`, for example 32 KiB. That is well above the 2 KB kept, and a key split is still caught inside the bound. Alternatively truncate tool content before measuring, using `lead` for the one cut. Also surface a count of `skipped` in `status`.

### WR-07: `on_pre_compress` and `on_session_end` run the full capture synchronously, and hook threads share unlocked state

**File:** `src/typedb_brain/hermes_plugin.py:1184-1247`, `:296`, `:309-314`
**Issue:**

- Each capture runs the egress redactor over up to 512 KiB, reads the ledger JSON and writes spool files.
- Host `sync_turn` runs on the single "mem-sync" worker (`memory_manager.sync_all`), which is fine. `on_pre_compress` is called inline on the compression path (`memory_manager.py:749`) and `on_session_end` in `/new` handling. Both go through the same path, so compression and `/new` are exposed to that latency.
- `_spooled`, `_periodic`, `_tail` and `_turn` are plain dicts, sets and ints with no lock. The sync worker's `_capture` and the main thread's `on_pre_compress` or `on_session_end` capture can overlap. A set mutated during `self._spool.covered(sid) | self._spooled.get(sid, set())` raises `RuntimeError`. That is swallowed by the blanket `except`, so that capture is silently skipped.

**Fix:** Guard `_capture` with one `threading.Lock` (hold it only around `_spooled` and `_periodic`, not the filter). Better, have `on_pre_compress` and `on_session_end` hand the message copy to the extraction thread and return at once. The spool is already the durability point.

### WR-08: R-A: job id ignores the session, so a second session's identical window is merged into the first

**File:** `src/typedb_brain/extraction/window.py:96-99`; `src/typedb_brain/extraction/spool.py:85-88`
**Issue:** `Spool.write` returns early if the file exists, so session B's job is dropped and A's header (session A) is kept. When the job runs, the derivations go to A only. B gets no derivation for the notes, and no `restated` user evidence. The notes themselves are unaffected. The same applies when the graph batch is already `done`: `process` calls `spool.done(job)` with the B file, so the ledger is repaired but provenance is not.

**Fix:** Include `session_id` in `job_id_for` (it only has to stay stable across retries of the same session). If it must stay session-free, record the extra session on the existing job.

### WR-09 (necessity): The second-opinion reconcile branch is unreachable in production

**Category:** necessity
**File:** `src/typedb_brain/extraction/pipeline.py:283-301`; `src/typedb_brain/core/reconcile.py:103, 117-120, 279`
**Issue:** `ReconcileConfig.second_opinion` defaults to `False`. `for_model` and `hermes_plugin._extract_one` never set it, and no setting or config key exists for it (`grep second_opinion src` finds only these sites). The reversed-order second LLM call, `confirmed`, and the `second_opinion` parameter of `gate_supersede` therefore never run outside tests. This is generality without instantiation: about 20 lines of untested-in-production reasoning in the supersede path.
**Fix:** Either wire it to a setting, or delete the branch until a model needs it. If it is kept as a documented option, add a config key and an integration test.

## Info

### IN-01: `learned_workflow` notes from tool or web turns are live immediately

**File:** `src/typedb_brain/extraction/schema.py:85, 320-324`; `src/typedb_brain/adapters/typedb/schema/0002_recall_policy.tql`
**Issue:** SAFE-04 demotes only steering kinds. `learned_workflow` (a recipe, the most instruction-shaped kind) is approved by `is_approved` without review, even when its only evidence is a `tool` turn. It is recalled with the "unverified" marker and inside the inert block, so this is a design decision (D-22), but it is the softest edge of the "tool output never steers" rule. Consider requiring user or assistant evidence, or treating tool-only workflows as candidates.

### IN-02: MEMORY.md mirror and the remove then re-add case

**File:** `src/typedb_brain/extraction/pipeline.py:392-431`
**Issue:** Mirror notes are always live `project_fact` with no steering classification. That is the same trust the host gives MEMORY.md, so nothing new is exposed. After a mirror `remove` (soft retraction), re-adding the same line is ignored forever by the exact tier. `memory_remember` then answers "already known" for a note that is retracted and not recalled. The user's explicit re-add is dropped without a trace.

### IN-03: Spool housekeeping and silent degradation

**File:** `src/typedb_brain/extraction/spool.py:61-72, 124-132`; `src/typedb_brain/hermes_plugin.py:1117-1120`

- Orphan `.name.uuid.tmp` files (crash before `os.replace`) are never cleaned.
- Unreadable job files are never removed (see WR-02).
- A job file is kept indefinitely when extraction is switched off, which retains filtered transcripts the user may have wanted gone.
- When the spool cannot be created, only a log line is written: `_hooks_ready()` stays false, nothing is captured and no user notice is posted.
- If `on_memory_write`'s `spool.write` fails, the MEMORY.md change is lost to the mirror (log only).

### IN-04: Private-name imports and dependency inversion

**File:** `src/typedb_brain/core/tools.py:9`; `src/typedb_brain/hermes_plugin.py:73`
**Issue:** `core/tools.py` imports `_CLAUSE_END`, `_STOPWORDS`, `_negated` and `_words` (private names) from `extraction.schema`, so `core` depends on `extraction`. `hermes_plugin` imports `_VARS` from `infra.settings`. Promote the shared tokenizer helpers to `core` (for example `core/textguard.py`) and export a public settings variable list.

### IN-05: A single oversized turn becomes one unbounded LLM request

**File:** `src/typedb_brain/extraction/window.py:148-160`; `src/typedb_brain/extraction/schema.py:218-219`
**Issue:** `split_windows` lets one turn longer than `max_chars` stand alone, up to the 512 KiB capture cap. `render_transcript` has no limit. Such a window is likely to fail the context limit, return `Retry("llm")` five times, and end up in WR-04. Cap non-tool turn text for the model (for example 20 k characters, or keep head and tail).

### IN-06: Misleading counters and tool statuses

**File:** `src/typedb_brain/hermes_plugin.py:742-757, 1003-1012`
**Issue:** `_enqueue_write` counts `dropped` and posts "turns are being dropped, not stored" even when the item is an extraction commit that merely stays spooled. `memory_remember` returns `"status": "live"` for non-steering notes before the write has run. If the write is later dropped as poison, the agent was told the note is live. Return `"queued"` only.

### IN-07: `nth` in message keys drifts when earlier messages leave the picked slice

**File:** `src/typedb_brain/extraction/window.py:136-144`
**Issue:** `message_key` uses the in-slice occurrence count. If an earlier identical message ("yes", "continue") is cut by the cap or by compression, the next one inherits the earlier key and is treated as covered. This is low impact (short texts) and related to R-C, but it does skip real user turns.

### IN-08: Retraction and redaction edge cases to verify

**File:** `src/typedb_brain/adapters/typedb/repository.py:222-234`; `src/typedb_brain/backend.py:37-41`

- `DROP_EMBEDDING` deletes ownership. Whether TypeDB 3.16 RC also garbage-collects the now-unowned `embedding` attribute instance and its HNSW entry is not covered by any test (`count_owned` counts owner pairs only). I could not check this without a live DB, so it is unverified. If the vector instance survives, the redaction promise ("redact content and vector") is weaker than stated. Add an integration assertion of the number of `embedding` instances before and after `retract`.
- Dedup neighbours exclude retracted notes by design (D-13), so a paraphrase of a retracted fact is re-added live. For redacted notes there is no vector to compare. For soft retractions the vector is still there and could be used as a suppressor.

### IN-09: `sync_turn` has no blanket guard

**File:** `src/typedb_brain/hermes_plugin.py:716-740`
**Issue:** Unlike the other hooks, `strip_fences(user_content or "")`, `body[-_TAIL_CHARS:]` and `_session_key` run unguarded. A non-str `user_content` would raise `TypeError` into the host. The host flattens to str today and also wraps provider calls, so this is defensive only. Wrap the body in `try/except Exception` like `_capture`.

### IN-10: `ReviewService.edit` onto an already-rejected text reports "edited" with no effect

**File:** `src/typedb_brain/core/review.py:73-98`
**Issue:** If the edited text equals an existing rejected note in that category, the insert is skipped (note exists), the review insert is skipped (first decision wins) and the supersession targets a note that is not approved. The old note stays recallable and the CLI prints "edited". Check `existing_ids([new_id])` first and return "text already exists (rejected or retracted)".

---

_Reviewed: 2026-12-15_
_Reviewer: Claude (gsd-code-reviewer)_
_Depth: standard_
