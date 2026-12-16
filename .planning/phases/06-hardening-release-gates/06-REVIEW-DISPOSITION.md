---
phase: 06
review: 06-REVIEW.md
titles: json
findings:
  - id: WR-01
    severity: warning
    disposition: open
    title: "Spool jobs containing U+2028, U+2029 or U+0085 can never be loaded (silent, permanent loss of that extraction window)"
  - id: WR-02
    severity: warning
    disposition: open
    title: "`--export-root` / `--spool-root` replace the default locations, but the runbook tells the user to add them; purge can exit 0 with plaintext left behind"
  - id: WR-03
    severity: warning
    disposition: open
    title: "A second `initialize()` that fails to resolve config leaves the provider writing, and a changed slug keeps writing to the old project's database"
  - id: WR-04
    severity: warning
    disposition: open
    title: "The heldout gate records HEAD but not whether the working tree is dirty"
  - id: IN-01
    severity: info
    disposition: open
    title: "Verdict rounds to 4 places, prediction does not"
  - id: IN-02
    severity: info
    disposition: open
    title: "`brain spool --retry` resets the batch before it knows the file can be moved"
  - id: IN-03
    severity: info
    disposition: open
    title: "Hard-coded personal absolute path in the README and pinned by a test"
  - id: IN-04
    severity: info
    disposition: open
    title: "Runbook step 4 tells the user to `brain restore` in a case where it must refuse"
open: 8
total: 8
recorded: 2026-12-16T11:27:09.918Z
---

# Phase 06: Code Review Disposition

| Finding | Severity | Disposition | Source |
|---------|----------|-------------|--------|
| WR-01 | warning | open | - |
| WR-02 | warning | open | - |
| WR-03 | warning | open | - |
| WR-04 | warning | open | - |
| IN-01 | info | open | - |
| IN-02 | info | open | - |
| IN-03 | info | open | - |
| IN-04 | info | open | - |

Dispositions: `open` (recorded, not yet triaged), `fixed`, `skipped`, `deferred`.
Set `deferred` by hand and put the reason in the Source cell; both are preserved. A `|` in the reason is kept as prose and escaped on the next run.
Re-running the gate keeps every row it can. A row the current review no longer reports is kept and its Source cell flagged, so a finding does not leave this record silently. ONE exception: when a finding id is REUSED by a different finding, the earlier decision cannot keep a row — the id is taken — and it is dropped. A RECORDED decision (anything but `open`) is named on the console when that happens; a row still at `open` is replaced silently, because `open` records no decision to lose.
