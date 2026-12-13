# Architecture Research

**Domain:** Long-term LLM agent memory (knowledge graph + vector recall) in TypeDB 3.16 RC, delivered as a Hermes Agent MemoryProvider plugin
**Researched:** 2026-12-13
**Confidence:** MEDIUM-HIGH (TypeQL/vector behaviour verified by live spike against `typedb/typedb:3.16.0-rc1`; Hermes hook contract verified from docs and pinned-commit source summaries, not from a running Hermes; Graphiti/Mem0 from the papers)

## Read this first: findings that change the plan

These came out of running real queries, not from docs. Each one affects roadmap or schema decisions.

| # | Finding | Evidence | Consequence |
|---|---------|----------|-------------|
| 1 | **Vector support exists only on an unmerged feature branch.** `typedb/typedb` PR #8014 ("Introduce vector value type...") is still `open`, base `master`, head `vector-search-impl-indexing`. Both `3.16.0-rc0` and `3.16.0-rc1` were cut from commits that contain that branch (`concept/index/`, `usearch` dep). `master` and 3.15.0 do not have it. rc1's release notes do not mention vectors at all. | `gh api repos/typedb/typedb/pulls/8014`, contents API at both release SHAs and `master` | Syntax or storage may change before GA, or vectors may slip to a later minor. Keep ALL vector-specific TypeQL in one module (`queries/vector.py`) and the `embedding` attribute isolated in its own migration, so a fallback (sidecar index keyed by `note_id`, the HANDOFF v1 plan B) swaps one adapter. Pin rc1 image digest; re-run the spike suite on every RC bump. |
| 2 | **Port 1750 is already taken** by container `steuerrecht-typedb` (`127.0.0.1:1750->1729`, also 1751->8000). PROJECT.md says 1750 is free. | `docker ps` | Pick another port for the brain container (e.g. 1752/1753) before the infrastructure phase. |
| 3 | **`cosine_similarity_search` cannot be wrapped in a function, and its vector and threshold must be literals.** Error: "third argument must be a numeric literal threshold". | Spike: `define fun similar_notes($v: vector..., $t: double)` rejected | The recall query is built in Python (query-builder module), with the vector rendered as a literal. Policy filters stay in schema functions; the search stays in the query. |
| 4 | **Zero-argument "current notes" function used as a join filter is catastrophically slow.** `let $r in live_notes(); $r is $n;` took **45 s** at 5,000 notes. The same filter written inline (`not { supersession (older: $n); }`) took **29 ms**; a function that takes the note as a parameter (`let $x in is_live_note($n)`) took **40 ms**. | Spike 2/4, 5,000 notes x 384 dims | Every policy function takes the candidate note as an argument (`fun is_recallable($n: note) -> { note }`). Never call a zero-arg set-returning function and join on it in the hot path. |
| 5 | **Hermes loads providers from `$HERMES_HOME/plugins/<name>/` AND from the `hermes_agent.memory_providers` pip entry point** (bundled dir wins, then user dir, then project dir, then entry point). This closes the "unchecked: loads from outside the install?" item in HANDOFF/PROJECT. | Hermes memory-provider doc; loader summary at commit `750c82d` | Ship as a pip package with an entry point, pinned by git tag. No copying into Hermes' tree, no reinstall dance on Hermes upgrades beyond re-running `pip install` in the same venv. |
| 6 | **Host calls `prefetch` synchronously with an 8 s join timeout** (`_EXTERNAL_PREFETCH_TIMEOUT_S = 8.0`), returns `""` if exceeded and keeps the thread running. `sync_turn` is already pushed to a single ordered background worker by the host and exceptions are logged, not raised. `on_pre_compress` raising is logged and compression proceeds (checkpoint API v1). | `memory_manager.py` summary at `750c82d` | Our own deadline must be far below 8 s (target p95 under 0.5 s, hard stop 1.5 s). Stay on checkpoint API v1; do not opt into v2 (it would let a TypeDB outage block context compression). |
| 7 | **Vector index facts:** one HNSW (usearch) index per attribute type, in memory, persisted at checkpoint every 60 s; WAL replay on restart; identical vectors collapse into one attribute instance (observed: two notes with the same vector share it, harmless). Dimension is fixed in the schema. | PR #8014 body; spike | Changing embedding model = new attribute type + backfill migration, never an in-place change. Store `embedding_model` on every note. |
| 8 | **`put`, `update`, `@key` and `redefine fun` all work in rc1.** `put` makes concept and relation upserts idempotent; `update $n has last_used_at ...` replaces a value; `redefine fun` changes policy without touching data. | Spike 6 / Spike 1 | Concept dedup and the `last_used_at` touch need no read-then-write dance. Review-policy changes are a function redefine, not a data migration. |
| 9 | **String escaping contract verified.** Escaping `\` first, then `"`, then `\n \r \t` round-trips quotes, backslashes, newlines, unicode, U+2028/2029 and a `"; insert ...` injection payload (0 injected rows). **A NUL byte (`\x00`) is a syntax error** and must be stripped. | Spike 5 | One `typeql_literals.py` module is the only place strings become query text. Test list is in the Testing section. |

## Standard Architecture

### System Overview

```
 HERMES PROCESS (one provider instance per profile, bound to ONE project)
┌──────────────────────────────────────────────────────────────────────────────┐
│  ADAPTER LAYER  (only code that imports agent.memory_provider)                │
│  ┌──────────────────────────────────────────────────────────────────────┐    │
│  │ TypeDBBrainProvider                                                   │    │
│  │  is_available | initialize | prefetch | queue_prefetch | sync_turn   │    │
│  │  on_pre_compress | on_session_end | on_memory_write | shutdown       │    │
│  │  get_tool_schemas | handle_tool_call | get_config_schema | save_config│   │
│  └───────┬──────────────────┬───────────────────────────┬───────────────┘    │
│          │ sync, deadline   │ enqueue (never blocks)    │ tool calls         │
├──────────┼──────────────────┼───────────────────────────┼────────────────────┤
│  CORE (pure Python, no Hermes import, no TypeDB import)                       │
│  ┌───────▼──────┐   ┌───────▼────────┐  ┌──────────────┐ ┌─────────────────┐ │
│  │ RecallEngine │   │ IngestWorker   │  │ SecretFilter │ │ ReviewService   │ │
│  │ plan/fuse/   │   │ (episode writer│  │ (first gate) │ │ list/accept/    │ │
│  │ rank/budget  │   │  + extraction  │  └──────────────┘ │ reject/link     │ │
│  └───┬───┬──────┘   │  worker, spool)│                   └────────┬────────┘ │
│      │   │          └──┬─────────┬───┘                            │          │
│      │   │             │         │ ExtractionPipeline             │          │
│      │   │             │         │  prompt vN -> validate ->      │          │
│      │   │             │         │  dedup -> reconcile -> commit  │          │
├──────┼───┼─────────────┼─────────┼────────────────────────────────┼──────────┤
│  PORTS (typing.Protocol)                                                      │
│   NoteRepository      Embedder           LLMClient        Clock               │
├──────┼───────────────────┼────────────────────┼───────────────────────────────┤
│  ADAPTERS                                                                     │
│  ┌───▼────────────────┐ ┌▼───────────────┐ ┌──▼───────────┐                    │
│  │ TypeDB repository  │ │ local embedder │ │ Anthropic    │   (+ Fake* for     │
│  │ ConnectionManager  │ │ hosted (opt-in)│ │ extraction   │    tests/eval)     │
│  │ typeql_literals    │ └────────────────┘ └──────────────┘                    │
│  │ queries/ (builders)│                                                        │
│  └───┬────────────────┘                                                        │
└──────┼─────────────────────────────────────────────────────────────────────────┘
       │ gRPC (typedb-driver, thread-safe, one shared Driver)
