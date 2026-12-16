---
phase: 03-recall-engine-dev-baseline
plan: 11
subsystem: testing
tags: [eval, canary, isolation, ablation, floor-sweep, recall]
status: complete

requires:
  - phase: 03-recall-engine-dev-baseline
    provides: eval runner and pinned result schema (03-10), choose_floor (03-04), RecallEngine and RecallConfig (03-03)
provides:
  - "run_canary: cross-project canary with control (marker in project A, probes on B, leaks counted)"
  - "result['canary'] {leaks, queries, control_ok, marker_id} in every run_eval; run_eval raises on leaks or a failed control"
  - "--ablation (variants full, vector, vector+concept), --sweep-floors (rows + chosen), --set-config KEY=VALUE"
affects: [03-12, 03-13]

requirements-completed: [ISOL-03, EVAL-01, EVAL-02]

actuals:
  tokens: 9000
  tasks: 2
  commits: 2

plan_head_before: a0eed4dda5261c4593b3834eeef7dedb8ca7ee8c
plan_head_after: 84f5ef2bf86a4e48af43c94b77288d6d238c1ccf

key-files:
  created:
    - eval/canary.py
    - tests/integration/test_canary.py
  modified:
    - eval/runner.py
    - tests/integration/test_eval_runner.py
    - tests/unit/test_eval_runner_cli.py

key-decisions:
  - "run_canary takes embedding and config keywords (it builds project A and its engine itself), and (text, context) pairs already cleaned, so run_eval reuses the prepared dev queries"
  - "The deliberate-leak test wires 'B' to A's engine by recording engines built inside canary.RecallEngine, so production code has no test hook"
  - "Sweep rows are the floor rows (0.30..0.55, floor_low = min(config.floor_low, floor)) followed by the floor_low rows (0.25..chosen floor) at the chosen floor; choose_floor picks both"
---

# Phase 3 Plan 11: Canary, ablation, sweep and overrides Summary

**Every eval run now proves cross-project isolation (marker note in a second project, 114 probes on the eval project, control on A, 0 leaks or the run raises), and the runner can ablate the legs, sweep the floors and override one RecallConfig field per run.**

## Accomplishments

- `eval/canary.py`: `run_canary`, `CanaryResult`, `CanaryVacuous`. Project A is created through `create_project_db` with a `canary-<8 hex>` project_fact (`CANARY-<uuid4>` plus a topic sentence). The control (exact marker text on A) must return the marker, else `CanaryVacuous`. Probes on B: marker text, a paraphrase, every prepared dev query. A leak is the marker id or any content containing `CANARY-`. A is deleted in `finally` after asserting the `test_` prefix.
- `run_eval` runs the canary after the dev queries (and after any ablation or sweep) and stores `result["canary"]`; it raises `RuntimeError("canary failed ...")` when `leaks > 0` or `control_ok` is false.
- `--ablation`: `variants` full / vector (concept and expansion off) / vector+concept (expansion off), each `{metrics, per_query}`, on the one seeded database.
- `--sweep-floors`: `sweep {rows, chosen}` as pinned; `chosen` is a full run at the floors `choose_floor` picked.
- `--set-config KEY=VALUE` (repeatable): `parse_set_config` converts by field type, applies all items in one `dataclasses.replace` so RecallConfig validation sees the combination, and reports unknown keys and bad values naming the key; the CLI exits 2 through `parser.error` before anything is read or opened.
- Real-model smoke (gemma, `--background 100 --ablation --set-config hop_decay=0.5`, 16.6 s): canary `{leaks: 0, queries: 114, control_ok: true}`, three variants, config shows 0.5. Not a baseline. The sweep was exercised only on the sample (a full dev sweep is about 57 passes).

## Verification

- `uv run pytest`: 620 passed.
- `uv run pytest --load-brain-env -m integration -rA`: 203 passed, 1 xfailed, 2 failed: `tests/integration/test_safe_wire.py::test_driver_errors_leak_nothing[CNT9]` and `[GVN7]`, the known worktree-path artifact (`nt-a` 4-gram in `.../agent-...`). No other failure. No flaky unit failure seen.
- `uv run ruff check .` and `uv run ruff format --check .` clean. `--help` lists `--sweep-floors`, `--ablation`, `--set-config`.
- `scripts/brain-up` was not run (container already up, per instructions).

## Deviations from Plan

**1. [Process] Task 1 and Task 2 runner code landed in one commit.** I wrote the canary hook, ablation, sweep and `--set-config` in `eval/runner.py` in one pass, so commit ffa55b5 (task 1) contains the task 2 runner code; commit 84f5ef2 adds its tests. No separate RED commits for TDD (same as 03-10).

**2. [Rule 3 - Blocking] `run_canary` signature adds `embedding` and `config` keywords.** The plan's signature has neither, but the canary must build project A with the embedder's `EmbeddingConfig` (the port carries no prefixes) and an engine for A.

**3. [Rule 1 - Test fix] `test_run_eval_on_the_sample` expectations changed.** The spy now also sees the canary's recalls (1 control on A, n+2 probes on B); the test asserts that exact sequence and that both databases are gone. Comparing metrics between two runs is flaky (latency fields), so the flag-run test compares injected ids.

## Known Stubs

None.

## Threat Flags

None. The canary creates and deletes only `test_` databases (prefix asserted before the delete; tests check the `test_canary*` databases are gone).

## Self-Check: PASSED

- FOUND: eval/canary.py, tests/integration/test_canary.py, eval/runner.py
- FOUND commits ffa55b5 and 84f5ef2
