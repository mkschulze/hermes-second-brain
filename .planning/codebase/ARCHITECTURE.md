---
last_mapped_commit: 78cc0b68496b20383c02efcb9c7be8a368dfcc48
last_mapped_at: 2026-12-16
---
<!-- refreshed: 2026-12-16 -->
# Architecture

**Analysis Date:** 2026-12-16

## System Overview

```text
┌──────────────────────────────────────────────────────────────────────┐
│ Hermes Agent host process (one per profile; loads the plugin)         │
│  `src/typedb_brain/__init__.py` register() → TypeDBBrainProvider      │
├──────────────────────────────────────────────────────────────────────┤
│ Hermes adapter: `src/typedb_brain/hermes_plugin.py` (only Hermes importer)│
│  prefetch · sync_turn · on_session_end · on_pre_compress · tools      │
│  writer thread (`_write_loop`) · extraction thread (`_extract_loop`)  │
└───────┬───────────────────────────┬──────────────────────┬───────────┘
        │ recall (never writes)     │ queued writes          │ jobs
        ▼                           ▼                       ▼
┌──────────────────────┐  ┌──────────────────────┐  ┌───────────────────────┐
│ `backend.py` Backend │  │ `backend.py` Backend  │  │ `extraction/` worker  │
│ (read role, 650 ms)  │  │ (write role, 5 s)     │  │ pipeline → CommitPlan │
└──────────┬───────────┘  └──────────┬───────────┘  └──────────┬────────────┘
           ▼                         ▼                         ▼
┌──────────────────────────────────────────────────────────────────────┐
│ Pure core: `src/typedb_brain/core/` (recall, rank, reconcile, secrets)│
│   ports.py defines Embedder / NoteReader / NoteSnapshot protocols      │
└───────┬───────────────────────────────────────────┬──────────────────┘
        ▼                                           ▼
┌──────────────────────────────┐        ┌──────────────────────────────┐
│ `adapters/typedb/` (driver,  │        │ `adapters/embedder/`          │
│ queries, repository, schema) │        │ fastembed (local ONNX)        │
└──────────────┬───────────────┘        └──────────────────────────────┘
               ▼
   TypeDB 3.16.0-rc1 at 127.0.0.1:1760 (one database per project)
```

## Component Responsibilities

| Component | Responsibility | File |
|-----------|----------------|------|
| Plugin entry | Registers the memory provider and the extraction auxiliary task with Hermes | `src/typedb_brain/__init__.py` |
| Hermes provider | Implements the Hermes `MemoryProvider` ABC; owns threads, queues, breaker, spool, session state | `src/typedb_brain/hermes_plugin.py` |
| Backend | Opens one project database and exposes recall/store operations; wraps driver errors as `BrainError` codes | `src/typedb_brain/backend.py` |
| Connection & project gate | Opens an existing project DB; `open_project` / `inspect_project` are the only read gate | `src/typedb_brain/adapters/typedb/connection.py` |
| Repository | All write operations (notes, links, derivations, reviews, extraction state) | `src/typedb_brain/adapters/typedb/repository.py` |
| Query builder | Owns every TypeQL string; no other module may contain TypeQL text | `src/typedb_brain/adapters/typedb/queries.py` |
| Recall reader | Vector and graph read queries behind the `NoteReader` port | `src/typedb_brain/adapters/typedb/recall_read.py` |
| Lifecycle | The only module that creates or deletes databases | `src/typedb_brain/adapters/typedb/lifecycle.py` |
| Migrations | Applies `schema/000N_*.tql` files in order | `src/typedb_brain/adapters/typedb/migrate.py` |
| Export / incident | Export/restore archives; secret-incident audit and purge mutations | `src/typedb_brain/adapters/typedb/export.py`, `src/typedb_brain/adapters/typedb/incident.py` |
| Recall engine | Candidate legs, RRF fusion, ranking factors, char budget, rendering input | `src/typedb_brain/core/recall.py` |
| Secret filter | Choke point: text passes `SecretFilter.clean` before storage, embedding or LLM | `src/typedb_brain/core/secrets.py` |
| Reconcile | Dedup/supersede decisions for extracted notes against neighbours | `src/typedb_brain/core/reconcile.py` |
| Review service | Accept/reject of candidate notes | `src/typedb_brain/core/review.py` |
| Extraction pipeline | Spool job → LLM → reconcile → CommitPlan; no writes | `src/typedb_brain/extraction/pipeline.py` |
| Extraction worker | Attempts, batch state, spool cleanup; hands plans to the writer | `src/typedb_brain/extraction/worker.py` |
| Spool | Durable, owner-only JSONL jobs under the plugin data dir | `src/typedb_brain/extraction/spool.py` |
| Window splitter | Chooses eligible turns and splits conversation into extraction windows | `src/typedb_brain/extraction/window.py` |
| Embedder | Local fastembed ONNX model with query/document prefixes | `src/typedb_brain/adapters/embedder/fastembed_embedder.py` |
| Settings | Reads `TYPEDB_BRAIN_*` values and opens driver connections | `src/typedb_brain/infra/settings.py` |
| Provisioning | First-start `.env` creation, admin password rotation, brain user | `src/typedb_brain/infra/provision.py` |
| CLI | `brain` command: init, recall, review, notes, export/restore, purge, spool, audit-secrets | `src/typedb_brain/cli/__init__.py` |
| Eval harness | Dev/heldout evaluation, not shipped to Hermes | `eval/runner.py`, `eval/heldout_gate.py` |

