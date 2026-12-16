# Hermes Second Brain (`typedb_brain`)

## What This Is

Long-term agent memory for Hermes Agent (Nous Research), stored as a linked knowledge graph in TypeDB and shipped as a Hermes MemoryProvider plugin (`typedb_brain`). It keeps small atomic notes, concepts, typed links between notes, provenance per session, and full history (bitemporal, never overwritten), and recalls relevant notes automatically before each model call using vector similarity plus graph expansion. Generic Hermes memory for the user's own projects, one isolated memory per project; TaxOn is the first consumer via a pinned release.

## Core Value

Before every model call, Hermes gets the right prior knowledge for the current project — current, approved, and never leaked from another project or containing a secret.

## Requirements

### Validated

- ✓ Own TypeDB container (127.0.0.1:1760 gRPC, 1761 HTTP, digest-pinned, named volume) and own non-admin TypeDB user; admin password rotated — Phase 1
- ✓ Driver facts the schema and recall rely on are proven by tests (`docs/driver-facts.md`, F1-F24) — Phase 1
- ✓ Safety kernel: secret filter (one `CleanText` choke point, fail closed), bound values, allow-listed identifiers; one database per project via `brain init`; schema v1 with versioned migrations; bitemporal history; export/restore (native + JSONL) with RC-bump runbook — Phase 2
- ✓ Recall engine over fixtures: vector (exact two-stage S1) + concept + 1-2 hop expansion, RRF and recency/staleness/link factors, absolute floor, budget, trace; policy as schema functions (migration 0002); local fastembed default (google/embeddinggemma-300m), hosted providers refused until an adapter exists; `brain recall --trace`; eval harness with 112-query dev set, cross-project canary (0 leaks), sealed 80-query heldout (never run); dev baseline hit@5 0.8163, heldout target 0.7163 — Phase 3
- ✓ Hermes plugin read path: `src/typedb_brain/` is the plugin directory (install by 40-char SHA, verified on v1.0.2 and loads on v1.0.3 without reinstall); `prefetch` with own 1.5 s deadline, in-flight guard and circuit breaker renders an inert fenced block inside `<memory-context>`; `sync_turn` fence-strips and secret-filters (rolling tail) and a primary-only background writer stores episodes (one Backend per role, capped exponential retry, outage codes never drop a turn); cron recalls only, subagent suppressed by the host; memory off without `memory.project`; background model download for primary only — Phase 4
- ✓ Extraction & review: `on_pre_compress`/`on_session_end`/periodic windows spool a filtered window and an extract thread calls the host LLM (`PluginLlm`, auxiliary task `typedb_brain_extraction`, default claude-sonnet-5-5, versioned prompt/schema `extract_v1`); code-gated reconcile (exact hash, T_dup 0.97/T_rel 0.50, token guard, supersede gates, cap 3) with migration 0003 batch markers so a second pass adds nothing; SAFE-04 steering gate (word-bounded backed user quote, polarity) caps tool/assistant evidence to facts; steering notes are candidates until accepted in chat (reply naming `#short`) or `brain review`; `memory_recall/link/remember` with intent guards; MEMORY.md mirror (remove = soft retraction); `brain notes list/show/edit/retract`, `brain status` — Phase 5
- ✓ Hardening & release gates: heldout gate run once after user confirmation (hit@5 0.80 vs target 0.7163, 0 cross-project leaks; Wilson lower bound 0.692); fault drills keep turn latency; volume 1k/10k/50k (p95 231 ms at 50k); batched `last_used_at`; `brain audit-secrets`; `brain purge` (no-echo value, typed-slug confirm, export, drop and restore, spool/export cleanup, rehearsal finds no residue); `brain spool` list/retry; README data flow and Gemma terms; tag `v0.1.0` (cc584a9) installable by 40-char SHA; daily-driver period confirmed by the user — Phase 6

