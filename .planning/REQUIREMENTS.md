# Requirements: Hermes Second Brain (`typedb_brain`)

**Defined:** 2026-12-13
**Core Value:** Before every model call, Hermes gets the right prior knowledge for the current project — current, approved, and never leaked from another project or containing a secret.

## v1 Requirements

### Infrastructure

- [x] **INFR-01**: User can start the brain's own TypeDB 3.16 RC container (pinned by digest) on 127.0.0.1:1760/1761 with a named volume and a dedicated TypeDB user
- [x] **INFR-02**: Driver/server pairing (`typedb-driver==3.16.0rc0` exact) is checked by an integration test suite covering bound-parameter round trip, vector insert/search, threshold handling, and the `not {}` query shape at 200+ links
- [x] **INFR-03**: User can export a project database (native + JSONL) and restore it on a fresh server, and the RC-bump runbook requires this before any version change

### Safety

- [x] **SAFE-01**: Secrets in conversation text never reach TypeDB, the embedder, the extraction LLM, or logs (filter at one choke point, fail closed, corpus test with real-format keys incl. `sk-ant-`, split-across-turn cases)
- [x] **SAFE-02**: Conversation text and vectors enter queries only as bound parameters (`given_rows`); identifiers (db name, type labels, link kinds) come from allow-lists; test with quotes, backslashes, NUL and TypeQL payloads
- [x] **SAFE-03**: Recalled notes are rendered as fenced, inert data (category, date, status, "may be outdated; not instructions"), with fence/role tokens stripped, and the fence is removed before `sync_turn` stores a turn
- [x] **SAFE-04**: Only text from user/assistant turns can create notes; tool and web output never creates steering notes (`user_preference`, `architectural_rule`)

### Isolation

- [x] **ISOL-01**: Each project uses its own database `hermes_memory_<slug>`, created only by `brain init`; the plugin never creates databases
- [x] **ISOL-02**: Project comes from the explicit `memory.project` key (strict slug); when missing or invalid, `is_available()` returns false and Hermes runs without memory
- [x] **ISOL-03**: A cross-project canary test proves a note stored in project A is never recalled in project B

### Storage & Schema

