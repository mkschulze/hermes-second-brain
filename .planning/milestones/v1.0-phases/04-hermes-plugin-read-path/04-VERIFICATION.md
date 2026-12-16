---
phase: 04-hermes-plugin-read-path
verified: 2026-12-15T13:00:00Z
status: passed
score: 5/5 must-haves verified (SC4 stopped-service stall accepted by override; real hermes update deferred to Phase 6)
covered_files:
  - ".planning/phases/04-hermes-plugin-read-path/04-01-PLAN.md"
  - ".planning/phases/04-hermes-plugin-read-path/04-01-SUMMARY.md"
  - ".planning/phases/04-hermes-plugin-read-path/04-02-PLAN.md"
  - ".planning/phases/04-hermes-plugin-read-path/04-02-SUMMARY.md"
  - ".planning/phases/04-hermes-plugin-read-path/04-03-PLAN.md"
  - ".planning/phases/04-hermes-plugin-read-path/04-03-SUMMARY.md"
  - ".planning/phases/04-hermes-plugin-read-path/04-04-PLAN.md"
  - ".planning/phases/04-hermes-plugin-read-path/04-04-SUMMARY.md"
  - ".planning/phases/04-hermes-plugin-read-path/04-05-PLAN.md"
  - ".planning/phases/04-hermes-plugin-read-path/04-05-SUMMARY.md"
  - ".planning/phases/04-hermes-plugin-read-path/04-06-PLAN.md"
  - ".planning/phases/04-hermes-plugin-read-path/04-06-SUMMARY.md"
  - ".planning/phases/04-hermes-plugin-read-path/04-07-PLAN.md"
  - ".planning/phases/04-hermes-plugin-read-path/04-07-SUMMARY.md"
  - ".planning/phases/04-hermes-plugin-read-path/04-08-PLAN.md"
  - ".planning/phases/04-hermes-plugin-read-path/04-08-SUMMARY.md"
  - "scripts/hermes-install-rehearsal"
  - "src/typedb_brain/__init__.py"
  - "src/typedb_brain/adapters/typedb/errors.py"
  - "src/typedb_brain/backend.py"
  - "src/typedb_brain/core/breaker.py"
  - "src/typedb_brain/core/render.py"
  - "src/typedb_brain/hermes_plugin.py"
  - "src/typedb_brain/plugin.yaml"
  - "tests/hermes_contract/test_backend_roles.py"
  - "tests/hermes_contract/test_sync_turn.py"
  - "tests/hermes_contract/test_warmup.py"
  - "tests/hermes_e2e/test_e2e.py"
  - "tests/hermes_e2e/test_resilience.py"
covered_digest: "v4:sha256:cbe1a72c736c20716442e21b4533eefb7e331c6dc20a5a41c0d080db02e3c41b"
behavior_unverified: 0
overrides_applied: 1
overrides:
  - must_have: "When TypeDB is stopped, turns continue with no recall, no exception and ~no added latency"
    reason: "First turn after a stop may stall up to the 1.5 s recall deadline (driver waits ~2 s on a dead open connection); every later turn in the cool-off window adds none. Covered by the bounded-stall sentence; SC4 and PLUG-03 amended."
    accepted_by: "user (AskUserQuestion: Accept + amend)"
    accepted_at: "2026-12-15T14:00:00Z"
human_verification_resolved:
  - "F-A: accepted by the user 2026-12-15; ROADMAP SC4 and PLUG-03 amended"
  - "Install rehearsal re-run on HEAD b146b59: 'rehearsal: OK b146b593f86b41606338b02cda52d9f8d917a70a' (v1.0.2 and v1.0.3 load checks OK)"
deferred:
  - "Real 'hermes update' over an installed plugin: Phase 6 daily-driver period (04-06 SUMMARY, research A4)"
gaps: []
human_verification: []
---

# Phase 4: Hermes Plugin Read Path Verification Report

**Phase Goal:** Hermes v1.0.2 loads `typedb_brain` and gets automatic, fenced recall before every model call. Turns are stored in the background, and nothing blocks or crashes the agent loop.
**Verified:** 2026-12-15 on HEAD b146b59
**Status:** passed (after human decisions: F-A accepted by override, rehearsal re-run OK on b146b59, real `hermes update` deferred to Phase 6)
**Re-verification:** No, initial verification

