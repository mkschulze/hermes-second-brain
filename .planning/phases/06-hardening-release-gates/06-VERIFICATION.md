---
phase: 06-hardening-release-gates
verified: 2026-12-16T12:00:00Z
status: human_needed
score: 4/5 must-haves verified
covered_files:
  - ".planning/phases/06-hardening-release-gates/06-01-PLAN.md"
  - ".planning/phases/06-hardening-release-gates/06-01-SUMMARY.md"
  - ".planning/phases/06-hardening-release-gates/06-02-PLAN.md"
  - ".planning/phases/06-hardening-release-gates/06-02-SUMMARY.md"
  - ".planning/phases/06-hardening-release-gates/06-03-PLAN.md"
  - ".planning/phases/06-hardening-release-gates/06-03-SUMMARY.md"
  - ".planning/phases/06-hardening-release-gates/06-04-PLAN.md"
  - ".planning/phases/06-hardening-release-gates/06-04-SUMMARY.md"
  - ".planning/phases/06-hardening-release-gates/06-05-PLAN.md"
  - ".planning/phases/06-hardening-release-gates/06-05-SUMMARY.md"
  - ".planning/phases/06-hardening-release-gates/06-06-PLAN.md"
  - ".planning/phases/06-hardening-release-gates/06-06-SUMMARY.md"
  - ".planning/phases/06-hardening-release-gates/06-07-PLAN.md"
  - ".planning/phases/06-hardening-release-gates/06-07-SUMMARY.md"
  - ".planning/phases/06-hardening-release-gates/06-08-PLAN.md"
  - ".planning/phases/06-hardening-release-gates/06-08-SUMMARY.md"
  - ".planning/phases/06-hardening-release-gates/06-09-PLAN.md"
  - ".planning/phases/06-hardening-release-gates/06-09-SUMMARY.md"
  - ".planning/phases/06-hardening-release-gates/06-10-PLAN.md"
  - ".planning/phases/06-hardening-release-gates/06-10-SUMMARY.md"
  - ".planning/phases/06-hardening-release-gates/06-11-PLAN.md"
  - ".planning/phases/06-hardening-release-gates/06-11-SUMMARY.md"
  - "README.md"
  - "docs/runbooks/purge.md"
  - "eval/heldout_gate.py"
  - "eval/results/heldout-20261216T095828Z.json"
  - "eval/results/volume-50k.json"
  - "src/typedb_brain/adapters/typedb/incident.py"
  - "src/typedb_brain/cli/purge.py"
  - "src/typedb_brain/hermes_plugin.py"
covered_digest: "v4:sha256:5576fcd97f30606a8f2bf9efa7ab4e5c9c59a93850937a8b912dbcc722d5b3ff"
behavior_unverified: 0
overrides_applied: 0
human_verification:
  - test: "EVAL-05 daily-driver period: install the tagged release (README command, --ref = cc584a9e6b5707c3df9a18478e61862729edbb54), run brain export then brain migrate on each existing project, set memory.project and TYPEDB_BRAIN_*, and use Hermes for real work over several days"
    expected: "In later sessions, facts, decisions and preferences from earlier sessions are recalled correctly, current (not superseded), never from another project, and turns are as fast as without memory"
    why_human: "Real-session usefulness over days cannot be checked from the codebase; ROADMAP criterion 4 is marked Human-verified and workflow.human_verify_mode is end-of-phase. 06-09 Task 3 is this check."
  - test: "Decide whether to fix WR-02 (purge --export-root/--spool-root replace the defaults) before relying on the v0.1.0 tag for incident response"
    expected: "Either a v0.1.1 tag makes the flags additive (or the runbook is corrected to say they replace the defaults), or the user accepts the residual for v0.1.0"
    why_human: "Product/risk decision. Not a failure of the stated criterion on the default path, but the runbook wording sends a user into the gap."
---

# Phase 6: Hardening & Release Gates Verification Report

**Phase Goal:** The brain is shown to be robust and accurate at recall, is used daily, and ships as a tagged release that can be pinned.
**Verified:** 2026-12-16
**Status:** human_needed
**Re-verification:** No, initial verification

All automated checks hold. The one open item is EVAL-05, the daily-driver period. It needs the user, so the phase stays `human_needed`.

## Goal Achievement

### Observable Truths (ROADMAP success criteria)

