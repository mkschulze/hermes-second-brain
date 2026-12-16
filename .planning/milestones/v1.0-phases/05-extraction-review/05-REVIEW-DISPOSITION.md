---
phase: 05
review: 05-REVIEW.md
titles: json
findings:
  - id: WR-01
    severity: warning
    disposition: fixed
    title: "A reply that only names `#id` authorised accept and reject"
  - id: WR-02
    severity: warning
    disposition: fixed
    title: "Coverage inheritance raced with the asynchronous capture"
  - id: WR-03
    severity: warning
    disposition: fixed
    title: "The tool-key secrecy test could not fail"
  - id: CR-01
    severity: critical
    disposition: fixed
    title: "Chat accept/reject can be driven by an injected instruction"
  - id: WR-04
    severity: warning
    disposition: fixed
    title: "Terminal `failed` discards the window"
  - id: WR-05
    severity: warning
    disposition: fixed
    title: "Pending nudge inside the recall deadline"
  - id: WR-06
    severity: warning
    disposition: fixed
    title: "Tool output counted raw against the capture cap"
  - id: WR-07
    severity: warning
    disposition: fixed
    title: "Capture on the hook thread and unlocked state"
  - id: WR-08
    severity: warning
    disposition: skipped
    title: "R-A, job id ignores the session"
open: 0
total: 9
unparsed: 13
recorded: 2026-12-15T21:42:09.862Z
---

# Phase 05: Code Review Disposition

| Finding | Severity | Disposition | Source |
|---------|----------|-------------|--------|
| WR-01 | warning | fixed | 05-REVIEW-FIX.md (not in the current review) |
| WR-02 | warning | fixed | 05-REVIEW-FIX.md (not in the current review) |
| WR-03 | warning | fixed | 05-REVIEW-FIX.md (not in the current review) |
| CR-01 | critical | fixed | 05-REVIEW-FIX.iter3.md (not in the current review) |
| WR-04 | warning | fixed | 05-REVIEW-FIX.iter3.md (not in the current review) |
| WR-05 | warning | fixed | 05-REVIEW-FIX.iter3.md (not in the current review) |
| WR-06 | warning | fixed | 05-REVIEW-FIX.iter3.md (not in the current review) |
| WR-07 | warning | fixed | 05-REVIEW-FIX.iter3.md (not in the current review) |
| WR-08 | warning | skipped | 05-REVIEW-FIX.iter3.md (not in the current review) |

Dispositions: `open` (recorded, not yet triaged), `fixed`, `skipped`, `deferred`.
Set `deferred` by hand and put the reason in the Source cell; both are preserved. A `|` in the reason is kept as prose and escaped on the next run.
Re-running the gate keeps every row it can. A row the current review no longer reports is kept and its Source cell flagged, so a finding does not leave this record silently. ONE exception: when a finding id is REUSED by a different finding, the earlier decision cannot keep a row — the id is taken — and it is dropped. A RECORDED decision (anything but `open`) is named on the console when that happens; a row still at `open` is replaced silently, because `open` records no decision to lose.