┌──────▼─────────────────────────────────────────────────────────────────────────┐
│ TypeDB 3.16 RC container (own port, own user)                                  │
│   hermes_memory_<project>  (one DB per project; schema + vector index)         │
└────────────────────────────────────────────────────────────────────────────────┘

 SEPARATE PROCESSES (same core, same repository, no Hermes):
   brain CLI:  init | migrate | review | extract --replay | eval
```

### Component Responsibilities

| Component | Responsibility | Talks to | Implementation notes |
|-----------|----------------|----------|----------------------|
| **Plugin adapter** (`plugin/provider.py`) | Translate Hermes hooks to core calls; own threading, deadlines, circuit breaker; honour `agent_context` (skip automatic writes for `cron`/`subagent`); fail closed if `memory.project` missing | Core services only | The single module that imports `agent.memory_provider`. Thin: no TypeQL, no prompts, no ranking. Guarded import so the package imports without Hermes (tests). |
| **Config / project resolver** (`config.py`) | Read `memory.project` and connection settings; validate project slug; derive `hermes_memory_<slug>`; no network | Adapter, CLI | `is_available()` = config present and slug valid and driver importable. Never touches the network. Slug regex like `^[a-z0-9][a-z0-9_-]{0,47}$`. |
| **Secret filter** (`core/secrets.py`) | Redact or drop secrets from any text before it is stored, embedded, or sent to an extraction LLM | Called by adapter (`sync_turn`, hooks) and by ExtractionPipeline (defence in depth) | Pure functions. Layers: known-prefix patterns (sk-, ghp_, AKIA, xox, PEM blocks, JWT, `password=`), high-entropy token heuristic, exact values of configured secrets. Fail closed: exception means the text is dropped. Hermes also scrubs provider-bound args host-side (`redact_for_egress`), but treat that as a bonus, not the gate. |
| **RecallEngine** (`core/recall.py`) | Query to ranked, budgeted context string. Plans the lookups, fuses candidates, applies hop expansion, ranks, renders | Repository, Embedder, Clock | Pure orchestration plus pure `rank.py`/`budget.py`. Enforces a deadline and returns what it has (partial recall beats none). |
| **IngestWorker** (`core/ingest.py`) | Single-writer background queue for episodes and touch updates; separate extraction worker; durable spool for extraction jobs; stop/flush | Repository, ExtractionPipeline | Threads created via `spawn_context_thread`. Bounded queue, never blocks caller. |
| **ExtractionPipeline** (`core/extraction/`) | Window of messages to validated note drafts to dedup/reconcile decisions to committed graph writes | LLMClient, Embedder, Repository, SecretFilter | Versioned prompt + JSON schema (`prompts/extract_v1.md`, `schemas/extract_v1.json`). Writes are idempotent. |
| **ReviewService** (`core/review.py`) | `list_pending`, `accept`, `reject`, `edit` (supersede with corrected text), `link`; records who/when | Repository | One class, two front ends: agent tools (`memory_review_*`) and `brain review`. Front ends contain no logic. |
| **Repository** (`adapters/typedb/repository.py`) | All reads/writes. Takes typed arguments, returns dataclasses. Constructed with one database name; no method takes a project argument | typedb-driver | Structural isolation: a repository instance physically cannot address another project's DB. |
| **typeql_literals** (`adapters/typedb/typeql_literals.py`) | `s()`, `dt()`, `vec()`, `ident()`: the only functions that turn Python values into query text | Query builders | `ident()` validates against an allowlist (link kinds, type names); free text never reaches an identifier position. |
| **ConnectionManager** (`adapters/typedb/connection.py`) | Lazy single `Driver`, per-call transaction timeout, circuit breaker (open after 2 consecutive failures, 30 s cool-off, half-open probe), schema-version check | Repository | Failed connect to a closed port returns instantly (measured 0.0 s); circuit breaker prevents hammering a black-holed host. |
| **Embedder port + adapters** | `embed(texts) -> list[list[float]]`, `dim`, `model_id`; local default, hosted opt-in, deterministic fake | RecallEngine, ExtractionPipeline | Warm the model in a background thread during `initialize()`. Until warm, `prefetch` returns `""` rather than blocking on a cold model load. Hosted adapter must receive only secret-filtered text. |
| **LLMClient port + adapters** | `complete_json(system, user, schema) -> dict`; Anthropic default, fake for tests | ExtractionPipeline | Model id from config (default Sonnet 5.5). Records model id + prompt version on each derivation. |
| **Migrations** (`adapters/typedb/migrations/`) | Ordered `NNNN_name.tql` (+ optional Python step) applied by `brain migrate`; `schema_meta.schema_version` bumped in the same schema tx | CLI only | Plugin never migrates and never creates databases; it checks the version on connect and degrades if it is not the expected one. |
| **CLI** (`cli/`) | `brain init --project`, `migrate`, `review`, `extract --replay`, `eval` | Core + repository | Separate process; shares nothing with Hermes except the TypeDB DB and the spool directory. |
| **Eval harness** (`eval/`) | Seed a throwaway DB from fixtures, run RecallEngine over query sets, compute metrics, enforce heldout single-use | RecallEngine, Repository | Fixture-seeded (bypasses extraction) so recall tuning is separable from extraction quality. |

## Recommended Project Structure

```
typedb_brain/                       # pip package; entry point -> typedb_brain:register
├── __init__.py                     # register(ctx) + guarded Hermes import
├── plugin/
│   ├── provider.py                 # TypeDBBrainProvider (hooks, threading, deadlines)
│   ├── tools.py                    # tool schemas + handlers (memory_recall, memory_link, memory_review_*)
│   └── config_schema.py            # get_config_schema / save_config
├── core/
│   ├── models.py                   # Turn, Episode, NoteDraft, Note, Link, RecallHit, Decision (dataclasses)
│   ├── secrets.py                  # SecretFilter
│   ├── recall.py                   # RecallEngine (plan -> fetch -> fuse -> expand -> rank -> budget)
│   ├── rank.py                     # pure: RRF fusion, recency/staleness/link factors
│   ├── budget.py                   # pure: char-budget fill + rendering
│   ├── ingest.py                   # IngestWorker, queues, spool, flush
│   ├── extraction/
│   │   ├── pipeline.py             # window -> drafts -> dedup -> reconcile -> commit plan
│   │   ├── dedup.py                # normalise, hash, thresholds
│   │   ├── reconcile.py            # LLM judge over neighbours (duplicate/supersedes/contradicts/refines/related)
│   │   ├── prompts/extract_v1.md
│   │   └── schemas/extract_v1.json
│   ├── review.py                   # ReviewService
│   └── ports.py                    # NoteRepository, Embedder, LLMClient, Clock Protocols
├── adapters/
│   ├── typedb/
│   │   ├── typeql_literals.py      # THE escaping module
│   │   ├── connection.py           # Driver, breaker, txn timeouts
│   │   ├── repository.py           # implements NoteRepository
│   │   ├── queries/                # builders: recall.py, vector.py, write.py, review.py
│   │   ├── schema/0001_initial.tql # ... + migrations/ runner
│   │   └── migrate.py
│   ├── embeddings/                 # local.py, hosted.py, fake.py
│   └── llm/                        # anthropic.py, fake.py
├── cli/                            # `brain` entry point
├── eval/                           # datasets/{dev,heldout}/, runner.py, metrics.py, ledger
└── tests/
    ├── unit/                       # no docker, no Hermes
    ├── typedb/                     # needs the container (marker: integration)
    └── hermes/                     # needs Hermes in the venv (marker: hermes)