## Pattern Overview

**Overall:** Hexagonal (ports and adapters) core with a Hermes-facing adapter. The pure core (`core/`, `extraction/pipeline.py`) has no driver, network or Hermes imports. Only `adapters/typedb/` and `infra/` import the `typedb` driver. Only `hermes_plugin.py` (and `__init__.py`, which loads it lazily) imports `agent.*`.

**Key Characteristics:**
- Ports are structural `typing.Protocol`s (`core/ports.py`: `Embedder`, `NoteReader`, `NoteSnapshot`; `extraction/pipeline.py`: `ExtractionLlm`; `core/extraction_model.py`: `GraphPort`). Adapters implement them without inheritance.
- Single writer: all graph writes go through one writer thread (`_write_loop` in `hermes_plugin.py`). Extraction threads compute plans and enqueue them; they never write directly (D-12, R-5).
- Read path never writes (D-15). `prefetch` uses a read-role `Backend` with a 650 ms timeout (`RECALL_TIMEOUT_MS` in `backend.py`); the write role has 5 s and the extraction role 10 s.
- Fail-closed and non-blocking: `sync_turn` enqueues and drops on a full queue; a circuit breaker (`core/breaker.py`) and an in-flight guard keep a dead TypeDB from stalling the agent.
- Module-level state is avoided per provider instance (D-13/D-14): a new `TypeDBBrainProvider` per load, one driver per provider instance.
- Database-per-project isolation: `core/project.py` names each database `hermes_memory_<slug>` (`PRODUCTION_NAMING`); `memory.project` missing means memory is disabled.

## Layers

**Hermes adapter (`src/typedb_brain/hermes_plugin.py`, 1,725 lines):**
- Purpose: Translate Hermes lifecycle hooks into backend calls, queues and threads.
- Location: `src/typedb_brain/hermes_plugin.py`
- Contains: `TypeDBBrainProvider` (hooks, tool handlers `_memory_recall`, `_memory_remember`, `_memory_review_*`, `_memory_link`), writer and extraction loops, session/coverage bookkeeping, warm-up thread.
- Depends on: `backend`, `core/*`, `extraction/*`, `infra/settings`, `adapters/embedder`, `agent.memory_provider`.
- Used by: Hermes host (via `register()`).

**Backend (`src/typedb_brain/backend.py`):**
- Purpose: Hermes-free facade over one open project database.
- Location: `src/typedb_brain/backend.py`
- Contains: `Backend.open`, `Backend.recall`, write methods, `RECALL_TIMEOUT_MS` / `WRITE_TIMEOUT_MS` / `EXTRACT_TIMEOUT_MS`, `neighbours_of`.
- Depends on: `adapters/typedb/*`, `core/*`.
- Used by: `hermes_plugin.py`, `cli/`, `eval/`.

**Pure core (`src/typedb_brain/core/`):**
- Purpose: Domain logic with no I/O.
- Location: `src/typedb_brain/core/`
- Contains: `identifiers.py` (enums: `NoteKind`, `LinkKind`, `Origin`, `EvidenceRole`, `Decision`, `ExtractionState`), `recall.py`, `rank.py` (RRF, recency, staleness, links factors), `budget.py`, `render.py`, `reconcile.py`, `secrets.py`, `canon.py`, `project.py`, `boundary.py` (`bindable_text`, `threshold_literal`), `breaker.py`, `trace.py`, `tools.py` (tool schemas), `review.py`.
- Depends on: stdlib only (plus `secrets.py` for `CleanText`).
- Used by: everything above it.

