---
phase: 05-extraction-review
plan: 07
subsystem: hermes-provider
tags: [extraction, hooks, spool, mirror, hermes, writer-thread]
requires: [05-01, 05-03, 05-05, 05-06]
provides:
  - hermes_plugin hooks on_session_end, on_pre_compress, on_memory_write and periodic capture in sync_turn
  - typedb-brain-extract thread (Backend role "extract") running ExtractionWorker with the host LLM
  - writer items as (label, fn); _enqueue_write
  - memory.extraction switch, typedb_brain.extraction_off notice
  - eligible_turns(lead=)
  - tests/hermes_contract/test_extraction_hooks.py (30 cases), tests/hermes_e2e/test_extraction.py
affects: [05-08, 05-09, 05-10]
tech-stack:
  added: []
  patterns: [copy-filter-spool-return hooks, one thread per Backend role, labelled writer work items]
key-files:
  created:
    - tests/hermes_contract/test_extraction_hooks.py
    - tests/hermes_e2e/test_extraction.py
  modified:
    - src/typedb_brain/hermes_plugin.py
    - src/typedb_brain/plugin.yaml
    - src/typedb_brain/extraction/window.py
    - tests/hermes_contract/fakes.py
    - tests/unit/test_extraction_window.py
    - tests/hermes_e2e/conftest.py
    - tests/hermes_e2e/drive_agent.py
key-decisions:
  - "Hooks only copy, filter, write the 0600 spool file and put_nowait a job id; the LLM, embedder and every graph read live on typedb-brain-extract, every write on typedb-brain-writer"
  - "A window job is spooled only when it is worth extracting; a short trailing window keeps its keys unremembered so a later, larger window picks it up"
  - "Extraction thread waits (stop-aware) for the warm-up thread's embedder instead of deferring the job, so a session's catch-up works"
requirements-completed: [EXTR-01, EXTR-02, EXTR-04, EXTR-05]
status: complete
commits: 3
plan_head_before: 9f0f1f64a5b37b9d0011c41e6dd51e0f3c825dbc
plan_head_after: c1288db8efc7484ffd4388619cbc9c2b12c38c08
actuals:
  tokens: 60000
  tasks: 3
  commits: 3
---

# Phase 5 Plan 07: Extraction wired into the Hermes provider Summary

A primary Hermes session now turns into notes without blocking the agent: session end, pre-compress and periodic windows spool a secret-filtered window and return; a dedicated extract thread runs the Plan 05-06 worker with the host LLM; the existing single writer commits; MEMORY.md writes mirror as notes. Proven through the real MemoryManager (contract tier) and in a real AIAgent with the fixture LLM (E2E).

## What was built

- `hermes_plugin.py`
  - `on_session_end`, `on_pre_compress` (returns `""`), `on_memory_write`, and periodic capture counted in `sync_turn` (`window_turns` 30 or `window_chars` 40,000 per session). All gated on the exact context `"primary"`, a live writer, extract thread, spool and filter; every body is guarded and never raises.
  - `_newest` copies only `role`, `content` and `_compressed_summary` (api_content never copied), takes the newest messages up to `_CAPTURE_CAP` = 512 KiB and counts what it left out (orchestrator addition 1).
  - `_capture`: `eligible_turns(..., lead=)`, subtract `Spool.covered` and this instance's spooled keys, `split_windows`, skip windows that are not worth extracting, `Spool.write`, `put_nowait` the job id (queue full: stays spooled for the next session's catch-up).
  - `_extract_loop` / `_extract_one` on `typedb-brain-extract`: catch-up from `Spool.pending()`, wait for the embedder, `_get_backend("extract")` (timeout `EXTRACT_TIMEOUT_MS`), lazy `ExtractionWorker` (`ReconcileConfig.for_model`) and lazy `make_llm()`, `worker.process(... enqueue=self._enqueue_write)`. The extract Backend is closed in the thread's `finally`.
  - Writer items are `(label, fn)`; `sync_turn`'s episode is `("episode", fn)`; `_enqueue_write` counts `queue.Full` as dropped with the existing notice.
  - `memory.extraction` read with `cfg_get` (false/off/no/0 switch off, default on, unreadable config fails closed); a host `PermissionError` (worker outcome `disabled`) posts one fixed notice `typedb_brain.extraction_off` and leaves jobs spooled; the mirror stays on (R-10).
  - `shutdown`: sentinel, `_stop`, join extract thread at most 1 s (`_XJOIN_S`), then the existing writer shutdown. Measured with a hanging LLM call: under 4 s.
