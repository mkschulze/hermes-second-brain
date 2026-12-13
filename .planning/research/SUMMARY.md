# Project Research Summary

**Project:** Hermes Second Brain (`typedb_brain`)
**Domain:** Long-term agent memory as a knowledge graph (TypeDB 3.16 RC, native HNSW vectors), shipped as a Hermes Agent `MemoryProvider` plugin (Python)
**Researched:** 2026-12-13
**Confidence:** MEDIUM-HIGH

## Executive Summary

This is a single-user, per-project long-term memory for Hermes Agent. It stores atomic notes, concepts, typed links, episodes and provenance in one TypeDB database per project, and it recalls relevant, approved, current notes before each model call. The closest reference shapes are Graphiti/Zep (temporal knowledge graph, bitemporal, invalidate instead of delete) and Mem0 (LLM extraction plus dedup), combined with the review UX of Claude/ChatGPT memory. The differentiators are category-gated review, never-delete supersede chains, physical per-project database isolation, and a deterministic recall hit-rate eval with a single-use heldout gate.

The recommended approach: TypeDB `typedb/typedb:3.16.0-rc1` pinned by tag and digest, `typedb-driver==3.16.0rc0` pinned exactly, fastembed (ONNX, no torch) with a multilingual local embedder as default, and the Anthropic SDK for extraction with `claude-sonnet-5-5`. The code is a pure Python core with ports and adapters. The Hermes adapter is the only module that imports Hermes. Recall is a two-stage read with a hard deadline that degrades to an empty string. Writes go to a single background writer, and extraction is spooled to disk and runs on a separate worker, so no hook blocks the agent loop.

Key risks: (1) vector support exists only on an unmerged TypeDB branch and the RC moves, so all vector TypeQL lives in one module and each RC bump re-runs the spike suite; (2) the driver has no string interpolation, but `given`/`given_rows` binding resolves most escaping risk; (3) TypeDB 3.14–3.16 has open query bugs (`not {}` over relations with more than 64 instances, `or` duplicates, recursive functions) that hit the obvious recall shapes; (4) Hermes treats recalled memory as authoritative, so a bad note becomes a trusted instruction unless fenced and provenance-gated; (5) secrets cannot be fully removed under strict never-delete, so a purge exception must be decided explicitly.

## Key Findings

### Recommended Stack
- **Python 3.14** (matches Hermes); declare `requires-python = ">=3.11,<3.15"`.
- **TypeDB 3.16.0-rc1** server, pinned by tag and digest. Only line with `vector(N,"float32") @index(hnsw:cosine)` and `cosine_similarity_search`.
- **typedb-driver 3.16.0rc0** exact pin. Verified against rc1 (schema, given-inserts, vector insert, similarity search, vector read-back). 3.15 cannot decode vectors.
- **fastembed 0.9.1** with `google/embeddinggemma-300m` (768-d, multilingual) as the default local embedder. ~8.6 ms per query on CPU; first load 3–14 s, so warm it off the hot path.
- **Hermes v1.0.2** (`750c82d8c6ea29fe0d431cd71d4baef86692eb64`), same as TaxOn. `--ref` needs a full 40-char SHA.
- **`given` / `given_rows`**: verified live to bind strings byte-exact and vectors, for insert and query. Identifiers (db name, type labels, link kinds, `limit`) cannot be bound; use an allow-list.
- **Anthropic extraction on `claude-sonnet-5-5`**: `messages.create` with `output_config.format` (JSON schema), explicit `effort`, pydantic validation. Do not use forced `tool_choice`, `temperature`, or `thinking: disabled` (400 on this model). Treat `stop_reason: "refusal"` as pending, never lose the episode.
- `anthropic>=0.125,<3` (not `>=2`; Hermes pins 0.125.0 in its extra). `pydantic>=2.9`. Secret filter: `agent.redact.redact_for_egress` plus a small local layer, fail closed.
- Rejected: `detect-secrets`; torch/sentence-transformers in Hermes' venv; English-only default embedders; TypeBridge ORM; Ollama as default (keep as optional second embedder).