| # | Truth | Status | Evidence |
|---|-------|--------|----------|
| 1 | Fault drills pass (TypeDB killed, embedder hang, extractor raise leave turn latency unchanged); 1k/10k/50k volume keeps prefetch in deadline; `last_used_at` writes batched; `brain audit-secrets` finds seeded secrets | VERIFIED | Drills: I re-ran `tests/hermes_contract/test_drills.py` and `test_last_used.py` with `-m hermes`: 11 passed. The orchestrator's serial run of record: contract drills 5 passed, e2e resilience 3 passed, no leftover scratch .env. Volume results are in `eval/results/volume-{1k,10k,50k}.json`: total p95 24.9 / 57.7 / 230.8 ms. The 50k `eval07` block says `limit_ms 1500, met true, margin_to_1400_ms 1169`, which is far inside the deadline. Hit@5 is 0.8265 / 0.8163 / 0.8163. Batching: `hermes_plugin.py` `_record_used` only fills an in-memory map under `_used_lock`, with no backend call. `_flush_used` runs on the writer thread, once per `flush_s` (600 s), and calls `backend.touch_last_used_many` (`repository.py:419`, chunks of 200). A failed flush merges the entries back. Nothing in the recall path calls `touch_last_used`. `audit-secrets` is wired in `cli/__init__.py:90`. Its seeded-secret tests are in `tests/integration/test_audit_secrets.py`, and the orchestrator's integration run passed (266). I did not re-run the 50k `slow` test, as instructed. |
| 2 | `brain purge` removes the item from the database, `brain export` directories and the spool; runbook lists the other copies; it is the only delete path; rehearsed on a test database | VERIFIED (default paths; see WR-02 warning) | `cli/purge.py`, `adapters/typedb/incident.py` and `lifecycle.drop_project_db` exist. `cli/__init__.py:95` wires `purge`. `docs/runbooks/purge.md` has the ordered steps, and the README calls purge "the only command that deletes knowledge". `tests/integration/test_purge_rehearsal.py` (8-character-window residue checks on database dir, exports, spool and server log) passed in the orchestrator's integration run. 06-SECURITY.md: 45/45 threats closed. Caveat: WR-02, below. |
| 3 | Heldout is a single-use gate: refuses without confirmation, logs each run, pre-run report plus user confirmation, then result meets target with 0 cross-project leaks | VERIFIED, with an honest caveat | `eval/heldout_gate.py` has the report-without-flag, `--confirm-heldout`, `--again` and `runs.jsonl` logic. `runs.jsonl` holds exactly one `started` and one `finished` record, and `again: false`. The confirmation file reads `confirm-heldout 2026-12-16T09:57:44Z 8a8c8c2...`, which matches the HEAD recorded in the run. The result `heldout-20261216T095828Z.json` has verdict **pass**, hit@5 **0.80** (k=56, n=70, interval 0.6918 to 0.8770) against target 0.7163, stale_leak 0.0 and cross_project_leaks 0. The recall config is identical to the dev-release config (`config` equal). No `src`/`eval/target.toml` diff between 8a8c8c2 and cc584a9. **Caveat:** the point estimate passes, but the interval's lower bound (0.6918) is below the 0.7163 target. The gate's rule is point estimate >= target, so the verdict is valid. The data does not prove the true hit rate is above target. Heldout paraphrase is the weakest category (hit@5 0.50, n=10). The heldout is now spent. |
| 4 | Human-verified: daily-driver period, recalls facts from earlier sessions | HUMAN NEEDED | The user has not yet confirmed (EVAL-05 is `[ ]` / Pending in REQUIREMENTS.md, and 06-09 SUMMARY says so). See human_verification. |
| 5 | Tagged release installs via `hermes plugins install ... --ref <40-char sha>`; README states the data flow and embedding model license | VERIFIED | `git cat-file -t v0.1.0` gives `tag` (annotated). `v0.1.0^{commit}` is cc584a9e6b5707c3df9a18478e61862729edbb54. HEAD differs from it by docs and planning files only (`git diff --stat cc584a9 HEAD -- src eval tests scripts` is empty). There is no git remote. README lines 13-28 give the `file://...#src/typedb_brain --ref $(rev-parse 'v0.1.0^{commit}')` install. Line 71 states the data flow: filtered windows go to Hermes' host/auxiliary LLM (Anthropic claude-sonnet-5-5 by default) and the plugin holds no key. Line 78 names the Gemma Terms of Use. The install rehearsal passed at that SHA per 06-09 SUMMARY (not re-run). |

**Score:** 4/5 truths verified, 0 failed, 1 awaiting human (criterion 4 / EVAL-05).

### Requirements Coverage

Every ID in the phase and in the PLAN frontmatter appears in REQUIREMENTS.md. No orphans: all eight IDs are claimed by at least one plan.

