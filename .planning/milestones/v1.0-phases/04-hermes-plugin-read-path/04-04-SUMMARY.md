---
phase: 04-hermes-plugin-read-path
plan: 04
subsystem: hermes-plugin
tags: [hermes, memory-provider, sync-turn, writer-thread, secret-filter, contract-tests]
requires:
  - phase: 04-03
    provides: Backend lifecycle, _backend_error, notices, FakeBackend
provides:
  - TypeDBBrainProvider.sync_turn with fence stripping, inline secret filter and a rolling tail window (PLUG-02, SAFE-03)
  - one typedb-brain-writer thread, bounded queue, retry through outages, primary-only (PLUG-04, D-12)
  - shutdown(): bounded join, closes the Backend, logs only a count
  - Hermes contract gate tests/hermes_contract/test_contract.py (PLUG-05, S-2)
affects: [04-05, 04-06, 04-07, 04-08, 05]
actuals:
  tokens: 26000
  tasks: 3
  commits: 2
plan_head_before: bc80f183e2880e7be100f7c0b4057c3cf9a887a9
plan_head_after: 46e763155eb57bf61f171b1c1b6d8dcade8d1c99
tech-stack:
  added: []
  patterns:
    - "the secret window is built from bare texts [tail, user, assistant]; the labelled transcript is assembled from the cleaned parts and filtered once more, so the label never sits between two halves of a split key"
    - "shutdown count is queue.unfinished_tasks minus the sentinel; the writer task_done()s every stored, dropped and sentinel item"
key-files:
  created:
    - tests/hermes_contract/test_sync_turn.py
    - tests/hermes_contract/test_contract.py
  modified:
    - src/typedb_brain/hermes_plugin.py
    - tests/hermes_contract/fakes.py
    - tests/hermes_contract/conftest.py
    - tests/hermes_contract/test_prefetch.py
key-decisions:
  - "Filter window excludes the 'user: ' label (see deviation 1)"
  - "Shared make fixture and constants (SLUG, ENV, N1, N2, UNSET) moved to conftest.py / fakes.py so test_sync_turn and test_contract reuse them; the fixture teardown now releases store_block and calls provider.shutdown()"
  - "Writer polls get(timeout=0.5) in addition to the sentinel, so a full queue at shutdown cannot leave it blocked"
requirements-completed: [PLUG-02, PLUG-04, PLUG-05, SAFE-03]
coverage:
  - id: D1
    description: "A primary turn is stored as one episode by the writer thread, fences stripped, secrets masked, nothing from messages/api_content/turn_author"
    requirement: PLUG-02
    verification:
      - kind: integration
        ref: "uv run pytest -m hermes tests/hermes_contract/test_sync_turn.py (27 cases)"
        status: pass
    human_judgment: false
  - id: D2
    description: "A key split across two turns is masked in the second transcript for every SPLIT_WINDOWS case"
    requirement: SAFE-03
    verification:
      - kind: integration
        ref: "test_a_key_split_across_two_turns_is_masked_in_the_second (6 cases)"
        status: pass
    human_judgment: false
  - id: D3
    description: "Only the exact context 'primary' writes (cron, subagent, flush, unknown, None, omitted never start the writer)"
    requirement: PLUG-04
    verification:
      - kind: integration
        ref: "test_only_the_exact_primary_context_writes (6 cases)"
        status: pass
    human_judgment: false
  - id: D4
    description: "sync_turn never blocks (50 calls vs a hung store under 50 ms, drops counted); outages retried without losing the turn; absent database never created; shutdown under 2.5 s"
    requirement: PLUG-02
    verification:
      - kind: integration
        ref: "test_sync_turn.py robustness cases, run three times in a row"
        status: pass
    human_judgment: false
  - id: D5
    description: "Hermes contract gate on 750c82d: abstract-complete, **kwargs, no mutable module/class state, claim refusal, session boundary, no Backend open on the calling thread"
    requirement: PLUG-05
    verification:
      - kind: integration
        ref: "uv run pytest -m hermes tests/hermes_contract/test_contract.py (7 cases)"
        status: pass
    human_judgment: false
duration: 35min
completed: 2026-12-15
status: complete
---

# Phase 4 Plan 04: Write path and contract gate Summary