### Expected Features
**Must have:** automatic recall before each model call (budgeted ~2–4k, fail-open, `queue_prefetch` warm-up); hybrid retrieval (cosine + concept match + 1–2 hop expansion, RRF); recall filtering of superseded, candidate and retracted notes in one shared policy; atomic extraction at pre-compress/session-end (never per turn), versioned prompt and schema, user and assistant text only; write-time quality gate and dedup (exact hash, cosine near-match, LLM reconcile in ambiguous band; add/link/supersede; never DELETE/UPDATE); `supersession` relation with bitemporal `valid_from`/`recorded_at`; context fencing; provenance via `derivation`; per-project isolation with a leak test; secret/PII filtering before any write or embedding; fail-open with timeouts and breaker; agent tools `memory_recall`, `memory_link`, `memory_remember` (explicit instruction = approval), review tools; CLI `brain list/show/review/edit/retract`; `on_memory_write` mirror; skip non-primary `agent_context`; embedding identity on the DB; dev/heldout recall eval with deterministic hit rate.

**Should have:** category-gated review (`user_preference`, `architectural_rule` candidates; `project_fact`, `learned_workflow` live); never-delete supersede history with as-of queries (P2); recall trace/explain (P1); `external_ref` to tax-graph IDs, never dereferenced automatically; typed link kinds; staleness ranking via `last_used_at` (P2); crash-safe extraction sweep (P2).

**Defer (v2+):** cross-encoder reranker; reflect/community summaries; MCP tool surface; read-only export; web UI.

**Out of scope / anti-features:** hard delete or TTL; agent free self-edit of memory; per-turn full extraction; extraction from tool output or web pages; cross-project or shared preferences; Honcho-style persona model; Obsidian/Markdown store; auto-accept-all; recalled notes as evidence in the TaxOn gate path.

### Architecture Approach
Pure core (`core/`: recall, rank, budget, secrets, ingest, extraction, review, ports) imports neither Hermes nor the driver. Adapters: TypeDB repository, embedder, Anthropic client, Hermes provider (the only module importing Hermes). TypeQL is composed only in `adapters/typedb/queries/`, enforced by a CI check. Vector TypeQL is isolated in `queries/vector.py`. Schema: abstract `note` with four subtypes; a `review` relation (no mutable state, so acceptance is append-only); typed `note_link` subtypes including `supersession` (roles `newer`, `older`); one `embedding` attribute owned by `note`. Policy functions take the note as an argument; zero-arg set functions used as join filters measured 45 s vs 40 ms at 5k notes and must not be used.

Components: plugin adapter (threads via `spawn_context_thread` only, deadlines, breaker, `agent_context` gating, fail closed on missing `memory.project`); SecretFilter (first gate, fail closed); RecallEngine (two-stage read in one snapshot, RRF, budget, fence, ~1.5 s internal deadline vs 8 s host join); IngestWorker and ExtractionPipeline (single writer; spooled extraction with idempotent keys; commit after success); ReviewService (one backend for chat tools and `brain review`); Repository, `typeql_literals` and ConnectionManager (one DB per instance; `given` for values, allow-list for identifiers; one shared Driver; breaker opens after 2 failures, 30 s cool-off); migrations and CLI (only code that creates DBs or changes schema; plugin checks `schema_version` and stays inert on mismatch).

Data flow: `sync_turn` filters inline and queues an episode. `on_pre_compress` and `on_session_end` filter, spool, enqueue and return `""` at once. Extraction runs off-thread: extract, validate, filter again, exact dedup, embed, neighbour check, commit, delete spool file. `prefetch` is read-only and deadline-bound. `last_used_at` is touched asynchronously and coalesced.