- ✓ TypeDB 3.16 (RC, pinned) schema: `note` with four subtypes (`user_preference`, `project_fact`, `architectural_rule`, `learned_workflow`), `concept`, `episode`, typed note links, `mention`, `derivation` — v1.0
- ✓ Bitemporal attributes: `valid_from` (when true) and `recorded_at` (when learned); `last_used_at` for stale ranking — v1.0
- ✓ Never delete knowledge: contradiction adds a `supersedes` link; old note stays, superseded notes are excluded from recall — v1.0
- ✓ Vector attribute (`vector(N, "float32") @index(hnsw:cosine)`) on notes; N set from the configured embedding model at database init — v1.0
- ✓ `external_ref` on notes to reference entities in external authoritative systems (e.g. the tax knowledge graph) by stable ID, without copying their content — v1.0
- ✓ Schema changes go through versioned migrations, never wipes — v1.0
- ✓ Strict one TypeDB database per project (`hermes_memory_<project>`), including user preferences — nothing crosses projects — v1.0
- ✓ Project chosen by explicit `memory.project` key in the Hermes profile config; if missing, `is_available()` returns false and Hermes runs without memory (fail closed, never guess) — v1.0
- ✓ Degrades gracefully: TypeDB down → no recall, no crash, no blocked turn — v1.0
- ✓ Embedding provider configurable; default is a local model (text stays on the machine); hosted API opt-in — v1.0
- ✓ Secrets never reach TypeDB (or a hosted embedding API): filtered in `sync_turn` before any write, with a test — v1.0
- ✓ All conversation strings bound via given_rows (verified on rc1; escaping only as a backstop; see docs/driver-facts.md), with a test for quotes and backslashes — v1.0

### Active

Next milestone not defined yet (start with `/gsd-new-milestone`). Candidates from the v1.0 audit (`.planning/milestones/v1.0-MILESTONE-AUDIT.md`):
- [ ] Cut v0.1.1 from main (review fixes WR-01..WR-06, accepted fail-closed latch) after an install rehearsal at the new HEAD
- [ ] Recall quality on paraphrase and multihop queries (heldout passed on the point estimate only)
- [ ] Security residuals R-1 (mask_preview whitespace + casefold) and R-2 (repeat heldout after a failed run); open info findings

### Out of Scope

- Obsidian export/sync — TypeDB Studio covers browsing and graph view; no second store to maintain
- Markdown as store of record, grep recall — weaker than graph + vector; reference repos showed the limits
- Cron jobs that delete or archive memory — conflicts with "never delete knowledge"
- Tax knowledge graph as a memory/recall source — it is an operational, authoritative system; Hermes queries it through tools (MCP / TaxOn core), built on the TaxOn side; the brain only links to it by ID
- Any write from the brain to the tax knowledge graph — curated system, no extraction writes
- Cross-project memory, including shared user preferences — strict isolation chosen
- Copying Hermes `USER.md` into the graph — Hermes keeps the stable profile itself
- Use in TaxOn's gate path — recalled notes may shape agent output, never replace a core check or serve as evidence
- MCP-only integration — a plugin gets lifecycle hooks (automatic recall/persist); MCP tools may be added later
- External embedding service as default — privacy; available only as opt-in config

## Context

**Current state (v1.0 shipped 2026-12-16):** release tag `v0.1.0` (cc584a9), installable by 40-char SHA from the local `file://` repo; main is ahead with review fixes for v0.1.1. ~10k lines of Python in `src/typedb_brain` (~34k incl. eval, tests, scripts). Stack: Python 3.14, TypeDB 3.16.0-rc1 + driver 3.16.0rc0, fastembed embeddinggemma-300m, Hermes v1.0.2. Heldout passed once (hit@5 0.80 vs 0.7163); daily-driver period confirmed by the user. Known debt: see the v1.0 audit.

- Detailed concept and prior decisions in `HANDOFF.md` (2026-12-13).
- Hermes plugin interface verified against source at 750c82d (Phase 4); the plugin installs into `$HERMES_HOME/plugins/typedb_brain/` and loads on v1.0.3 without reinstall.
- `memory.provider` is single-select in Hermes `config.yaml`.
- TypeDB 3.16.0-rc0 (2026-12-02) introduced `vector(N, "float32")` with mandatory `@index(hnsw:cosine)` (usearch) and `cosine_similarity_search(attr, vec, threshold)` returning a similarity score; max length 65,535. 3.16.0-rc1 (2026-12-09) is the latest RC.
- Reference repos reviewed (`moghalsaif/how-to-make-a-second-brain-with-hermes-and-obsidian`, `mistrysiddh/hermes-brain-template`): ideas taken — review step, four note categories, secret filter before write, dedup, stale ranking. Don't clone `hermes-brain-template` unchecked (tree lists archived session files).
- TaxOn integration plan: TaxOn's Hermes profile template (plan 11-27) gets `memory.provider: typedb_brain`, `memory.project`, and connection values in the profile `.env`; memory off by default and off for comparison runs (golden-case parity with Claude Code). A later small TaxOn plan adds it as an option after the first brain release.
- The user is building a comprehensive, operational tax knowledge graph (TaxOn); the brain references its entities via `external_ref` only.
- Modeling and query work should use the `modeling` and `typeql` skills.

