# Feature Research

**Domain:** Long-term agent memory (knowledge-graph, automatic recall before each model call) as a Hermes MemoryProvider plugin
**Researched:** 2026-12-13
**Confidence:** MEDIUM-HIGH (Hermes docs, Graphiti/Zep and Mem0 papers, LongMemEval/LoCoMo pages are primary; vendor comparison blogs and benchmark claims are LOW and marked as such)

Note on method: I did not run the `research-plan` / `classify-confidence` seam. I used WebSearch/WebFetch directly and tagged confidence by hand (primary docs and papers = HIGH, vendor blogs = LOW-MEDIUM). Re-run if the synthesizer needs seam-cached digests.

## Landscape in one paragraph

The field splits into four shapes. (1) **Extract-and-store fact stores** (Mem0, Supermemory, Hermes' Mem0/Supermemory plugins): an LLM pulls facts from turns, dedups against top-k similar, search is vector. (2) **Temporal knowledge graphs** (Zep/Graphiti, Cognee, Hindsight): entities and edges, hybrid vector + BM25 + graph search, invalidation instead of deletion. (3) **Agent-self-edited memory** (Letta/MemGPT core blocks plus archival, LangMem hot-path tools): the agent decides what to remember. (4) **Consumer memory** (Claude, ChatGPT): summaries plus saved items, user can view, edit, delete, pause, go incognito, scope to a project. Our project is shape (2) with the review UX of shape (4) and a stricter safety posture than any of them. The honest differentiators are: candidate review by category, bitemporal supersede with no deletion, strict per-project isolation, and a measured recall bar. Everything else is table stakes or a trap.

## Hermes provider ecosystem (what already exists in the slot)

Only one external provider is active at a time; built-in MEMORY.md/USER.md stay on alongside it (HIGH, official docs). Hermes states that data passes a secret scrub before reaching a provider, but the developer guide does not describe a general scrubber, so keep our own filter (defense in depth).

| Provider | Storage | What it does (relevant to us) | Tools |
|----------|---------|-------------------------------|-------|
| Honcho | cloud / self-host | dialectic user modeling, background conclusions, recall modes hybrid/context/tools | 5 |
| OpenViking | self-host | filesystem hierarchy, L0/L1/L2 tiered loading, auto-extraction into 6 categories at session commit, `forget` tool | 6 |
| Mem0 | cloud / self-host / OSS | LLM fact extraction, auto dedup, semantic search, optional rerank | 4 (search/add/update/delete) |
| Hindsight | cloud / local Postgres | knowledge graph, entity resolution, multi-strategy retrieval, "reflect" synthesis, bank scoping, tag filters | 3 |
| Holographic | local SQLite | FTS5 + HRR algebra, trust scoring from feedback, older clashing memories fade, optional auto-extract (off by default) | 2 |
| Supermemory | cloud / self-host | per-turn capture, profile recall, **context fencing** against recursive pollution, container-tag scoping | 4 |
| ByteRover | local (+cloud) | markdown knowledge tree, pre-compress capture hook, hand-editable; needs `brv` CLI (unsupported) | 3 |
| RetainDB | cloud paid | vector + BM25 + cross-encoder in parallel, 7 memory types (unsupported) | ~10 |
| Memori | cloud | background turn capture, recall of facts and summaries | 5 |

Gaps none of them fill (our opening): no candidate-review/approval workflow, no bitemporal supersede with history kept, no strict per-project database isolation, no published retrieval hit-rate eval with a heldout gate. Providers that expose `forget`/`delete` conflict with our "never delete" rule (see anti-features and the retraction note below).

Hermes interface facts that shape features (HIGH, but docs are current-latest and the pin is v1.0.2 / `750c82d`; **verify each against source at the pin**): `prefetch(query, *, session_id)`, `queue_prefetch` (pre-warm next turn), `sync_turn(user, assistant, *, session_id, messages)`, `on_pre_compress` with optional checkpoint contract v2 (durable commit, idempotent keyed by content), `on_session_end`, `on_memory_write`, `on_turn_start`, `agent_context` of `primary|cron|subagent` (skip automatic writes unless primary), threads via `spawn_context_thread`, storage paths from `hermes_home`, prefetch result ceiling is large but keep our own budget far below.

## Feature Landscape

### Table Stakes (Users Expect These)

Missing any of these and the memory feels broken, unsafe, or untrustworthy.

| Feature | Why Expected | Complexity | Notes |
|---------|--------------|------------|-------|
| Automatic recall injected before each model call (`prefetch`) | The whole point; every Hermes provider and Claude/ChatGPT do it | MEDIUM | Hard char budget (~2-4k), deterministic ordering, p95 latency target. Use `queue_prefetch` to pre-warm; embedding on the hot path is the latency risk |
| Hybrid retrieval: vector + keyword/concept + graph expansion | Pure vector misses exact terms (error codes, identifiers); Graphiti and RetainDB both fuse cosine + BM25 + graph | MEDIUM | Fuse with Reciprocal Rank Fusion, then apply recency/link/staleness as light boosts, not as separate stages. Check whether TypeDB offers any full-text; concept `contains` match is the fallback |
| Recall filtering: drop superseded, candidate, and retracted notes | Stale or unapproved memory injected = worse than none | LOW | Do it in a TypeQL function so every path (prefetch, tool, CLI) shares it |
| Extraction of atomic notes, concepts, links from conversation | Mem0, Graphiti, LangMem, Hermes plugins all do it | HIGH | Versioned prompt and output schema; extract from user and assistant text only, not tool output or web content (memory-poisoning vector); batch at `on_pre_compress`/`on_session_end`, not every turn |
| Write-time quality gate | Unchecked per-turn extraction floods the store with junk and repeats; one (LOW-confidence, unverified) audit of a Mem0 deployment reports ~98% junk and one fact written 668 times | MEDIUM | Cap notes per extraction, require self-contained atomic statement, min length, reject transient task chatter, exact-hash dedup before any LLM call |
| Dedup/merge before write | Mem0 ADD/UPDATE/DELETE/NOOP, Graphiti entity+fact resolution | MEDIUM | Normalised exact match, then top-k cosine near-match, then LLM decision: ADD / NOOP-link-to-existing / SUPERSEDE. Map Mem0's four ops onto "add, no-op, supersede, link"; never DELETE |
| Contradiction handling via supersede, history kept | LongMemEval "knowledge-update" is a core ability; Graphiti invalidates edges instead of deleting | MEDIUM | `supersedes` link plus recorded timestamps; contradiction candidate found by similarity to existing notes, decided by LLM. Superseded notes excluded from recall |
| Bitemporal fields (`valid_from`, `recorded_at`, derived `valid_to`) | Graphiti's four timestamps (t_valid, t_invalid, t_created, t_expired) are the reference model | LOW-MEDIUM | `valid_to` can be derived from the superseding note's `valid_from`, so no extra stored field; keep the invariant that a note is either current or has exactly one successor chain |
| Context fencing of injected memory | Without it, recalled notes get re-extracted as new memories and amplify themselves (Supermemory ships fencing for this reason) | LOW | Wrap injected block in a fixed tag; strip that tag from turns before `sync_turn` storage and extraction; test it |
| Provenance (note -> episode/session) | Graphiti traces every fact to its episode; ChatGPT shows sources; needed to debug bad memories | LOW | `derivation` relation already planned; show it in every inspection view |
| Scoping / isolation | Claude project memory, Hindsight banks, Supermemory tags, LangMem namespaces | LOW-MEDIUM | Here it is stricter: one database per project, fail closed on missing `memory.project`. Add a leak test (query project B never returns project A) |
| Secret/PII filtering before any write or embedding | Hermes scrubs, ChatGPT warns on sensitive data; hosted embedding makes leaks external | MEDIUM | Regex/entropy patterns for keys, tokens, private keys, connection strings, `.env` lines; run in `sync_turn` and again on extraction output; redact rather than store; test with real-format fixtures. PII (names, emails) beyond secrets: filter obvious patterns only, do not promise more |
| TypeQL string escaping | Driver has no bound parameters | LOW | One shared escape function, single code path to the DB, test with quotes, backslashes, newlines |
| Non-blocking, fail-open operation | Mem0 uses a circuit breaker so memory failure never blocks a response; Hermes requires non-blocking `sync_turn` | MEDIUM | Timeouts on prefetch (return empty), circuit breaker after N failures, background write queue with bounded size; TypeDB down = no recall, no crash |
| Agent tools: recall, remember, link, review | Every Hermes provider exposes search plus add (and usually update/delete) | LOW-MEDIUM | `memory_recall`, `memory_link`, review tools per plan; **add `memory_remember`** (explicit user "remember X"); an explicit user instruction counts as approval and skips the candidate queue, which also cuts review fatigue |
| Inspect, edit, and retract memories (user-facing) | Claude Settings > Memory and ChatGPT both let you view, correct, and delete; ByteRover/OpenViking are hand-editable | MEDIUM | CLI `brain list/show/review/edit/retract`; edit = new note that supersedes (history kept); TypeDB Studio stays the raw graph browser |
| Review of candidates (accept/reject, who/when recorded) | Planned hybrid review; Claude/ChatGPT let users prune after the fact, so approval-before-use is stronger | MEDIUM | `acceptance` relation; batch review (list + accept-all-of-kind), surface pending count at session start so the queue does not rot |
| Mirror built-in MEMORY.md writes (`on_memory_write`) | Hermes lifecycle hook; Mem0/Honcho plugins mirror | LOW | Treat as a user-authored write: live, provenance `builtin_memory` |
| Skip writes in non-primary contexts | Hermes `agent_context` of cron/subagent; avoids cron or subagent chatter becoming memory | LOW | Check at the top of every write hook |
| Versioned schema migrations, embedding-model identity on each note | Vector dimension is fixed at DB init; swapping the embedding model silently corrupts similarity | MEDIUM | Store `embedding_model` and dimension in a meta record; refuse to start on mismatch; provide a re-embed command (re-embedding is a migration, not a wipe) |
| Recall eval harness with dev/heldout split | Mem0 and Zep numbers are not comparable across vendors; you need your own number to tune against | MEDIUM-HIGH | See Evaluation section below |

### Differentiators (Competitive Advantage)

Align with Core Value: right knowledge, current, approved, no leaks.

| Feature | Value Proposition | Complexity | Notes |
|---------|-------------------|------------|-------|
| Category-gated review (preference/rule need approval, fact/workflow go live) | Nobody in the Hermes slot gates behaviour-steering notes on approval; keeps live recall low-friction while protecting high-impact notes | MEDIUM | Already decided. Add "explicit-remember = approved" and a per-category config override |
| Never-delete bitemporal history with supersede chains | Mem0 UPDATE overwrites and DELETE removes; Graphiti keeps history but only on edges. Auditable "what did we believe then, and why did it change" | MEDIUM | Enables as-of queries cheaply (below). Retraction (see anti-feature note) is the one controlled exception |
| Per-project database isolation with fail-closed config | Others scope by tag/namespace inside one store (Graphiti reference servers do not even authenticate `group_id`); physical DB separation removes a class of leaks | LOW | Mostly infrastructure; value is the leak test and the fail-closed `is_available()` |
| `external_ref` to authoritative external systems by stable ID | Lets notes point at tax-graph entities without copying or trusting their content | LOW | Recall output can render `see external: <id>`; never dereference automatically |
| Recall trace / explain (`memory_why`, `brain recall --explain`) | ChatGPT shows which memories influenced an answer; here it is the main tuning and debugging tool | LOW | Log per prefetch: query, candidates with per-stage scores, what was cut by budget, what was injected. Also feeds the eval harness |
| Hit-rate eval with single-use heldout gate | Most vendors publish LLM-judged numbers that are not reproducible; a deterministic gold-note hit rate is more honest | MEDIUM-HIGH | Retrieval-level, no LLM judge; categories mirror LongMemEval abilities (below) |
| Crash-safe extraction from stored episodes | Episodes are stored per turn, so extraction can be re-run for sessions that never ended cleanly | MEDIUM | On `initialize`, sweep unextracted episodes of dead sessions; idempotent keyed by content (matches Hermes checkpoint contract) |
| As-of recall (`valid at date X`) | Graphiti's headline temporal feature; data model already supports it | LOW (given bitemporal data) | Expose as optional `memory_recall(query, as_of=...)`; not needed for automatic recall |
| Graph-aware link kinds (supports / contradicts / refines / supersedes) | Typed links give ranking and expansion signals plain vector stores lack | MEDIUM | Use `refines`/`supports` for 1-2 hop expansion; `contradicts` without supersede = flag for the user |
| Staleness ranking with `last_used_at` | Holographic does trust scoring from feedback; stale rank is cheap and avoids deletion | LOW-MEDIUM | Write `last_used_at` asynchronously (never on the prefetch hot path); cap the boost so frequently recalled notes do not run away |
| Query formation from recent context, not just the last user message | "do it", "and the second one" retrieve nothing with the raw message | LOW-MEDIUM | Concatenate last user message with last assistant turn summary for the embedding query; measure in dev eval before keeping |
| Local-first embeddings and extraction-model choice | Honest privacy story vs. cloud-by-default Mem0/Supermemory/Honcho | MEDIUM | Already decided; value is only real if the default really sends nothing out |
| Daily-driver `brain` CLI health commands (`stats`, `doctor`) | Operators of local stores need to see queue depth, pending reviews, embedding model, DB reachability | LOW | Cheap, prevents silent failure |

### Anti-Features (Commonly Requested, Often Problematic)

| Feature | Why Requested | Why Problematic | Alternative |
|---------|---------------|-----------------|-------------|
| Hard delete / auto-expire by TTL or cron | "Forgetting" is expected (Claude reset, ChatGPT delete, OpenViking `forget`) | Conflicts with never-delete; cron decay already out of scope | Rank decay only (staleness); user-initiated **retraction** = tombstone: content redacted/blanked, node and links kept, excluded from recall. **Open requirement decision**: retraction is the only way to remove an accidentally stored secret or a private fact, so "never delete" needs an explicit carve-out for redaction |
| Agent self-edits memory freely (Letta core-memory blocks, Mem0 `update`/`delete` tools) | Agent autonomy, in-context always-on memory | Bypasses review and supersede; a hallucination or injected instruction rewrites trusted memory | Agent may propose (candidate) or link; only supersede through the dedup/contradiction path; review stays human |
| Extract on every turn with full LLM pass (Mem0 default shape) | Fresh memory immediately | Cost, junk, latency, feedback loop | Episode-per-turn (cheap, filtered) plus batched extraction at compress/session end plus crash sweep |
| Extract from tool output, web pages, file contents | More facts | Memory poisoning: injected text becomes a persistent "approved" instruction; also bulk, noisy, secret-laden | User and assistant messages only; tool results excluded from episodes by default |
| Cross-project or shared user-preference memory | Convenience (one profile everywhere), Claude/ChatGPT do it | Leaks; explicitly out of scope | Per-project preferences; Hermes USER.md carries the stable global profile |
| Persona / dialectic user model (Honcho style) | Rich personalization | Heavy, opaque, overlaps USER.md, hard to evaluate or review | Keep `user_preference` notes atomic and reviewable |
| LLM-generated community summaries and global graph synthesis (Graphiti communities, Hindsight reflect, Cognee improve) | "Insight across everything" | High LLM cost, drifts without periodic rebuilds (Graphiti admits label-propagation drift), unreviewable, not needed at this scale | 1-2 hop expansion only; revisit if dev eval shows multi-hop failures |
| Cross-encoder / LLM reranker on the hot path | RetainDB/Graphiti use it, better ordering | Latency on every model call, cost | RRF plus light boosts; optional later behind config if eval justifies |
| Obsidian/Markdown export or sync, Markdown as store | Familiar browsing | Second store to maintain; already out of scope | TypeDB Studio |
| Web UI / dashboard | Claude and ChatGPT have settings pages | Large build for a single-user local tool | CLI + agent tools + Studio |
| Multi-user auth, ACLs, sharing | Graphiti/Cognee permission models | Single user, local; adds attack surface | Project isolation by DB and TypeDB user |
| Memory in TaxOn gate path / treating notes as evidence | "Use what we know" | Notes are unverified agent output | Notes shape output only; core checks authoritative |
| Public leaderboard chasing (LoCoMo/LongMemEval score claims) | Marketing comparability | Vendor numbers disagree wildly (Mem0 itself reports different LoCoMo figures on different pages); LoCoMo conversations (~9K tokens) fit in context and its standard judge is lenient per one cited audit (MEDIUM-LOW) | Own deterministic retrieval eval; optionally spot-check with a small LongMemEval subset |
| Auto-accept-all setting for candidates | Reduces review burden | Removes the only gate on behaviour-steering notes | Explicit-remember auto-approval and batch review instead |

## Evaluation: how recall benchmarks measure hit rate (and what to copy)

| Benchmark | Shape | How "hit" is measured | Takeaway for us |
|-----------|-------|-----------------------|-----------------|
| LongMemEval (ICLR 2025; 500 questions) | Chat histories as sessions; S about 115k tokens (~40 sessions), M about 500 sessions, Oracle = evidence only | Two metric families. **Retrieval**: session-level (retrieved sessions include `answer_session_ids`) and turn-level (`has_answer` turns), recall@k / NDCG@k; abstention questions excluded from retrieval scoring. **QA**: GPT-4o judge on answer correctness | Copy the retrieval half: gold-evidence-in-top-k, no judge needed. Copy the ability taxonomy: single-session user/assistant/preference, multi-session, temporal reasoning, knowledge-update, abstention |
| LoCoMo (1,986-ish QA, ~300 turns / ~9K tokens per dialogue, up to 35 sessions) | Persona dialogues; categories single-hop, multi-hop, temporal, commonsense/open-domain, adversarial | Answer F1 or LLM-as-judge (Mem0's "J"); not retrieval-native | Too small to stress retrieval and judge-dependent; use as inspiration for categories only |
| Zep results for reference (HIGH, from paper) | gpt-4o, LongMemEval: overall 60.2 -> 71.2 vs full context at about 115k -> 1.6k tokens; weak spots single-session-preference 56.7, multi-session 57.9, **single-session-assistant dropped** (94.6 -> 80.4) | n/a | Preference and multi-session are the hard categories; assistant-said facts get lost if you extract only user statements |
| Mem0 paper (HIGH for paper, vendor-run) | LoCoMo overall J: Mem0 66.9, Mem0g 68.4, Zep 66.0 (as run by Mem0), full-context 72.9, LangMem 58.1; p95 total latency 1.4s vs 17.1s full context | LLM judge | Even the "winner" trails full context on accuracy; the pitch is tokens and latency |

Recommended eval design for this project (MEDIUM confidence, derived):
- **Metric:** hit rate = fraction of queries where every gold note ID is in the **injected block** (post-budget), plus recall@k before the budget cut to localize failures (search vs. budget vs. filter).
- **Categories to stratify** (report each, heldout is gated per weakest category): single-fact, multi-note synthesis (needs graph hop), knowledge-update (must return the new note, never the superseded one), temporal/as-of, preference-after-approval (candidate must not appear before accept), abstention/precision (irrelevant query injects nothing, or only below a token budget), **isolation** (zero cross-project hits), **secret** (zero secrets in store, hard fail).
- **Deterministic, no LLM judge** for the gate; an LLM judge only for optional end-to-end QA exploration. Judge leniency is a documented weakness (one audit cited by Mem0: lenient judge accepted ~63% of wrong answers; MEDIUM-LOW, vendor-hosted).
- **Dev vs heldout:** build both from real session transcripts plus synthetic updates; freeze heldout before any tuning; heldout run is single-use and needs user confirmation per project rules (report dev vs threshold, weakest categories, predicted pass/fail first).
- **Always report** tokens injected per query and prefetch latency next to hit rate; a hit rate bought by injecting 20k chars is not a win.
- Small categories (about 30 items) have wide error bars; plan at least ~30-50 queries per category or report intervals.

## Feature Dependencies

```
Secret filter + TypeQL escaping
    └──required by──> Episode storage (sync_turn)
                          └──required by──> Extraction (pre_compress / session_end / crash sweep)
                                                └──required by──> Dedup / contradiction (needs embeddings + similarity search)
                                                                      └──required by──> Supersede chains + bitemporal fields
                                                                                            └──enables──> As-of recall
Embeddings (local default) + embedding_model identity
    └──required by──> Vector recall, near-dup detection, contradiction candidate lookup
Schema: note subtypes + candidate state + acceptance relation
    └──required by──> Review (chat tools + CLI)
                          └──required by──> Recall filtering of unapproved candidates
Recall filtering (superseded, candidate, retracted) ──required by──> prefetch
Project isolation (DB per project, fail closed) ──required by──> everything that touches the DB
Context fencing ──required by──> Extraction (else self-amplification)
Recall trace log ──enables──> Eval harness ──gates──> Release (dev baseline -> heldout)
last_used_at stale ranking ──enhances──> prefetch ranking (after baseline exists)
Query formation from context ──enhances──> prefetch (only if dev eval shows gain)
Retraction (tombstone) ──conflicts with──> literal "never delete" (needs explicit requirement wording)
Agent self-edit tools ──conflicts with──> Review gate and supersede discipline
Per-turn full extraction ──conflicts with──> Write-time quality gate and non-blocking sync
```

### Dependency Notes

- **Extraction requires episodes stored safely first:** the crash sweep and any re-extraction after a prompt-version bump read from episodes, so secret filtering on `sync_turn` is a hard predecessor of everything downstream.
- **Dedup and contradiction share one mechanism:** both look up top-k similar existing notes and ask the LLM to choose add / no-op / supersede / link. Build once, in the extraction phase, not as two features.
- **Review requires the candidate state in the schema from day one**, otherwise migrating existing notes into candidate/accepted later is a data migration. Put `acceptance` in the first schema even if the CLI ships later.
- **Eval harness requires the recall trace and a stable note-ID scheme**, and must exist before ranking is tuned; otherwise tuning has nothing to measure and the heldout gate loses meaning.
- **Context fencing requires a stable delimiter** shared by `prefetch` output and the `sync_turn` stripper; test round trip.
- **Embedding model change requires a re-embed path**: vector dimension is fixed at DB init, so record model identity on first init.
- **Retraction conflicts with never-delete:** decide the wording in requirements (redact content, keep node and provenance links) rather than discovering the conflict when a secret leaks.

## MVP Definition

### Launch With (v1)

Maps to PROJECT.md Active requirements plus the gaps found here.

- [ ] Schema with note subtypes, candidate state, acceptance, bitemporal fields, `supersedes`, `external_ref`, `embedding_model` meta, versioned migrations
- [ ] Secret filter + TypeQL escaping with tests; episode storage in `sync_turn`, non-blocking, fail-open
- [ ] Fenced `prefetch`: hybrid vector + concept + 1-2 hop, RRF, filter superseded/candidate/retracted, budgeted, with recall trace
- [ ] Extraction at `on_pre_compress`/`on_session_end` with write-time quality gate, dedup, contradiction -> supersede
- [ ] Review: candidate categories, chat tools and `brain review`, explicit `memory_remember` auto-approved
- [ ] Inspect/edit/retract CLI (`list`, `show`, `edit` as supersede, `retract`)
- [ ] Eval harness: dev set, deterministic hit rate by category, isolation and secret hard checks, heldout gate procedure
- [ ] `on_memory_write` mirror; skip writes for non-primary `agent_context`

### Add After Validation (v1.x)

- [ ] `last_used_at` stale ranking, async write (add once dev baseline exists, to prove it helps)
- [ ] Crash-safe extraction sweep (if daily use shows lost sessions; cheap if episodes already exist)
- [ ] Query formation from recent context (if multi-turn follow-up failures show in eval)
- [ ] As-of recall parameter on `memory_recall`
- [ ] Concept aliases / normalisation (if concept match misses show in trace logs)
- [ ] Optional LongMemEval-subset adapter for outside-world sanity check

### Future Consideration (v2+)

- [ ] Cross-encoder rerank behind config (only if eval shows ordering is the bottleneck)
- [ ] Reflect/synthesis pass over notes (only with a review path for its output)
- [ ] MCP tool surface for use outside Hermes
- [ ] Read-only export for browsing (if Studio proves insufficient)

## Feature Prioritization Matrix

| Feature | User Value | Implementation Cost | Priority |
|---------|------------|---------------------|----------|
| Secret filter + escaping + episode store | HIGH | MEDIUM | P1 |
| Fenced hybrid prefetch with filtering | HIGH | MEDIUM | P1 |
| Extraction + quality gate + dedup + supersede | HIGH | HIGH | P1 |
| Candidate review (tools + CLI) | HIGH | MEDIUM | P1 |
| Eval harness + heldout gate | HIGH | MEDIUM-HIGH | P1 |
| Recall trace / explain | HIGH | LOW | P1 |
| Fail-open + circuit breaker | HIGH | MEDIUM | P1 |
| Inspect / edit / retract CLI | HIGH | MEDIUM | P1 |
| `memory_remember` explicit save | MEDIUM | LOW | P1 |
| Embedding model identity + re-embed | MEDIUM | MEDIUM | P1 (identity), P2 (re-embed) |
| Stale ranking (`last_used_at`) | MEDIUM | LOW-MEDIUM | P2 |
| Crash-safe extraction sweep | MEDIUM | MEDIUM | P2 |
| Query formation from context | MEDIUM | LOW-MEDIUM | P2 |
| As-of recall | LOW | LOW | P2 |
| Concept aliases | LOW-MEDIUM | MEDIUM | P2 |
| `brain stats` / `doctor` | MEDIUM | LOW | P2 |
| Cross-encoder rerank | LOW-MEDIUM | MEDIUM | P3 |
| Reflect / community summaries | LOW | HIGH | P3 |
| Web UI, export, multi-user | LOW | HIGH | Do not build |

**Priority key:** P1 must have for launch; P2 add when possible; P3 future.

## Competitor Feature Analysis

| Feature | Mem0 | Zep/Graphiti | Letta | LangMem | Cognee | Claude / ChatGPT | Our Approach |
|---------|------|--------------|-------|---------|--------|------------------|--------------|
| Extraction | LLM per message pair + rolling summary | LLM episodes -> entities and edges | Agent self-edits blocks; sleep-time agents consolidate | Hot-path tools or background manager | Pipeline: add/cognify (v1.0: remember/recall/improve/forget) | Model-driven; Claude saves topics during chat | Batched LLM extraction at compress/end, versioned schema |
| Dedup / merge | ADD/UPDATE/DELETE/NOOP vs top-s similar | Entity resolution by embedding + FTS + LLM; fact dedup within entity pair | Agent-driven | Memory manager consolidates | Graph-level | Opaque | Exact, then near-match -> link or supersede |
| Contradiction / temporal | Mem0 DELETE/overwrite; Mem0g marks edges invalid | Bitemporal edges, LLM invalidation, history kept | None native | Update/delete by manager | Temporal search type (unverified) | Overwrites summary | `supersedes` chain, bitemporal on notes, nothing deleted |
| Recall | Vector (+ graph in Mem0g, rerank in platform) | Cosine + BM25 + BFS, RRF/MMR/cross-encoder/node-distance rerank | Core always in context; archival is pull-based search | Search tool over namespaces | Graph completion, RAG, chunks | Summary injected + chat search | Hybrid vector + concept + graph hop, RRF, budgeted |
| Categories | None fixed | Custom entity/edge types (Pydantic) | Blocks (human, persona, custom) | Semantic / episodic / procedural | Ontologies (RDF) | Topics | Four note subtypes |
| User review | Dashboard edit/delete after the fact | None | ADE edit blocks | None | None | View/edit/delete after the fact | **Approval before use** for steering categories |
| Forgetting | Delete API | Invalidate, never delete | Agent rewrites | Manager deletes | `forget` at item/dataset/user | Delete, pause, reset, incognito | Rank decay + retraction tombstone, no deletion |
| Scoping | user/agent/run IDs | `group_id` partitions | Per agent, shared blocks | Namespaces | Datasets, node sets | Per-project memory (Claude), project-only (ChatGPT) | DB per project, fail closed |
| Provenance | Limited | Episode links on every fact | Message history | Limited | Relational store keeps provenance | Sources shown (ChatGPT) | `derivation` note -> episode, shown in inspection |
| Secrets/PII | Not a core feature | Not a core feature | Not a core feature | Not a core feature | Not a core feature | Policies and warnings only | Filter before any write or embedding, tested |
| Eval | Self-published LoCoMo/LongMemEval (numbers vary by page) | Self-published DMR, LongMemEval | MemGPT DMR | Compared in Mem0 paper | Not verified | None public | Own deterministic hit rate, dev + single-use heldout |

## Sources

- Hermes memory provider docs (HIGH, official): https://hermesagent.com/docs/user-guide/features/memory-providers
- Hermes memory provider plugin developer guide (HIGH, official; may be newer than v1.0.2 pin): https://hermesagent.com/docs/developer-guide/memory-provider-plugin
- Zep/Graphiti paper (HIGH, primary): https://arxiv.org/html/2501.13956 ; repo README (HIGH): https://github.com/getzep/graphiti
- Mem0 paper (HIGH for method, vendor-run results): https://arxiv.org/html/2504.19413v1
- LongMemEval repo and abstract (HIGH): https://github.com/xiaowu0162/LongMemEval , https://arxiv.org/abs/2410.10813
- LoCoMo project page (HIGH): https://snap-research.github.io/locomo/
- LangMem conceptual guide (HIGH, official): https://langchain-ai.github.io/langmem/concepts/conceptual_guide/
- Cognee overview (MEDIUM, official, partial): https://docs.cognee.ai/core-concepts/overview
- Letta (MEDIUM, search summaries of vendor blogs): https://www.letta.com/blog/agent-memory , https://letta.com/blog/sleep-time-compute , https://letta.com/blog/memory-blocks
- Claude memory support docs (HIGH, official): https://support.claude.com/en/articles/11817273
- ChatGPT Memory FAQ (HIGH, official): https://help.openai.com/en/articles/8590148-memory-faq
- Hermes provider comparison, hosted by Hindsight vendor (LOW-MEDIUM, interested party): https://hindsight.ai/articles/hermes-agent-memory-providers-compared
- How to read memory benchmarks, hosted by Mem0 (LOW-MEDIUM, interested party; LoCoMo judge-leniency figure unverified): https://mem0.ai/library/agent-memory/how-to-read-memory-benchmarks
- Junk-memory audit (LOW, secondary write-up, not traced to a primary issue or to Mem0 specifically): https://pub.towardsai.net/i-thought-i-understood-llm-memory-until-i-learnt-this-79324874d4b2
- HaluMem (MEDIUM, arXiv, hallucination in memory systems): https://arxiv.org/pdf/2511.03506v3

## Gaps

- Hermes v1.0.2 source (`agent/memory_provider.py` at `750c82d`) not read: hooks like `on_turn_start`, `agent_context`, checkpoint contract v2, and `queue_prefetch` may not exist at the pin.
- Whether TypeDB 3.16 RC offers full-text/keyword search beyond `contains`; decides whether the keyword leg is a real BM25-style signal.
- Cognee search types, Letta archival/recall details, and ChatGPT internal behaviour were only partly confirmed.
- LoCoMo size figure (1,986 QA) is from memory, not the page; the Mem0-cited audit says 1,540 scored questions.

---
*Feature research for: agent long-term memory (Hermes MemoryProvider, TypeDB knowledge graph)*
*Researched: 2026-12-13*
