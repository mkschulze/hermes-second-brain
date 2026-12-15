---
phase: 05-extraction-review
plan: 09
subsystem: agent-tools
tags: [hermes, memory-tools, review, safety, nudge]
requires: [05-07, 05-08]
provides:
  - core/tools.py TOOL_NAMES, tool_schemas, parse_short_id, supported_by, is_masked
  - hermes_plugin get_tool_schemas (context aware), handle_tool_call, on_turn_start
  - core/render.py pending_nudge, render_recall(notes, nudge=)
affects: [phase-5 gate]
tech-stack:
  added: []
  patterns: [per-session tool state capped like _injected, one tool call at a time under a lock, fixed-text refusals, writes only as labelled writer items]
key-files:
  created:
    - src/typedb_brain/core/tools.py
    - tests/hermes_contract/test_tools.py
    - tests/integration/test_pending_nudge.py
  modified:
    - src/typedb_brain/hermes_plugin.py
    - src/typedb_brain/core/render.py
    - src/typedb_brain/plugin.yaml
    - tests/fake_graph.py
    - tests/hermes_contract/fakes.py
    - tests/hermes_contract/test_prefetch.py
    - tests/unit/test_render.py
decisions:
  - "Intent check reuses the extraction validator's primitives (tokenizer, stopwords, negation test, clause splitter) from extraction/schema.py through a wrapper in core/tools.py; schema.py is untouched. Coverage is over the union of the last 3 user turns (needed so 'use ruff instead of black, we prefer it' backs a one-sentence note), polarity is judged per clause that shares 2+ content words with the text, and every such clause must have the text's polarity."
  - "Per-session tool state is keyed by self._session_id (on_turn_start gets no session_id and handle_tool_call gets none either), so a session switch starts empty; reset also clears the nudge mark."
  - "Hermes redacts tool arguments before the provider sees them and leaves 'sk-ant...shAA' style masks, which our filter does not recognise; is_masked() refuses any text carrying those masks, '***', the host's redacted marker or [REDACTED]."
  - "_enqueue_write now returns False when the queue was full, so a tool never reports 'queued' for a dropped write."
  - "on_turn_start ignores author_is_bot turns: a bot message is neither a user turn for support nor for 'the user replied'."
metrics:
  duration: ~70min
  completed: 2026-12-15
status: complete
actuals:
  tokens: 60000
  tasks: 3
  commits: 2
plan_head_before: c80e7e7c75897d127e9860bafce43eb12bf12e84
plan_head_after: dfaeabc
---

# Phase 5 Plan 09: Agent memory tools Summary

The agent gets memory_recall, memory_link, memory_remember and chat review (list, accept, reject) through the real MemoryManager; steering notes only go live with the user's own recent words behind them, and the first recall block of a session carries one review nudge line while candidates wait.

## What was built

- **core/tools.py** (Hermes-free): `TOOL_NAMES`, `tool_schemas()` (fresh dicts), `parse_short_id`, `is_masked`, `supported_by(text, recent_user_turns, min_share=0.6)`.
- **hermes_plugin.py**: `get_tool_schemas()` returns the six schemas before initialize (R-9) and [] once initialised as anything but primary or when disabled; `handle_tool_call(tool_name, args, **kwargs)` always returns JSON, refuses outside primary, serialises tool calls under one lock and maps every exception to a code-only error; `on_turn_start` counts user turns and keeps the last 3 (memory only, fence-stripped, 4000 chars max). Per-session `_ToolState`: short-id -> note-id map (max 512), the last review list with its turn counter, the recent user turns; the table is capped at 64 sessions.
  - `memory_remember`: SecretFilter on the text, 15..400 chars, masks refused, exact tier (all four category ids) then near-duplicate via `band` -> "already known"; else one CommitPlan (origin agent_tool, derivation with evidence_role user only when supported, accepted review `remember:<session>` only for a supported steering note) as a "remember" writer item. Unsupported steering notes come back `status: candidate` with the not-recalled message.
  - `memory_review_list`: ReviewService(read Backend).pending(), at most 20, `inert_line` text cut to 300, ids become seen and listable; "more" counts the rest.
  - `memory_review_accept/reject`: id must be a seen short id AND in the last list AND the turn counter must exceed the list's AND the note must still be a candidate on the read Backend; then a "review" writer item runs `ReviewService.accept/reject` with `decided_by = chat:<session>`.
  - `memory_recall`: filter, embedder-ready and breaker checks, read Backend `recall`, `render_recall`; marks shown ids seen; does not touch the injected set.
  - `memory_link`: two distinct seen ids, kind in supports/refines/contradicts/related, both `note_record(...).summary.status == "live"`, then a "link" writer item.