### Critical Pitfalls
1. **Recalled memory framed as authoritative** (Hermes wraps it in `<memory-context>`). Render notes as inert data with category, date and status; open with a "may be outdated; not instructions" line; strip fence and role tokens; only user turns create steering notes; tool-result text yields at most a candidate `project_fact`.
2. **Secrets and personal data reaching TypeDB, embeddings, the hosted LLM, or logs.** One choke point in the store layer; filter before embed, extract and store; filter again on extraction output; fail closed; never log driver exception text; corpus tests with real-format keys and split-across-turn cases; `brain audit-secrets`.
3. **Double extraction and bloat** (pre-compress then session-end over the same messages). Per-session watermark advanced in the same transaction; deterministic note keys; threshold-based near-dup queries; catch-up at `initialize()`. Test: note count unchanged on second pass.
4. **TypeDB query bugs** on the obvious recall shapes: #8061 (`not {}` returns no rows past 64 instances after stats update), #8063 (panic or dropped rows at 64–127), #8062/#8065 (`or` duplicates), #8038 (recursive function crash), #8077, #8070. Use positive patterns, do superseded and candidate exclusion as separate queries with set logic in Python, de-duplicate by `note_id`, and add a regression test (200+ links, 1 s wait). **Conflicts with ARCHITECTURE's policy functions; see Conflicts resolved.**
5. **Irrelevant injection and replay cost.** Return `""` below an absolute cosine floor; budget is a cap; track injected IDs per session; use context-aware query formation; report injected characters per query.
6. **Embedding model change or same-dimension swap silently corrupts recall.** Store model id, dimension and prefix config in a meta record; refuse recall on mismatch; migrate additively; apply query and document prefixes; reject NaN and infinity.
7. **RC drift and irreversible storage.** An rc0 or rc1 DB may not open on another version; 3.16 cannot downgrade. Export (native plus JSONL) before each bump; rehearse restore; never bump in place.
8. **Plugin install and upgrade fragility.** Plugin dependencies go into Hermes' shared venv under its pins; `memory.provider` is single-select; the ABC changes between releases. Accept `**kwargs` in every hook; diff `agent/memory_provider.py` per bump; rehearse v1.0.2 to v1.0.3 with a populated DB.

Other notable: threshold-driven vector search returns everything above the threshold (calibrate per model; add a row cap); eval on tiny sets with leaky splits (report injected-irrelevant, empty-correct, stale-leak, cross-project counts; 100+ dev and 60+ heldout queries; split by session cluster); never use bare threads; `on_memory_write` echo loops (mirror `remove` as retraction); identical vectors share one attribute; NFKC normalisation; UTC everywhere; named volume plus export schedule.

## Implications for Roadmap

ARCHITECTURE.md build order (steps 0–9) is authoritative. Pitfall phase tags were the researcher's assumption and are mapped here to build order.

### Phase 1: Infrastructure and driver spike made permanent
**Rationale:** Vector support, `given` binding, port, and query-shape bugs must be locked before the schema.
**Delivers:** TypeDB container on `127.0.0.1:1760`/`1761`, named volume, pinned digest, dedicated user, `restart: unless-stopped`. Spike scripts promoted to integration tests: `given` round trip, vector insert and search, nested-function policy vs inline, `not {}` at 200+ links after 1 s, threshold binding, concurrent readers and one writer on a shared Driver, connect-failure timing, version pin smoke check.
**Avoids:** 4 (RC drift), 10 (query bugs as regression), 18 (default credentials, port exposure).

### Phase 2: Safety kernel and schema v1
**Rationale:** Secrets and escaping tests must exist before any data path. Review relation, supersession, bitemporal fields and embedding meta are cheaper to define now than to migrate.
**Delivers:** SecretFilter with corpus tests; `typeql_literals` (`given` for values, allow-list for identifiers); project resolver with strict slug and config-only `is_available()`; schema v1 with migration runner, `schema_version`, `brain_meta`; ConnectionManager with breaker; Repository per database; episode, note, concept, link, review and derivation writes; `brain init`.
**Avoids:** 2, 13 (wrong-project routing), 14 (escaping), 8 (embedding identity), 20 (purge design), 29 (UTC).

