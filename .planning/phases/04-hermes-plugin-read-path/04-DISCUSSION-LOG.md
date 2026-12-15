# Phase 4: Hermes Plugin Read Path - Discussion Log

> **Audit trail only.** Do not use as input to planning, research, or execution agents.
> Decisions are captured in CONTEXT.md — this log preserves the alternatives considered.

**Date:** 2026-12-15
**Phase:** 4-Hermes Plugin Read Path
**Areas discussed:** Packaging & test harness, Model provisioning, Recall rendering, Trivial turns

---

## Packaging & test harness

| Option | Description | Selected |
|--------|-------------|----------|
| `src/typedb_brain/` = plugin dir, installed by 40-char SHA | Verified on v1.0.2, v1.0.3, main | ✓ |
| pip entry point | Wiped by `hermes pm repair` | |
| Contract + opt-in E2E tiers, `ruamel.yaml==0.18.16`, `.hermes-ref` clone | Real manager and real AIAgent | ✓ |
| Contract tier only | Less proof of fence placement and agent_context behaviour | |

**User's choice:** Accept all

---

## Model provisioning

| Option | Description | Selected |
|--------|-------------|----------|
| Explicit command | One setup step; no surprise download | |
| Background download | First session downloads in the background with a notice | ✓ |
| You decide | | |

**User's choice:** Background download

---

## Recall rendering

| Option | Description | Selected |
|--------|-------------|----------|
| Inert block only | Fewer tokens | ✓ |
| Block + static system line | ~40 tokens per request, stronger counter to the host's "authoritative" wording | |
| You decide | | |

**User's choice:** Inert block only

---

## Trivial turns

| Option | Description | Selected |
|--------|-------------|----------|
| Skip trivial turns | Less extraction noise | |
| Store everything | Complete history | |
| You decide | | ✓ |

**User's choice:** You decide (Claude: store everything)

---

## Decided autonomously

[auto] [Read path] — Q: "Deadline and budget" → Selected: "own 1.5 s deadline, in-flight guard, breaker; 3,000 chars" (reversible technical — decided autonomously: config)
[auto] [Read path] — Q: "Embedder not ready" → Selected: "return empty while warm-up runs" (reversible technical — decided autonomously: one flag)
[auto] [Read path] — Q: "queue_prefetch" → Selected: "documented no-op" (reversible technical — decided autonomously: one method)
[auto] [Read path] — Q: "Engine exceptions" → Selected: "absorbed, code-only log, breaker failure" (reversible technical — decided autonomously: wrapper)
[auto] [Read path] — Q: "Recall cache" → Selected: "none; later keyed by database" (reversible technical — decided autonomously: not built)
[auto] [Read path] — Q: "recall_status" → Selected: "reset per prefetch" (reversible technical — decided autonomously: one field)
[auto] [Write path] — Q: "What is stored" → Selected: "user/assistant text only, stripped and filtered" (reversible technical — decided autonomously: one function)
[auto] [Write path] — Q: "Writer" → Selected: "bounded queue, primary-only writer thread" (reversible technical — decided autonomously: one class)
[auto] [Contract] — Q: "Hooks and state" → Selected: "**kwargs everywhere, no module state, lazy I/O" (reversible technical — decided autonomously: contract tests)
[auto] [Config] — Q: "Credentials and project" → Selected: "get_secret from profile .env; cfg_get memory.project, strict slug" (reversible technical — decided autonomously: config read)
[auto] [Docs] — Q: "Stale layout constraint" → Selected: "update CLAUDE.md / PROJECT.md" (reversible technical — decided autonomously: docs)

## Claude's Discretion

- Trivial turns: store everything (episodes are raw history; Phase 5 extraction can skip them).
- Model cache: shared `~/.local/share/typedb_brain/models` (override `TYPEDB_BRAIN_MODEL_DIR`); per-profile state under `plugin_data_dir`.
- Breaker thresholds, header wording, date format, short-id length, notice texts, module split.

## Deferred Ideas

- Static system_prompt_block reinforcement
- `plugins.isolation: host`
- Dashboard/Desktop config-save round trips (daily-driver period)