```

### Structure Rationale

- **`core/` imports neither Hermes nor typedb-driver.** Everything that decides behaviour (ranking, dedup thresholds, review policy, secret filtering, budgeting) is testable with fakes in milliseconds.
- **`adapters/typedb/queries/` is the only place TypeQL text is composed.** A unit test can grep the rest of the package for query-looking f-strings; an f-string with `match`/`insert` outside `queries/` fails CI. This is the cheap structural guard for the no-bound-parameters risk.
- **Vector TypeQL isolated in `queries/vector.py`** so finding 1 (unmerged feature branch) costs one file to swap.
- **Eval and CLI sit next to the package, not in the plugin path.** Hermes never imports them.

## TypeDB Schema (v1 proposal)

Everything marked **[tested]** ran against rc1 in the spike; **[untested]** is derived from docs.

```typeql
define
  # ---- attributes
  attribute note_id,            value string;
  attribute episode_id,         value string;
  attribute session_id,         value string;
  attribute name,               value string;                 # concept, lowercased/normalised
  attribute content,            value string;
  attribute content_hash,       value string;                 # sha256(normalised content): exact dedup
  attribute valid_from,         value datetime;               # when the fact became true (UTC)
  attribute recorded_at,        value datetime;               # when the brain learned it (UTC)
  attribute last_used_at,       value datetime;
  attribute origin,             value string @values("extraction","memory_write","agent_tool","user");
  attribute extraction_version, value string;                 # prompt+schema version
  attribute model_id,           value string;                 # extractor or embedder id
  attribute decision,           value string @values("accepted","rejected");   # [tested]
  attribute decided_at,         value datetime;
  attribute decided_by,         value string;
  attribute external_ref,       value string;                 # "taxon-kg:<stable id>", never copied content
  attribute schema_version,     value integer;
  attribute embedding,          value vector(384, "float32") @index(hnsw:cosine);  # [tested]; N from config at init

  # ---- notes: abstract parent, four subtypes                                 [tested]
  entity note @abstract,
    owns note_id @key, owns content @card(1), owns content_hash @card(1),
    owns valid_from @card(1), owns recorded_at @card(1), owns origin @card(1),
    owns last_used_at @card(0..1), owns embedding @card(0..1), owns model_id,
    owns external_ref @card(0..),
    plays supersession:newer, plays supersession:older,
    plays note_link:source, plays note_link:target,
    plays mention:note, plays review:note, plays derivation:note;
  entity user_preference    sub note;
  entity project_fact       sub note;
  entity architectural_rule sub note;
  entity learned_workflow   sub note;

  entity concept, owns name @key, plays mention:concept;
  entity session, owns session_id @key, owns recorded_at @card(1), plays session_episode:session, plays derivation:source;
  entity episode, owns episode_id @key, owns content @card(1), owns recorded_at @card(1),
    plays session_episode:episode, plays derivation:source;      # content = filtered "user\n\nassistant" text

  relation session_episode, relates session @card(1), relates episode @card(1);
  relation mention,    relates note @card(1), relates concept @card(1);
  relation derivation, relates source, relates note @card(1),
    owns extraction_version, owns model_id;                      # provenance: session/episode -> note
  relation review,     relates note @card(1),
    owns decision @card(1), owns decided_at @card(1), owns decided_by @card(1);

  # ---- links: abstract parent + one subtype per kind (typed, not a string)   [tested for supersession, related]
  relation note_link @abstract, relates source, relates target, owns recorded_at @card(1), owns origin;
  relation supports    sub note_link;
  relation refines     sub note_link;
  relation contradicts sub note_link;
  relation related     sub note_link;
  relation supersession sub note_link, relates newer as source, relates older as target;

  entity schema_meta, owns schema_version @card(1);