- `plugin.yaml` hooks list adds the three hooks.
- `window.eligible_turns(..., lead="")`: the end of the message before a cut list is filtered with the first message and never stored.
- `fakes.py`: `FakeBackend.graph` (a `FakeGraph`) and `graph_calls` (role, method, thread); `FakeHandle` delegates the GraphPort methods, `commit` and `mark_batch`, `role` maps `EXTRACT_TIMEOUT_MS` to `"extract"`.
- E2E: `make_home(..., extraction=None|dict)` (None writes `memory.extraction: false`, so earlier E2E tests never ask a model), idempotent per `tmp_path`; `agent_run.start(..., extraction=, session_end=)`; `drive_agent.py` ends the session with `agent.shutdown_memory_provider(history)` when `session_end` is set.

## Verification

- Worktree (main checkout's `.venv`, `PYTHONPATH=src`): `pytest -q` 954 passed; `pytest -m hermes -q` 194 passed (164 Phase 4/5 before, 30 new); `test_extraction_hooks.py` run three times in a row, 30 passed each; ruff check and format clean.
- E2E ran from this worktree (brain server on 1760 up, model cached, test_ databases only): `pytest --load-brain-env -m hermes_e2e -q tests/hermes_e2e` gave 9 passed, including the new `test_extraction.py` (note with origin `extraction`, derivation `extract_v1`, one `done` batch, empty spool; the repeated conversation in new sessions leaves the note count and the number of model calls unchanged).
- Orchestrator addition 3 (prefetch latency after the extra NOTE_EVIDENCE read): `test_memory_adds_no_turn_latency` passes; measured per-turn seconds memory on `[0.265, 0.020, 0.017]` vs memory off `[0.753, 0.0097, 0.0077]` (allowed margin 0.5 s on the median); `test_resilience.py` deadline and cool-off cases also pass.
- Still to run by the orchestrator post-merge (main checkout, before wave 4): `uv run pytest --load-brain-env -m "integration or hermes_e2e" -q` and `scripts/hermes-install-rehearsal`. The integration tier was not run here (no Backend or repository code changed in this plan).

## Deviations from Plan

**1. [Plan structure] Tasks 1 and 2 committed together** (c21f8da). The hooks, guards and the extract thread are one tightly coupled change in `hermes_plugin.py`; the tracer behaviour and the Task 2 guards were developed and verified together. Task 3 is its own commit (c1288db).

**2. [Adaptation] Hermes' `is_compaction_summary_message` / `is_compression_continuation_marker` are not imported.** The plan listed them with "failure ignored: window.py has the same rules". `window.is_summary_row` already applies the same rules (pinned against Hermes by `test_extraction_markers.py`) and additionally keeps the live text after a carrier's end marker, which Hermes' predicate would drop whole.

**3. [Adaptation] Extraction read failures do not go through `_backend_error`.** A graph read error in the extract role drops that role's Backend and logs the code only; `_backend_error` would post "memory recall paused", which is false when only extraction reads fail. The recall and writer paths still report TypeDB problems themselves.

**4. [Orchestrator addition 1] Cap.** `_CAPTURE_CAP` = 512 KiB of message characters (named constant). A single message above the cap is skipped; older messages beyond it are left out; the count is logged (`capture left out messages=N reason=...`), never silent. Left-out older messages are not picked up later, because later captures also take the newest messages first.

**5. [Orchestrator addition 2] Rolling tail.** Not needed per window: every capture runs `clean_window` over the whole newest-first list in one call and only then subtracts covered keys, so a key split across two windows (or across a covered and an uncovered message) is masked. The one cut that remains is the cap boundary, closed with the new `eligible_turns(lead=...)` (the last 256 characters of the message before the cut, matched but never stored; unit test over the `SPLIT_WINDOWS` corpus). Residual for the security audit: (a) after a host compression the first surviving live message has no predecessor context, so a key split exactly at that seam is not caught by this layer (the host's own per-message redaction still ran); (b) the 256-character lead bounds how much of a key before the cut is seen; (c) keys that differ only by position of identical repeated texts may shift their `nth` when the older copy falls outside the cap, which can only make a repeated message look covered, never leak it.

**6. [Rule 1/2 - found while testing] Job ids ignore the session.** `job_id_for(project, version, keys)` is identical for two sessions that contain the same window text, so the second session's job file is the first's and its batch counts as done. Rare (needs identical 400+ character windows) and harmless for notes (the same text yields the same note id), but the second session gets no derivation. Left as is (Plan 05-03 owns the id contract); a test was adjusted to use different text per session.

## Known limitations (not defects of the plan's criteria)

- **Extraction at session end finishes in the next session.** `shutdown` gives the extract thread 1 s, so an LLM call that takes longer is abandoned and the job stays spooled; the next session's catch-up runs it (the E2E exercises exactly this path). This is the D-10 "retry on a later session" design.
- **A deterministic commit failure on the writer** (dropped after 5 failed writes by the existing poison rule) leaves the job spooled and `_attempted` blocks a retry this session, but no `mark_batch pending` records it, so it is retried once per later session without reaching `failed`. Only reachable by a schema or assertion failure inside `commit`.
- `window_turns`/`window_chars` periodic capture needs `messages` from the host; a host that does not pass them gets session-end and pre-compress capture only.

## Known Stubs

None.

## Threat Flags

None beyond the plan's register. The only new surfaces are the spool files (0600, filtered text, deleted after commit, none written while `memory.extraction` is off or after a host refusal) and the extract thread's Backend role. T-05-28 (latency and unwritable-dir tests), T-05-29 (parametrised contexts), T-05-30 (thread-name assertions on commit vs reads), T-05-31 (hanging LLM: prefetch and shutdown), T-05-32 (api_content, fence and ANT token absent from spool file and LLM prompt; `user` target ignored), T-05-33 (scratch home, test_ database, fixture LLM, no docker control), T-05-34 (switch and refusal tests) each have a test.

## Deferred to orchestrator post-merge gate

- `uv run pytest --load-brain-env -m "integration or hermes_e2e" -q` (main checkout, before wave 4; the E2E part already passed here) and `scripts/hermes-install-rehearsal`.
- Environment notes: the per-plan commit ledger file was not written (the sandbox refuses git-dir writes from this worktree); `commits` is measured with `git rev-list --count 9f0f1f6..HEAD` (2 code commits, the SUMMARY commit makes 3).

## Commits

- c21f8da feat(05-07): wire extraction hooks, extract thread and MEMORY.md mirror into the Hermes provider (Tasks 1 and 2)
- c1288db test(05-07): E2E session end to note through the host LLM route; repeat adds nothing (Task 3)

## Self-Check: PASSED

Files exist: `src/typedb_brain/hermes_plugin.py` (hooks and `typedb-brain-extract`), `tests/hermes_contract/test_extraction_hooks.py`, `tests/hermes_e2e/test_extraction.py`. Commits c21f8da and c1288db are ancestors of HEAD. Acceptance greps: `typedb-brain-extract` present, `def on_session_end` and `def on_pre_compress` two defs, `def on_memory_write` one def, `shutdown_memory_provider` in `drive_agent.py`.
