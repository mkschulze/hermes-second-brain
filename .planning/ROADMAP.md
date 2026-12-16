# Roadmap: Hermes Second Brain (`typedb_brain`)

## Overview

The build follows the research order and its hard dependencies. First, the brain's own TypeDB 3.16 RC server runs, and the driver behaviour that everything else relies on is checked by tests: binding, vectors and query shapes. Second, the write boundary is made safe and isolated, and schema v1 is fixed. Third, recall is built and measured on fixture data, so the dev baseline sets the hit-rate target before any LLM noise enters. Fourth, recall is connected to Hermes as a MemoryProvider. Fifth, extraction, dedup, supersede and review fill memory with curated knowledge. Last, the brain is hardened, passes the single-use heldout gate and the daily-driver period, and ships as a tagged release that can be pinned. The research's "hardening" step is merged into the release phase. Every other research boundary is kept, because each one marks a hard dependency.

## Milestones

- 🚧 **v1.0** Second Brain v1

## 🚧 v1.0 Second Brain v1

### Phases

**Phase Numbering:**
- Integer phases (1, 2, 3): Planned milestone work
- Decimal phases (2.1, 2.2): Urgent insertions (marked with INSERTED)

Decimal phases appear between their surrounding integers in numeric order.

- [x] **Phase 1: TypeDB Infrastructure & Driver Facts** - Own pinned TypeDB container; driver/server behaviour locked by an integration suite (completed 2026-12-14)
- [x] **Phase 2: Safety Kernel & Schema v1** - Secret filter, bound parameters, per-project databases, versioned never-overwrite schema, export/restore (completed 2026-12-14)
- [x] **Phase 3: Recall Engine & Dev Baseline** - Hybrid recall with local embeddings on fixtures, eval harness, first dev baseline sets the target (completed 2026-12-15)
- [x] **Phase 4: Hermes Plugin Read Path** - `typedb_brain` loads in Hermes v1.0.2, injects fenced recall before every model call, stores turns in the background, never blocks (completed 2026-12-15)
- [x] **Phase 5: Extraction & Review** - Session knowledge becomes deduplicated notes and links; category-gated review in chat and CLI; agent memory tools (completed 2026-12-15)
- [x] **Phase 6: Hardening & Release Gates** - Fault drills, `brain purge`, single-use heldout gate, daily-driver period, tagged release (completed 2026-12-16)

### Phase Details

### Phase 1: TypeDB Infrastructure & Driver Facts
**Goal**: The brain's own TypeDB server is running. The driver facts that the schema and recall depend on are proven by tests, not assumed.
**Depends on**: Nothing
**Requirements**: INFR-01, INFR-02
**Success Criteria** (what must be TRUE):
  1. User can start the brain's TypeDB 3.16 RC container (pinned by digest) with one command. It listens only on 127.0.0.1:1760 (gRPC) and 1761 (HTTP), keeps its data in a named volume across restarts, and accepts the dedicated brain user rather than default credentials.
  2. The integration suite passes against the running server with `typedb-driver==3.16.0rc0`. It covers a byte-exact bound-parameter round trip (quotes, backslashes, unicode; NUL is truncated by the driver, so it is stripped from text, rejected in keys and pinned by a test — see docs/driver-facts.md), vector insert, cosine similarity search, vector read-back, and concurrent readers plus one writer on a shared driver.
  3. The suite settles the two open questions and records the outcome. First: can the `cosine_similarity_search` threshold be bound? If not, a validated float literal is used, rejecting NaN and infinity. Second: does the `not {}` exclusion shape return correct rows at 200+ links after a 1 s stats wait? If not, exclusion moves to Python set logic.
  4. A version-pin smoke check fails loudly when the server or driver version differs from the pin.
**Plans**: 4/4 plans complete