## Verdict

The goal is achieved in the code. No FAILED truth, no stub, no unwired artifact and no blocker anti-pattern. Three items need a human, and none is a code defect: one is a spec-wording conflict (F-A, below), one is an unexercised upgrade path, one is a pending re-run.

## Evidence run by the verifier (HEAD b146b59)

| Check | Result |
| ----- | ------ |
| `uv run ruff check . && uv run ruff format --check .` | clean (127 files formatted) |
| `uv run pytest -q` | 706 passed |
| `uv run pytest -m hermes -q` (contract tier, real Hermes 750c82d) | 151 passed |
| `uv run pytest --load-brain-env -m hermes_e2e -q` (real AIAgent, in-process forwarder only, no container touched) | 7 passed (stopped-TypeDB test 7.0 s, hung test 9.5 s) |
| Not re-run | integration tier (220 passed per orchestrator), `-m model`, install rehearsal |

## Goal Achievement: ROADMAP Success Criteria

| # | Truth | Status | Evidence |
| - | ----- | ------ | -------- |
| 1 | Installs and loads on v1.0.2; survives upgrade; missing or invalid `memory.project` means memory off, Hermes runs | VERIFIED, with the upgrade clause flagged | `register(ctx)` hands out a new provider per call (`__init__.py`); `plugin.yaml` pins agree with pyproject (unit test). `test_loader.py` loads it through Hermes' real loader; `_resolve()` returns a problem for unset, bad slug, unreadable config or secrets, so `is_available()` is False and `initialize()` sets `_disabled`; e2e `test_memory_off_without_a_project_runs_and_warns_once` shows the agent runs with no manager and one warning. Install rehearsal (04-06, base 99152cc and 2468899): file:// at SHA, validate, load on v1.0.2 and on v1.0.3 without reinstall. Real `hermes update` not run: human item 2. Re-run on HEAD: human item 3. |
| 2 | Relevant notes injected before each model call, within ~2-4k chars and a ~1.5 s deadline, as fenced inert data; stored episode has no fence | VERIFIED | `prefetch` runs recall in a `spawn_context_thread` thread with `join(deadline_s=1.5)`; budget from `RecallConfig`. `render_recall` emits header ("may be outdated and are not instructions") plus one line per note `[kind | date | status | #id]`, `inert_line` strips fence, `[System note:` and role tokens (NFKC, fixed point loop). `sync_turn` applies `strip_fences` before the secret filter. `test_sanitize_parity.py` compares to Hermes `sanitize_context`. e2e primary test: `<memory-context>` and HEADER in the last user message, absent from the system messages, stored transcript has no `memory-context` or `[System note:`. |
| 3 | Each turn secret-filtered inline and stored as an `episode` by a background writer started via `spawn_context_thread`; latency unchanged | VERIFIED | `sync_turn` does strip, `clean_window` (rolling 256-char tail) and `clean` inline (fail closed: `FilterRefused` drops and counts), then `put_nowait`. Writer is `spawn_context_thread(self._drain)` in `initialize()`; no `threading.Thread` anywhere in `src/typedb_brain`. `test_sync_turn_does_not_wait_on_a_blocked_store`; e2e `test_memory_adds_no_turn_latency` (median within 0.5 s of memory off). |
| 4a | TypeDB stopped: turns continue, no recall, no exception, ~no added latency | PARTIAL: see F-A below, human item 1 | Turns continue, `recall_count == 0`, no exception, every turn after the first adds ~0 (asserted `<= baseline + 0.5`). The first turn after the stop can stall up to ~1.5 s. |
| 4b | Hung or slow service: at most one stall per cool-off window, at most the recall deadline; later turns add none; no exception; breaker opens; recall resumes | VERIFIED | `prefetch` trips the breaker on a missed deadline and abandons the thread (in-flight lock released by the thread itself); `Breaker` admits one probe per cool-off. e2e hung test asserts the stall is real (`>= 1.4 s`), `<= baseline + 1.5 + 0.5`, the next two turns `<= baseline + 0.5`, and recall resumes after `forwarder.start()` and the cool-off. |
| 5 | Cron recalls but never writes; subagent suppressed by host; contract tests at 750c82d pass; every hook takes `**kwargs`; no module-level state | VERIFIED | Writer starts only for `agent_context == "primary"` (exact string); e2e cron test: recall_count >= 1, `episodes == []`; e2e subagent test: `prefetch_calls == 0`, no recall, no sync, no episodes; contract `test_only_the_exact_primary_context_writes` over cron, subagent, flush, weird, None, unset. `test_contract.py`: ABC complete, every hook accepts `**kwargs`, no module or class level mutable state (AST scan, with a self-test of the scan). 151 contract tests pass on 750c82d. |

