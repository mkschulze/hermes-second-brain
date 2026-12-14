# Phase 3: Recall Engine & Dev Baseline - Discussion Log

> **Audit trail only.** Do not use as input to planning, research, or execution agents.
> Decisions are captured in CONTEXT.md — this log preserves the alternatives considered.

**Date:** 2026-12-14
**Phase:** 3-Recall Engine & Dev Baseline
**Areas discussed:** Embedding & policy schema, Eval sets, Developer interface

---

## Embedding & policy schema

| Option | Description | Selected |
|--------|-------------|----------|
| fastembed==0.9.1 | In-process ONNX; benchmarked on 3.14 | ✓ |
| Ollama over HTTP | Adds a daemon | |
| embeddinggemma-300m default | Best toy-set separation, 7 ms/query, Gemma licence | ✓ |
| jina-embeddings-v2-base-de default | Apache-2.0, 2 GB RSS | |
| Policy as schema functions (migration 0002) | One definition, `redefine fun` later | ✓ |
| Policy inline in recall queries | No migration, two copies of the policy | |
| Hosted: port + config only | No hosted adapter yet | ✓ |
| Hosted: one Voyage adapter (urllib) | Proves the opt-in path end to end now | |

**User's choice:** Accept all; hosted embedder "Port + config only"

---

## Eval sets

| Option | Description | Selected |
|--------|-------------|----------|
| 8 categories, 14 dev / 10 heldout each | Includes anaphora and cross-lingual | ✓ |
| 6 categories, 17 dev / 10 heldout each | Drops anaphora and cross-lingual | |
| Heldout sealed as plaintext out of tree | Manifest with hashes in the repo | (Claude's discretion) |
| Heldout as encrypted blob with a user passphrase | Phase 6 asks for the passphrase | |
| Synthetic + user extras | 10-20 private real paraphrases | |
| Synthetic only | Claude authors all queries | ✓ |
| Target = point minus 10 pts | Fixed margin | ✓ |
| Target = Wilson lower bound rounded down to 5 | Follows sample size | |
| User sets the number | Extra pause | |

**User's choice:** Accept all; sealing "You decide"; "Synthetic only"; "Point minus 10 pts"

---

## Developer interface

| Option | Description | Selected |
|--------|-------------|----------|
| `brain recall SLUG "query" [--trace]` + dev-only eval runner | Eval not shipped | ✓ |
| Also ship `brain eval` | Eval as a CLI subcommand | |

**User's choice:** Accept all

---

## Decided autonomously

[auto] [Recall] — Q: "Vector query shape" → Selected: "S1 exact stage then policy stage, parity test vs numpy" (reversible technical — decided autonomously: one query module plus one test)
[auto] [Recall] — Q: "Fusion and ranking defaults" → Selected: "RRF k=60, weights 1.0, hop decay 0.6, factors clamped [0.5, 1.2]" (reversible technical — decided autonomously: config values)
[auto] [Recall] — Q: "Relevance floor" → Selected: "start 0.42 / 0.35, final values from a dev sweep" (reversible technical — decided autonomously: config plus calibration)
[auto] [Recall] — Q: "Budget" → Selected: "3,000 chars, max 8 notes, greedy skip-and-continue" (reversible technical — decided autonomously: config)
[auto] [Recall] — Q: "Embedder not ready" → Selected: "return empty, never download on the recall path" (reversible technical — decided autonomously: one flag)
[auto] [Recall] — Q: "Session de-duplication" → Selected: "caller passes already_injected; no engine state" (reversible technical — decided autonomously: one argument)
[auto] [Recall] — Q: "Writes on the recall path" → Selected: "READ transaction only, TSV9 asserted; no last_used_at touch" (reversible technical — decided autonomously: structural)
[auto] [Safety] — Q: "Embedder input" → Selected: "secret-filtered text only (CleanText)" (reversible technical — decided autonomously: one type at the port)
[auto] [Trace] — Q: "Reasons for policy-filtered notes" → Selected: "diagnostic lookups only when trace=True" (reversible technical — decided autonomously: separate code path)
[auto] [Eval] — Q: "Statistics" → Selected: "stdlib Wilson, cluster bootstrap, exact McNemar" (reversible technical — decided autonomously: a few lines each)
[auto] [Eval] — Q: "Distractors and embedding cache" → Selected: "near-miss notes + ~2,000 seeded background; gitignored .eval-cache/" (reversible technical — decided autonomously: fixture tooling)
[auto] [Eval] — Q: "Cross-project canary" → Selected: "A/B databases, control on A, 0 leaks on B" (reversible technical — decided autonomously: one test)

## Claude's Discretion

- Heldout sealing: plaintext out of tree (`~/.local/share/typedb_brain/heldout/`, 0700/0600), manifest with hashes in the repo, loader refuses without `--confirm-heldout` and a matching hash. This avoids a passphrase prompt during autonomous execution.
- Module split, fixture layout, trace field names beyond Pattern 5, result file layout, model cache directory parameter.

## Deferred Ideas

- Hosted embedder adapters (Voyage, OpenAI)
- Real-session query phrasings from `~/.hermes` (Phase 6 daily-driver period)
- `brain eval` as a shipped subcommand