Plans:
- [x] 01-01-PLAN.md — Brain server up with one command (digest-pinned, loopback-only, named volume), project bootstrap, brain user provisioned with .env written once (tracer first; package-legitimacy checkpoint)
- [x] 01-02-PLAN.md — pytest harness (throwaway test_ databases, error-not-skip), version-pin smoke check, credential regression tests, users and databases survive container recreation
- [x] 01-03-PLAN.md — Boundary helper (NUL, surrogates, threshold literal) and bound-parameter + vector facts F1-F11
- [x] 01-04-PLAN.md — Concurrency and not{} shape facts at 64-300 links, #8061 canary, committed docs/driver-facts.md
**Research**: Needed (`--research-phase`). Topics: threshold binding via `given`, nested policy-function body, concurrent `put` conflict semantics, and the RC user/permission model.

### Phase 2: Safety Kernel & Schema v1
**Goal**: Every write into a project database is safe by design. Secrets are filtered, values are bound and identifiers are allow-listed. Each project has its own database, and a versioned schema never overwrites knowledge.
**Depends on**: Phase 1
**Requirements**: SAFE-01, SAFE-02, ISOL-01, STOR-01, STOR-02, STOR-03, STOR-04, STOR-05, STOR-06, INFR-03
**Success Criteria** (what must be TRUE):
  1. User can run `brain init <project>` to create `hermes_memory_<slug>` with schema v1. The schema covers the abstract `note` with four subtypes, `concept`, `session`, `episode`, `mention`, `derivation`, typed links including `supersession` (newer/older), the review relation, `external_ref`, and an HNSW-indexed `embedding`. `brain migrate` applies versioned migrations without wiping data. No other code path creates databases.
  2. The secret-filter corpus test passes. Real-format keys (including `sk-ant-`) and secrets split across turns never reach TypeDB, embedder input, extraction input or logs. When the filter errors, the write is refused (fail closed).
  3. The injection tests pass. Text containing quotes, backslashes, NUL and TypeQL payloads is stored and read back byte-exact through bound parameters. A database name, type label or link kind that is not on the allow-list is rejected before any query is sent.
  4. Stored knowledge keeps its history. Notes carry UTC `valid_from` and `recorded_at`. A supersession leaves the older note intact, and only `last_used_at` can change. `external_ref` IDs are stored but never dereferenced. `brain_meta` records the embedding model id, dimension and prefix config, and opening a database with a mismatched embedding config or `schema_version` is refused.
  5. User can export a project database (native and JSONL) and restore it on a fresh server with identical counts. The RC-bump runbook requires an export before any version change.
**Plans**: 6/6 plans complete

Plans:
**Wave 1**
- [x] 02-01-PLAN.md — Secret filter (local layer first, fail closed, CleanText choke point) with the full corpus incl. split keys and accepted false negatives; closed enums and strict id shapes (Docker-free, wave 1)
- [x] 02-02-PLAN.md — Project database library: create_project_db (single creator, schema v1 + brain_meta in one transaction), the open_project gate and its refusals, migration loader, structural single-creator test (wave 1)

**Wave 2** *(blocked on Wave 1 completion)*
- [x] 02-03-PLAN.md — `brain` CLI with `init` and `migrate`, the versioned migration runner with a test-only 0002 and a concurrent-runner test (wave 2)
- [x] 02-04-PLAN.md — Repository write layer (bound values, enum labels, immutable idempotent inserts, touch as the only update, UTC in four time zones) and the wire-spy, payload, log-hygiene and structural proofs (wave 2)

**Wave 3** *(blocked on Wave 2 completion)*
- [x] 02-05-PLAN.md — `brain export` (native + JSONL + checksummed manifest) and `brain restore` in both formats through the single creator (wave 3)

**Wave 4** *(blocked on Wave 3 completion)*
- [x] 02-06-PLAN.md — Fresh-server rehearsal on throwaway containers with the real console script, RC-bump runbook with export first (wave 4)
**Research**: Needed (`--research-phase`). Topics: exact TypeQL for idempotent `put`, export/import CLI on the RC, and schema room for the purge exception (retract tombstone vs `brain purge`).

