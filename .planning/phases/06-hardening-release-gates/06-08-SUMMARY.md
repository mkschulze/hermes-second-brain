---
phase: 06-hardening-release-gates
plan: 08
subsystem: eval
tags: [heldout, release-gate, volume, EVAL-03, EVAL-07]
requires:
  - phase: 06-hardening-release-gates
    provides: "06-01..06-07, 06-10, 06-11 merged; heldout_gate, volume test"
provides:
  - "dev-release.json and refreshed volume results at the release-candidate HEAD"
  - "single confirmed heldout run, verdict pass, logged in runs.jsonl"
affects: [06-09]
key-files:
  created:
    - eval/results/dev-release.json
    - eval/results/heldout-20261216T095828Z.json
    - .planning/phases/06-hardening-release-gates/06-08-heldout-confirmation.txt
  modified:
    - .gitignore
    - eval/results/volume-1k.json
    - eval/results/volume-10k.json
    - eval/results/volume-50k.json
decisions:
  - "Heldout run once, on the user's explicit confirm-heldout; nothing tuned, no --again"
status: complete
commits: 3
plan_head_before: f3b7dfc90cabba628e847773374c84d8bacce1e2
plan_head_after: 05ca1f3f2f6c3490d14b1ce01f80d9b91d3377c0
actuals:
  tokens: 6000
  tasks: 3
  commits: 3
completed: 2026-12-16
---

# Phase 6 Plan 08: Heldout gate Summary

The single-use heldout ran once after every tier was green at the release-candidate HEAD and the user confirmed; verdict pass, hit@5 0.80 against the 0.7163 target, 0 stale leaks, 0 cross-project leaks.

## Task results

1. Task 1 (tracer, commits c343c99, 8a8c8c2): `.gitignore` now ignores `.planning/state.json`, `.vscode/`, `/HANDOFF.md`. All tiers at c343c99, serial: unit 1084 passed; contract 326 passed; ruff clean; integration 269 passed, 1 xfailed; e2e 9 passed; volume 3 passed. Dev eval re-run into `dev-release.json`: hit@5 0.8265 (interval 0.7396-0.8888), identical to dev-calibrated.
2. Task 2 (checkpoint:decision, blocking-human): the user saw dev 0.8265 vs 0.7163, weakest categories paraphrase 0.571, gated 0.714, anaphora 0.786 plus near-domain negatives (5 of 7 leaking), the prediction (pass, with uncertainty caveats) and what the run does. Answer: **confirm-heldout**. Recorded as `confirm-heldout 2026-12-16T09:57:44Z 8a8c8c216948d4722ecacf424e652d7ae66b2723` in `06-08-heldout-confirmation.txt` (the SHA equals the dev-release commit).
3. Task 3 (commit 05ca1f3): verify chain run once; confirmation line matched, recall config diff empty before and after, `eval.heldout_gate --confirm-heldout` exit 0.

## EVAL-07 (volume tier)

Met. 50k p95 prefetch 230.84 ms against the 1,500 ms limit; the margin to 1,400 ms (1,169 ms) is reported only, not gated. 06-06-SUMMARY did not need to record a defer.

## Heldout result (heldout-20261216T095828Z.json)

Gate block: target 0.7163, hit@5 0.8, stale_leak 0.0, cross_project_leaks 0, verdict **pass**, again false. Canary: 0 leaks over 82 queries, control ok.

Overall hit@5 0.80 (56/70, interval 0.6918-0.8770). The interval lower bound is below the target, so the pass is a point estimate; the dev prediction was "pass".

| Category | hit@5 | k/n | interval |
|----------|-------|-----|----------|
| direct | 1.0 | 10/10 | 0.7225-1.0 |
| temporal-current | 1.0 | 10/10 | 0.7225-1.0 |
| gated | 0.9 | 9/10 | 0.5958-0.9821 |
| cross-lingual | 0.8 | 8/10 | 0.4902-0.9433 |
| anaphora | 0.8 | 8/10 | 0.4902-0.9433 |
| multihop | 0.6 | 6/10 | 0.3127-0.8318 |
| paraphrase | 0.5 | 5/10 | 0.2366-0.7634 |

Negatives: empty_correct 0.9 overall (off-domain 1.0, near-domain 0.8). Paraphrase and multihop are the weakest categories on heldout; paraphrase is also weakest on dev. Both are known weaknesses; nothing was tuned.

runs.jsonl (0600) holds exactly one `started` and one `finished` record for this run, head 8a8c8c2, manifest sha256 906fdbc7...b619b.

## Deviations from Plan

- [Observation, not a fix] The contract tier showed one transient failure of `test_prefetch.py::test_an_abandoned_recall_that_fails_late_drops_its_backend` on the first run; green on 3 re-runs with nothing changed. A timing flake in the hermes/contract tier; recorded, not repaired (out of scope, no code change).
- Otherwise: plan executed as written. STATE.md and ROADMAP.md left to the orchestrator as instructed.

## Known Stubs

None.

## Next

Plan 06-09 Task 1 precondition (latest heldout verdict pass) is met. The heldout is now spent; any later re-run needs `--again` and would no longer be unseen.

## Self-Check: PASSED

Files present: heldout-20261216T095828Z.json, 06-08-heldout-confirmation.txt, dev-release.json. Commits c343c99, 8a8c8c2, 05ca1f3 in HEAD history.