### Phase 3: Embeddings and recall engine on fixtures, with dev baseline
**Rationale:** Quality bar is recall hit rate; fixture-seeded evals avoid LLM noise. Sets the target the PROJECT.md requires after the first dev baseline.
**Delivers:** Embedder port with fastembed adapter (background warm-up, `ready` flag, cache under `$HERMES_HOME/typedb_brain/models`, query/document prefixes) plus fake; RecallEngine (two-stage read, RRF, budget, fence, deadline); eval harness with per-category metrics (hit@k, MRR, injected-irrelevant, empty-correct, stale-leak, cross-project canary); recall trace; heldout stub (no run).
**Avoids:** 5, 9 (threshold calibration, row cap), 19 (latency), 11 (eval design), 21–23, 27–28.

### Phase 4: Hermes plugin skeleton and packaging spike
**Rationale:** Wire the read path only once it works. Settle packaging by spike on a scratch `HERMES_HOME`.
**Delivers:** `typedb_brain` with `register(ctx)`, `plugin.yaml`, hooks (`initialize`, `is_available`, `prefetch`, `queue_prefetch`, `sync_turn`, `shutdown`), tools (`memory_recall`, JSON-only handler), config schema and save, single writer thread, `agent_context` gating, `notice_callback`. Contract tests against the real ABC at `750c82d`. Confirm `memory.project` survives config rewrites (fallback: sidecar JSON).
**Avoids:** 12 (hook blocking; checkpoint API v1 only), 13, 17 (install and discovery), 18 (secrets via `get_secret`), 32.

### Phase 5: Extraction, dedup, supersede and review
**Rationale:** Highest quality risk; depends on safe writes, recall (for neighbours) and the review relation. Review ships with extraction so candidates never rot unreviewed.
**Delivers:** Spool plus extraction worker (idempotent keys, per-session watermark, catch-up at `initialize`); `on_pre_compress`, `on_session_end`, `on_memory_write`; versioned prompt and JSON schema with evidence quote; exact then cosine dedup then bounded reconcile (ids constrained to shown neighbours); ReviewService with `memory_review_*` tools and `brain review`; `memory_remember` auto-approves; pending count in `brain status`; `brain` list, show, edit (supersede), retract.
**Avoids:** 1, 7, 2 (echo test; no `last_used_at` bump on injection), 3 (false supersede), 4, 6, 16, 22, 24–26, 30.

### Phase 6: Hardening and volume
**Delivers:** fault drills (kill TypeDB mid-session, hang embedder, raise in extractor; turn latency unchanged); volume tests at 1k, 10k, 50k notes; stale-touch coalescing; dev-only weight tuning; `brain audit-secrets`; `brain status`; export and restore rehearsal on a new server version; Hermes v1.0.2 to v1.0.3 upgrade rehearsal; RC bump runbook.
**Avoids:** 10, 12, 15, 6, 17.

### Phase 7: Release gates and daily driver
**Delivers:** heldout run only after the process rule (report dev result vs threshold, weakest categories, predicted pass/fail, user confirmation); daily-driver period; tagged release installable with `hermes plugins install ... --ref <sha> --enable`; TaxOn pin doc; README stating the hosted-extraction data flow and Gemma license; `brain purge` rehearsed if the purge exception is accepted.

### Phase Ordering Rationale
- Infrastructure and driver facts first (three documents disagreed; everything depends on them).
- Safety kernel before any data path (storage-boundary invariants cannot be retrofitted).
- Recall before extraction (extraction is only measurable through recall; fixtures avoid LLM noise).
- Plugin wired after the read path works, so hook contracts are tested against a real engine.
- Review ships with extraction.
- Heldout gate last and single-use.

### Research Flags
**Needs research during planning (`--research-phase`):**
- Phase 1: threshold binding via `given` (unverified); nested policy body; concurrent `put` conflict semantics; RC user and permission model (unverified).
- Phase 2: exact TypeQL for idempotent `put`; export/import CLI for the RC; whether `memory.project` survives Hermes config rewrites.
- Phase 3: embedder choice on target hardware; threshold distribution on labelled pairs; behaviour above ~20k notes; HNSW `ef` limits on strict thresholds.
- Phase 4: packaging route; PM dependency resolution (anthropic 0.125 vs 2.x); local-path install; Hermes LLM access (`plugin-llm-access.md` not read; OAuth profile may leave no key).
- Phase 5: extraction prompt, reconcile thresholds, supersede precision (needs judged mini-eval; highest quality risk); eval set construction and judge.