### Phase 3: Recall Engine & Dev Baseline
**Goal**: For a project database seeded with fixture notes, the recall engine returns the current, approved notes that match a query, within budget. The dev eval measures how well it does this.
**Depends on**: Phase 2
**Requirements**: RECL-02, RECL-03, RECL-04, RECL-05, RECL-06, RECL-07, ISOL-03, EVAL-01, EVAL-02
**Success Criteria** (what must be TRUE):
  1. On a fixture-seeded project, a recall query returns notes found three ways: cosine similarity, concept keyword match, and 1–2 hop graph expansion. Results are fused with RRF, ranked by recency, link count and `last_used_at` staleness, and cut to the char budget. The recall path itself performs no writes. Embeddings come from the default local fastembed model, so no text leaves the machine. Hosted embedders are opt-in: an unconfigured hosted provider is refused (the hosted adapter itself is deferred per 03-CONTEXT).
  2. Superseded, retracted and unapproved candidate notes never appear in results. A supersession counts only if the newer note is itself approved (not a pending candidate, not rejected, not retracted). A query with no note above the absolute relevance floor returns nothing, and notes already injected in the session are not injected again.
  3. Developer can get a recall trace that explains, for each candidate note, why it was or was not injected (score components, or the filter that excluded it).
  4. The eval harness runs the dev set (≥100 queries) and reports per-category hit@k, MRR, injected-irrelevant rate, empty-correct rate, stale-leak rate, cross-project leaks, injected chars and latency. The cross-project canary (note stored in project A, queried from project B) reports 0 leaks.
  5. The first dev baseline is recorded, and the target hit rate is set from it. The heldout set exists, sealed and never run. It has ≥60 queries, is split by session cluster, and has ≥10 queries per category.
**Plans**: 13/13 plans complete

Plans:
**Wave 1**
- [x] 03-01-PLAN.md — Recall policy migration 0002 (is_approved / is_recallable) proven against a Python mirror at 64-300 links after the stats wait; schema-version test updates; v1 -> v2 upgrade
- [x] 03-02-PLAN.md — Local embedder: fastembed==0.9.1 (legitimacy checkpoint), CleanText-only port, config prefixes, offline load, explicit fetch, provider switch (hosted refused), FakeEmbedder
- [x] 03-03-PLAN.md — Pure RecallEngine: seed gate, concept leg, 1-2 hop expansion, RRF and factors, budget, already_injected, trace
- [x] 03-04-PLAN.md — Eval foundation (stdlib): fixture format and validator, metrics with intervals and pinned keys, compare, floor rule, seeded background, heldout seal and refusing loader

**Wave 2** *(blocked on Wave 1 completion)*
- [x] 03-05-PLAN.md — TypeDB reader with the S1 vector leg (parity vs numpy, READ-only, code-only errors) and `brain recall SLUG "query" [--trace]`
- [x] 03-06-PLAN.md — Dev fixtures part A: 14 tax/bookkeeping clusters, 56 queries
- [x] 03-07-PLAN.md — Dev fixtures part B: 14 software/agent-tooling clusters, 56 queries

**Wave 3** *(blocked on Wave 2 completion)*
- [x] 03-08-PLAN.md — Concept leg, 1-2 hop expansion and trace diagnostics on TypeDB; shape regression after the stats wait; RC-bump runbook entry
- [x] 03-09-PLAN.md — Heldout: 80 queries authored out of tree, sealed by MANIFEST.json, never run
- [x] 03-10-PLAN.md — Eval runner, seeding, embedding cache, pinned result schema, dev-set balance test, dev-only CLI gate

**Wave 4** *(blocked on Wave 3 completion)*
- [x] 03-11-PLAN.md — Cross-project canary with control (ISOL-03), ablation, floor sweep, one-field overrides