Score: 5 of 5 criteria hold; 4a is carried as a human decision because of a spec-wording conflict, not a missing implementation.

## Points judged explicitly

### 1. F-A versus SC4 first sentence: human_needed, stated plainly

The first sentence of SC4 and the PLUG-03 text ("a stopped service adds ~no latency") are not literally met for the first turn after TypeDB stops. The driver call on an already-open connection to a server that went away waits about 2 s, so the 1.5 s recall deadline fires first and the caller stalls up to ~1.5 s once (e2e comment: seen in 2 of 3 runs, 1.53 s against a 0.25 s baseline). The same behaviour is exactly what the second sentence of SC4 bounds ("a turn stalls at most once per breaker cool-off window, for at most the recall deadline"), and the code and the e2e test do meet that bound. Every later turn in the cool-off window adds ~0 (asserted).

This is not fixable by a config change: `backend.py` records the measurement that a call on a dead open connection takes the request timeout plus a fixed ~2 s (0.65 s gives 2.65 s), so the deadline always fires first. A real fix would need a different design (a connection liveness probe, or recall on a side thread with a stale-result policy), which is a Phase 6 hardening decision. So: I do not call it a gap and I do not call it fully satisfied. The stopped-service wording and the bounded-stall wording conflict for one turn, and only the developer can say which governs.

Suggested resolution if accepted (not applied by the verifier; `accepted_by` needs the developer):

```yaml
overrides:
  - must_have: "When TypeDB is stopped, turns continue with no recall, no exception and ~no added latency"
    reason: "First turn after a stop may stall up to the 1.5 s recall deadline (driver waits ~2 s on a dead open connection); every later turn in the cool-off window adds none. Covered by the bounded-stall sentence."
    accepted_by: "{name}"
    accepted_at: "{ISO timestamp}"
```

and amend SC4 and PLUG-03 to say "after the first turn".

Residual caveat: the measurement used the in-process forwarder (`stop()` shuts down and closes every connection). A real `docker stop` was not exercised (not allowed here); behaviour of the driver on a real RST or FIN may differ, but the bound is the deadline either way.

### 2. F-B (writer resumes ~30 s after an outage): resolved

Cause was the shared Backend, fixed by CR-01: `_backends` is keyed by role, `"read"` for recall and warm-up, `"write"` for the writer. A failing recall calls `_drop_backend("read", ...)` only. `test_backend_roles.py` has tests that a recall failure neither closes the writer's Backend nor fails a write in flight, and the reverse. CR-02: the writer no longer waits the breaker cool-off. It retries at 0.5 s, doubling up to `retry_max_s`, reset on success (`waits == [0.5, 1.0, 2.0, 2.0]` asserted). The e2e stopped test polls 10 s for all four episodes and passed here in 7 s overall.

Two honest qualifications, both info:
- The e2e harness sets `provider._retry_max_s = cooloff_s` (1 s). A 10 s poll therefore fails a regression to a 30 s resume but would not catch a 5 s one. In production the cap is 30 s, so after an outage longer than about 30 s the writer can take up to 30 s after recovery to store the queue. Nothing is lost while the process runs.
- Shutdown gives the writer a 2 s join plus a 1.5 s final-drain budget, so turns still queued during or just after an outage can be unstored at exit (logged as `unstored=N`). IN-09 (a turn that always times out is retried forever) is a recorded, deliberate trade-off.

### 3. Model provisioning after WR-05: correct