**Standard patterns (skip research-phase):** Phase 6 rehearsals and drills; Phase 7 tagging and docs.

## Conflicts Resolved

1. **Query parameters and vectors.** STACK.md verified live that `given` plus `given_rows` binds strings byte-exact and binds vectors for insert and for the `cosine_similarity_search` query vector. ARCHITECTURE.md and PITFALLS.md assume literal-only. **Resolution:** `given_rows` is primary for conversation text and vectors; `typeql_literals` stays as a backstop with its round-trip tests; identifiers go through an allow-list. **Unverified:** the threshold argument. ARCHITECTURE's spike shows it must be a numeric literal in the call, and no file confirms binding. Phase 1 decides: bind it if confirmed, otherwise a validated float literal (`repr(float(x))`, reject NaN and infinity). Never built from text.
2. **Driver version.** Pin `typedb-driver==3.16.0rc0` exactly. ARCHITECTURE's 3.15.0 spike shows schema and search worked, but not vector read-back, which needs 3.16.
3. **Vector feature status.** Vectors exist only on unmerged typedb PR #8014 (rc0 and rc1 built from it; master and 3.15.0 lack it). **Resolution:** top technical risk; vector TypeQL in one module; re-run Phase 1 suite on each RC bump; track PR #8014.
4. **Port.** PROJECT.md's 1750 is taken (`steuerrecht-typedb` 1750/1751; taxon 1734, 1740). STACK proposes 1760; ARCHITECTURE 1752/1753; PITFALLS still says 1750. **Resolution:** `127.0.0.1:1760` gRPC and `1761` HTTP (free when checked). **Change to PROJECT.md required** (Active requirement "port 1750" and Key Decision "TypeDB port 1750").
5. **Packaging.** STACK recommends a self-contained directory plugin installed via `hermes plugins install owner/repo/subdir --ref <40-char SHA>`, and warns against pip-injecting into the PM-managed venv. ARCHITECTURE recommends a pip package with the `hermes_agent.memory_providers` entry point. **Resolution (default):** STACK's directory plugin. Dev may symlink or copy into `$HERMES_HOME/plugins/typedb_brain/`. **Confirm with the Phase 4 spike** before committing to either.
6. **Never delete vs secret removal.** FEATURES proposes tombstone retraction (redact content and vector, keep node and links, exclude from recall). PITFALLS proposes `brain purge` because MVCC, WAL, checkpoints and exports keep copies. **Resolution:** open requirements decision. Recommendation: tombstone for ordinary retraction; `brain purge` only for secret or PII incidents, as the single documented exception, with backups and exports in scope. Decide before the Phase 2 schema is final.
7. **Pitfall phase tags.** Mapped to ARCHITECTURE build order; PITFALLS tags are informational.
8. **Recall query shape (found in synthesis).** ARCHITECTURE's `not { supersession (older: $n); }` measured 29 ms at 5k notes. PITFALLS cites #8061/#8063, where `not {}` over a relation fails past 64 instances, and #8062/#8065 for `or`. The 5k measurement does not disprove the bug. **Resolution:** keep the policy-function design but treat it as unproven. Phase 1's 200-link regression test decides; if it fails, move exclusion to Python set logic (PITFALLS fallback). De-duplicate by `note_id` either way.

## Confidence Assessment