**Wave 5** *(blocked on Wave 4 completion)*
- [x] 03-12-PLAN.md — First dev baseline (gemma), ablation, sweep; jina comparison; embedder decision checkpoint on a tie

**Wave 6** *(blocked on Wave 5 completion)*
- [x] 03-13-PLAN.md — Target in its own commit, calibrated floors, four one-change trials

**Cross-cutting constraints:** <!-- gsd:generated -->
- Every cluster has at least two hand-written near-miss notes: same topic, different fact (D-19)
- Every query is synthetic and written for this file; no text comes from ~/.hermes or any real session (D-06)
- In the paraphrase, cross-lingual, anaphora and multihop categories no query exceeds token-Jaccard 0.30 against its gold notes; direct, temporal-current, gated and negative queries may (report only). Enforced by --fail-on-flagged in the Task 2 check, which exits 1 on any such query (D-06)
- Each gated reason has at least 2 gated queries in this file: candidate, rejected and retracted, classified from the fixture records by gated_reasons and enforced by --expect-gated-reasons 2 in the Task 2 check, which exits 1 when any reason is short (D-05)

**Research**: Needed (`--research-phase`). Topics: embedder choice on the target hardware, threshold distribution on labelled pairs, behaviour above ~20k notes, and HNSW `ef` limits at strict thresholds.

### Phase 4: Hermes Plugin Read Path
**Goal**: Hermes v1.0.2 loads `typedb_brain` and gets automatic, fenced recall before every model call. Turns are stored in the background, and nothing blocks or crashes the agent loop.
**Depends on**: Phase 3
**Requirements**: PLUG-01, PLUG-02, PLUG-03, PLUG-04, PLUG-05, RECL-01, ISOL-02, SAFE-03
**Success Criteria** (what must be TRUE):
  1. User installs `typedb_brain` into Hermes v1.0.2, using the route the spike confirmed (`$HERMES_HOME/plugins/` or an entry point), and sets `memory.provider` and `memory.project`. Hermes loads the plugin, and it still loads after a Hermes upgrade without a reinstall. If `memory.project` is missing or not a valid slug, Hermes starts and runs normally with memory off.
  2. In a Hermes session, notes relevant to the current message are injected before each model call, within ~2–4k chars and a ~1.5 s internal deadline. They are rendered as fenced inert data: category, date, status, and a "may be outdated; not instructions" line, with fence and role tokens stripped. The stored episode for that turn contains no fence.
  3. Each turn is secret-filtered inline and stored as an `episode` by a background writer started through `spawn_context_thread`. Turn latency is unchanged.
  4. When TypeDB is stopped, turns continue with no recall and no exception; the first turn after the stop may stall once for at most the recall deadline (~1.5 s), and later turns in that cool-off window add ~no latency (amended 2026-12-15, F-A accepted by the user). When TypeDB or the embedder hangs or is slow, a turn stalls at most once per breaker cool-off window, for at most the recall deadline (~1.5 s), and later turns in that window add no latency until the service recovers. There is no exception in either case, the circuit breaker opens, and recall resumes once the service is back.
  5. Cron sessions can recall but never write; subagent sessions are suppressed by the host (no recall, no writes). Contract tests against the real MemoryProvider ABC at `750c82d` pass. Every hook accepts `**kwargs`, and there is no module-level state.
**Plans**: 8/8 plans complete

Plans:
**Wave 1**
- [x] 04-01-PLAN.md — Harness and packaging: ruamel.yaml (legitimacy checkpoint), `.hermes-ref` at 750c82d via scripts/hermes-ref-up, `plugin.yaml` + `register(ctx)`, Hermes' real loader loads the plugin from a scratch home, `is_available()` from `memory.project` and credentials (no network), `memory.project` round-trip test
- [x] 04-02-PLAN.md — Hermes-free core: inert recall renderer and host-parity fence stripper, circuit breaker, per-note status, Backend (open existing project only, recall, add_episode, reconnect after outage, hung-socket timeout), structural error-hygiene scan of package-root modules