```

### Modeling decisions (with the reason and the rejected alternative)

| Question | Decision | Why | Rejected |
|----------|----------|-----|----------|
| Note categories | Abstract `note` + 4 subtypes | Typed queries (`isa user_preference`), review policy per category, one vector index shared by all subtypes (search over `embedding` returns all four; verified) | Single `note` with `category` string |
| Candidate/approval state | **`review` relation, no state attribute.** A note is *pending* when its category requires review and no `review` exists. `decision` is `accepted` or `rejected`; who/when on the relation | Never overwrites anything; audit trail is the relation; a new decision supersedes nothing because there is exactly one per note (enforce with `@card(1)` on `plays review:note`, or reject a second review in `ReviewService`). | Mutable `status` attribute (history lost); `candidate_*` subtypes (TypeDB cannot reclassify an instance in place, so accept would mean delete + reinsert, violating never-delete; not tested but follows from no `sub` mutation on data) |
| Review-required categories | Policy lives in a **schema function** that takes the note as an argument; `redefine fun` changes it | Changing "also review project_fact" is one redefine, no data change [tested]. | Hard-coding `isa user_preference` in Python queries |
| Supersession | **Relation subtype** `supersession sub note_link` with role specialisation `newer as source, older as target` | Strict typing (`not { supersession (older: $n); }` cheaply excludes superseded notes: 29 ms at 5k notes), polymorphic traversal via `note_link` still works [tested], role names carry direction | `link_kind` string attribute with `@values` (works, but loses role-level type safety and makes the hot-path negation a string comparison) |
| Candidate that supersedes | A supersession edge only counts if its `newer` note is itself recallable | Otherwise an unreviewed, possibly wrong candidate can hide an accepted rule from recall | Letting any `supersession` edge hide its target |
| Bitemporal | `valid_from` (fact true since) and `recorded_at` (learned at). **No `valid_to` stored**: end of validity is derived from the superseding note's `valid_from` | One fewer mutable field; supersession is the single source of truth for "no longer current" | Storing `valid_to` and keeping it consistent |
| `last_used_at` | Only mutable attribute; updated by background touch via `update`, coalesced (at most once per note per hour) | Stale ranking needs it; recall path must stay read-only | Writing in `prefetch` (slows the hot path, write contention with ingest) |
| Vector placement | `embedding` owned by abstract `note` only; one attribute type, one HNSW index. Concepts matched by name, not vector, in v1 | One index to maintain; concept vectors add a second index and a second model-swap problem for little gain | `embedding` on concept and episode (defer; episode embeddings would need the same secret-filter guarantee) |
| Embedding model change | New attribute type `embedding_<model>_<dim>` via migration, backfill job re-embeds, query builder switches by config, old attribute kept | Dimension is part of the type; cannot mix models in one index | In-place redefine |
| Provenance | `session` + per-turn `episode`; `derivation(source: session or episode, note)` carries extraction version and model | Extraction runs over windows, so notes derive from a session slice, not one turn | `episode @key session_id` (HANDOFF sketch): one key per session cannot hold per-turn rows |
| External entities | `external_ref` string `system:id` on notes; no copy of content | PROJECT constraint; resolved by the TaxOn-side tool, not the brain | Entity mirroring |
| Per-project DB | `hermes_memory_<slug>`; created only by `brain init`; plugin refuses to run if the DB or schema version is missing | A typo in `memory.project` must not silently create a stray DB (that is wrong-project routing by another route) | Auto-create on first use |
| Time zone | All datetimes UTC, naive `datetime` | Avoid `datetime-tz` mixing in comparisons | Local time |

### Policy functions (parameterised on purpose)

```typeql
define
  fun is_effective_supersession($old: note) -> { note }:         # [pattern tested; exact body untested]
    match
      supersession (newer: $new, older: $old);
      let $ok in is_recallable_basic($new);                      # candidate-superseder does not count until accepted
    return { $old };

  fun is_recallable($n: note) -> { note }:                       # [tested in spike with inline equivalents]
    match
      not { let $x in is_effective_supersession($n); };
      not { review (note: $n) has decision "rejected"; };
      { $n isa project_fact; } or { $n isa learned_workflow; }
        or { review (note: $n) has decision "accepted"; };
    return { $n };
```

Caveat: the second function body is the intended shape, not a verified one. The spike verified (a) a function with a note parameter used as a join filter (40 ms) and (b) the same policy written inline with `not`/`or` (96 ms). Verify the nested-function form (and recursion hazards if `is_recallable_basic` ends up circular) in the schema phase; fall back to inlining the policy in `queries/recall.py` with a unit test that the inline and function forms return identical sets.

## Architectural Patterns

### Pattern 1: Pure core, ports and adapters

**What:** Core services depend on `Protocol`s (`NoteRepository`, `Embedder`, `LLMClient`, `Clock`). TypeDB, local/hosted embedders, Anthropic, and Hermes are adapters.
**When to use:** Always here: Hermes may not be installed, TypeDB may be down, the vector feature may be swapped.
**Trade-offs:** A little indirection; pays back in test speed and in surviving finding 1.

```python
class NoteRepository(Protocol):
    def vector_candidates(self, qvec: Sequence[float], *, k: int, floor: float) -> list[Candidate]: ...
    def concept_candidates(self, keywords: Sequence[str], *, k: int) -> list[Candidate]: ...
    def expand(self, seed_ids: Sequence[str], *, hops: int, per_seed: int) -> list[Candidate]: ...
    def add_episode(self, ep: Episode) -> None: ...
    def commit_extraction(self, plan: CommitPlan) -> CommitResult: ...   # idempotent
    def touch(self, note_ids: Sequence[str], at: datetime) -> None: ...
```

### Pattern 2: Two-stage recall inside one read transaction

**What:** Stage 1 is the vector search (plus concept match), filtered by policy, limited to K. Stage 2 expands from the surviving seed IDs. Both stages use one READ transaction (consistent snapshot), but separate queries.
**When to use:** Always. A single combined pipeline with `try { mention ... }` expansion multiplied rows and took 476 ms vs 96 ms for filtered search alone at 5k notes.
**Trade-offs:** Two round trips (about 2 ms each locally); expansion query is generated as a disjunction over seed IDs.

```typeql
# Stage 1 (vector literal and threshold are inlined by queries/vector.py)
match
  let $e, $s in cosine_similarity_search(embedding, vector([...], "float32"), 0.30);
  $n isa note, has embedding $e, has note_id $id;
  let $ok in is_recallable($n);          # parameterised function: fast