**Extraction (`src/typedb_brain/extraction/`):**
- Purpose: Turn captured conversation into reviewed candidate notes.
- Location: `src/typedb_brain/extraction/`
- Contains: `pipeline.py` (`run_job`, `run_mirror`, result types `Ok`/`Retry`/`Disabled`), `worker.py` (`ExtractionWorker`), `spool.py` (`Spool`, `Job`, `MirrorOp`), `window.py` (`split_windows`, `eligible_turns`), `schema.py` (`EXTRACTION_VERSION` and the versioned LLM schema).
- Depends on: `core/*` only; the LLM is injected as `ExtractionLlm`.
- Used by: `hermes_plugin.py` (`_extract_loop`).

**Adapters (`src/typedb_brain/adapters/`):**
- Purpose: Concrete I/O.
- `typedb/`: `connection.py`, `repository.py` (writes), `recall_read.py` (reads), `queries.py` (TypeQL text), `lifecycle.py` (create/restore DBs), `migrate.py`, `export.py`, `incident.py`, `values.py`, `errors.py` (`BrainError` codes), `schema/*.tql`.
- `embedder/`: `fastembed_embedder.py`; `select_embedder` refuses any provider except `fastembed`.

**Infra (`src/typedb_brain/infra/`):**
- Purpose: Environment and bootstrap.
- Contains: `settings.py` (`Settings`, `connect`), `provision.py` (`python -m typedb_brain.infra.provision`, used by `scripts/brain-up`), `pins.py` (checks pinned versions against the live server).

**CLI (`src/typedb_brain/cli/`):**
- Purpose: The `brain` console script (`typedb_brain.cli:main`).
- Contains: `__init__.py` (argparse tree and dispatch), `notes.py`, `purge.py`, `spool.py`.

## Data Flow

### Primary Request Path (recall before a model call)

1. Hermes calls `TypeDBBrainProvider.prefetch(query, session_id=...)` (`src/typedb_brain/hermes_plugin.py:672`). Returns `""` if disabled, no filter, empty query, or embedder not ready.
2. If the embedder is not ready, a warm-up thread starts (`_start_warm`, `_warm`) and the call returns empty (`hermes_plugin.py:672-690`).
3. The query goes through `SecretFilter.clean` (`src/typedb_brain/core/secrets.py`); `FilterRefused` returns empty.
4. An in-flight guard and `Breaker.allow()` gate the call (`hermes_plugin.py` lines around 690-700).
5. `RecallEngine.recall` (`src/typedb_brain/core/recall.py`) embeds the query via the `Embedder` port, runs vector and concept legs through `NoteReader` (`adapters/typedb/recall_read.py`), fuses with RRF (`core/rank.py`), applies factors and the 3,000-char budget (`core/budget.py`).
6. `core/render.py` produces the fenced, inert background block; `_note_used` queues `last_used_at` touches, flushed by the writer (`_flush_used`).

### Write Path (store a turn)

1. `sync_turn` (`hermes_plugin.py:885`) → `_store_turn` → `_enqueue_write`, which uses a bounded queue and drops the turn when full (`hermes_plugin.py:941`).
2. `_write_loop` (`hermes_plugin.py:978`) is the single writer thread. Items are closures that call `Backend` / `Repository` methods.
3. Each `Repository` write validates and cleans free text (guarded by `tests/unit/test_repository_guards.py`) and issues TypeQL built in `queries.py` with `given` bindings.

### Extraction Path (background, never on the recall path)

1. `_capture` / `on_session_end` / `on_pre_compress` (`hermes_plugin.py:1447`, `:1531`, `:1534`) copy messages into a `Spool` job (`extraction/spool.py`), secret-filtered and owner-only.
2. `_extract_loop` (`hermes_plugin.py:1609`) pulls job ids from `_xqueue` and calls `ExtractionWorker` (`extraction/worker.py`).
3. `run_job` (`extraction/pipeline.py:164`) splits windows, calls the host LLM through `_HostLlm` (`hermes_plugin.py:159`), validates output with the schema, embeds via the `Embedder`, runs reconcile against neighbours (`core/reconcile.py`) and returns a `CommitPlan` (`core/extraction_model.py`).
4. `ExtractionWorker` hands the plan to the writer queue; the spool file is deleted only inside that writer function after commit (`extraction/worker.py` docstring, WR-03/WR-04).
5. Failures: `Retry` increments attempts; after `max_attempts` the job reaches `failed` and its file is moved aside, never deleted unprocessed.