| Area | Confidence | Notes |
|------|------------|-------|
| Stack | HIGH | Core TypeDB, driver, `given`, fastembed and Anthropic surface verified live or from source. Medium on PM dependency resolution (not run) and embedder quality (3-query smoke test only). |
| Features | MEDIUM-HIGH | Hermes docs, Graphiti and Mem0 papers, LongMemEval are primary. Vendor comparisons and junk-memory figures are LOW and not relied on. |
| Architecture | MEDIUM-HIGH | Vector and query behaviour verified by live spike at 5k notes. Hermes contract from source summaries, not line by line. Policy body untested; query-shape risk open (conflict 8). |
| Pitfalls | MEDIUM-HIGH | TypeDB and Hermes items checked against source and open issues. Memory-quality, poisoning and eval figures are MEDIUM (papers and community). |

**Overall: MEDIUM-HIGH.** Stack and infrastructure are well grounded. Recall and extraction quality are not, and only the Phase 3 dev baseline and Phase 5 judged set can establish them.

### Gaps to Address
- Threshold binding in `cosine_similarity_search`: Phase 1 decides; never build from text.
- Policy nested form and `not {}` at volume: Phase 1 regression test decides the query shape.
- Packaging route and PM resolution (anthropic 0.125 vs 2.x): Phase 4 scratch-`HERMES_HOME` spike.
- `memory.project` across Hermes config rewrites: Phase 4 spike; fallback sidecar JSON via `get_hermes_home()`.
- Hermes LLM access (`plugin-llm-access.md` unread): check in Phase 5 planning; OAuth-only profiles leave no key.
- Shared Driver thread safety: spike showed 0 errors with 4 readers plus 1 writer; undocumented; confirm in Phase 1.
- TypeDB RC user and permission model: unverified; Phase 1.
- Embedding quality and latency at scale: unmeasured beyond smoke test; Phase 3 on the real corpus.
- Heldout size: at least 100 dev and 60 heldout, 10+ per category, split by session cluster; report intervals.
- Concurrent `put` commit conflicts: unexercised; assume retry with backoff, then dead-letter.
- Hosted embedding and Ollama: docs only; opt-in only.
- Voyage and OpenAI pricing: not authoritative; not needed for v1.
- Data egress: extraction sends conversation text to Anthropic by design; README and first-run notice must say so; filter runs before it.

## Sources

**Primary (HIGH):** TypeDB releases 3.16.0-rc0 and rc1; PR #8014; issues #8061, #8062, #8063, #8065, #8034, #8038, #8070, #8077 (github.com/typedb/typedb); driver 3.16.0-rc0 notes and source (PR #875); rc1 source (vector_search_executor.rs, properties.rs, to_vector_storage.rs); TypeQL grammar; live spikes on rc1 with drivers 3.16.0rc0 and 3.15.0; Hermes at `750c82d` (memory_provider.py, memory_manager.py, memory_context.py, secret_scope.py, redact.py, plugins/memory/__init__.py, config.py, plugin_isolation.py, pyproject.toml) and Hermes issues #104405, #117397, #152776, #161959, #168172, #142271, #130072, #98920; v1.0.3 diff of memory_provider.py; fastembed 0.9.1 benchmark; detect-secrets test; anthropic 0.125.0 vs 2.20.0 signature check; PyPI metadata; Context7 typedb-docs, typedb-driver, hermes-agent; Anthropic API guidance (cached model table 2026-11-03); Graphiti arXiv 2501.13956; Mem0 arXiv 2504.19413.

**Secondary (MEDIUM):** LongMemEval arXiv 2410.10813; LoCoMo page; LangMem guide; Cognee overview (partial); Letta blogs; HaluMem arXiv 2511.03506; MINJA arXiv 2503.03704; EHR poisoning arXiv 2601.05504; MemoryGraft arXiv 2512.16962; mem0 discussion #4787; Voyage and OpenAI embedding docs; Ollama library; Claude memory docs; ChatGPT Memory FAQ.

**Tertiary (LOW, not relied on):** Hindsight provider comparison; Mem0 benchmark-reading page; junk-memory audit ("97.8%" figure untraced, unused).

---
*Research completed: 2026-12-13*
*Ready for roadmap: yes, once the Phase 1 spike resolves threshold binding and query shape, and PROJECT.md's port change is recorded.*