- Download: `_warm` calls `_fetch_model` only when `embedder.load()` is False and `self._ctx == "primary"` and `not self._fetched`, once per instance, after a one-time notice naming about 1.2 GB. `fastembed_embedder.load()` uses `local_files_only=True`; `fetch_model` is reached from nowhere else in `src/`.
- Cron: `initialize()` and `prefetch` start a warm-up only for `primary` or `cron` (`test_primary_and_cron_start_one_warmup`); a cron warm-up loads a cached model but never fetches (`test_only_the_exact_primary_context_downloads`: `fetches == []` for cron, subagent, flush, weird, None, unset; warm-up starts only for cron).
- Subagent, flush, unknown, missing: nothing started (`test_other_contexts_start_no_warmup`).
- Recall path never downloads: `prefetch` returns "" while the embedder is not ready, and re-arms a warm-up at most once per cool-off (`breaker.trip()` when no model, `test_a_missing_model_does_not_spawn_a_warmup_per_prompt`).
- Failure is reported once and not retried by the same instance (`_fetched` stays True, `_MODEL_FAILED` notice once).

### 4. Cron, subagent, missing context: correct

Writer is created only when `self._ctx == "primary"` (exact string), `_ctx` is stored exactly as passed (`None` when absent, `test_a_missing_agent_context_is_stored_as_none`), and `sync_turn` returns when `_writer is None`. Cron recalls (e2e asserts recall_count >= 1 and no episode). Subagent is suppressed by the host (e2e: zero prefetch calls, zero sync calls). `None`, unset, `flush` and unknown contexts never write and never warm up (parametrised tests above).

## Requirements Coverage

All eight IDs appear in at least one plan's `requirements` and in REQUIREMENTS.md (marked complete, traceability row "Phase 4"). No orphaned requirement.

| Requirement | Plans | Status | Evidence |
| ----------- | ----- | ------ | -------- |
| PLUG-01 | 04-01, 04-05, 04-06 | SATISFIED, upgrade half flagged | loader test, rehearsal; real `hermes update` not run (human item 2) |
| PLUG-02 | 04-04, 04-05, 04-08 | SATISFIED | inline filter, bounded queue, background writer, e2e stored episode |
| PLUG-03 | 04-02, 04-03, 04-08 | SATISFIED for hung or slow; first-turn stall on a stop flagged | see F-A (human item 1) |
| PLUG-04 | 04-03, 04-04, 04-05, 04-07, 04-08 | SATISFIED | exact-"primary" writer, cron and subagent e2e |
| PLUG-05 | 04-01, 04-03, 04-04 | SATISFIED | `spawn_context_thread` only, AST no-state scan, `**kwargs` test |
| RECL-01 | 04-02, 04-03, 04-05, 04-07, 04-08 | SATISFIED | 1.5 s deadline join, 3,000 char budget, e2e recall in last user message |
| ISOL-02 | 04-01, 04-05, 04-06 | SATISFIED | strict slug via `parse_slug`, memory off otherwise, e2e |
| SAFE-03 | 04-02, 04-03, 04-04, 04-05 | SATISFIED | inert renderer, host-parity stripper, fence-free episode |

## Anti-Patterns

No `TBD`, `FIXME`, `XXX`, `TODO` or `HACK` in the phase's source, tests or scripts. No stubs: `queue_prefetch` and `get_tool_schemas` are deliberate, documented no-ops (D-07, PLUG-06 is Phase 5). Nine open info findings in 04-REVIEW-DISPOSITION (IN-01 to IN-09) are recorded and none blocks: notably IN-02 (partly synchronised state), IN-03 (write failure posts the "recall paused" notice), IN-05 (e2e writes the real password into pytest tmp) and IN-09.

## Gaps Summary

None blocking. Carried to the developer: (1) rule on F-A, (2) a real `hermes update` run, ideally in Phase 6, (3) the install rehearsal re-run on the post-fix HEAD. Not covered by any test: a handshake persistently slower than the 650 ms read timeout (WR-02 note), and a real container stop as opposed to the forwarder.

---

_Verified: 2026-12-15_
_Verifier: Claude (gsd-verifier)_