**sync_turn strips fences, filters secrets inline across a rolling tail, and hands each primary turn to one bounded-queue writer thread that stores it as an episode; a contract suite on the real Hermes ABC and MemoryManager closes the plugin's host contract.**

## Accomplishments

- `sync_turn(user, assistant, *, session_id, messages, turn_author, **kwargs)`: returns at once unless the writer exists (exact context `primary`); `messages` and `turn_author` are never read. Stored transcript `user: <u>\n\nassistant: <a>`, episode id `ep-<uuid4 hex>`, session id unchanged when `parse_id` accepts it else `h-<40 hex of sha256>`.
- `_drain` writer: FIFO, retries the same turn after `_backend_error` and a `cooloff_s` wait that shutdown interrupts; `TypeError`/`ValueError` drop only that turn (`dropped`); refused turns counted in `refused`; a full queue counts in `dropped`.
- `shutdown()`: sets the stop flag, sentinel, `join(timeout=2.0)`, closes the Backend, logs `%d turns not stored at shutdown` (count only).
- `on_session_switch(reset=True)` clears the tail.
- Contract suite: abstract-complete with no thread, `**kwargs` on every overridden hook, AST scan over hermes_plugin.py, backend.py, core/render.py, core/breaker.py (plus a self-test of the scan), claim refusal across two homes, `commit_session_boundary_async(reason="new_session")`, no Backend open on the calling thread.
- `uv run pytest -m hermes` 117 passed three runs in a row; `uv run pytest -q` 706 passed; ruff clean; integration tier 211 passed, only the two known worktree artifacts (test_safe_wire CNT9/GVN7) fail.

## Task Commits

1. **Tasks 1 and 2: write path (tracer) and gating/robustness** - `8a6f2d3` (feat). Both tasks edit the same function set and one test file, so they landed as one commit.
2. **Task 3: contract gate** - `46e7631` (test). No production change was needed.

## Deviations from Plan

**1. [Rule 1 - Bug] The plan's window `[tail, "user: ...\n\nassistant: ..."]` hides a split key**
- **Found during:** Task 1 (6 of the SPLIT_WINDOWS cases failed: ant, openai-proj, voyage, ghp, akia, jwt)
- **Issue:** the `user: ` label of the second turn sits between the two halves of the key in the glued text, so the matcher never sees it.
- **Fix:** window is `[tail, u, a]` over bare texts (tail = last 256 chars of the previous `u\n\na`); the labelled transcript is then built from the cleaned parts and passed through `SecretFilter.clean` once more, which also yields the `CleanText` the Backend requires. Cost: still well under the 50 ms bound for 50 calls.
- **Files modified:** src/typedb_brain/hermes_plugin.py
- **Commit:** 8a6f2d3

**2. [Rule 3 - Blocking] `_cooloff_s` did not exist** (the plan said Plan 04-03 provided it); added `self._cooloff_s` in `__init__`. Same for `_backend_error(exc, backend)`: it takes `(code, type, backend)` since 04-03.

**3. [Rule 3 - Blocking] Shared test fixture moved.** The `make` fixture lived in test_prefetch.py; it and its constants moved to conftest.py / fakes.py. FakeBackend gained `store_fail_n`, `write_threads`, `write_types`.

**4. [Minor]** The kwargs gate skips dunder names (`__init__`).

## Known Stubs

None.

## Threat Flags

None. Mitigations T-04-17..T-04-22 are covered by tests (secret masking and split keys, api_content, six non-primary contexts, bounded queue, claim refusal, credential-shaped session id digest).

## Phase 5 prerequisites

Extraction that reads `messages` must drop every `api_content` key and run `strip_fences` first, because user rows carry the previous recall block there (04-RESEARCH.md Pitfall 2). Phase 4 never reads `messages`.

## Notes for later plans

- Turns queued in memory are lost if the process dies or the 2 s join expires during an outage; only the count is logged. No spool (D-17 location unused).
- The writer does no breaker accounting and does not clear the down/project notice flags on success; only a successful recall or warm-up does, so a second outage seen only by the writer posts no new notice until then.
- The episode format reaches the real Repository in Plan 04-05; not exercised against TypeDB here.

## Self-Check: PASSED

- FOUND: src/typedb_brain/hermes_plugin.py, tests/hermes_contract/test_sync_turn.py, tests/hermes_contract/test_contract.py
- FOUND commits 8a6f2d3, 46e7631 (ancestors of HEAD)