| Requirement | Source Plan(s) | Status | Evidence |
|-------------|----------------|--------|----------|
| EVAL-03 | 06-06, 06-08 | SATISFIED | Gate, confirmation file, single logged run, verdict pass (criterion 3) |
| EVAL-04 | 06-01, 06-05 | SATISFIED | Drills pass (re-run 11 passed; orchestrator serial run of record) |
| EVAL-05 | 06-09 | NEEDS HUMAN | REQUIREMENTS.md Pending; correctly not marked complete |
| EVAL-06 | 06-07, 06-09 | SATISFIED | Annotated tag at the rehearsed SHA, README, rehearsal |
| EVAL-07 | 06-06 | SATISFIED | 50k p95 230.8 ms against the 1,500 ms limit, `met: true` |
| EVAL-08 | 06-02 | SATISFIED | `brain audit-secrets` wired, tested |
| EVAL-09 | 06-01 | SATISFIED | Batched flush on the writer thread, tested |
| STOR-08 | 06-03, 06-04, 06-10, 06-11 | SATISFIED (see WR-02) | purge core, file side, command, runbook, rehearsal |

### Behavioral Spot-Checks

| Behavior | Command | Result | Status |
|----------|---------|--------|--------|
| Unit tier | `uv run pytest tests/unit -q` | 1084 passed | PASS |
| Lint | `uv run ruff check .` | All checks passed | PASS |
| Drills and last_used batching | `uv run pytest tests/hermes_contract/test_drills.py tests/hermes_contract/test_last_used.py -m hermes` | 11 passed | PASS |
| Contract / integration / e2e full tiers | not re-run by me | orchestrator: contract 326, integration 266 passed 1 xfailed, e2e resilience 3 passed | Cited, not independently run |
| Slow volume test and heldout | not run (instructed) | result files inspected only | n/a |

### Probe Execution

SKIPPED. No `probe-*.sh` is declared by the plans. `scripts/hermes-install-rehearsal` is the closest equivalent. I did not re-run it because it clones and installs. The orchestrator cites the 06-09 run at the tagged SHA.

### Anti-Patterns

I did not scan for stub markers across the whole phase. The unit, contract and lint results above are the evidence for code quality. There are no unreferenced TBD/FIXME/XXX blockers I know of. `06-REVIEW.md` found 0 critical, 4 warning and 4 info, all `open` in 06-REVIEW-DISPOSITION.md.

| Finding | Severity | Impact on goal |
|---------|----------|----------------|
| WR-02: `--export-root` / `--spool-root` replace the default roots, but runbook step 2 says to "add" them. A user who passes only a custom root skips the default spool/export. Purge then prints success and exits 0 with plaintext left on disk. | Warning | Hurts STOR-08's promise ("removes it from export directories and spool"). Default usage with no flags is correct and was rehearsed. A secret-incident command that exits 0 with a copy left behind is worth fixing before it is relied on. |
| WR-03: a second `initialize()` can keep a cached backend bound to a previous project's database (latent; the review says Hermes creates a new instance per load) | Warning | Touches the core isolation value if Hermes ever re-initialises an instance. Not shown to occur. |
| WR-01: spool jobs containing U+2028/2029/0085 are never loaded (extraction window silently lost) | Warning | Robustness, not a phase criterion. |
| WR-04: heldout gate does not record a dirty working tree | Warning | Provenance only. For this run, the tree was clean and HEAD matched. |
| IN-01 to IN-04 | Info | None on the goal. |

### Human Verification Required

1. **EVAL-05 daily-driver period.**
   - **Test:** Install the tagged release with the README command at SHA `cc584a9e6b5707c3df9a18478e61862729edbb54`. For each existing project, run `brain export` and then `brain migrate`. Set `memory.project` and the `TYPEDB_BRAIN_*` values. Use Hermes for real work over several days, then ask later sessions about earlier facts.
   - **Expected:** Earlier facts are recalled correctly and are current, nothing comes from another project, and turns stay fast. Wrong supersessions and junk notes go to a v0.1.1 list.
   - **Why human:** Daily-use quality cannot be observed in the codebase.
2. **WR-02 decision.** Choose whether to fix it in a v0.1.1 tag or correct the runbook now. Also decide whether to patch WR-01 and WR-03 before or during the daily-driver period. Any fix goes in a new tag. v0.1.0 must not be moved.

### Gaps Summary

No automated gap. Every must-have I could check in the codebase is present, wired and backed by a passing test or result file. The phase is not `passed` because EVAL-05 needs the user.

Two things to report:
- The heldout pass is a point-estimate pass. The 95% interval (0.69 to 0.88) includes values below the 0.7163 target. The paraphrase category (0.50, n=10) is the weak spot.
- WR-02 is a real purge defect on the non-default-flag path, shipped in the tag. I rate it a warning because the stated criterion holds on the default path and the gap was rehearsed only there.

---

_Verified: 2026-12-16_
_Verifier: Claude (gsd-verifier)_
