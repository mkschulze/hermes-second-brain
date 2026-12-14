# Phase 2: Safety Kernel & Schema v1 - Discussion Log

> **Audit trail only.** Do not use as input to planning, research, or execution agents.
> Decisions are captured in CONTEXT.md — this log preserves the alternatives considered.

**Date:** 2026-12-14
**Phase:** 2-Safety Kernel & Schema v1
**Areas discussed:** Schema v1, Secret filter, CLI and database lifecycle

---

## Schema v1

| Option | Description | Selected |
|--------|-------------|----------|
| At most one review decision per note; change of mind = superseding note | History stays in the graph | ✓ |
| Many review decisions per note, latest wins | History on the review relation | |
| Retraction relation in v1 now | Operation ships in Phase 5 | ✓ |
| Add retraction by migration in Phase 5 | Smaller v1 schema | |
| Turn text in its own `transcript` attribute | No shared attribute node with notes | ✓ |
| Reuse `content` | One attribute type | |

**User's choice:** Accept all

---

## Secret filter

| Option | Description | Selected |
|--------|-------------|----------|
| Tighter matching | Require a digit or symbol in a suspected key body; fewer benign words lost, a few oddly shaped keys could slip through | ✓ |
| Fail-closed bias | Redact on doubt; benign hyphenated words masked for good | |
| You decide | | |
| Credentials only | Tax IDs and IBANs stay in memory and can be recalled | ✓ |
| Also mask PII | Tax IDs and IBANs masked before storage; never recallable | |
| You decide | | |

**User's choice:** Tighter matching; Credentials only

---

## CLI and database lifecycle

| Option | Description | Selected |
|--------|-------------|----------|
| `brain` | Matches ROADMAP and docs | ✓ |
| `typedb-brain` | Less clash risk in Hermes' shared venv | |
| Only lifecycle.py creates databases (init + restore) | Structural test | ✓ |
| Restore only into a database `brain init` created | Two-step restore | |
| Slug `^[a-z][a-z0-9_]{0,47}$` via fullmatch | Trailing newline cannot pass | ✓ |
| Also allow hyphens | | |

**User's choice:** Accept all

---

## Decided autonomously

[auto] [Writes] — Q: "Idempotent write pattern" → Selected: "match not {...}; insert for attributes, put only for concepts and attribute-less relations" (reversible technical — decided autonomously: query text in one module)
[auto] [Writes] — Q: "Timestamps" → Selected: "UtcDatetime wrapper" (reversible technical — decided autonomously: one helper)
[auto] [Secrets] — Q: "Filter layer order" → Selected: "local first and primary, Hermes second when importable" (reversible technical — decided autonomously: filter internals)
[auto] [Secrets] — Q: "Choke point" → Selected: "one CleanText type" (reversible technical — decided autonomously: one type plus a structural test)
[auto] [Logs] — Q: "Driver errors in logs" → Selected: "log only [CODE]" (reversible technical — decided autonomously: one logging helper)
[auto] [Lifecycle] — Q: "Re-init of an existing database" → Selected: "refused" (reversible technical — decided autonomously: one check)
[auto] [Migrations] — Q: "How to prove the runner" → Selected: "test-only migration 0002 on a populated database" (reversible technical — decided autonomously: test fixture)
[auto] [Export] — Q: "RC-bump enforcement" → Selected: "runbook plus manifest.json, no brain-up guard" (reversible technical — decided autonomously: docs and one file)
[auto] [NUL] — Q: "Success criterion 3 byte-exact NUL" → Selected: "assert Phase 1 strip/reject behaviour" (reversible technical — decided autonomously: locked in Phase 1)

## Claude's Discretion

Module split, query text, JSONL layout, error-code taxonomy, extra CLI flags, default export directory, default embedding config constant.

## Deferred Ideas

PII masking (Steuer-ID, IBAN); brain-up digest guard; loopback guard in Settings()/connect() for Phase 4.
