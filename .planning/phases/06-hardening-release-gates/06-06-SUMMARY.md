---
phase: 06-hardening-release-gates
plan: 06
subsystem: eval-gates
tags: [eval, heldout-gate, volume, typedb, recall-latency]
requires:
  - phase: 03-eval
    provides: sealed heldout set and manifest, eval.runner.run_eval, dev-calibrated.json, target.toml
provides:
  - "python -m eval.heldout_gate: pre-run report (exit 0, no plaintext read) and a logged, single-use --confirm-heldout run"
  - "slow-marked volume test at 1k/10k/50k notes and committed eval/results/volume-{1k,10k,50k}.json"
  - "EVAL-07 measured: 50k total recall p95 227.6 ms against the 1,500 ms limit"
affects: [06-08 heldout run, 06-09 tag decision, phase verification]
actuals:
  tokens: 7767
  tasks: 3
  commits: 3
  note: "tokens = chars/4 over the realized diff (31067 chars, incl. the three result JSON files)"
plan_head_before: 3eda2c9bcf018553fbcef933e1a1f6d5a2a1a2c6
plan_head_after: a39dbf55c3cc74203ecc1b64d7f13a3fbb39af30
commits: 3
tech-stack:
  added: []
  patterns:
    - "append-only 0600 run log written before the single-use data is loaded"
    - "timing run of record made serially, alone on the brain server"
key-files:
  created:
    - eval/heldout_gate.py
    - tests/unit/test_eval_heldout_gate.py
    - tests/integration/test_heldout_gate.py
    - tests/integration/test_volume.py
    - eval/results/volume-1k.json
    - eval/results/volume-10k.json
    - eval/results/volume-50k.json
  modified:
    - pyproject.toml
key-decisions:
  - "O-4 checkpoint answered by the user: accept. EVAL-07 met by measurement; no recall change (floor 0.42, vector_limit 100 untouched)"
  - "gate verdict uses the 4-decimal hit@5 value against the 4-decimal target; equal passes"
  - "a failed or crashed run does not block a later run; only a finished record needs --again"
requirements-completed: [EVAL-07]
coverage:
  - id: D1
    description: "heldout gate command: report without the flag reads no plaintext; confirmed run logs started before loading, then finished or failed; repeat and config mismatch refused"
    requirement: EVAL-03
    verification:
      - kind: unit
        ref: "tests/unit/test_eval_heldout_gate.py (12 cases)"
        status: pass
      - kind: integration
        ref: "tests/integration/test_heldout_gate.py#test_confirmed_run_on_a_sealed_sample"
        status: pass
    human_judgment: false
  - id: D2
    description: "volume measurement at 1k/10k/50k notes, 50k total p95 <= 1,500 ms"
    requirement: EVAL-07
    verification:
      - kind: integration
        ref: "uv run pytest --load-brain-env -m 'integration and slow' tests/integration/test_volume.py (serial, alone)"
        status: pass
    human_judgment: false
duration: 70min
completed: 2026-12-16
status: complete
---

# Phase 6 Plan 06: Heldout gate command and volume test Summary

The heldout gate exists and has not been run; the volume test measured 50k notes at a total recall p95 of 227.6 ms, so EVAL-07 is met.

## What was built

- `eval/heldout_gate.py` (Task 1): without `--confirm-heldout` it prints the report (dev hit@5 0.8265 with interval 0.7396-0.8888 against target 0.7163, the weakest categories paraphrase 0.5714, gated 0.7143 and anaphora 0.7857, negatives, invariants, manifest counts, config match, prior runs, predicted pass) and exits 0 without opening the plaintext. With the flag it appends `started` to `runs.jsonl` (0600, fsynced) before loading, runs `run_eval` with the dev result's config, writes `eval/results/heldout-<stamp>.json` and appends `finished` or `failed`. A finished run blocks a second one without `--again`; a config that differs from the dev result is refused before anything is appended.
- `tests/integration/test_volume.py` and the `slow` marker (Task 2): `addopts` gains `and not slow`, so default and `-m integration` runs skip it.

## Volume result (the timing run of record)

POST-MERGE, SERIAL run in the main checkout, started at 6451eeb, nothing else running on the brain server (127.0.0.1:1760, `test_` databases only). Real gemma embeddings.

| Notes | hit@5 | total p50 / p95 (ms) |
|---|---|---|
| 1k | 0.8265 | 18.43 / 24.39 |
| 10k | 0.8163 | 50.57 / 62.12 |
| 50k | 0.8163 (0.7282-0.8805) | 186.59 / 227.64 |

At 50k the per-stage p95 in ms was: embed 11.58, vector 179.59, concept 3.66, expand 35.01, rank 0.14. The vector stage grows linearly with the corpus (3.8, 35.6, 170.9 ms p50). The reported margin to 1,400 ms is 1,172.36 ms; it is not a gate. Canary leaks 0, control ok. `git diff --exit-code 6451eeb -- eval/target.toml src/typedb_brain/core/recall.py src/typedb_brain/core/rank.py` was empty after the run.

**EVAL-07 met** (50k total p95 227.6 ms <= 1,500 ms).

## Task 3 decision

The blocking `checkpoint:decision` (O-4) was shown with the numbers above. The user's exact answer was "accept". EVAL-07 is recorded as met by measurement and no recall setting was changed. The floor and limit options and `defer` were not taken.

## Deviations from Plan

None - plan executed exactly as written. The only unplanned event was the root-pin guard failing on the first dispatch because of a build-time substitution bug in the guard script; the orchestrator fixed it and I re-ran from the start of the work (no files had been changed).

## Known Stubs

None.

## Notes for later plans

- The confirmed heldout run is Plan 06-08. The gate's pre-run report predicts pass (dev lower bound 0.7396 >= 0.7163). It was never run against the real sealed file here; only sample-based tests cover the confirmed path.
- The volume figures come from one run on one machine (Apple M5 Max). `.eval-cache/` is gitignored and holds the embedding cache; free disk was about 40 GB.

## Self-Check: PASSED

- eval/heldout_gate.py, tests/unit/test_eval_heldout_gate.py, tests/integration/test_heldout_gate.py, tests/integration/test_volume.py, eval/results/volume-1k.json, volume-10k.json and volume-50k.json: found.
- Commits c8215e1, 6451eeb and a39dbf5 are ancestors of HEAD.