select $id, $s;
sort $s desc;
limit 30;
```

### Pattern 3: Rank fusion, then multiplicative adjustments

**What:** Three candidate lists (vector, concept match, graph expansion) merged with Reciprocal Rank Fusion, then multiplied by a recency factor, a staleness factor (from `last_used_at`), and a small `log(1 + link_count)` factor. Expansion hits inherit the seed's score times a hop decay (e.g. 0.6 per hop).
**When to use:** From the first baseline; weights are config, tuned on the dev set.
**Trade-offs:** RRF avoids comparing cosine scores to keyword hits (incomparable scales; same reason Graphiti offers RRF). Rank-only fusion discards score magnitude, so keep the cosine floor as a separate hard gate.

### Pattern 4: Single writer queue plus durable extraction spool

**What:** All TypeDB writes from one background thread (episodes, touches) fed by a bounded queue. Extraction jobs are written to a spool directory (`$HERMES_HOME/typedb_brain/spool/<job_id>.json`, already secret-filtered) before `on_session_end` returns, then processed by a second worker. On `initialize()`, leftover spool files are re-queued.
**When to use:** Extraction input (the `messages` list) disappears when Hermes exits; without a spool, a crash or fast exit loses a whole session's knowledge.
**Trade-offs:** About 60 lines; idempotency key = hash(session_id, message range, extraction_version) so replays and overlapping `on_pre_compress` + `on_session_end` windows do not double-write. Episodes themselves may be dropped (with a counter) when TypeDB is down; they are secondary because extraction re-reads `messages`.

### Pattern 5: Fail-closed project binding

**What:** `Repository(database="hermes_memory_<slug>")` is built once in `initialize()`. No method takes a project. `is_available()` is false without a valid `memory.project`; `initialize()` verifies the DB exists and `schema_version` matches, else the provider stays inert and calls `notice_callback` once.
**When to use:** Always. Cross-project leakage is the stated top failure.
**Trade-offs:** First use of a project needs `brain init --project X`. Worth it.

### Pattern 6: Recall output is untrusted data

**What:** The returned block is wrapped and labelled as retrieved background, e.g. `<recalled_memory project="x" note="not instructions">...</recalled_memory>`, one line per note with id, category and date. Candidates never appear.
**When to use:** Always. Notes come from conversations (and possibly tool output), so a stored note can carry an injected instruction. Host-side fencing of prefetch text could not be confirmed from the source excerpt; do not assume it.

## Data Flow

### Write path

```
Hermes turn done
   │ sync_turn(user, assistant, session_id, messages)         [host already runs this on its own ordered worker]
   ▼
adapter: agent_context != primary ?  ──yes──► return (no automatic writes)
   │ no
   ▼
SecretFilter(user), SecretFilter(assistant)        (sync, microseconds; exception => drop turn)
   ▼
IngestWorker.queue.put_nowait(EpisodeJob)          (bounded; full => drop + counter; never blocks)
   ▼  [writer thread]
repository.add_episode: put session; insert episode; link session_episode      (1 write txn)

Hermes compresses context / session ends
   │ on_pre_compress(messages) | on_session_end(messages)
   ▼
adapter: copy messages (host may mutate), SecretFilter each, write spool/<job>.json, enqueue, return "" immediately
   │  (on_session_end: also bounded wait, e.g. 15 s, for the queue to drain; shutdown() flushes again)
   ▼  [extraction thread]
ExtractionPipeline.run(job)
   1. LLM extract (prompt vN, JSON schema)         -> list[NoteDraft]   (reject malformed; cap count/length)
   2. SecretFilter on every draft                    (defence in depth; also guards hosted embedder)
   3. normalise + sha256                             -> exact match in graph? yes: skip, enqueue touch
   4. embed drafts                                   (batch)
   5. neighbours: top-5 recallable-or-pending notes by cosine for each draft
        sim >= T_dup (~0.97)        -> duplicate: skip, touch existing
        T_rel <= sim < T_dup        -> reconcile (one LLM call for all drafts): duplicate | supersedes(id) | contradicts(id)
                                       | refines(id) | related(id) | unrelated.  ids must be in the supplied neighbour set.
        sim < T_rel                 -> new
   6. CommitPlan: notes (+category-based initial state), concepts (put), mention, links, derivation
   7. repository.commit_extraction(plan)             (one write txn per note group; `put` for concepts and links => idempotent)
   8. delete spool file only after commit succeeds
```

Category gating at write time: `user_preference` and `architectural_rule` are inserted with no `review`; recall treats them as pending. `project_fact`/`learned_workflow` are live at once. `on_memory_write` mirrors a built-in MEMORY.md/USER.md write as a note with `origin=memory_write` (target `user` maps to `user_preference`, so it is pending too); a `replace` with `metadata["previous_content"]` finds the mirrored note by hash and adds a supersession; `remove` is **not** mirrored (never delete); if `previous_content` is absent (older Hermes), do nothing destructive.

### Read path

```
prefetch(query, session_id)            [host joins our thread with 8 s timeout; we use our own 1.5 s deadline]
   │
   ▼  RecallEngine (deadline-aware; each step may be skipped on timeout, partial result returned)
 0. breaker open or embedder cold or schema mismatch?  -> return "" (log once)
 1. normalise query: strip skill scaffolding, cap 2k chars
 2. in parallel:  a) embed(query)            b) keywords (str ops, stopwords) -> concept names
 3. READ txn (one snapshot):
      q1 concept match: exact name, then `contains` -> note ids via `mention`, policy-filtered
      q2 vector search (floor ~0.30, K=30) + is_recallable($n)
      q3 expand: seeds = top ~8 fused; 1 hop via note_link (all kinds except supersession) and shared concept;
                 2nd hop only from top-3 seeds; every hop result policy-filtered
 4. fuse (RRF) -> multiply recency / staleness / link factors -> hop decay for expanded notes
 5. budget: greedy fill to ~3,000 chars (config), cap per category, drop near-duplicates, render fenced block
 6. enqueue touch(note_ids) for the notes actually injected (async, coalesced)
 7. cache result keyed by (session_id, hash(query)) for the fallback below
queue_prefetch(query)  [after each turn, host runs it on its background worker]
   -> run the same recall for the turn's text and cache it; also keeps the embedder and connection warm.
   prefetch returns the cached entry when its own live recall exceeds the deadline.