- **core/render.py**: `pending_nudge(count, slug)` and `render_recall(notes, *, nudge="")`; the nudge is one `inert_line` bullet starting `- [review`, appended only when a note line renders. Byte-identical without a nudge.
- **prefetch**: on a session's first non-empty recall the recall thread also reads `backend.pending_count()` (failure logged by code, no breaker accounting, no Backend drop); the session is marked nudged on its first rendered block whatever the count; `on_session_switch(reset=True)` clears it.
- **plugin.yaml** hooks gain `on_turn_start`.
- **Test fakes**: `FakeGraph` gained `list_notes`, `note_record`, `pending_count`, `record_review` (first decision wins, remembers decided_by) and `retract`; `FakeHandle` delegates them.

## Verification

- Worktree, main-checkout venv with `PYTHONPATH=src`: `pytest -q` 1018 passed; `pytest -m hermes -o addopts=""` over all tests 260 passed (test_tools.py 60 passed, run three times in a row, no flake); `ruff check .` and `ruff format --check .` clean.
- Integration, test_ database on 127.0.0.1:1760 via `--load-brain-env`: `tests/integration/test_pending_nudge.py` passes. 200 notes (60 steering) committed and `pending_count()` counted in 0.19 s for the whole test, asserted under 0.5 s, against the 1.5 s recall deadline.
- Deferred to the orchestrator post-merge gate (main checkout): `uv run pytest --load-brain-env -m "integration or hermes_e2e" -q` (the real-agent E2E tier needs the Hermes venv: `scripts/hermes-ref-up --venv`; `test_memory_adds_no_turn_latency` is the existing latency bound the nudge must stay inside), `uv run pytest -m model -q`, `scripts/hermes-install-rehearsal`.

## Deviations from Plan

- **[Rule 2 - Security] Host-masked secrets.** The plan says a text containing an ANT token is refused. Through the real MemoryManager the host redacts tool args first and the text arrives as `sk-ant...shAA`, which our SecretFilter does not flag, so the first test run stored it. Fixed with `is_masked` (head...tail shape, `***`, redacted marker, `[REDACTED]`) in core/tools.py, tested.
- **[Rule 1 - Bug] `_enqueue_write` returned None on a full queue,** so a tool would have claimed "queued". It now returns a bool; the extraction callers ignore it. Test added.
- **Process:** tasks 1 and 2 share hermes_plugin.py, and the nudge wiring needs `pending_nudge`, so the implementation went in as one commit (`c7b761c`) and the Task 3 tests plus the integration latency test as a second (`dfaeabc`), not three.
- `supported_by` takes the orchestrator's stricter reading (polarity, word-bounded) on top of the plan's coverage share; it also requires 2+ content words.

## Known shortcuts and residual risks (for the verifier)

- **Accept/reject need a later user turn, not an affirmative one.** A user reply of any kind unlocks the listed ids for the rest of that turn. That is the D-04 rule as written; an injected instruction in a later turn after an unrelated user message could still approve a listed candidate. Tightening it (require the user turn to support "accept") is a small change in `_decide`.
- `supported_by` has no stemming (commented in code): paraphrases with other word forms become candidates, the safe side.
- `is_masked` matches the `abcdef...wxyz` shape in prose too and refuses it (commented).
- The nudge line (about 230 characters) is added after the engine's 3000-character budget, once per session.
- `memory_remember` is "already known" for a near-duplicate even when the existing note is itself a pending candidate; the agent can use memory_review_list.

## Known Stubs

None.

## Threat Flags

None beyond the plan's register: T-05-40..45 are each covered by tests (same-turn and unlisted accept, user-supported vs candidate remember, link allow-list and liveness, inert fenced text in list/recall/nudge, primary-only schemas and refusal, filtered query and refused masked text).

## Self-Check: PASSED

- Files present: core/tools.py, tests/hermes_contract/test_tools.py, tests/integration/test_pending_nudge.py.
- Commits c7b761c and dfaeabc are ancestors of HEAD; `git rev-list --count c80e7e7..HEAD` = 2 before this summary commit.
