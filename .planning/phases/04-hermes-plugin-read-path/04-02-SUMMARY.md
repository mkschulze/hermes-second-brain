---
phase: 04-hermes-plugin-read-path
plan: 02
subsystem: recall-rendering-and-backend
tags: [render, fence-stripping, circuit-breaker, typedb-backend, outage]
requires: [phase-03 recall engine, phase-02 repository and connection gate]
provides:
  - core/render.py (HEADER, strip_fences, inert_line, short_id, render_recall)
  - core/breaker.py (Breaker)
  - RecalledNote.status
  - backend.py (Backend, RECALL_TIMEOUT_MS)
  - tests/fence_corpus.py, tests/tcp_forwarder.py
affects: [04-03 provider, 04-08 E2E outage tests]
tech-stack:
  added: []
  patterns: [code-only error translation at the package root, fixed-point token stripping]
key-files:
  created:
    - src/typedb_brain/core/render.py
    - src/typedb_brain/core/breaker.py
    - src/typedb_brain/backend.py
    - tests/fence_corpus.py
    - tests/tcp_forwarder.py
    - tests/unit/test_render.py
    - tests/unit/test_breaker.py
    - tests/integration/test_backend.py
  modified:
    - src/typedb_brain/core/recall.py
    - tests/unit/test_recall_engine.py
    - tests/unit/test_structural.py
decisions:
  - "inert_line strips to a fixed point (loop until unchanged) so a removal cannot join two halves of a fence tag; strip_fences stays single-pass to mirror the host exactly"
  - "Backend.recall re-raises BrainError (incl. EmbedderNotReady) and ValueError unchanged, so the provider can absorb them separately (D-08); everything else becomes ReadFailed(code)"
metrics:
  tasks: 3
  completed: 2026-12-15
status: complete
commits: 3
plan_head_before: b2f3e1b7c6b8e92ad13cfb26652b26f8a0b6c925
plan_head_after: a8c344d5568ebf5618207612d14c59a349ef1c37
actuals:
  tokens: 6500
  tasks: 3
  commits: 3
---

# Phase 4 Plan 02: Recall renderer, breaker and Backend Summary

Inert one-line-per-note recall block with host-parity fence stripping, a thread-safe circuit breaker with immediate deadline trip, and a Hermes-free Backend that only opens existing project databases and fails fast (closed, stopped or hung server) with code-only errors.

## What was built

- **Renderer (Task 1, 3564aa3).** `render_recall` returns `""` for no notes, else the not-instructions `HEADER` plus `- [<kind> | <UTC date> | <status> | #<sha256(id)[:8]>] <text>` per note. Text goes through NFKC, the host's three sanitize regexes, role-token patterns (ChatML, XML-ish role tags, `[INST]`, `<<SYS>>`, line-leading role labels) and whitespace collapse; notes empty after stripping are omitted. `strip_fences` is the host sanitizer only (store side, D-11). `RecalledNote.status` is `stale` when the staleness factor is below 1.0 (R-3). A full 3,000-char / 8-note block renders under 4,000 chars (pinned in test).
- **Breaker (Task 2, 47e7062).** Closed / open / single half-open probe, `trip()` for a deadline miss, injected clock, lock-guarded state. Probe at exactly `open_until` is admitted once.
- **Backend (Task 3, a8c344d).** `Backend.open` = connect, `inspect_project`, `open_project`; never creates (database list unchanged on `ProjectMissing`). Closed port raises `ReadFailed` fast; after `Forwarder.stop()` recall raises a `BrainError` and a fresh open recovers; after `Forwarder.hang()` recall on an open Backend and a fresh open through the hung forwarder raised within bounds (the whole hang test takes 6.1 s; the asserted bounds are 5 s for recall and 3 s for open). The structural error-hygiene scan now includes package-root modules; a scratch `log.warning("... %s", e)` in backend.py made it fail, then was reverted.

## Verification

- `uv run pytest -q`: 703 passed. `uv run ruff check .` and `ruff format --check .`: clean.
- `uv run pytest --load-brain-env -m integration -q tests/integration/test_backend.py`: 8 passed.
- Whole integration tier: 211 passed, 1 xfailed, 2 failed (`test_safe_wire` CNT9 and GVN7, the known worktree-path artifact, unrelated to this plan).
- `render.py` imports no Hermes module (grep 0); `backend.py` has no `databases.create` (grep 0).

## Deviations from Plan

None - plan executed as written. One small test-design adjustment: the "corpus never survives" parametrisation excludes the corpus's deliberate "must survive" items (checked separately in `test_plain_text_survives`).

## Known Stubs

None.

## Threat Flags

None. `tests/tcp_forwarder.py` is test-only and binds 127.0.0.1.

## Notes for downstream plans

- Plan 04-03: the structural package-root scan covers `hermes_plugin.py` only after the wave merge; run the full suite there.
- `Backend.open` calls `inspect_project` twice (once for the embedding, once inside `open_project`): two cheap reads, kept to follow the plan's gate shape.
- A `fail()` while the breaker is open extends `open_until` (cool-off restarts from the latest failure).

## Self-Check: PASSED

Files render.py, breaker.py, backend.py, fence_corpus.py, tcp_forwarder.py and the three test files exist; commits 3564aa3, 47e7062, a8c344d are in HEAD history.