### Tool Calls (agent-invoked memory)

- `get_tool_schemas` / `handle_tool_call` (`hermes_plugin.py:493`, `:1101`) route tool names from `core/tools.py` (`TOOL_NAMES`) to `_memory_recall`, `_memory_remember`, `_memory_review_list`, `_memory_review_accept`, `_memory_review_reject`, `_memory_link`. Writes from tools are queued through `_queue_write`.

**State Management:**
- Per-session state lives on the provider instance: `_session_id`, `_injected_for` (already-injected note ids per session), `_nudged`, `_covered` (extraction coverage by session key), `_tools` (`_ToolState`).
- Persistent state: TypeDB (notes, history), the spool under `$HERMES_HOME/plugin-data/typedb_brain/`, and the sidecar config written by Hermes.

## Key Abstractions

**Note / Derivation / Link (graph model):**
- Purpose: Atomic knowledge units with provenance and typed links; never deleted, history kept bitemporally.
- Examples: `src/typedb_brain/adapters/typedb/schema/0001_initial.tql`, `0002_recall_policy.tql`, `0003_extraction.tql`.
- Pattern: Enumerated values are constrained in TypeQL (`@values(...)`) and mirrored in Python enums in `core/identifiers.py`; `tests/unit/test_structural.py::test_schema_enums_match_the_allow_lists` keeps them equal.

**Port protocols:**
- Purpose: Decouple recall and extraction from TypeDB and fastembed.
- Examples: `src/typedb_brain/core/ports.py` (`Embedder`, `NoteReader`, `NoteSnapshot`), `src/typedb_brain/core/extraction_model.py` (`GraphPort`), `src/typedb_brain/extraction/pipeline.py` (`ExtractionLlm`).
- Pattern: `typing.Protocol` with no inheritance; test doubles in `tests/fake_embedder.py`, `tests/fake_graph.py`, `tests/fake_llm.py`.

**CleanText:**
- Purpose: A type-level marker that text passed the secret filter; repository functions accept only `CleanText` for free text.
- Examples: `src/typedb_brain/core/secrets.py`, `src/typedb_brain/adapters/typedb/repository.py`.

**BrainError and error codes:**
- Purpose: Driver exceptions never leave the adapter; only a code string is raised (D-08, D-13).
- Examples: `src/typedb_brain/adapters/typedb/errors.py` (`error_code`, `is_outage_code`).

**CommitPlan:**
- Purpose: The single unit of graph change produced by extraction, applied by the writer.
- Examples: `src/typedb_brain/core/extraction_model.py` (`CommitPlan`, `PlannedNote`, `PlannedLink`, `PlannedRetraction`, `PlannedSupersession`, `PlannedDerivation`).

## Entry Points

**Hermes plugin registration:**
- Location: `src/typedb_brain/__init__.py` (`register(ctx)`)
- Triggers: Hermes plugin loader on `memory.provider: typedb_brain`.
- Responsibilities: Registers the extraction auxiliary task and `TypeDBBrainProvider()`.

**Hermes provider hooks:**
- Location: `src/typedb_brain/hermes_plugin.py` (`TypeDBBrainProvider`)
- Triggers: `initialize` (session start), `prefetch` (before each model call), `sync_turn` (after each turn), `on_session_end`, `on_pre_compress`, `on_memory_write`, `on_turn_start`, `shutdown`. Declared in `src/typedb_brain/plugin.yaml`.

**`brain` CLI:**
- Location: `src/typedb_brain/cli/__init__.py` (`main`), script `brain` in `pyproject.toml`.
- Triggers: manual operator use.
- Responsibilities: `init`, `migrate`, `export`, `restore`, `recall`, `status`, `review`, `notes`, `audit-secrets`, `purge`, `spool`.

**Provisioning:**
- Location: `src/typedb_brain/infra/provision.py` (`main`), run by `scripts/brain-up`.

**Eval:**
- Location: `eval/runner.py` (dev run), `eval/heldout_gate.py` (single-use gate, never imported by the runner), `eval/models.py` (model fetch).

## Architectural Constraints