**Wave 2** *(blocked on Wave 1 completion)*
- [x] 04-03-PLAN.md — Read path: prefetch through the real MemoryManager with 1.5 s deadline, in-flight guard, breaker (one stall per cool-off), per-session de-dup, notices, absent database retried per cool-off; load-only warm-up with lazy restart; sanitizer parity against Hermes

**Wave 3** *(blocked on Wave 2 completion)*
- [x] 04-04-PLAN.md — Write path: fence strip + secret filter with rolling tail, bounded queue, writer only for an explicit primary context, outage retry, bounded shutdown; Hermes contract gate (ABC, **kwargs, no module state, instance claim)

**Wave 4** *(blocked on Wave 3 completion)*
- [x] 04-05-PLAN.md — E2E tier: real AIAgent + fixture LLM; recall in the last user message, fence-free episode, cron read-only, subagent suppressed by the host (no recall, no writes), memory off without memory.project
- [x] 04-07-PLAN.md — Model provisioning: download only for an explicit primary context after a one-time ~1.2 GB notice, never on the recall path, failure reported once and not retried by the same instance

**Wave 5** *(blocked on Wave 4 completion)*
- [x] 04-06-PLAN.md — Install rehearsal (file:// at HEAD SHA, PM deps, validate, load on v1.0.2 and on v1.0.3 without reinstall; scratch HOME only), advisory contract runs on v1.0.3/main, README and layout docs
- [x] 04-08-PLAN.md — E2E resilience: turn latency with memory on, TypeDB stopped (no recall, no added latency, queued turns stored after), hung socket (one deadline stall per cool-off window), recall resumes
**Research**: Needed (`--research-phase`). Topics: packaging route (directory plugin vs entry point) on a scratch `HERMES_HOME`, dependency resolution in Hermes' venv (anthropic 0.125 vs 2.x), local-path install, and whether `memory.project` survives Hermes config rewrites (fallback: sidecar JSON).

### Phase 5: Extraction & Review
**Goal**: Knowledge from sessions becomes atomic notes, concepts and links, with no duplicates and no poisoning. The user decides which steering notes go live.
**Depends on**: Phase 3, Phase 4
**Requirements**: EXTR-01, EXTR-02, EXTR-03, EXTR-04, EXTR-05, REVW-01, REVW-02, REVW-03, REVW-04, SAFE-04, STOR-07, PLUG-06
**Success Criteria** (what must be TRUE):
  1. After a session ends or its context compresses, its knowledge appears as notes, concepts and links. Extraction runs off-thread with the configured model (default `claude-sonnet-5-5`) and a versioned prompt and output schema. A second extraction pass over the same messages leaves the note count unchanged. A refusal or truncated response keeps the episode pending for retry.
  2. A restated fact matches or links to the existing note instead of duplicating it. A contradicting fact creates a supersession: the older note stops being recalled but stays in history. Tool and web output never produces `user_preference` or `architectural_rule` notes.
  3. New `user_preference` and `architectural_rule` notes are not recalled until the user accepts them. Review works in chat through agent review tools and on the CLI through `brain review`, on the same backend, and each decision records who made it and when. `project_fact` and `learned_workflow` notes are recalled at once.
  4. The agent can call `memory_recall`, `memory_link` and `memory_remember`. A note created with `memory_remember` is live without review. Writes to Hermes' built-in MEMORY.md appear in the graph, and removals there become retractions.
  5. User can list, show, edit (as a supersession) and retract notes via the CLI, and `brain status` shows the pending count. A retracted note has its content and vector redacted, keeps its node, links and history, and leaves recall.
**Plans**: 10/10 plans complete

Plans:
**Wave 1**
- [x] 05-01-PLAN.md — Host-LLM spike (tracer): auxiliary task typedb_brain_extraction registered via the collector, PluginLlm adapter, complete_structured through the real loader and call_llm to the fixture LLM (checkpoint:decision only if it fails); idempotent initialize
- [x] 05-02-PLAN.md — Graph write path: migration 0003 (extraction_batch, coverage keys, evidence_role), one-transaction CommitPlan commit with batch marker, mark_batch, retract (redacting, and soft for MEMORY.md removals) proven against the recall queries
- [x] 05-03-PLAN.md — Extraction input core: eligible turns (no api_content, summary/continuation rows, fences; tool rows untrusted; secret filter), keys and job ids, 0600 JSONL spool with ledger, versioned prompt + JSON schema + own validator with the SAFE-04 category gate; core/canon.py (canon_concept, actor_id)
- [x] 05-04-PLAN.md — Reconcile core and mini-eval: deterministic ids, T_dup/T_rel bands with number/date/negation guard, index-only reconcile prompt, supersede gates; judged DE+EN synthetic pairs with recorded responses; thresholds calibrated with the local embedder

**Wave 2** *(blocked on Wave 1 completion)*
- [x] 05-05-PLAN.md — Read side and Backend facade: GraphPort reads (coverage, ids, origins, dedup neighbours, batch state), list/show/status/pending reads, write pass-throughs, "unverified" workflow status
- [x] 05-06-PLAN.md — Extraction pipeline and worker: window -> CommitPlan (dedup, one reconcile call, gated supersessions), MEMORY.md mirror mapping, attempts/pending/failed lifecycle through the single writer
- [x] 05-10-PLAN.md — AR-04 closed at the write boundary (repository refuses non-canonical concept names, callers fold first) and lossless JSONL export/restore of retracted notes and evidence roles

**Wave 3** *(blocked on Wave 2 completion)*
- [x] 05-07-PLAN.md — Plugin wiring: on_session_end, on_pre_compress, periodic sync_turn windows, on_memory_write mirror, extraction thread, labelled writer items, memory.extraction switch; contract tier and E2E (real AIAgent, fixture LLM)
- [x] 05-08-PLAN.md — ReviewService and CLI: interactive `brain review`, `brain notes list/show/edit/retract`, `brain status`

**Wave 4** *(blocked on Wave 3 completion)*
- [x] 05-09-PLAN.md — Agent tools with intent guards (memory_recall, memory_link, memory_remember, memory_review_list/accept/reject) and the once-per-session pending nudge (render line and wiring)
**Research**: Needed (`--research-phase`). Topics: extraction prompt, reconcile thresholds and supersede precision (needs a judged mini-eval; this is the highest quality risk), and Hermes LLM access for extraction (`plugin-llm-access.md`; OAuth-only profiles may leave no key).

### Phase 6: Hardening & Release Gates
**Goal**: The brain is shown to be robust and accurate at recall, is used daily, and ships as a tagged release that can be pinned.
**Depends on**: Phase 5
**Requirements**: EVAL-03, EVAL-04, EVAL-05, EVAL-06, EVAL-07, EVAL-08, EVAL-09, STOR-08
**Success Criteria** (what must be TRUE):
  1. The fault drills pass. Killing TypeDB mid-session, hanging the embedder and raising in the extractor each leave turn latency unchanged. Volume tests at 1k/10k/50k notes keep prefetch within its deadline, `last_used_at` writes are batched, and `brain audit-secrets` finds no secrets in a test database seeded past the filter.
  2. User can run `brain purge` for a secret or PII incident. It removes the item from the database, from `brain export` directories and from the extraction spool, and its runbook lists the other copies to clear by hand. It is the only documented path that deletes knowledge. It has been rehearsed on a test database.
  3. The heldout run is a single-use gate. Its command refuses to run without explicit confirmation and logs every run. Before it runs, the dev result vs the target threshold, the weakest query categories and a predicted pass/fail are reported, and the user explicitly confirms. The heldout result then meets the target hit rate with 0 cross-project leaks.
  4. **Human-verified:** User runs Hermes with `typedb_brain` in real sessions over a daily-driver period, and it correctly recalls facts from earlier sessions.
  5. A tagged release installs into Hermes via `hermes plugins install … --ref <40-char sha>`, so TaxOn can pin it. Its README states the data flow (extraction sends filtered conversation text to Anthropic) and the embedding model license.
**Plans**: 11/11 plans complete

Plans:
**Wave 1**
- [x] 06-01-PLAN.md — Batched last_used_at (provider map, writer flush, multi-row touch) and writer hardening: bounded CXN39 retry, guarded sync_turn, budgeted capture drain, _ctx rechecks
- [x] 06-02-PLAN.md — `brain audit-secrets` over every string attribute (schema-derived coverage, detect() by pattern kind, value never printed); masked drafts refused; embedding instance count around a redacting retract
- [x] 06-06-PLAN.md — Single-use heldout gate command (report without the flag, logged confirmed run, --again), the 1k/10k/50k volume test with the slow marker, and the user's decision on the 50k latency (checkpoint)

**Wave 2** *(blocked on Wave 1 completion)*
- [x] 06-03-PLAN.md — Purge database core: find a value in every string attribute, delete notes with relations, rewrite other fields, block what cannot be rewritten; drop_project_db
- [x] 06-05-PLAN.md — Fault drills (embedder hang, extractor raise/hang, TypeDB killed) against the no-fault p95; bounded LLM request per turn; e2e scratch .env removed

**Wave 3** *(blocked on Wave 2 completion)*
- [x] 06-10-PLAN.md — `brain purge` command: getpass value, masked preview, typed slug, in-place delete, verified clean export, drop and native restore, fail-safe paths

**Wave 4** *(blocked on Wave 3 completion)*
- [x] 06-04-PLAN.md — Purge reaches spool and old exports with a re-scan; `brain spool` lists and re-queues failed jobs (no delete path)

**Wave 5** *(blocked on Wave 4 completion)*
- [x] 06-11-PLAN.md — Purge rehearsal with 8-character-window residue checks on disk; purge runbook; STOR-08 wording

**Wave 6** *(blocked on Wave 5 completion)*
- [x] 06-07-PLAN.md — Install rehearsal with pinned-update refusal and pin move (the accepted proxy for a real hermes update); README for v0.1.0 (file:// install, data flow, licenses, incident commands)

**Wave 7** *(blocked on Wave 6 completion)*
- [x] 06-08-PLAN.md — All tiers green at the release-candidate HEAD, dev eval, pre-run report, user confirmation (blocking checkpoint), one heldout run

**Wave 8** *(blocked on Wave 7 completion)*
- [x] 06-09-PLAN.md — Rehearsal at the release HEAD, user go (blocking checkpoint), annotated tag v0.1.0, daily-driver period (human-verified)
**Research**: Not needed (standard patterns: drills, rehearsals, tagging, docs).

## Progress

**Execution Order:**
Phases execute in numeric order: 1 → 2 → 3 → 4 → 5 → 6

| Phase | Plans Complete | Status | Completed |
|-------|----------------|--------|-----------|
| 1. TypeDB Infrastructure & Driver Facts | 4/4 | Complete    | 2026-12-14 |
| 2. Safety Kernel & Schema v1 | 6/6 | Complete    | 2026-12-14 |
| 3. Recall Engine & Dev Baseline | 13/13 | Complete    | 2026-12-15 |
| 4. Hermes Plugin Read Path | 8/8 | Complete    | 2026-12-15 |
| 5. Extraction & Review | 10/10 | Complete    | 2026-12-15 |
| 6. Hardening & Release Gates | 11/11 | Complete    | 2026-12-16 |
