---
phase: 04-hermes-plugin-read-path
plan: 03
subsystem: hermes-plugin
tags: [hermes, memory-provider, prefetch, circuit-breaker, recall, contract-tests]
requires:
  - phase: 04-01
    provides: provider skeleton, availability, hermes contract tier
  - phase: 04-02
    provides: render_recall, Breaker, Backend
provides:
  - TypeDBBrainProvider.prefetch with own deadline thread, in-flight guard and breaker (RECL-01, PLUG-03)
  - recall_status, queue_prefetch no-op, on_session_switch, per-session injected-id sets (R-2, D-07, D-10)
  - background warm-up that loads the cached model and doubles as the once-per-cool-off retry of an absent database (D-06, R-1)
  - once-per-episode degradation notices through notice_callback (D-14)
  - FakeBackend, backend_factory, join_warmup test fakes
affects: [04-04, 04-07, 04-08]
actuals:
  tokens: 21000
  tasks: 2
  commits: 2
plan_head_before: 14e08852ba9b5ee5cc9227572123b14482cb3be1
plan_head_after: 17d4793b9858dd965fc1352a0c4e5879c6769c4d
tech-stack:
  added: []
  patterns:
    - "recall in its own spawn_context_thread; a Lock acquired non-blocking is the in-flight guard; the thread itself drops its Backend and posts the notice, so an abandoned recall that fails late still cleans up"
    - "config errors (ProjectMissing, SchemaMismatch, EmbeddingMismatch) trip the breaker at once, so exactly one retry runs per cool-off window"
key-files:
  created:
    - tests/hermes_contract/fakes.py
    - tests/hermes_contract/test_prefetch.py
    - tests/hermes_contract/test_sanitize_parity.py
  modified:
    - src/typedb_brain/hermes_plugin.py
    - src/typedb_brain/adapters/typedb/errors.py
key-decisions:
  - "Notice helper is _post_notice, because 04-01 already stores the callback in self._notice"
  - "In-flight guard is a non-blocking Lock, not an Event: acquire is an atomic test-and-set"
  - "A load that finds no cached model does not count as a failure; the next prefetch restarts the warm-up (04-07 adds the download)"
  - "Failure notices are posted on the first failure, cleared on any successful recall or load"
requirements-completed: [RECL-01, PLUG-03, SAFE-03, PLUG-05, PLUG-04]
coverage:
  - id: D1
    description: "A real MemoryManager gets the inert recall block; status reflects only the last prefetch; notes are not re-injected within a session (64 sessions tracked, oldest evicted); the host's sanitizer leaves the block untouched"
    requirement: RECL-01
    verification:
      - kind: integration
        ref: "uv run pytest -m hermes tests/hermes_contract/test_prefetch.py tests/hermes_contract/test_sanitize_parity.py"
        status: pass
    human_judgment: false
  - id: D2
    description: "A hung, slow, stopped or failing backend or embedder returns '' without raising: one stall of at most deadline_s per cool-off window, no thread pile-up, one probe after the cool-off, Backend dropped and reopened"
    requirement: PLUG-03
    verification:
      - kind: integration
        ref: "tests/hermes_contract/test_prefetch.py (hang, bounded stall, abandoned recall, seven exception classes)"
        status: pass
    human_judgment: false
  - id: D3
    description: "Queries pass SecretFilter (local plus redact_for_egress urls=True) before the backend; notices and logs carry fixed text or codes only, once per outage"
    requirement: SAFE-03
    verification:
      - kind: integration
        ref: "tests/hermes_contract/test_prefetch.py (query cleaned, refused query, notice cases)"
        status: pass
    human_judgment: false
  - id: D4
    description: "initialize starts no I/O on the calling thread; exactly primary and cron start the load-only warm-up; model dir from TYPEDB_BRAIN_MODEL_DIR else the default; absent database retried once per cool-off, never created"
    requirement: PLUG-05
    verification:
      - kind: integration
        ref: "tests/hermes_contract/test_prefetch.py (warm-up contexts, model dir, absent database, not-ready restart)"
        status: pass
    human_judgment: false
duration: 40min
completed: 2026-12-15
status: complete
---

# Phase 4 Plan 03: Prefetch read path Summary

**prefetch runs the Phase 3 recall through the Backend in a 1.5 s deadline thread behind an in-flight guard and breaker, returns the inert block through Hermes' real MemoryManager, and returns "" on every failure with at most one stall per cool-off window.**

## Accomplishments

- `prefetch`: blank query, not-ready embedder (D-06), SecretFilter, in-flight guard, breaker, then recall in `typedb-brain-recall`; a deadline miss trips the breaker and leaves the thread to finish and release the guard itself.
- Backend lifecycle: opened lazily in worker threads (never in `initialize`), shared, dropped by whichever thread sees a failure, reopened on the next allowed attempt.
- Warm-up thread `typedb-brain-warmup` for primary and cron: open Backend, pick the embedder for the database's EmbeddingConfig, `load()` only. `prefetch` restarts it when none is alive and the breaker allows, which is also how an absent or mismatched database is retried once per cool-off.
- 39 hermes contract tests in test_prefetch.py plus 3 groups in test_sanitize_parity.py, run three times in a row without flakes. `uv run pytest -q` 706 passed, ruff clean.

## Task Commits

1. **Task 1 (tracer): prefetch end to end, with fail-open path** - `fd82629` (feat). The implementation of both tasks landed here because they share one function; Task 1 tests ride along.
2. **Task 2: fail-open contract cases** - `17d4793` (test)

## Deviations from Plan

**1. [Rule 3 - Blocking] `_notice` name clash**
- **Issue:** 04-01 stores the host callback in `self._notice`; the plan also names a `_notice(key, text)` method.
- **Fix:** method is `_post_notice`.
- **Commit:** fd82629

**2. [Rule 3 - Blocking] error hygiene scan forbids passing a bound exception to anything but error_code/type/isinstance**
- **Issue:** the plan's `_backend_error(exc, backend)` and `getattr(exc, "code")` would fail `tests/unit/test_structural.py`.
- **Fix:** helpers take `(code, type)`; `error_code()` in `adapters/typedb/errors.py` now returns the sanitised `.code` of a `BrainError` (ReadFailed/WriteFailed) so the log keeps the driver code. No test of error_code existed; all 706 default tests pass.
- **Files modified:** src/typedb_brain/adapters/typedb/errors.py, src/typedb_brain/hermes_plugin.py
- **Commit:** fd82629

**3. [Minor] In-flight guard is a Lock**, not an Event (atomic test-and-set); `_inflight.locked()` replaces `is_set()`.

## Known Stubs

None.

## Threat Flags

None.

## Notes for later plans

- No `shutdown()` yet: the Backend is closed only on failure. Plan 04-04 (D-12) must close it with the writer.
- A warm-up that finds no cached model is not a failure; each prefetch then starts one cheap load attempt until 04-07 adds the primary-only download.
- Not run: real TypeDB or fastembed; the contract tier uses fakes. The 04-08 E2E covers the hung socket.

## Self-Check: PASSED

- FOUND: src/typedb_brain/hermes_plugin.py, tests/hermes_contract/fakes.py, test_prefetch.py, test_sanitize_parity.py
- FOUND commits fd82629, 17d4793 (ancestors of HEAD)
