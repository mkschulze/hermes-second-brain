---
phase: 04-hermes-plugin-read-path
plan: 07
subsystem: hermes-plugin
tags: [hermes, memory-provider, model-download, warm-up, contract-tests]
requires:
  - phase: 04-03
    provides: warm-up thread, _model_dir, _post_notice, _count_failure
  - phase: 04-04
    provides: shared make fixture, shutdown
provides:
  - fetch_model constructor seam and the primary-only download branch of _warm() (D-03, R-4)
  - notice keys typedb_brain.model and typedb_brain.model_failed
  - fetch_stub test fake and tests/hermes_contract/test_warmup.py (11 cases)
affects: [04-08]
actuals:
  tokens: 9000
  tasks: 2
  commits: 1
plan_head_before: 8d8f88d07fdf46b5077d25ca5d281813ee537c77
plan_head_after: aeaa52578a57e273e0dd71187a57b696e699c0f2
tech-stack:
  added: []
  patterns:
    - "download seam imported lazily inside the call; one attempt per instance via an instance flag"
key-files:
  created:
    - tests/hermes_contract/test_warmup.py
  modified:
    - src/typedb_brain/hermes_plugin.py
    - tests/hermes_contract/fakes.py
    - tests/hermes_contract/conftest.py
key-decisions:
  - "One attempt per instance is enforced by _fetched (set before the call); _download_failed records a raised failure"
  - "A download that returns but leaves the model unloadable counts as one breaker failure"
requirements-completed: [RECL-01, PLUG-03, PLUG-04]
coverage:
  - id: D1
    description: "A primary session with no cached model posts one notice (model id, about 1.2 GB, directory) before fetch_model runs on typedb-brain-warmup, then recall comes up without a restart"
    requirement: PLUG-03
    verification:
      - kind: integration
        ref: "uv run pytest -m hermes tests/hermes_contract/test_warmup.py"
        status: pass
    human_judgment: false
  - id: D2
    description: "cron, subagent, flush, an unknown value, None and an omitted agent_context never call fetch_model, also not via a prefetch-triggered warm-up"
    requirement: PLUG-04
    verification:
      - kind: integration
        ref: "test_only_the_exact_primary_context_downloads (6 cases)"
        status: pass
    human_judgment: false
  - id: D3
    description: "A failed download posts one model_failed notice, logs the class only, is not retried by the same instance and is retried by a new one; prefetch stays under 50 ms while the download blocks"
    requirement: RECL-01
    verification:
      - kind: integration
        ref: "test_a_failed_download_is_reported_once_and_left_to_the_next_session, test_prefetch_never_waits_for_the_download"
        status: pass
    human_judgment: false
duration: 15min
completed: 2026-12-15
status: complete
---

# Phase 4 Plan 07: Model download on the warm-up thread Summary

**A primary session with no cached model posts one size notice, downloads on the warm-up thread and gets recall without a restart; no other context ever downloads, prefetch never waits, and a failure is reported once and left to the next session.**

## Accomplishments

- `_warm()`: when `load()` is False and `self._ctx == "primary"` (single exact comparison) and no attempt was made yet, posts `typedb_brain.model`, calls the `fetch_model` seam with the directory resolved by 04-03, loads again on the same embedder and publishes it. Any other context keeps the load-only behaviour.
- Failure: `typedb_brain.model_failed` notice, log line with the exception class only, `_download_failed = True`, one breaker failure; never retried by the instance.
- Test harness: `fetch_stub(events, *, on_fetch, exc, block)` in fakes.py; `make` in conftest.py takes `fetch=` (a factory of `h`) and defaults to a recording no-op, so no existing or future test can reach the real 1.2 GB download. `h.events` holds notices and fetches in call order.
- `uv run pytest -m hermes` 128 passed three runs in a row; `uv run pytest -q` 706 passed; ruff check and format clean; the lazy-import grep prints 0.

## Task Commits

Both tasks edit the same branch of `_warm()` and one test file, so they landed as one commit: `aeaa525` (feat).

## Deviations from Plan

**1. [Rule 3 - Blocking] conftest.py changed (not in files_modified).** Every existing primary test with `available=False` would now have called the real `fetch_model` (1.2 GB into the scratch HOME). The `make` fixture now injects a no-op `fetch_stub` by default and records notices into `h.events`.

**2. [Minor] Two flags.** `_fetched` gates the single attempt (also covers a download that returns but leaves the model unloadable); `_download_failed` records a raised failure. The plan named only the latter.

**3. [Minor] Plan commit ledger not created** before the first commit; `plan_head_before` is the worktree base `8d8f88d`, so `commits: 1` is the measured `rev-list` count.

## Known Stubs

None.

## Threat Flags

None. T-04-14, T-04-30, T-04-31 are covered by the blocked-download timing test, the six non-primary parametrised cases, and the class-only log assertion.

## Notes for later plans

- Not run: the real `fetch_model` or fastembed; the contract tier uses the stub.
- A long-running gateway retries a failed download only when it builds a new agent (new provider instance).

## Self-Check: PASSED

- FOUND: src/typedb_brain/hermes_plugin.py, tests/hermes_contract/test_warmup.py, tests/hermes_contract/fakes.py, tests/hermes_contract/conftest.py
- FOUND commit aeaa525 (ancestor of HEAD)
