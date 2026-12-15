---
phase: 04-hermes-plugin-read-path
plan: 05
subsystem: hermes-plugin
tags: [hermes, e2e, aiagent, fixture-llm, recall, episodes]
requires:
  - phase: 04-03
    provides: provider recall path (prefetch, warm-up, breaker)
  - phase: 04-04
    provides: primary-only writer and sync_turn
provides:
  - opt-in hermes_e2e tier: a real Hermes 750c82d AIAgent against a fixture OpenAI-compatible LLM (RECL-01, SAFE-03, PLUG-02, PLUG-04, ISOL-02, PLUG-01)
  - reusable harness for Plan 04-08 (AgentRun, agent_run, forwarder, e2e_project, episodes)
affects: [04-06, 04-08]
actuals:
  tokens: 14000
  tasks: 2
  commits: 1
plan_head_before: 8d8f88d07fdf46b5077d25ca5d281813ee537c77
plan_head_after: 0a9932ddda7f40743447d9cfedd3ca5aa99b3358
tech-stack:
  added: []
  patterns:
    - "Hermes runs in a `python -I` subprocess of the .hermes-ref venv with a minimal env (PATH, HOME and HERMES_HOME under tmp_path); the parent talks to it through JSON event lines"
    - "the driver wraps plugins.memory.load_memory_provider to set the test_ prefix and a short cool-off before initialize(), and counts prefetch/sync_turn calls"
key-files:
  created:
    - tests/hermes_e2e/__init__.py
    - tests/hermes_e2e/conftest.py
    - tests/hermes_e2e/fixture_llm.py
    - tests/hermes_e2e/drive_agent.py
    - tests/hermes_e2e/test_e2e.py
  modified: []
key-decisions:
  - "Cron/subagent 'no episode' is asserted as zero episodes in the test's own fresh test_ database (stronger than filtering by session id)"
  - "The memory-off warning is counted by the reason text 'memory.project is not set', because Hermes' warning names the key twice (reason plus fix hint) while printing once"
requirements-completed: [RECL-01, SAFE-03, PLUG-02, PLUG-04, ISOL-02, PLUG-01]
status: complete
---

# Phase 4 Plan 05: Real-AIAgent E2E tier Summary

A real Hermes v1.0.2 AIAgent now runs end to end against the plugin: the recall block reaches the model only inside the last user message, the turn lands as a fence-free episode, cron recalls without writing, the host suppresses a subagent, and a missing `memory.project` leaves Hermes working with one warning.

## What was built

- `tests/hermes_e2e/fixture_llm.py`: `FixtureLLM`, `/v1/models` and `/v1/chat/completions` (stream and non-stream) answering "FIXTURE REPLY" on 127.0.0.1:0, recording request bodies.
- `tests/hermes_e2e/drive_agent.py`: subprocess driver (events `ready`, `turn`, `done`); records agent_context, prefetch calls, recall count, `sync_turn` user strings, turn seconds, session id.
- `tests/hermes_e2e/conftest.py`: `hermes_venv_python`, `model_dir`, `gemma` (never downloads; fails fast), `e2e_project` (test_ database, two embedded notes), `llm`, `forwarder`, `make_home`, `AgentRun`, `agent_run`, `episodes`; every test in the directory gets the `hermes_e2e` marker.
- `tests/hermes_e2e/test_e2e.py`: tracer (primary), cron, subagent, memory-off.

## Verification

- `uv run pytest --load-brain-env -m hermes_e2e -q tests/hermes_e2e`: 4 passed (about 11 s).
- `uv run pytest -q`: 706 passed (hermes_e2e deselected); `-m hermes`: 117 passed; ruff check and format clean.
- `-m integration`: 211 passed, 2 failed (`test_safe_wire` CNT9 and GVN7, the known worktree-path artifact), 1 xfailed.
- Grep gates: no `hermes_memory_` and no `docker|compose` in `tests/hermes_e2e`.

## Deviations from Plan

### Environment setup

**1. [Rule 3 - Blocked precondition] `.hermes-ref/.venv` was missing**
- **Found during:** Task 1 precondition check. The main checkout had the Hermes clone but no venv (the one built in Plan 04-01 lived in a since-removed worktree).
- **Fix:** ran `scripts/hermes-ref-up --venv` in this worktree. That is the venv build the user approved in the Plan 04-01 package checkpoint (the project's own locked pins plus Hermes editable), not a substitute package. It created a gitignored `.hermes-ref/` (clone and venv) in the worktree; `tests/hermes_ref.py` prefers it. Not committed.
- **Follow-up:** run `scripts/hermes-ref-up --venv` in the main checkout after the merge, or the E2E tier fails with "run scripts/hermes-ref-up --venv".

### Auto-fixed issues

**2. [Rule 1 - Bug in plan assertion] "memory.project" exactly once**
- **Issue:** Hermes prints the unavailable warning once, but its text contains `memory.project` twice, so a raw count of 1 can never pass.
- **Fix:** the test counts the reason text `memory.project is not set` (exactly 1).
- **Files modified:** tests/hermes_e2e/test_e2e.py

**3. Task commits merged.** Tasks 1 and 2 share `test_e2e.py` and were written together, so they went in one commit (0a9932d) instead of two.

## Known Stubs

None.

## Threat Flags

None. The scratch `.env` (mode 0600) lives under tmp_path; the subprocess env holds only PATH, HOME, HERMES_HOME; databases carry the test_ prefix; the tier has no docker or compose call.

## Self-Check: PASSED

- tests/hermes_e2e/{__init__,conftest,fixture_llm,drive_agent,test_e2e}.py present; commit 0a9932d is an ancestor of HEAD.
