---
phase: 06-hardening-release-gates
plan: 09
subsystem: release
tags: [release, tag, install-rehearsal, EVAL-06, EVAL-05]
requires:
  - phase: 06-hardening-release-gates
    provides: "06-08 heldout verdict pass; 06-07 install rehearsal and README install line"
provides:
  - "annotated local tag v0.1.0 on cc584a9e6b5707c3df9a18478e61862729edbb54"
affects: []
key-files:
  created: []
  modified: []
decisions:
  - "User selected tag at the blocking-human checkpoint; v0.1.0 created on the rehearsed SHA, local only"
status: complete
commits: 0
plan_head_before: cc584a9e6b5707c3df9a18478e61862729edbb54
plan_head_after: cc584a9e6b5707c3df9a18478e61862729edbb54
actuals:
  tokens: 2000
  tasks: 3
  commits: 0
completed: 2026-12-16
---

# Phase 6 Plan 09: Release tag Summary

Annotated tag `v0.1.0` now points at the commit that passed the install rehearsal, `cc584a9e6b5707c3df9a18478e61862729edbb54`. It was created locally; no remote exists and nothing was pushed.

`commits: 0` is correct. The plan changes no files; its only artifact is the git ref `refs/tags/v0.1.0`. The commit that holds this SUMMARY lands after the tag, as expected, and the tag still pins cc584a9.

## Task results

1. Task 1 (tracer, verification only): the precondition held (newest `eval/results/heldout-20261216T095828Z.json` verdict pass). Tree clean before and after. `scripts/hermes-install-rehearsal` exited 0 with last line `rehearsal: OK cc584a9e6b5707c3df9a18478e61862729edbb54`, equal to HEAD. Pinned `hermes plugins update` was refused, `install --force --ref` moved the pin, and the plugin loaded on Hermes v1.0.2 and v1.0.3. `git remote` was empty and no v0.1.0 tag existed.
2. Task 2 (checkpoint:decision, gate blocking-human): the user saw the release SHA, the rehearsal result, the gate summary and the caveats. Their answer, exactly: **tag**.
   - Caveats shown: heldout point-estimate pass (hit@5 0.80 against 0.7163) but interval lower bound 0.692 is below 0.7163; paraphrase and multihop are weak; one contract timing flake.
3. Task 3: re-checked that cc584a9 is an ancestor of HEAD and that v0.1.0 did not exist. Created the tag on the recorded SHA (not on HEAD):
   `git tag -a v0.1.0 -m "typedb_brain v0.1.0 (TypeDB 3.16.0-rc1, Hermes v1.0.2)" cc584a9e6b5707c3df9a18478e61862729edbb54`

## Tag verification

- `git rev-parse 'v0.1.0^{commit}'` prints `cc584a9e6b5707c3df9a18478e61862729edbb54`, equal to the rehearsed SHA.
- `git cat-file -t v0.1.0` prints `tag` (annotated). Tag object: `b86623b13322a8681cf23cae8a3b9e234944ae61`.
- `git remote` prints nothing. Nothing pushed.

## Requirements

- EVAL-06 met: tag on the rehearsed commit plus a passing install rehearsal at that SHA. The real core `hermes update` was not run; the accepted proxy is amendment A-2 (pinned update refused, pin moved with `--force --ref`, plugin loads).
- EVAL-05 open: needs the user's own confirmation of recall in real sessions over the daily-driver period. Phase verification stays `human_needed`. EVAL-05 is not marked complete.

## Install command for TaxOn and the daily driver

From the README, with the SHA resolved from the tag:

```bash
hermes plugins install "file:///Users/cell/dev_local/hermes-second-brain#src/typedb_brain" --ref cc584a9e6b5707c3df9a18478e61862729edbb54 --enable --yes-deps
```

## Daily-driver steps (EVAL-05, H-9, H-10)

1. Install with the command above; `hermes memory status` shows typedb_brain.
2. For every existing project database, run `uv run brain export SLUG`, then `uv run brain migrate SLUG` (schema v3). Memory stays off with a notice until the migrate has run.
3. Set `memory.project` and the `TYPEDB_BRAIN_*` values as the README says.
4. Use Hermes for real work over several days. In later sessions ask about facts, decisions and preferences from earlier sessions.
5. Check `uv run brain status SLUG` and review candidates with `uv run brain review SLUG`.
6. Watch extraction and supersede precision: wrong supersessions, junk or duplicate notes, unintended steering notes. Note each one for the patch tag v0.1.1. Daily-use fixes go into a new tag, never a moved v0.1.0.

Expected: facts from earlier sessions are recalled correctly when relevant, current rather than superseded, never from another project, and turns stay as fast as without memory.

## Deviations from Plan

None. Plan executed as written; the tag was created only after the user's explicit "tag".

## Known Stubs

None.

## Threat Flags

None.

## Self-Check: PASSED

- tag v0.1.0 resolves to cc584a9e6b5707c3df9a18478e61862729edbb54, type tag, no remote