```

Latency budget (measured numbers are 5,000 notes x 384 dims, local container, warm):

| Step | Target p95 | Measured / note |
|------|-----------|-----------------|
| Embed query (local model, warm) | 50 ms | not measured; depends on STACK choice. Cold load must happen off the hot path |
| Concept match | 20 ms | expansion-style lookups were 1 ms |
| Vector search + inline policy | 100 ms | 29 ms (supersession only), 96 ms (full policy incl. `or` + review) |
| Expansion (stage 2) | 50 ms | 1 ms for one seed; the combined single-pipeline form was 476 ms, hence two stages |
| Rank + render | 5 ms | pure Python |
| **Total typical** | **under 400 ms** | hard internal deadline 1.5 s; host kills at 8 s |

### Key Data Flows

1. **Prefetch** is synchronous, read-only, deadline-bound, and degrades to `""`.
2. **sync_turn** does only the secret filter inline; all I/O is queued.
3. **Extraction** is asynchronous, spooled, idempotent, and the only path that creates notes besides `memory_link`, `on_memory_write` and review edits.
4. **Review** (`accept`/`reject`) is one write: a `review` relation. It changes what `is_recallable` returns on the next prefetch; no cache invalidation needed except the (session-scoped) recall cache, which is keyed by query and short-lived.

## Threading and Degradation Model

| Thread | Created by | Lifetime | Does |
|--------|-----------|----------|------|
| Agent loop thread | Hermes | process | calls hooks; our code must return fast |
| Host prefetch thread | Hermes (`prefetch_all`, joined 8 s) | per call | runs our `prefetch`; we enforce 1.5 s ourselves |
| Writer | `spawn_context_thread` in `initialize()` | until `shutdown` | episodes + touches, single writer, bounded queue (e.g. 256) |
| Extractor | `spawn_context_thread` in `initialize()` | until `shutdown` | spool jobs, LLM calls (seconds to minutes), commits |
| Embedder warm-up | `spawn_context_thread` | once | load local model; sets `ready` flag |

Rules:

- **Always `spawn_context_thread`, never bare `threading.Thread`.** Hermes keeps profile isolation (`HERMES_HOME`) and per-turn secret scope in `contextvars`; a bare thread would write into the default agent's store. The long-lived workers capture the profile context at `initialize()`, which is correct because a provider instance is bound to exactly one profile (the multiplexing contract). Keep no profile-specific state at module or class level.
- **TypeDB driver is shared across threads.** Spike: 4 concurrent reader threads plus 1 writer on one `Driver`, 0 errors. Still one transaction per operation, always as a context manager, always with `transaction_timeout_millis`.
- **Write transactions are short.** One per episode, one per note group. The writer being single removes write-write conflicts inside the plugin; the CLI and the plugin are the only other writers and touch different data (review relations, spool replay).
- **TypeDB down:** `is_available()` is unaffected (no network). Connect/query exception increments the breaker; breaker open means `prefetch` returns `""`, tools return a JSON error string (`handle_tool_call` must return a JSON string), `sync_turn` still secret-filters and queues, then drops on a full queue with a counter. Extraction jobs stay in the spool and replay on the next healthy `initialize()` or when the half-open probe succeeds. One `notice_callback` per degradation episode, guarded for `None`.
- **Never raise out of a hook.** Wrap each hook body; `on_pre_compress` must also never block compression, so it enqueues and returns `""` (checkpoint API v1 semantics).
- **Subagents and cron:** Hermes already withholds `prefetch/sync_turn/on_session_end` for `subagent`; `on_pre_compress` still runs for them, so check `agent_context` there too. For `cron`, skip automatic writes.
- **Shutdown:** `shutdown()` stops accepting, drains the writer for a bounded time, leaves unprocessed extraction work in the spool, closes the driver. Daemon threads die with the process, which is why the spool, not the queue, is the source of truth for extraction.

## How Graphiti/Zep and Mem0 structure this (reference, not a template)

| Aspect | Graphiti/Zep | Mem0 / Mem0g | This design |
|--------|--------------|--------------|-------------|
| Raw layer | Episodic subgraph, non-lossy; edges to extracted entities | Messages only transient (summary + last m=10 messages feed extraction) | `session` + `episode` kept, `derivation` for provenance |
| Extraction | LLM, current message + previous 4; speaker always an entity; reflection pass | LLM on (summary, recent window, latest pair) yields candidate facts | LLM on a message window at pre-compress / session end (batch, not per turn) |
| Dedup/resolution | Embedding + full-text candidates, then LLM judge; edge dedup limited to the same entity pair | Top-s (s=10) similar memories, LLM picks ADD / UPDATE / DELETE / NOOP via function call | Exact hash, then cosine thresholds, LLM reconcile only in the ambiguous band; **no DELETE, no UPDATE: supersede** |
| Contradiction | LLM compares with related edges; sets old edge's invalid time to new edge's valid time | Mem0g conflict detector flags, LLM resolver marks relations obsolete (not deleted) | `supersession` relation; end of validity derived from the newer note |
| Time model | Bitemporal: event time (`t_valid`, `t_invalid`) and transaction time (`t_created`, `t_expired`) | Creation timestamp, obsolete flag | `valid_from` + `recorded_at`; validity end derived |
| Retrieval | Cosine over facts/entities, BM25, BFS; rerank RRF/MMR/episode-mentions/node-distance/cross-encoder; constructor emits facts with dates | Vector top-k; Mem0g: entity-anchored subgraph traversal plus triplet embedding match | Cosine + concept name match + 1-2 hop; RRF; recency/staleness factors; char budget |
| Cost/latency reference | Heavy graph LLM calls on write, 90% latency cut vs full context | Mem0 search p50 0.148 s / p95 0.200 s; Mem0g 0.476 / 0.657 s; total p95 1.44 s / 2.59 s | Search path has no LLM; extraction is off the critical path |
| What we deliberately skip | Community subgraph and summaries; entity-resolution LLM calls on every entity | Per-pair extraction on every turn; DELETE operation | Concepts are plain named nodes; concept merge is a later feature |

Take-aways applied: (1) keep raw episodes as non-lossy source; (2) LLM judges only the ambiguous dedup band, with ids constrained to the retrieved neighbours; (3) invalidate, never delete; (4) separate write-time cost from read-time latency; (5) rank fusion over multiple retrievers.

## Testing without Hermes

| Layer | Needs | What it proves |
|-------|-------|----------------|
| `unit/` pure core | nothing (Python only) | secret filter table tests (real-looking keys never survive; benign text unchanged; filter exception drops text); `typeql_literals` round trips (quote, backslash, trailing backslash, newline/CR/tab, unicode, U+2028/2029, injection payload, NUL stripped); RRF/recency/staleness math; budget fill and fencing; dedup normalisation and thresholds; extraction output schema validation incl. rejected malformed and invented ids; review state machine against a fake repository; spool idempotency |
| `unit/` plugin shell | A stub `MemoryProvider` base class injected by `conftest.py` when `agent.memory_provider` is not importable | hook signatures, `is_available()` false without `memory.project` (fail closed), `agent_context` skipping, `sync_turn` returns in under 50 ms with a hung repository, exceptions never escape hooks, `handle_tool_call` always returns JSON |
| `typedb/` integration | The rc1 container (own port, pinned digest) | schema applies; supersession excludes the old note; candidate ignored until accepted; rejected never recalled; unapproved superseder does not hide its target; the policy function equals the inline policy; vector round trip and search with real dimension; concept `put` idempotent; escaping round trip against the live server; migration runner on empty and on v1 DB; cross-project isolation (note in DB A is invisible through repository B); breaker behaviour when the container is stopped |
| `hermes/` integration | Hermes `v1.0.2` / `750c82d` in the local venv | entry-point discovery via `hermes_agent.memory_providers`; real `MemoryManager` calls our hooks; prefetch under the host's thread-join; `spawn_context_thread` context propagation |
| `eval/` | TypeDB container + embedder | recall hit rate on dev set; forbidden-hit rate (superseded, candidate, other-project, secret-bearing notes) must be exactly 0 |

Heldout enforcement: `eval/runner.py` refuses `--set heldout` without `--confirm-heldout`, and appends every heldout run to a committed ledger file; a second run needs an explicit override flag and is recorded as a burned gate. The human confirmation step (compare dev result to threshold, list weakest categories, predict pass or fail, wait for the user) stays a process rule; the tool only makes accidental runs hard.

Eval design note: seed recall evals from **fixtures** (hand-authored notes, concepts, links, supersessions, candidates inserted via the repository, with the real embedder), not from extraction output. That isolates recall tuning from LLM variance; extraction quality gets its own small, separately judged set.

## Suggested Build Order

Dependencies drive the order; each step is testable before the next starts.

| # | Step | Depends on | Delivers / unblocks | Test surface |
|---|------|-----------|---------------------|--------------|
| 0 | **Infrastructure spike made permanent**: container on a free port with own user, pinned rc1 digest, spike scripts promoted to integration tests | nothing | Finding 1-4 become regression tests on each RC bump | `typedb/` |
| 1 | **Safety kernel**: `typeql_literals`, `SecretFilter`, config/project resolver (slug, fail closed), models | nothing | The two mandated tests (secrets, escaping) exist before any data path | `unit/` |
| 2 | **Schema v1 + migration runner + ConnectionManager + Repository** (episodes, notes, concepts, links, review, policy functions) | 1, 0 | A real graph to build recall on; `brain init`, `brain migrate` | `typedb/` |
| 3 | **Embedder port + local adapter + fake**; model-dimension plumbed into migration `0001` | 2 | `embedding` attribute with correct N | `unit/`, `typedb/` |
| 4 | **RecallEngine + eval harness on fixtures** (dev set first) | 2, 3 | First dev baseline BEFORE extraction exists; sets the target hit rate (PROJECT says target is set after first dev baseline) | `eval/`, `unit/` |
| 5 | **Plugin skeleton**: `is_available/initialize`, `prefetch`, `queue_prefetch`, `sync_turn` (filter + episode), `shutdown`, `memory_recall` tool, writer thread, breaker | 2, 4 (3 for embed) | Daily-driver-capable read path; hook contract tests | `unit/` shell, `hermes/` |
| 6 | **Extraction pipeline**: schema + prompt v1, dedup (exact, cosine), reconcile step, spool, `on_pre_compress`, `on_session_end`, `on_memory_write`, `memory_link` | 2, 3, 5 | Notes flow in automatically | `unit/` with fake LLM; small judged extraction set |
| 7 | **ReviewService + chat review tools + `brain review`** | 2 (policy), 6 (candidates exist) | Candidates become live; same backend two front ends | `unit/`, `typedb/` |
| 8 | **Hardening**: degradation drills (stop container mid-session), spool replay, crash during extraction, stale-touch coalescing, recall-weights tuning on dev | 5-7 | Core Value checks | `typedb/`, `hermes/` |
| 9 | **Release gates**: heldout run (user-confirmed), daily-driver period, tag, entry-point packaging, TaxOn pin doc | 8 | v1 done criteria | `eval/` |

Parallelism: 3 and the Repository half of 2 are independent once the schema is fixed; the plugin skeleton (5) and extraction (6) can overlap after 4 if the `NoteRepository` port is frozen at step 2. Review (7) can start as soon as `review` + policy exist (step 2) with fake-candidate fixtures, even before extraction produces real ones.

Why recall (4) before extraction (6): the quality bar is recall hit rate, extraction can only be evaluated through it, and fixture-seeded evals cost no LLM calls.

### Research flags for phases

| Phase | Flag | Reason |
|-------|------|--------|
| 0 | Re-verify on every RC bump | Vectors live on an unmerged branch (finding 1) |
| 2 | Nested parameterised policy functions | Body shape not yet verified; fallback is inline policy |
| 3 | Embedding model and library choice | Dimension, cold-start time, CPU latency on the target machine; belongs to STACK research |
| 4 | Threshold floor and top-k semantics at larger scale | Spike returned all rows above the threshold (floor 0.0 returned all 5,000 candidates sorted in 29 ms); behaviour above ~20k notes is untested, also whether an internal HNSW `ef` limits recall for strict thresholds |
| 5 | How the plugin reads `memory.project` | Hermes passes only `hermes_home`, `platform`, etc. to `initialize`; reading `config.yaml` from `hermes_home` (and exposing `is_available()` without it) needs a source check at the pinned commit |
| 6 | Extraction prompt, reconcile thresholds, supersede precision | Needs its own mini-eval; highest quality risk |
| 7 | Chat review UX (tool naming, candidate listing size) | Standard patterns, low risk |
| 9 | Packaging | Standard, but confirm entry-point loading on the pinned Hermes |

## Scaling Considerations

| Scale | Architecture Adjustments |
|-------|--------------------------|
| 1k notes (first months) | Nothing to do. Search + policy under 100 ms. |
| 10k notes | Still one HNSW index in memory (384 dims x 4 bytes = 1.5 KB per vector, about 15 MB). Raise cosine floor; keep `limit`. Recheck stage-2 query size. |
| 100k notes | Index about 150 MB in RAM, 60 s checkpoints, WAL replay on restart grows with commits since last checkpoint. Re-measure search latency, consider storing only the effective floor and `K`, add `note` archiving by *ranking*, never deletion. Probably far beyond one user's project memory. |

### Scaling Priorities

1. **First bottleneck:** extraction LLM cost and latency, not storage. Batch per compression/session, skip trivially short windows, one reconcile call per run.
2. **Second bottleneck:** prefetch tail latency when the local embedder is cold or the machine is busy. Warm in `initialize()`, serve cached recall past the deadline.

## Anti-Patterns

### Anti-Pattern 1: Zero-argument set functions as join filters

**What people do:** `fun live_notes() -> { note }` and `let $r in live_notes(); $r is $n;`.
**Why it's wrong:** Measured 45 s vs 40 ms at 5,000 notes; the planner evaluates the function for the whole type.
**Do this instead:** Pass the bound variable as an argument, or inline the negation.

### Anti-Pattern 2: Policy in Python strings scattered across queries

**What people do:** Re-implement "not superseded, not rejected, approved or auto-live" in each query builder.
**Why it's wrong:** One missed copy leaks a candidate or superseded note into recall.
**Do this instead:** One policy definition (schema function, with an inline twin in `queries/recall.py` guarded by an equivalence test), used by every read path including expansion and CLI listings.

### Anti-Pattern 3: LLM output into identifier positions or ids

**What people do:** Interpolate the model's `link_kind` or note ids into TypeQL.
**Why it's wrong:** Escaping protects string literals, not type names; invented ids create dangling links.
**Do this instead:** `ident()` allowlist for link kinds; reconcile output validated against the neighbour set that was shown to the model.

### Anti-Pattern 4: Doing LLM or embedding work inside hooks

**What people do:** Extraction in `on_pre_compress`, blocking until done.
**Why it's wrong:** Delays context compression, and with checkpoint v2 a failure blocks it.
**Do this instead:** Spool, enqueue, return `""`.

### Anti-Pattern 5: Writing `last_used_at` during recall

**What people do:** Update on every hit inside `prefetch`.
**Why it's wrong:** Turns a read path into a write path (latency, conflicts), and creates a rich-get-richer ranking loop.
**Do this instead:** Async coalesced touch; base staleness mainly on `recorded_at`/`valid_from` with `last_used_at` as a softer signal; cap the boost.

### Anti-Pattern 6: Auto-creating databases or running migrations from the plugin

**What people do:** Create DB on first `initialize()`.
**Why it's wrong:** A mistyped project key silently creates an empty, wrong memory; concurrent schema transactions during a live session also lock the database.
**Do this instead:** `brain init` and `brain migrate` only; the plugin verifies and stays inert on mismatch.

### Anti-Pattern 7: A candidate superseder hiding accepted knowledge

**What people do:** Treat any `supersession` edge as effective.
**Why it's wrong:** An unreviewed or rejected note can erase an approved rule from recall.
**Do this instead:** Effective only when the newer note is itself recallable.

## Integration Points

### External Services

| Service | Integration Pattern | Notes |
|---------|---------------------|-------|
| TypeDB 3.16 RC | `typedb-driver` (Python; spike used 3.15.0 against rc1 server, worked), gRPC, one shared `Driver`, `TransactionOptions(transaction_timeout_millis=...)` | Pin server image digest and driver version; re-run spike tests per RC. Driver has no bound parameters, hence `typeql_literals`. rc1 added a 255-byte username limit. |
| Hermes Agent v1.0.2 | Entry point `hermes_agent.memory_providers`; `register(ctx)` calls `ctx.register_memory_provider(...)` | Package, not single module, so `config_schema.py`/`cli.py` sit beside `__init__.py`. Only one external provider allowed. Tool names must not collide with core tool names. |
| LLM for extraction | `LLMClient` port, Anthropic adapter, model id in config (Sonnet 5.5 default) | Input is secret-filtered; record model + prompt version on `derivation`. |
| Embeddings | `Embedder` port; local default | Hosted only by opt-in, only secret-filtered text. |
| TaxOn KG | None directly | `external_ref` strings only; resolved by TaxOn-side tools. |

### Internal Boundaries

| Boundary | Communication | Notes |
|----------|---------------|-------|
| Adapter to core | Direct calls with dataclasses; deadlines passed as arguments | Adapter owns threads and timeouts |
| Core to TypeDB | `NoteRepository` Protocol | The only seam to mock in unit tests |
| Plugin to CLI | Shared DB and spool directory, no IPC | CLI `review` writes `review` relations; plugin sees them on next recall |
| Chat review tools to CLI review | Same `ReviewService` | Front ends hold no logic |
| Extraction to recall | Via the graph only | Recall never reads the spool |

## Sources

- TypeDB 3.16.0-rc0 and 3.16.0-rc1 release notes (`gh api repos/typedb/typedb/releases/tags/...`): vector type, limits (HIGH). rc1 notes list no vector changes.
- typedb/typedb PR #8014 (open, `vector-search-impl-indexing`): storage layout, checkpoint/WAL behaviour, MVCC filtering of search candidates, limits; commit-level check that rc0/rc1 target SHAs contain `usearch` while `master` does not (HIGH).
- Live spike against `typedb/typedb:3.16.0-rc1` with `typedb-driver` 3.15.0 (Python 3.14): schema with abstract note + subtypes + role-specialised relations + vector attribute; `cosine_similarity_search` semantics (threshold is a floor, returns all above it, scores ordered); function-with-literal restriction; parameterised vs zero-arg function performance; `put`, `update`, `redefine fun`, `@key` violation; escaping round trip; concurrent readers/writer; connect-failure behaviour (HIGH for what was run; scale numbers are single-machine, 5,000 notes, MEDIUM for extrapolation).
- TypeDB docs via Context7 `/typedb/typedb-docs`: role specialisation (`relates ... as`), functions, negation, `@independent`, `@card`, pipelines (HIGH).
- TypeDB Python driver README via Context7 `/typedb/typedb-driver`: driver, transaction types and options (HIGH).
- Hermes docs via Context7 `/nousresearch/hermes-agent` and `developer-guide/memory-provider-plugin.md`: hook table, threading contract, init kwargs, discovery order, checkpoint API (MEDIUM-HIGH).
- Hermes source summaries at commit `750c82d` (`agent/memory_provider.py`, `agent/memory_manager.py`, `plugins/memory/__init__.py`): prefetch 8 s join, sync worker, error handling, discovery and load order (MEDIUM: obtained through a summarising fetch tool, not read line by line; verify when Hermes is installed locally).
- Zep/Graphiti paper, arXiv 2501.13956 (HTML v1): episodic/entity/community subgraphs, ingestion steps, bitemporal model, retrieval and reranking (HIGH).
- Mem0 paper, arXiv 2504.19413 (HTML): extraction/update phases, ADD/UPDATE/DELETE/NOOP, Mem0g conflict detection and obsolescence marking, latency table (HIGH).
- Project inputs: `.planning/PROJECT.md`, `HANDOFF.md` (2026-12-13).

---
*Architecture research for: LLM agent long-term memory in TypeDB 3.16 as a Hermes MemoryProvider*
*Researched: 2026-12-13*
