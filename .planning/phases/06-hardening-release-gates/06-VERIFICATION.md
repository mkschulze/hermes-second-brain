---
phase: 06-hardening-release-gates
verified: 2026-12-16T15:00:00Z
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
  - "src/typedb_brain/cli/__init__.py"
  - "src/typedb_brain/cli/purge.py"
  - "src/typedb_brain/extraction/spool.py"
  - "src/typedb_brain/hermes_plugin.py"
  - "tests/hermes_contract/test_reinitialize.py"
  - "tests/unit/test_cli_purge.py"
  - "tests/unit/test_eval_heldout_gate.py"
  - "tests/unit/test_spool.py"
covered_digest: "v4:sha256:2bbc1c3c0818cbe083a73c8859cef0876cb5074b33ee68392d0e4965ce1e165d"
behavior_unverified: 0
overrides_applied: 0
re_verification:
  previous_status: human_needed
  previous_score: 4/5
  gaps_closed: []
  gaps_remaining: []
  regressions: []
human_verification:
  - test: "EVAL-05 daily-driver period: install the tagged release (README command, --ref = cc584a9e6b5707c3df9a18478e61862729edbb54), run brain export then brain migrate on each existing project, set memory.project and TYPEDB_BRAIN_*, and use Hermes for real work over several days"
    expected: "In later sessions, facts, decisions and preferences from earlier sessions are recalled correctly, current (not superseded), never from another project, and turns are as fast as without memory"
    why_human: "Real-session usefulness over days cannot be checked from the codebase; ROADMAP criterion 4 is marked Human-verified and workflow.human_verify_mode is end-of-phase. 06-09 Task 3 is this check."
  - test: "Decide when to cut a v0.1.1 tag that carries the review fixes now on main (WR-01 to WR-06), and confirm the strict latch rule is acceptable: a second initialize() on the same provider instance that resolves no or a different memory.project turns memory off until Hermes restarts"
    expected: "Either the daily-driver period runs on v0.1.1, or the user accepts that v0.1.0 lacks the fixes. A transient config or secret read failure on a re-initialize is accepted as a reason for memory off, or the rule is relaxed"
    why_human: "Release and risk decision. The fixes are on main only; the v0.1.0 tag (cc584a9) is unchanged and must not be moved. The latch is a threading and state-machine change that tests prove only at the logic level (06-REVIEW-FIX.md 'Needs human verification')."
---

# Phase 6: Hardening & Release Gates Verification Report

**Phase Goal:** The brain is shown to be robust and accurate at recall, is used daily, and ships as a tagged release that can be pinned.
**Verified:** 2026-12-16
**Status:** human_needed
**Re-verification:** Yes. After the code-review fixes (WR-01 to WR-06) landed on main after the v0.1.0 tag.

No automated gap. The only open item is EVAL-05, the daily-driver period, which needs the user. The WR-02 human item from the previous report is resolved by the fix and is dropped.

## What changed since the previous verification

`git diff --stat cc584a9 HEAD -- src eval tests scripts docs README.md` shows 10 files (317 insertions, 16 deletions). The `v0.1.0` tag is still an annotated tag whose commit is `cc584a9e6b5707c3df9a18478e61862729edbb54`. The README is unchanged. Main now carries v0.1.1 candidate fixes beyond the tag.

| Fix | What I read in the code | Status |
|-----|-------------------------|--------|
| WR-01 spool separators | `extraction/spool.py` new `_jsonl_lines` splits on `"\n"` only. `Spool.load` and `scrub_job` use it. No `splitlines` call remains in the file. Regression test in `tests/unit/test_spool.py`. | Fixed |
| WR-02 purge roots | `cli/purge.py` `_warn_unscanned_defaults` is called after the roots are resolved and warns on stderr when an existing default spool or export directory is not scanned. `cli/__init__.py` help text and `docs/runbooks/purge.md` step 2 now say the flags replace the defaults. Test in `tests/unit/test_cli_purge.py`. | Fixed (documented replace semantics plus warning) |
| WR-03, WR-05, WR-06 latch | `hermes_plugin.py` `_latch()` and `_latched`. `initialize()` returns at once when latched. A changed or lost slug latches. `_get_backend`, the writer loop, `_enqueue_pending`, `_extract_one`, `_post_notice`, `_hooks_ready` and the `sync_turn` gate all honour it. Four new `-m hermes` tests in `tests/hermes_contract/test_reinitialize.py`. | Fixed (logic level; see human item 2) |
| WR-04 heldout dirty flag | `eval/heldout_gate.py` `_dirty()` records `git status --porcelain -- src eval` in the `started` record and the result. | Fixed (the spent run is unaffected: its tree was clean and HEAD matched) |

