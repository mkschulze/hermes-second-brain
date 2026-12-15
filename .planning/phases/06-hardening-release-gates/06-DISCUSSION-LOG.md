# Phase 6: Hardening & Release Gates - Discussion Log

> **Audit trail only.** Do not use as input to planning, research, or execution agents.
> Decisions are captured in CONTEXT.md — this log preserves the alternatives considered.

**Date:** 2026-12-15
**Phase:** 6-Hardening & Release Gates
**Areas discussed:** Purge, Release, Gate order

---

## Purge

| Option | Description | Selected |
|--------|-------------|----------|
| Accept all | Value via no-echo prompt; delete notes, redact transcripts/concepts; rebuild DB; delete tainted exports; scan spool | ✓ |
| Change Q1 (target) | Purge by note id only | |
| Change Q2/Q3 (delete+rebuild) | Redact in place without rebuild | |
| Discuss deeper | One question at a time | |

**User's choice:** Accept all

---

## Release

| Option | Description | Selected |
|--------|-------------|----------|
| Local file:// URL | Tag locally; TaxOn pins the local repo path at the sha | ✓ |
| Private GitHub repo | Create a private repo and push main plus the tag | |
| You decide | Pick at release time, ask before any push | |

**User's choice:** Local file:// URL

| Option | Description | Selected |
|--------|-------------|----------|
| v0.1.0 | Matches pyproject; RC-backed first release | ✓ |
| v1.0.0 | Matches milestone name; bump pyproject | |
| You decide | Claude picks | |

**User's choice:** v0.1.0

---

## Gate order

| Option | Description | Selected |
|--------|-------------|----------|
| Tag first, then daily-drive | Heldout gate, then tag; daily use on the tagged release; phase stays human_needed | ✓ |
| Daily-drive first, then tag | Daily use on HEAD; phase pauses days before the tag | |
| You decide | Claude picks | |

**User's choice:** Tag first, then daily-drive

---

## Decided autonomously

[auto] [Drills] — Q: "Fault drill form" → Selected: "pytest integration test per fault, p95 latency vs no-fault baseline" (reversible technical — decided autonomously: tests only)
[auto] [Volume] — Q: "Corpus at 1k/10k/50k" → Selected: "dev fixtures + seeded background generator, cached real embeddings" (reversible technical — decided autonomously: test tooling only)
[auto] [Volume] — Q: "Where it runs" → Selected: "slow-marked integration test + eval/results/volume-*.json" (reversible technical — decided autonomously: one marker)
[auto] [Batching] — Q: "last_used_at" → Selected: "in-memory map flushed by the writer queue per interval and on shutdown" (reversible technical — decided autonomously: internal)
[auto] [Audit] — Q: "brain audit-secrets" → Selected: "SecretFilter detection over content/transcripts/concepts, never prints values, exit 1 on findings" (reversible technical — decided autonomously: additive read-only command)
[auto] [Heldout] — Q: "Gate command" → Selected: "python -m eval.heldout_gate, --confirm-heldout, report-only without it, human checkpoint" (reversible technical — decided autonomously: eval tooling)
[auto] [Heldout] — Q: "Run log" → Selected: "append-only runs.jsonl beside the sealed set + eval/results file" (reversible technical — decided autonomously: a file location)
[auto] [Hardening] — Q: "STATE Phase 6 concerns" → Selected: "IN-09, IN-05, Phase 5 SECURITY follow-ups, hermes update check, rehearsal at release HEAD in scope" (reversible technical — decided autonomously: planner scope)
[auto] [Release] — Q: "README data flow" → Selected: "names Hermes' host/auxiliary LLM, Gemma terms, extraction off switch" (reversible technical — decided autonomously: docs text)

## Claude's Discretion

Module split, purge placeholder text, flush interval default, drill latency margin, volume report layout.

## Deferred Ideas

Hosted git remote; daily-driver observations; roadmap wording fixes.