## Constraints

- **Tech stack**: TypeDB 3.16 RC, pinned — vectors only exist there; risk of syntax/storage change before GA, re-check on each RC bump
- **Tech stack**: Python package `src/typedb_brain/`; Hermes plugin as thin wrapper (Phase 4)
- **Dependency**: Hermes v1.0.2 (commit `750c82d`), installed in a local venv here — same pin as TaxOn 11-27, not blocked on it
- **Infrastructure**: Own TypeDB container on 127.0.0.1:1760/1761 — 1750/1751 taken by steuerrecht-typedb; avoids taxon 1734/1740, Apex 1732
- **Performance**: `prefetch` runs before every model call; `sync_turn` must never block the agent loop
- **Security**: Secrets filtered before any storage or embedding; values bound via given_rows, similarity threshold and limit only as validated literals (docs/driver-facts.md)
- **Privacy**: Default embedding model is local
- **Data**: Never delete knowledge; history kept bitemporally
- **Isolation**: One database per project; memory disabled when `memory.project` is missing
- **Process**: Heldout eval is a single-use gate — compare dev result to threshold, list weakest query categories, predict pass/fail, and wait for user confirmation before running

## Key Decisions

| Decision | Rationale | Outcome |
|----------|-----------|---------|
| MemoryProvider plugin, not MCP | Lifecycle hooks give automatic recall/persist; MCP only gives optional tools | ✓ Good — v1.0 (lifecycle hooks drive recall and capture) |
| Use TypeDB 3.16 RC vectors in v1, hybrid recall | Native HNSW cosine search removes need for an embedding sidecar; graph expansion adds context | ✓ Good — v1.0 (exact two-stage search; re-check on every RC bump) |
| Embedding provider configurable, local default | Privacy by default; quality upgrade available | ✓ Good — v1.0 (local default; hosted refused until an adapter exists) |
| Review step hybrid by category | `user_preference`/`architectural_rule` steer behaviour strongly → need approval; facts/workflows useful at once | ✓ Phase 5 (assistant-only workflows marked unverified) |
| Review via chat tools and CLI | Same backend, two front ends | ✓ Phase 5 (`ReviewService`; chat needs a reply naming `#short`; CLI interactive loop) |
| Extraction model configurable, Sonnet 5.5 default | Cheaper; review step and supersedes catch mistakes | ✓ Phase 5 via Hermes host LLM (auxiliary task, OAuth works, no plugin key, no new dependency) |
| Strict DB per project, incl. preferences | No cross-project leakage | ✓ Good — v1.0 (0 cross-project leaks in dev canary and heldout) |
| Explicit `memory.project` key, fail closed | Wrong-project routing would leak; cwd and profile names are unreliable | ✓ Good — v1.0 (plus fail-closed latch on re-initialize, v0.1.1) |
| Tax KG stays a separate tool-queried system; brain links by `external_ref` | Different trust levels and write paths; single memory slot taken | ✓ Good — v1.0 |
| Never delete knowledge; `supersedes` links | Keeps history, auditable | ✓ Good — v1.0 (purge is the single exception) |
| Retract (redact, keep node) + `brain purge` only for secret/PII incidents | A leaked secret must be removable incl. WAL/exports; everything else stays never-delete | ✓ Phase 6 (8-char minimum; `brain spool` has no delete path; copies outside the brain listed in docs/runbooks/purge.md) |
| Bound parameters (`given_rows`) for all conversation text and vectors | Verified live on rc1; escaping only as backstop | ✓ Proven Phase 1 (F1-F4). Threshold and limit cannot be bound (REP257/TQL03): threshold via `threshold_literal`, limit a fixed int literal |
| Hermes v1.0.2 / `750c82d` installed locally | Matches TaxOn pin; unblocks integration tests | ✓ Good — v1.0 |
| TypeDB port 1760/1761 | 1750 taken by steuerrecht-typedb (found in research) | ✓ Running Phase 1, loopback-only; `Settings.from_env` rejects non-loopback addresses (TLS off) |
| No Obsidian | TypeDB Studio covers browsing | ✓ Good — v1.0 |
| v1 done = recall quality bar (dev + heldout eval) + daily use + tagged release | "Operational" brain, measurable recall | ✓ Phase 6 (heldout passed once, daily use confirmed, `v0.1.0`) |
| Relative imports only inside `src/typedb_brain` | Hermes loads the package under another module name (Phase 4 research) | ✓ Enforced by `tests/unit/test_relative_imports.py` — Phase 1 |
| `not {}` exclusion stays in TypeQL for the five tested shapes | Correct at 64-300 links; #8061 canary strict-xfail | ✓ Phase 1; any new shape needs its own regression test, Python set logic is the fallback |
| Writer retries STC2 only | CNT9 key violations are not retryable | ✓ Phase 1 (F18-F20) |
| Phase commits go to `main` | Solo repo, no remote; user decision 2026-12-14 | ✓ `git.allow_default_branch_commits=true` |
| Secret filter: tighter matching for ambiguous text, explicit `password=`/`secret:` values (8+ chars) always masked; credentials only (no PII) | D-04 + amendment (user, 2026-12-14) | ✓ Phase 2 |
| Secret-filter findings triaged: realistic leaks fixed, contrived variants logged as known limits | 7 rounds of automated review findings | ✓ Policy from 2026-12-14 |
| Parallel waves in git worktrees (`worktree.baseRef: head`) | Repo has no origin | ✓ Phase 2 |
| Default embedder `google/embeddinggemma-300m` (Gemma terms) over `jina-embeddings-v2-base-de` (Apache-2.0) | Dev tie at each model's chosen floors (hit@5 0.83 vs 0.80, McNemar p=0.65); gemma better on paraphrase and cross-lingual | ✓ User decision 2026-12-15 (Phase 3) |
| Heldout target = dev baseline hit@5 point estimate minus 10 points | User decision in Phase 3 discuss | ✓ `eval/target.toml` 0.7163 (re-checked after WR-01 re-baseline) |
| Heldout sealed as out-of-tree plaintext + in-repo manifest hash; Phase 3 has no heldout run path | Avoids a passphrase prompt; guards accidental reads, not an adversary | ✓ Phase 3 (Claude's discretion) |
| A stopped TypeDB may cost one recall-deadline stall (~1.5 s) per breaker cool-off window | Driver on a dead open connection waits request timeout + ~2 s, so the deadline fires first; no config fix | ✓ User decision 2026-12-15 (Phase 4, F-A; SC4/PLUG-03 amended) |
| Extraction through Hermes' host LLM (`PluginLlm` + own auxiliary task), not a plugin-owned Anthropic key | Collector exposes no `ctx.llm`; spike proved the route on 750c82d; no dependency, OAuth works | ✓ User decision 2026-12-15 (Phase 5) |
| `memory_remember` / chat approval count only with intent | Prompt injection must not create live steering notes | ✓ User decision 2026-12-15 (Phase 5; PLUG-06 amended) |
| One TypeDB Backend per role (read 650 ms, write 5 s) | A shared driver let a timed-out recall close the writer's connection (review CR-01) | ✓ Phase 4 |
| Recall policy as TypeDB schema functions, applied in a stage after the vector search | Same-stage policy flips the planner to the lossy ANN path | ✓ Phase 3 (S1 parity vs numpy at 4k notes) |
| Supersession counts only if the newer note is approved (not candidate/rejected/retracted) | A chain a<-b<-c must hide a | ✓ Phase 3 (RECL-03 reworded) |
| Fail-closed latch: a re-initialize that changes or loses `memory.project` turns memory off until Hermes restarts | Writing into the wrong project's database would leak (review WR-05/06) | ✓ User accepted 2026-12-16 (Phase 6 UAT); ships in v0.1.1 |

## Evolution

This document evolves at phase transitions and milestone boundaries.

**After each phase transition** (via `/gsd-transition`):
1. Requirements invalidated? → Move to Out of Scope with reason
2. Requirements validated? → Move to Validated with phase reference
3. New requirements emerged? → Add to Active
4. Decisions to log? → Add to Key Decisions
5. "What This Is" still accurate? → Update if drifted

**After each milestone** (via `/gsd-complete-milestone`):
1. Full review of all sections
2. Core Value check — still the right priority?
3. Audit Out of Scope — reasons still valid?
4. Update Context with current state

---
*Last updated: 2026-12-16 after v1.0 milestone*