`06-REVIEW.md` (final iteration) lists 0 critical, 0 warning, 7 info. `06-REVIEW-DISPOSITION.md` still shows WR-01 to WR-04 as `open`, which is stale bookkeeping: the commits `ed288cd`, `f44aa28`, `2acc83e`, `56f6b4b` fixed them. This is a documentation inconsistency, not a code gap.

## Goal Achievement

### Observable Truths (ROADMAP success criteria)

| # | Truth | Status | Evidence |
|---|-------|--------|----------|
| 1 | Fault drills pass (TypeDB killed, embedder hang, extractor raise leave turn latency unchanged); 1k/10k/50k volume keeps prefetch in deadline; `last_used_at` writes batched; `brain audit-secrets` finds seeded secrets | VERIFIED | Unchanged from the previous report for the tag. This run: `uv run pytest -m hermes tests/hermes_contract` gave 331 passed, which includes `test_drills.py` and `test_last_used.py`. Volume results in `eval/results/volume-{1k,10k,50k}.json`: total p95 24.9 / 57.7 / 230.8 ms against a 1,500 ms limit, 50k `met: true`. Batching: `_record_used` only fills an in-memory map; `_flush_used` runs on the writer thread and calls `touch_last_used_many`. `audit-secrets` is wired in `cli/__init__.py`. The latch changes to the writer loop do not touch the recall path. I did not re-run the `slow` volume test or the integration tier (orchestrator and fixer: 266 passed, 1 xfailed). |
| 2 | `brain purge` removes the item from the database, `brain export` directories and the spool; runbook lists the other copies; it is the only delete path; rehearsed on a test database | VERIFIED | `cli/purge.py`, `adapters/typedb/incident.py`, `lifecycle.drop_project_db` present; `purge` wired in `cli/__init__.py`. The default-path rehearsal (`tests/integration/test_purge_rehearsal.py`) is cited from the earlier integration run. The non-default-flag defect (WR-02) is now closed: the flags are documented as replacing the defaults and a skipped existing default root produces a stderr warning before the preview. A user who passes only a custom root is told, not silently left with plaintext. The warning does not change the exit code, which is acceptable because the user still confirms by typing the slug after reading the roots list. |
| 3 | Heldout is a single-use gate: refuses without confirmation, logs each run, pre-run report plus user confirmation, then result meets target with 0 cross-project leaks | VERIFIED, with an honest caveat | `eval/heldout_gate.py` logic unchanged apart from the added `dirty` field. Result `eval/results/heldout-20261216T095828Z.json` (verdict pass, hit@5 0.80, k=56, n=70, interval 0.6918 to 0.8770, target 0.7163, stale_leak 0.0, cross_project_leaks 0) and the confirmation file are unchanged. **Caveat:** the interval's lower bound is below the target; the gate rule is point estimate >= target, so the verdict is valid. Paraphrase is the weakest heldout category (0.50, n=10). The heldout is spent. I did not run it and did not read the heldout data. |
| 4 | Human-verified: daily-driver period, recalls facts from earlier sessions | HUMAN NEEDED | EVAL-05 is `[ ]` / Pending in REQUIREMENTS.md. See human_verification item 1. |
| 5 | Tagged release installs via `hermes plugins install ... --ref <40-char sha>`; README states the data flow and embedding model license | VERIFIED | `git cat-file -t v0.1.0` gives `tag`; `v0.1.0^{commit}` is `cc584a9e6b5707c3df9a18478e61862729edbb54`. The README is identical to the tagged version and gives the `file://...#src/typedb_brain --ref` install, the data flow (host LLM, plugin holds no key) and the Gemma Terms of Use. The install rehearsal at that SHA is cited from 06-09 SUMMARY, not re-run. |

**Score:** 4/5 truths verified, 0 failed, 1 awaiting human (criterion 4 / EVAL-05).

### Requirements Coverage

All eight IDs (EVAL-03 to EVAL-09, STOR-08) appear in the PLAN frontmatter and in REQUIREMENTS.md. No orphans.

