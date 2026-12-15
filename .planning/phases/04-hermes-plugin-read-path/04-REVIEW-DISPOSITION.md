---
phase: 04
review: 04-REVIEW.md
titles: json
findings:
  - id: IN-01
    severity: info
    disposition: open
    title: "`_download_failed` is written and never read (carried, unchanged)"
  - id: IN-02
    severity: info
    disposition: open
    title: "Provider state shared across threads is only partly synchronised (carried, unchanged)"
  - id: IN-03
    severity: info
    disposition: open
    title: "A write-side failure posts the \"memory recall paused\" notice (carried, unchanged)"
  - id: IN-04
    severity: info
    disposition: open
    title: "A private name is imported across modules (carried, unchanged)"
  - id: IN-05
    severity: info
    disposition: open
    title: "The e2e tier writes the real TypeDB password into pytest tmp, and nothing pins the test server to port 1760 (carried, unchanged)"
  - id: IN-06
    severity: info
    disposition: open
    title: "`initialize()` is not idempotent (carried, unchanged)"
  - id: IN-07
    severity: info
    disposition: open
    title: "Recall drops a healthy Backend on any non-ValueError, including an embedder failure (carried, unchanged)"
  - id: IN-08
    severity: info
    disposition: open
    title: "Stale comment after the `sync_turn` early return (residual)"
  - id: IN-09
    severity: info
    disposition: open
    title: "A turn that always times out is retried forever and blocks the queue behind it (new, judgment)"
  - id: WR-01
    severity: warning
    disposition: fixed
    title: "The outage-vs-poison split is by exception class (fixed: requires human verification)"
  - id: WR-02
    severity: warning
    disposition: fixed
    title: "The 650 ms request timeout also covers the open handshake (fixed: requires human verification)"
  - id: WR-03
    severity: warning
    disposition: fixed
    title: "A test assertion is vacuous"
  - id: CR-01
    severity: critical
    disposition: fixed
    title: "One shared Backend closed by whichever thread fails first"
  - id: CR-02
    severity: critical
    disposition: fixed
    title: "The writer waited the full 30 s cool-off after every failure"
  - id: WR-04
    severity: warning
    disposition: fixed
    title: "Recall request timeout (2.0 s) exceeded the recall deadline (1.5 s)"
  - id: WR-05
    severity: warning
    disposition: fixed
    title: "Prefetch-triggered warm-up ignored `agent_context` and was not rate limited"
  - id: WR-06
    severity: warning
    disposition: fixed
    title: "Hermes imports in `_resolve()` were outside the try block"
  - id: WR-07
    severity: warning
    disposition: fixed
    title: "Wall-clock and thread-count assertions were flaky under load"
  - id: WR-08
    severity: warning
    disposition: fixed
    title: "The tests gave false assurance about F-B and cool-off behaviour"
open: 9
total: 19
recorded: 2026-12-15T12:22:44.345Z
---

# Phase 04: Code Review Disposition

| Finding | Severity | Disposition | Source |
|---------|----------|-------------|--------|
| IN-01 | info | open | - |
| IN-02 | info | open | - |
| IN-03 | info | open | - |
| IN-04 | info | open | - |
| IN-05 | info | open | - |
| IN-06 | info | open | - |
| IN-07 | info | open | - |
| IN-08 | info | open | - |
| IN-09 | info | open | - |
| WR-01 | warning | fixed | 04-REVIEW-FIX.md (not in the current review) |
| WR-02 | warning | fixed | 04-REVIEW-FIX.md (not in the current review) |
| WR-03 | warning | fixed | 04-REVIEW-FIX.md (not in the current review) |
| CR-01 | critical | fixed | 04-REVIEW-FIX.iter2.md (not in the current review) |
| CR-02 | critical | fixed | 04-REVIEW-FIX.iter2.md (not in the current review) |
| WR-04 | warning | fixed | 04-REVIEW-FIX.iter2.md (not in the current review) |
| WR-05 | warning | fixed | 04-REVIEW-FIX.iter2.md (not in the current review) |
| WR-06 | warning | fixed | 04-REVIEW-FIX.iter2.md (not in the current review) |
| WR-07 | warning | fixed | 04-REVIEW-FIX.iter2.md (not in the current review) |
| WR-08 | warning | fixed | 04-REVIEW-FIX.iter2.md (not in the current review) |

Dispositions: `open` (recorded, not yet triaged), `fixed`, `skipped`, `deferred`.
Set `deferred` by hand and put the reason in the Source cell; both are preserved. A `|` in the reason is kept as prose and escaped on the next run.
Re-running the gate keeps every row it can. A row the current review no longer reports is kept and its Source cell flagged, so a finding does not leave this record silently. ONE exception: when a finding id is REUSED by a different finding, the earlier decision cannot keep a row — the id is taken — and it is dropped. A RECORDED decision (anything but `open`) is named on the console when that happens; a row still at `open` is replaced silently, because `open` records no decision to lose.
