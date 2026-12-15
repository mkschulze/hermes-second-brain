# Phase 5: Extraction & Review - Discussion Log

> **Audit trail only.** Do not use as input to planning, research, or execution agents.
> Decisions are captured in CONTEXT.md — this log preserves the alternatives considered.

**Date:** 2026-12-15
**Phase:** 5-Extraction & Review
**Areas discussed:** Extraction route & persisted state, Steering-note safety, Review UX & eval

---

## Extraction route & persisted state

| Option | Description | Selected |
|--------|-------------|----------|
| ctx.llm auxiliary task (first framing) | Host-owned auth, no new dependency | ✓ (first answer, then corrected) |
| Host LLM + spike (corrected framing) | Provider builds PluginLlm itself (collector exposes no ctx.llm), registers aux task; no stop_reason; spike first, SDK fallback | ✓ |
| Anthropic SDK + own key | New dependency, exact refusal handling, fails on OAuth-only | |
| Both | Host default, SDK when a key is set | |
| Migration 0003 extraction state | Persisted in graph, visible in brain status | ✓ |
| Spool files only | No schema change, progress lost with plugin_data_dir | |

**User's choice:** Accept all; after the correction (05-RESEARCH Pitfall 9 verified in source), "Host LLM + spike (Recommended)".
**Notes:** The first summary overstated `ctx.llm` availability; re-asked with the accurate trade-offs.

---

## Steering-note safety

| Option | Description | Selected |
|--------|-------------|----------|
| Tool output: pass, facts only | Untrusted marking; code caps at project_fact/learned_workflow | ✓ |
| Tool output: exclude entirely | Smallest surface, loses tool-only facts | |
| Agent approval: only with intent | Remember needs recent user support; accept needs a user turn after list | ✓ |
| Agent approval: always | PLUG-06 as written | |
| Extraction on by default | No setup, model spend per session | ✓ |
| Extraction opt-in | Config flag first | |

**User's choice:** Pass, facts only; Only with intent; On by default

---

## Review UX & eval

| Option | Description | Selected |
|--------|-------------|----------|
| brain review subcommands | Scriptable | |
| brain review interactive loop | Batch-friendly | ✓ |
| Both | More code | |
| Mini-eval fixtures only | No token spend | ✓ |
| Plus one real-model run | Measures real supersede precision | |

**User's choice:** Interactive loop; Fixtures only

---

## Decided autonomously

[auto] [Pipeline] — Q: "Triggers" → Selected: "pre_compress, session_end, periodic windows; copy, filter, spool, enqueue, return fast; primary only" (reversible technical — decided autonomously: hook code)
[auto] [Pipeline] — Q: "Spool" → Selected: "filtered JSONL, 0600, plugin_data_dir, deleted after commit" (reversible technical — decided autonomously: file format)
[auto] [Pipeline] — Q: "Failures" → Selected: "keep pending, backoff, failed after N, no repair call" (reversible technical — decided autonomously: retry policy)
[auto] [Pipeline] — Q: "Output validation" → Selected: "complete_structured + own validator, version on derivation" (reversible technical — decided autonomously: module)
[auto] [Pipeline] — Q: "Writes" → Selected: "commit plan through the single writer; deterministic note ids" (reversible technical — decided autonomously: internal)
[auto] [Reconcile] — Q: "Order" → Selected: "hash no-op, T_dup/T_rel bands with token guard, indices not ids" (reversible technical — decided autonomously: config and prompt)
[auto] [Reconcile] — Q: "Supersede gates" → Selected: "code gates, failures downgrade to contradicts, cap 3 per window" (reversible technical — decided autonomously: gating code)
[auto] [Reconcile] — Q: "Concept names" → Selected: "canon_concept before SecretFilter.clean" (reversible technical — decided autonomously: helper)
[auto] [Tools] — Q: "Agent tools" → Selected: "memory_recall/link/remember + review list/accept/reject, primary only" (reversible technical — decided autonomously: tool schemas)
[auto] [MEMORY.md] — Q: "Mirror" → Selected: "target memory only; add/replace/remove mapping" (reversible technical — decided autonomously: mapping)
[auto] [CLI] — Q: "Notes commands" → Selected: "brain notes list/show/edit/retract, brain status counts" (reversible technical — decided autonomously: CLI surface)
[auto] [CLI] — Q: "Retraction" → Selected: "placeholder content, vector removed, content_hash kept" (reversible technical — decided autonomously: repository method)
[auto] [Recall] — Q: "Pending nudge" → Selected: "one line in first prefetch block when candidates pend" (reversible technical — decided autonomously: render line)
[auto] [Hygiene] — Q: "Phase 4 follow-ups" → Selected: "idempotent initialize, primary gating, per-role Backends" (reversible technical — decided autonomously: internal)

## Claude's Discretion

- learned_workflow with shell commands: live, evidence_role recorded, unverified flag in recall.
- MEMORY.md remove: retraction only for mirror-created notes; redact vs soft exclusion left to the planner.

## Deferred Ideas

- brain extract --replay; cross-encoder/reflection; real-model supersede eval (Phase 6 daily driver); SDK adapter as spike fallback only; USER.md mirroring (out of scope).