| Requirement | Source Plan(s) | Status | Evidence |
|-------------|----------------|--------|----------|
| EVAL-03 | 06-06, 06-08 | SATISFIED | Gate, confirmation file, one logged run, verdict pass |
| EVAL-04 | 06-01, 06-05 | SATISFIED | Drills pass (331 contract tests green) |
| EVAL-05 | 06-09 | NEEDS HUMAN | REQUIREMENTS.md Pending; correctly not marked complete |
| EVAL-06 | 06-07, 06-09 | SATISFIED | Annotated tag at the rehearsed SHA, README, rehearsal |
| EVAL-07 | 06-06 | SATISFIED | 50k p95 230.8 ms against 1,500 ms, `met: true` |
| EVAL-08 | 06-02 | SATISFIED | `brain audit-secrets` wired and tested |
| EVAL-09 | 06-01 | SATISFIED | Batched flush on the writer thread, tested |
| STOR-08 | 06-03, 06-04, 06-10, 06-11 | SATISFIED | purge core, file side, command, runbook, rehearsal; WR-02 closed on main |

### Behavioral Spot-Checks

| Behavior | Command | Result | Status |
|----------|---------|--------|--------|
| Unit tier | `uv run pytest tests/unit -q` | 1089 passed, 3 deselected | PASS |
| Hermes contract tier incl. drills, last_used, reinitialize latch | `uv run pytest -m hermes -q tests/hermes_contract` | 331 passed | PASS |
| Lint | `uv run ruff check .` | All checks passed | PASS |
| Integration tier (`integration and not slow`) | not re-run by me (needs the profile env, which I may not read) | fixer and orchestrator: 266 passed, 1 xfailed | Cited, not independently run |
| Slow volume tests and heldout | not run (instructed) | result files inspected only | n/a |

### Probe Execution

SKIPPED. No `probe-*.sh` is declared by the plans. `scripts/hermes-install-rehearsal` clones and installs, so I did not re-run it. Its result at the tagged SHA is cited from 06-09 SUMMARY.

### Anti-Patterns

I read the diff since the tag in full. I found no stub, no unreferenced TBD/FIXME/XXX and no empty implementation in the changed lines. The final review reports 7 info findings and none is a blocker.

| Finding | Severity | Impact on goal |
|---------|----------|----------------|
| IN-07: a lost slug on re-initialize latches as hard as a changed slug, so one transient config or secret read failure ends memory for the session and discards the queue | Info (design choice, stricter than the old behaviour) | Only matters if Hermes re-initializes the same instance. Per the stack notes Hermes creates a new instance per load. See human item 2. |
| IN-06: the latch discards queued work without counting it | Info | Observability only. |
| IN-08: two benign check-then-act races in the latch | Info | Invariants slightly weaker than the commit message says; no cross-project write path found. |
| IN-01 to IN-04 | Info | None on the goal. |

### Human Verification Required

1. **EVAL-05 daily-driver period.**
   - **Test:** Install the tagged release with the README command at SHA `cc584a9e6b5707c3df9a18478e61862729edbb54` (or v0.1.1 if you cut it first). For each existing project, run `brain export` and then `brain migrate`. Set `memory.project` and the `TYPEDB_BRAIN_*` values. Use Hermes for real work over several days, then ask later sessions about earlier facts.
   - **Expected:** Earlier facts are recalled correctly and are current, nothing comes from another project, and turns stay fast. Wrong supersessions and junk notes go to a v0.1.1 list.
   - **Why human:** Daily-use quality cannot be observed in the codebase.
2. **v0.1.1 and the latch rule.** Decide when to tag the review fixes. Confirm the fail-closed latch is acceptable. Any fix goes in a new tag; v0.1.0 must not be moved.

Resolved since the previous report: the WR-02 decision item. The fix and the runbook wording remove the reason for it.

### Gaps Summary

No automated gap. Every must-have I could check in the codebase is present, wired and backed by a passing test or result file. All review warnings (WR-01 to WR-06) are fixed on main. The phase is not `passed` because EVAL-05 needs the user.

Things to know:
- The heldout pass is a point-estimate pass. The 95% interval (0.69 to 0.88) includes values below the 0.7163 target.
- Main is ahead of the tag. Anyone pinning v0.1.0 gets the WR-01 to WR-06 defects. WR-02 is the one that affects incident response; the runbook on the tag still says "add".
- `06-REVIEW-DISPOSITION.md` marks WR-01 to WR-04 `open` although they are fixed. Update it so the record matches the code.

---

_Verified: 2026-12-16_
_Verifier: Claude (gsd-verifier)_