- **Threading:** The provider starts up to four kinds of thread via `spawn_context_thread` (`hermes_plugin.py`): the writer (`_drain` → `_write_loop`, line ~478), warm-up (`_warm`, line ~594, on demand), extraction (`_extract_loop`, line ~1365), and a per-call recall thread (`typedb-brain-recall`, line ~722) that `prefetch` waits on up to its deadline. One `Driver` per provider instance; no sharing across instances.
- **Global state:** No module-level mutable provider state by design (`core/recall.py` states "No module or class state (D-14)"). Module constants only: `RECALL_TIMEOUT_MS` etc. in `backend.py`, `CALIBRATED_FLOORS` in `core/recall.py`, `_NEIGHBOUR_STATUS` in `backend.py`.
- **Circular imports:** Forbidden by convention: the package imports itself relatively because Hermes loads it under another module name (`tests/unit/test_relative_imports.py`). `core/` must not import `adapters/` (`core/recall.py` mirrors `MAX_VECTOR_LIMIT` and a unit test pins equality).
- **Import boundaries (enforced by tests):** only `adapters/typedb/` and `infra/` import `typedb` (`tests/unit/test_structural.py`); only `adapters/typedb/lifecycle.py` creates or deletes databases; TypeQL text lives only in `queries.py`; only allowed queries mutate; the package imports no network module (`test_package_imports_no_network_module`).
- **Hermes import:** only `hermes_plugin.py` may import `agent.*` (D-13). Keep `typedb_brain` importable without Hermes.
- **Schema evolution:** migrations are additive and ordered; `SCHEMA_EMBEDDING_ATTRIBUTES` in `core/project.py` must be updated with any new vector attribute.
- **Hosted embedders:** not implemented; `select_embedder` refuses them by name.

## Anti-Patterns

### Monolithic provider module

**What happens:** `src/typedb_brain/hermes_plugin.py` is 1,725 lines and holds the Hermes adapter, the writer and extraction threads, session bookkeeping, tool handlers and the host-LLM bridge in one `TypeDBBrainProvider` class (about 60 methods).
**Why it's wrong:** Thread-safety and lifecycle rules are spread across one class; changes to recall, storage or extraction scheduling touch the same file as Hermes hook wiring.
**Do this instead:** Put new domain logic in `core/` or `extraction/` behind a port, and keep `hermes_plugin.py` to hook translation and scheduling. Follow the existing split: `_memory_review_*` handlers delegate to `core/review.py`.

### TypeQL built from strings outside queries.py

**What happens:** Query text is required to live in `src/typedb_brain/adapters/typedb/queries.py`.
**Why it's wrong:** Free text interpolated into TypeQL is an injection risk; the structural tests enforce this.
**Do this instead:** Add a query function in `queries.py` and bind values with `given` / `given_rows` (`tests/integration/test_bound_params.py`).

### Direct driver use in core or hooks

**What happens:** Not present, and tests forbid it. Keep it that way.
**Do this instead:** Go through `Backend` or `Repository`.

## Error Handling

**Strategy:** Errors become codes at the adapter boundary and the provider degrades rather than raising into the agent loop.

**Patterns:**
- `Backend.open` and read/write wrappers convert driver exceptions to `ReadFailed` / `WriteFailed` with `error_code(e)` and `from None` (`src/typedb_brain/backend.py`).
- `Breaker` (`core/breaker.py`) opens after outage codes; hooks return early while open, and retry on a cool-off.
- Extraction returns `Ok`, `Retry` or `Disabled` (`extraction/pipeline.py`); `Disabled` for host refusal, `Retry` for model problems.
- Secret filter fails closed: `FilterRefused` drops the text, never the raw value (`core/secrets.py`).

## Cross-Cutting Concerns

**Logging:** Python `logging` with module loggers (`log = logging.getLogger(__name__)`). Logs carry error codes, not driver text or payloads.
**Validation:** Slugs through `core/project.parse_slug`; enums through `core/identifiers.py`; LLM output through `extraction/schema.py` and `core/reconcile.parse_reconcile`; text through `SecretFilter.clean`.
**Authentication:** TypeDB user and password from `TYPEDB_BRAIN_*` via `infra/settings.py`; provisioning rotates the admin password and creates a brain user (`infra/provision.py`). No API key is held by the plugin; the LLM is Hermes' auxiliary route.

---

*Architecture analysis: 2026-12-16*