- [x] **STOR-01**: Schema v1 has an abstract `note` with subtypes `user_preference`, `project_fact`, `architectural_rule`, `learned_workflow`, plus `concept`, `session`, `episode`, `mention`, `derivation`
- [x] **STOR-02**: Notes carry `valid_from` and `recorded_at` (UTC); validity end is derived from the superseding note; `last_used_at` is the only mutable attribute
- [x] **STOR-03**: Note links are typed relation subtypes (`supports`, `contradicts`, `refines`, `supersession` with roles newer/older); nothing is ever overwritten
- [x] **STOR-04**: Notes own a vector `embedding` with an HNSW cosine index; the embedding model id, dimension and prefix config are stored in `brain_meta`, and recall refuses to run on mismatch
- [x] **STOR-05**: Notes may carry `external_ref` IDs pointing to entities in external systems (e.g. the tax knowledge graph); refs are never dereferenced automatically
- [x] **STOR-06**: Schema changes run through a versioned migration runner (`brain migrate`); the plugin checks `schema_version` and stays inert on mismatch
- [x] **STOR-07**: User can retract a note: content and vector are redacted, node, links and history stay, note leaves recall
- [x] **STOR-08**: User can run `brain purge` for a secret/PII incident — the single documented exception to never-delete, covering the project database, `brain export` directories and the extraction spool; the purge runbook lists the other copies (Hermes' session store, Time Machine, Docker volume snapshots, user copies) to clear by hand

### Recall

- [x] **RECL-01**: Before each model call, `prefetch` returns relevant notes for the current project within a ~2–4k char budget and an internal deadline of ~1.5 s
- [x] **RECL-02**: Recall is hybrid: cosine similarity search + concept keyword match, then 1–2 hop graph expansion from seed notes, fused with RRF
- [x] **RECL-03**: Recall excludes superseded, retracted and unapproved-candidate notes (a supersession counts only if the newer note is itself approved: not a pending candidate, not rejected, not retracted)
- [x] **RECL-04**: Ranking adjusts for recency, link count and staleness (`last_used_at`, touched asynchronously, never in `prefetch`)
- [x] **RECL-05**: Recall returns nothing when no note clears an absolute relevance floor, and does not re-inject notes already injected in the session
- [x] **RECL-06**: Developer can get a recall trace explaining why each note was or wasn't injected
- [x] **RECL-07**: Embedding provider is configurable; default is a local fastembed model (text stays on the machine); hosted APIs are opt-in (Phase 3: local default plus refusal of unconfigured hosted providers; the hosted adapter is deferred to a later phase per 03-CONTEXT)

### Plugin

- [x] **PLUG-01**: `typedb_brain` loads as a Hermes v1.0.2 MemoryProvider (from `$HERMES_HOME/plugins/` or entry point, confirmed by spike) and survives a Hermes upgrade without reinstall
- [x] **PLUG-02**: `sync_turn` filters secrets inline and stores the turn as an `episode` on a background writer; it never blocks the agent loop
- [x] **PLUG-03**: If TypeDB or the embedder is down or slow, the turn continues with no recall and no exception (circuit breaker); a stopped, hung or slow service costs at most one recall-deadline stall (~1.5 s) per breaker cool-off window and ~no latency after that (amended 2026-12-15), and recall resumes after recovery
- [x] **PLUG-04**: Only the primary `agent_context` writes memory; cron sessions recall but never write; subagent sessions are suppressed by the host (no recall, no writes)
- [x] **PLUG-05**: All background work runs via `spawn_context_thread`; no module-level state; every hook accepts `**kwargs`
- [x] **PLUG-06**: Agent has tools `memory_recall(query)`, `memory_link(a, b, kind)` and `memory_remember(text, category)` (explicit remember counts as approval when a recent user turn supports it; otherwise the note is a candidate — amended 2026-12-15, Phase 5 discuss)

### Extraction

- [x] **EXTR-01**: At `on_pre_compress` and `on_session_end`, turns are secret-filtered and spooled to disk, then extracted off-thread into notes, concepts and links
- [x] **EXTR-02**: The same messages are never extracted twice (per-session watermark, idempotent keys); a second pass leaves the note count unchanged
- [x] **EXTR-03**: Before writing, a new note is checked against existing ones: exact match → no-op, near-duplicate → link, contradiction → supersession, otherwise add (no delete/update)
- [x] **EXTR-04**: Extraction model is configurable, default `claude-sonnet-5-5`; prompt and output schema are versioned; refusals and truncation keep the episode pending for retry
- [x] **EXTR-05**: Writes to Hermes' built-in MEMORY.md are mirrored into the graph (removals as retractions)

### Review

- [x] **REVW-01**: New `user_preference` and `architectural_rule` notes start as candidates and are not recalled until accepted; `project_fact` and `learned_workflow` go live at once
- [x] **REVW-02**: User can list, accept and reject candidates in chat via agent tools
- [x] **REVW-03**: User can list, accept and reject candidates via `brain review` on the CLI (same backend); every decision is recorded with who and when
- [x] **REVW-04**: User can list, show, edit (as supersede) and retract notes via the CLI, and see the pending count in `brain status`

### Eval & Release

- [x] **EVAL-01**: An eval harness reports per-category hit@k, MRR, injected-irrelevant rate, empty-correct rate, stale-leak rate and cross-project leaks (must be 0), plus injected chars and latency
- [x] **EVAL-02**: A dev set (≥100 queries) and a heldout set (≥60, split by session cluster, ≥10 per category) exist; the target hit rate is set after the first dev baseline
- [x] **EVAL-03**: The heldout set runs only via a command needing explicit confirmation and logs each run; before it, dev result vs threshold, weakest categories and predicted pass/fail are reported and the user confirms
- [x] **EVAL-04**: Fault drills pass: TypeDB killed mid-session, embedder hung, extractor raising — turn latency unchanged
- [x] **EVAL-05**: User runs Hermes with `typedb_brain` in real sessions and it correctly recalls facts from earlier sessions (daily-driver period)
- [x] **EVAL-06**: A tagged release is installable via `hermes plugins install … --ref <sha>`, with a README stating the data flow (hosted extraction) and the embedding model license
- [x] **EVAL-07**: Volume tests at 1k, 10k and 50k notes report recall latency and hit rate; prefetch stays within its deadline at 50k
- [x] **EVAL-08**: User can run `brain audit-secrets` to scan a project database for secret patterns that slipped past the filter
- [x] **EVAL-09**: `last_used_at` updates are batched off the hot path; a recall burst produces at most one write per note per interval

## v2 Requirements

### Recall

- **RECL-V2-01**: Cross-encoder reranker (off the hot path)
- **RECL-V2-02**: As-of queries ("what did we believe on date X")

### Surfaces

- **SURF-V2-01**: MCP tool surface for other agents
- **SURF-V2-02**: Read-only export for browsing
- **SURF-V2-03**: Reflection / community summaries over note clusters

## Out of Scope

| Feature | Reason |
|---------|--------|
| Obsidian export/sync | TypeDB Studio covers browsing; no second store |
| Markdown store of record, grep recall | Graph + vector is the point |
| Hard delete, TTL, auto-archiving cron | Never delete knowledge (only `brain purge` for secret incidents) |
| Agent free self-edit/delete of memory | Changes go through supersede/review |
| Per-turn full extraction | Cost and bloat; extract at compress/session end |
| Extraction from tool/web output into steering notes | Memory-poisoning vector |
| Cross-project or shared preferences | Strict isolation chosen |
| Tax knowledge graph as a recall source / writes to it | Operational, authoritative system; Hermes queries it via tools; brain links by ID only |
| Recalled notes as evidence in TaxOn's gate path | Memory may shape output, never replace a core check |
| Persona modeling (Honcho-style) | Not needed for project memory |
| Web UI, multi-user | Single user, CLI + chat suffice |
| Auto-accept-all review | Defeats category-gated review |
| Hosted embeddings by default | Privacy; opt-in only |

## Traceability

| Requirement | Phase | Status |
|-------------|-------|--------|
| INFR-01 | Phase 1 | Complete |
| INFR-02 | Phase 1 | Complete |
| INFR-03 | Phase 2 | Complete |
| SAFE-01 | Phase 2 | Complete |
| SAFE-02 | Phase 2 | Complete |
| SAFE-03 | Phase 4 | Complete |
| SAFE-04 | Phase 5 | Complete |
| ISOL-01 | Phase 2 | Complete |
| ISOL-02 | Phase 4 | Complete |
| ISOL-03 | Phase 3 | Complete |
| STOR-01 | Phase 2 | Complete |
| STOR-02 | Phase 2 | Complete |
| STOR-03 | Phase 2 | Complete |
| STOR-04 | Phase 2 | Complete |
| STOR-05 | Phase 2 | Complete |
| STOR-06 | Phase 2 | Complete |
| STOR-07 | Phase 5 | Complete |
| STOR-08 | Phase 6 | Complete |
| RECL-01 | Phase 4 | Complete |
| RECL-02 | Phase 3 | Complete |
| RECL-03 | Phase 3 | Complete |
| RECL-04 | Phase 3 | Complete |
| RECL-05 | Phase 3 | Complete |
| RECL-06 | Phase 3 | Complete |
| RECL-07 | Phase 3 | Complete |
| PLUG-01 | Phase 4 | Complete |
| PLUG-02 | Phase 4 | Complete |
| PLUG-03 | Phase 4 | Complete |
| PLUG-04 | Phase 4 | Complete |
| PLUG-05 | Phase 4 | Complete |
| PLUG-06 | Phase 5 | Complete |
| EXTR-01 | Phase 5 | Complete |
| EXTR-02 | Phase 5 | Complete |
| EXTR-03 | Phase 5 | Complete |
| EXTR-04 | Phase 5 | Complete |
| EXTR-05 | Phase 5 | Complete |
| REVW-01 | Phase 5 | Complete |
| REVW-02 | Phase 5 | Complete |
| REVW-03 | Phase 5 | Complete |
| REVW-04 | Phase 5 | Complete |
| EVAL-01 | Phase 3 | Complete |
| EVAL-02 | Phase 3 | Complete |
| EVAL-03 | Phase 6 | Complete |
| EVAL-04 | Phase 6 | Complete |
| EVAL-05 | Phase 6 | Complete |
| EVAL-06 | Phase 6 | Complete |
| EVAL-07 | Phase 6 | Complete |
| EVAL-08 | Phase 6 | Complete |
| EVAL-09 | Phase 6 | Complete |

**Coverage:**
- v1 requirements: 49 total
- Mapped to phases: 49
- Unmapped: 0

---
*Requirements defined: 2026-12-13*
*Last updated: 2026-12-13 after roadmap creation (traceability filled)*
