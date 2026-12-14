# Phase 2: Safety Kernel & Schema v1 - Research

**Researched:** 2026-12-13
**Domain:** TypeDB 3.16.0-rc1 schema v1 + migrations + export/restore, bound-parameter write layer, secret filter (local layer + Hermes port), project/database naming, Python 3.14 + `typedb-driver==3.16.0rc0`
**Confidence:** HIGH for everything tagged `[VERIFIED: live spike]` (run this session on a throwaway `typedb/typedb:3.16.0-rc1` container on 127.0.0.1:17610, driver `3.16.0rc0`, Python 3.14.8, container removed afterwards); MEDIUM for the secret-filter corpus coverage (fake keys in real formats, not real keys) and for items in the Assumptions Log.

Tag convention (same as Phase 1): `[VERIFIED: live spike]` = I ran it against the live server this session (scripts in the session scratchpad `phase2/`, not in the repo). Phase 1 facts are cited as `F1`..`F24` (from `01-RESEARCH.md`); Phase 2 facts are numbered `P2-F1`.. below.

<user_constraints>
## User Constraints

**No `02-CONTEXT.md` exists for Phase 2** (not discussed yet). The constraints below are the locked decisions the planner must honour: Phase 1 `01-CONTEXT.md` (copied verbatim where they bind Phase 2), plus project-level decisions from `PROJECT.md` / `REQUIREMENTS.md` / `ROADMAP.md`. Everything under "Claude's Discretion" is my recommendation, to be confirmed in discuss-phase if the user wants.

### Locked Decisions (from Phase 1 CONTEXT.md, binding on Phase 2)
- "Code lives in an installable package `src/typedb_brain/` (subpackages for core, adapters, cli as they appear); the Hermes plugin is added in Phase 4 as a thin wrapper that imports it; only that wrapper may import Hermes"
- "Toolchain is uv + Python 3.14 + pytest + ruff, with `typedb-driver==3.16.0rc0` pinned exactly"
- "Integration tests run against the real brain server on 127.0.0.1:1760, but only inside throwaway databases named `test_<uuid>` that are dropped after each test/session; tests never touch `hermes_memory_*` databases; no testcontainers dependency"
- "`@pytest.mark.integration` for tests needing TypeDB; unit tests run without Docker"; integration tests error (not skip) when the server is unreachable
- "NUL bytes (driver silently truncates at NUL) -> strip NUL from free text at the boundary helper; reject NUL in @key values; tests pin the real truncation behaviour"
- Phase 1 plan 01-02 produces `typedb_brain.core.boundary: bindable_text, bindable_key, threshold_literal`; plan 01-01 produces `typedb_brain.infra.settings` (`Settings`, `connect`) and tests/conftest.py `Scratch` helper (`define`, `write`, `read`). Phase 2 builds on these [CITED: 01-01-PLAN.md "Artifacts this phase produces"].

### Locked Decisions (project level)
- One TypeDB database per project, `hermes_memory_<slug>`, created only by `brain init`; the plugin never creates databases (ISOL-01, ISOL-02).
- Never delete knowledge; history kept bitemporally; ordinary retraction = redact content+vector, keep node/links/history (STOR-07, Phase 5); `brain purge` is the single documented exception (STOR-08, Phase 6). PROJECT.md Key Decision: "Retract (redact, keep node) + `brain purge` only for secret/PII incidents".
- `given_rows` for all conversation text and vectors; identifiers from allow-lists; escaping only as a backstop (SAFE-02).
- Schema v1 shape is fixed by REQUIREMENTS: abstract `note` + `user_preference`, `project_fact`, `architectural_rule`, `learned_workflow`; `concept`, `session`, `episode`, `mention`, `derivation`; link subtypes `supports`, `contradicts`, `refines`, `supersession` (roles `newer`/`older`); review relation; `external_ref`; HNSW-indexed `embedding`; `brain_meta` with model id, dimension, prefix config; `schema_version`.
- Heldout eval is a single-use gate (not touched in Phase 2). Global rule: do not run it before the user confirms.
- "Do not write to the repo except RESEARCH.md; do not commit" applies to this research run only.

### Claude's Discretion (my recommendations; planner may adjust)
- Exact module split, query text, test file layout, CLI flags, JSONL record layout, error-code taxonomy, local secret patterns.
- Whether recall policy functions (`is_recallable`, ...) ship in Phase 2 or Phase 3 (recommendation: Phase 3, as migration 0002).
- Whether the RC-bump export requirement is also enforced by a script guard (recommendation: runbook + manifest only).

### Deferred Ideas (OUT OF SCOPE)
- Recall engine, embedder, eval (Phase 3); Hermes plugin, fencing (SAFE-03), `memory.project` config reading (ISOL-02) (Phase 4); extraction, review UX, retraction operation (STOR-07), SAFE-04 (Phase 5); `brain purge`, `brain audit-secrets` (Phase 6). Phase 2 only leaves schema room for them.
</user_constraints>

<phase_requirements>
## Phase Requirements

| ID | Description | Research Support |
|----|-------------|------------------|
| SAFE-01 | Secrets never reach TypeDB, embedder, extraction LLM, or logs; one choke point, fail closed, corpus incl. `sk-ant-`, split-across-turn | Secret filter design + measured corpus results (P2-F21/F22), `CleanText` choke point, wire-level spy test, log hygiene (P2-F16) |
| SAFE-02 | Text and vectors only as bound parameters; identifiers from allow-lists; payload tests | Idempotent write query patterns (P2-F3..F7), `UtcDatetime` fix (P2-F1/F2), allow-list enums, structural tests |
| ISOL-01 | `hermes_memory_<slug>` created only by `brain init` | Slug regex + naming policy (P2-F17), lifecycle module is the only creator, gate design (P2-F11) |
| STOR-01 | Abstract `note` + 4 subtypes + `concept`, `session`, `episode`, `mention`, `derivation` | Validated schema v1 text (Standard Stack / Code Examples) |
| STOR-02 | `valid_from`/`recorded_at` UTC; validity end derived; `last_used_at` only mutable | Datetime handling (P2-F1/F2), touch query (P2-F13), "no update/delete" structural test |
| STOR-03 | Typed link relation subtypes, nothing overwritten | `note_link` hierarchy + role override facts (P2-F20), supersession insert pattern |
| STOR-04 | Vector `embedding` HNSW cosine; `brain_meta` model id/dim/prefix; refuse on mismatch | Migration template for dim (P2-F18), gate design, additive second-vector path (P2-F8) |
| STOR-05 | `external_ref` ids, never dereferenced | `owns external_ref @card(0..)`; regex-validated string; export carries it |
| STOR-06 | Versioned migration runner; plugin inert on version mismatch | Migration semantics (P2-F8..F11), runner design, race handling |
| INFR-03 | Export (native + JSONL), restore on fresh server, RC-bump runbook requires export | Export/import facts (P2-F14/F15), fresh-server rehearsal, runbook contents |
</phase_requirements>

## Project Constraints (from CLAUDE.md)

Source: `/Users/cell/dev_local/hermes-second-brain/.claude/CLAUDE.md` (read this session). Directives that bind this phase:
- Tech stack: TypeDB 3.16 RC pinned; re-check on each RC bump. Own container on 127.0.0.1:1760/1761; never touch 1750/1751, 1734, 1740.
- Security: "Secrets filtered before any storage or embedding". The CLAUDE.md line "TypeQL strings escaped (no bound parameters in driver)" is **outdated**: `given`/`given_rows` binding works (Phase 1 F1, this phase P2-F3). Phase 1 research wins.
- Data: never delete knowledge; Isolation: one DB per project; Privacy: default embedding model is local.
- Layout: CONTEXT.md D-01 (`src/typedb_brain/`, thin Phase 4 wrapper) overrides CLAUDE.md's "plugin under `plugins/memory/typedb_brain/`".
- "Do not make direct repo edits outside a GSD workflow" (executor runs under `/gsd-execute-phase`).
- `.planning/config.json`: `nyquist_validation: false` (no Validation Architecture section; test commands are given in Code Examples), `security_enforcement: true`, ASVS level 1, block on high.
- Project skills: none. Global `typeql` and `modeling` skills were read this session and applied (schema uses abstract supertype + subtypes, role specialisation, `@card` on every `relates`, noun-named types, no reserved words).

## Summary

Phase 2 needs **no new dependencies**: everything is stdlib (`re`, `json`, `hashlib`, `argparse`, `tomllib`, `calendar`) on top of the Phase 1 stack. The schema in this document was applied to the live rc1 server and exercised for every relevant operation (inserts of all four note subtypes with vectors, shared HNSW index across subtypes, supersession, review, retraction, session/episode/derivation, native export and restore on a **fresh** server, JSONL round trip, migration semantics on a populated database). It is a refinement of ARCHITECTURE.md's proposal, with five deliberate changes found by running it: (1) `plays review:note @card(0..1)` and `plays retraction:note @card(0..1)` so a second decision/retraction is rejected at commit (a plain `plays` allowed duplicates); (2) the episode text is its own attribute `transcript` so a note and a turn with identical text do not share one attribute node (matters for retraction and purge); (3) `brain_meta` also stores `embedding_attribute` so a later embedding-model change (new vector attribute type) needs no backfill of a required field; (4) `origin` gains `"import"`; (5) the embedding dimension is a template slot filled from a validated integer.

The most important findings the planner would otherwise miss: **(a)** Python `datetime` is not bindable, and the driver's `Datetime` helper silently shifts stored times by the local UTC offset (driver source lines 67 and 72; reproduced in `Europe/Berlin` and `America/New_York`). A 20-line `UtcDatetime` subclass fixes it and was verified across four time zones including the DST fold hour. Without it every `recorded_at`/`valid_from` is wrong on a non-UTC machine, which breaks the bitemporal requirement (STOR-02). **(b)** `put` is idempotent only when every attribute in the pattern is identical; with a different `recorded_at` on retry it inserts a duplicate relation (verified). Use `match not {...}; insert ...` for everything with attributes, `put` only for concepts and attribute-less relations. **(c)** Hermes' own redactor (`redact_for_egress`, pinned `750c82d`) misses Voyage `pa-` keys, MongoDB Atlas `al-` keys, prose passwords ("the password is X"), and **every key split across two chunks** (22 of 28+26 corpus cases missed). It also fails closed by returning the placeholder `[redaction-unavailable]`. The local layer is therefore the primary gate, not "defence in depth"; it must run **first**, because Hermes' head/tail masking of one half of a split key destroys the shape the local layer needs. **(d)** Driver exception text echoes keys, bad values and whole query text; it must never be logged (log only the first `[CODE]`). **(e)** Native export is client-side, exclusive-create, plaintext, honours `umask`, works for the non-admin `brain` user and restores onto a fresh server with identical counts and identical vector search; but it cannot filter, so JSONL (via `fetch`) is the canonical format for the later `brain purge` rebuild.

**Primary recommendation:** Build three plans: (1) a Docker-free safety kernel (secret filter + corpus, allow-list enums, project slug/naming, `UtcDatetime`/error-code/log hygiene, structural tests); (2) schema v1 migration `0001` + lifecycle (`init`, gate) + migration runner + the repository write layer using the verified `match not ... insert` patterns with a `CleanText` choke point; (3) export/restore (native + JSONL + manifest), CLI wiring, and the RC-bump runbook with a fresh-server rehearsal checkpoint.

## Architectural Responsibility Map

| Capability | Primary Tier | Secondary Tier | Rationale |
|------------|-------------|----------------|-----------|
| Secret filtering (local layer, `CleanText`) | Core (pure Python, no Hermes/driver import) | Hermes wrapper supplies the optional second layer callable (Phase 4) | Must run before embed/extract/store; testable without Docker or Hermes |
| Identifier allow-lists, slug, DB naming | Core | Repository (re-asserts at the driver boundary) | Pure validation; rejects before any query is built |
| Value binding, datetime/vector conversion, error codes | `adapters/typedb` (driver boundary) | Core `boundary` (Phase 1) | Only module that imports `typedb.driver`; owns the driver bugs (datetime) |
| Query text (all TypeQL) | `adapters/typedb/queries` | - | Single place where `match`/`insert` text exists; f-strings only for allow-listed labels and validated numbers |
| Schema definition, `schema_version`, `brain_meta` | TypeDB (schema + data) | Migration runner (Python) | Version lives in the DB it describes; runner is the only schema writer |
| Database creation/import | `adapters/typedb/lifecycle.py` (only creator) | CLI (`brain init`, `brain restore`) | ISOL-01: one module may call `databases.create` / `import_from_file` |
| Project gate (exists, initialised, version, embedding config) | `adapters/typedb` (`open_project`) | Plugin (Phase 4) calls it, stays inert on failure | STOR-06 / STOR-04 refusal logic must exist before the plugin does |
| Export/import (native, JSONL), manifest, counts | `adapters/typedb/export.py` | CLI | Needs driver + queries; runs as the `brain` user |
| Test DB isolation | pytest fixtures (`test_` prefix) | Naming policy object (prefix is injected, never a CLI option) | Server has no per-DB permissions (Phase 1) |

## Standard Stack

### Core
| Library | Version | Purpose | Why Standard |
|---------|---------|---------|--------------|
| `typedb-driver` | `==3.16.0rc0` (already pinned by Phase 1) | All DB access incl. `Database.export_to_file`, `DatabaseManager.import_from_file`, `TransactionOptions(schema_lock_acquire_timeout_millis=...)` | Pinned; export/import API verified: `export_to_file(schema_file_path, data_file_path, compression=FileCompression.UNCOMPRESSED)`, `import_from_file(name, schema: str, data_file_path)` [VERIFIED: live spike, `inspect.signature`] |
| Python stdlib | 3.14 (range `>=3.11,<3.15`) | `re`, `json`, `hashlib`, `argparse`, `calendar`, `tomllib`, `logging` | No new dependency; `argparse` is enough for 5 subcommands |
| `pytest` / `ruff` | `9.2.0` / `0.17.7` (Phase 1) | Tests, lint | Already approved in Phase 1 |

### Supporting
| Library | Version | Purpose | When to Use |
|---------|---------|---------|-------------|
| Hermes `agent.redact.redact_for_egress` | pinned `750c82d` (Phase 4 wrapper passes it in) | Second secret layer | Only inside Hermes; core takes it as a `Callable[[str], str]` port. For tests: optional marker `hermes` that reads a checkout path from an env var; otherwise a stub with the same fail-closed contract |

### Alternatives Considered
| Instead of | Could Use | Tradeoff |
|------------|-----------|----------|
| stdlib `argparse` | `typer`/`click` | New dependency in Hermes' shared venv for no gain; five subcommands |
| Hypothesis property tests for escaping | parametrized payload list | Binding makes escaping moot (Phase 1 F1); the corpus is the valuable test. Rejected as a new dependency |
| `detect-secrets` | local layer | Already rejected in STACK.md |
| Mutable `status` attribute for review | `review` relation | Rejected in ARCHITECTURE; confirmed workable (P2-F5) |

**Installation:** none. `uv add` is not needed in Phase 2. If the executor believes a dependency is required, that is a deviation to flag.

**Version verification:** no new packages. Driver version checked live: `importlib.metadata.version('typedb-driver')` -> `3.16.0rc0` in the spike venv; server `TypeDB CE 3.16.0-rc1` [VERIFIED: live spike].

## Package Legitimacy Audit

No external packages are installed in this phase (stdlib only; `typedb-driver`, `pytest`, `ruff` were audited and gated in Phase 1). Package Legitimacy Gate: not applicable.

**Packages removed due to [SLOP] verdict:** none
**Packages flagged as suspicious [SUS]:** none new (Phase 1's three remain behind their Phase 1 checkpoint)

## Architecture Patterns

### System Architecture Diagram

```
 CLI  brain init|migrate|export|restore|status        (adapters/cli; argparse)
   |        project slug --> core.project.parse_slug() --> NamePolicy(prefix="hermes_memory_").db_name(slug)
   |                                   |  (regex fullmatch; anything else: ValueError before any driver call)
   v                                   v
 adapters/typedb/lifecycle.py  <--- ONLY module allowed to call databases.create / import_from_file
   |  init:  contains? -> create -> ONE schema tx { define (0001, dim substituted) ; insert brain_meta } -> commit
   |  restore: contains? -> import_from_file(name, schema_text, data_path) -> verify counts -> open_project()
   v
 adapters/typedb/migrate.py     for each pending NNNN_*.tql:  ONE schema tx { re-read version ; define/redefine ; backfill ; update version } -> commit
   v
 adapters/typedb/connection.open_project(driver, naming, slug, EmbeddingConfig)      <- the gate (never creates)
   |  not contains -> ProjectMissing ; INF2 on brain_meta -> NotInitialised ; version != EXPECTED -> SchemaMismatch ;
   |  (attribute, model_id, dim, doc_prefix, query_prefix) != config -> EmbeddingMismatch
   v
 adapters/typedb/repository.py  (one instance = one database; no method takes a project)
   write_note / link / supersede / review / add_session / add_episode / derive / touch_last_used
   |   inputs: CleanText for free text (type + runtime check), enums for labels, regex-validated ids, aware-UTC datetimes
   |   every write = 1 WRITE tx, 1..n queries, `given` rows, `match not {..}; insert` => idempotent; STC2 => bounded retry
   v
 adapters/typedb/queries/*.py   all TypeQL text; given-based; f-string only for allow-listed labels + validated ints/floats
   v
 TypeDB 3.16.0-rc1  (127.0.0.1:1760)        error text NEVER logged: only first [CODE] via errors.error_code(e)

 core/secrets.py   SecretFilter.clean(text) -> CleanText | raises FilterRefused
   order:  bindable_text (strip NUL, reject lone surrogate)  ->  LOCAL layer (window-aware)  ->  optional Hermes layer  ->  refuse on "[redaction-unavailable]"
 export.py: native (schema.typeql + data.typedb[.zst]) for RC bumps ; JSONL (fetch docs) for purge/rebuild ; manifest.json (counts, versions, sha256)
```

### Recommended Project Structure
```
src/typedb_brain/
├── core/
│   ├── boundary.py          # Phase 1: bindable_text, bindable_key, threshold_literal
│   ├── secrets.py           # SecretFilter, CleanText, FilterRefused, patterns, redact_window
│   ├── identifiers.py       # NoteKind, LinkKind, Origin, Decision enums; ID/external_ref regexes
│   ├── project.py           # parse_slug(), NamePolicy
│   └── models.py            # NoteDraft, Episode, EmbeddingConfig (frozen dataclasses)
├── adapters/typedb/
│   ├── errors.py            # error_code(e) ; class hierarchy ProjectMissing/NotInitialised/SchemaMismatch/EmbeddingMismatch/FilterRefused
│   ├── values.py            # UtcDatetime, to_given(); the only place driver value types are built
│   ├── queries/             # meta.py, write.py, read.py (counts, export fetches) ; no TypeQL elsewhere
│   ├── lifecycle.py         # create_project_db(), restore_project_db()  <- only callers of create/import
│   ├── connection.py        # open_project() gate, run_write() with STC2 retry
│   ├── migrate.py           # runner
│   ├── repository.py
│   ├── export.py            # native + JSONL + manifest
│   └── schema/0001_initial.tql   (package data; read with importlib.resources)
├── cli/__init__.py          # main(): argparse subcommands
tests/unit/  (secrets corpus, identifiers, project, values/TZ, structural, logging)
tests/integration/ (schema, gate, writes, migrate, export)
docs/runbooks/rc-bump.md
```
`[project.scripts] brain = "typedb_brain.cli:main"` is added in Phase 2 (Phase 1 removed the generated script table).

### Pattern 1: Immutable idempotent insert (`match not ... insert`)
**What:** The write for every row with attributes. First writer wins; a replay with a different clock or different content is a silent no-op. [VERIFIED: live spike, P2-F3]
**When to use:** notes, sessions, episodes, links, reviews, retractions, derivations, `brain_meta`.
```typeql
given $i: string, $c: string, $h: string, $vf: datetime, $ra: datetime, $o: string, $v: vector(8,"float32");
match not { $x isa note, has note_id == $i; };
insert $n isa project_fact, has note_id == $i, has content == $c, has content_hash == $h,
  has valid_from == $vf, has recorded_at == $ra, has origin == $o, has embedding == $v;
```
`project_fact` is substituted from the `NoteKind` enum (`kind.value`), `8` from `EmbeddingConfig.dim` (validated int). Results: replay -> no-op; changed content + new clock -> no-op; two rows with the same id **in one batch** -> `[CNT9]` (dedupe in Python); six concurrent transactions -> one commits, five get `[STC2]`, retry becomes a no-op [VERIFIED: live spike].

### Pattern 2: `put` only where identity is the whole pattern
`put $c isa concept, has concept_name == $n;` and attribute-less relations (`put mention (note: $x, concept: $k);`) are idempotent (3x put -> 1 instance). `put` of a relation **with** `has recorded_at == $ra` inserted a second `supersession` when `$ra` differed (instances: 1 after 2x same, 2 after a different clock) [VERIFIED: live spike, P2-F4]. Rule: if a pattern contains an attribute that can differ between attempts, use Pattern 1.

### Pattern 3: Multi-statement idempotent write transaction
One WRITE tx, several `tx.query(...)` calls, one `commit()`: session, episode, `session_episode`, note, `derivation` (source = session or episode via `{ $s isa session, has session_id == $src; } or { $s isa episode, has episode_id == $src; }`). Replaying the whole transaction with a new clock left counts unchanged (session 1, episode 1, link 1, note 1, derivation 2) [VERIFIED: live spike, P2-F23].

### Pattern 4: Atomic init = schema + `brain_meta` in one SCHEMA transaction
`given` rows work inside a schema transaction. A deliberately invalid `brain_meta` insert made the **commit fail and left the database schema empty** (`'define'`), so a failed `brain init` leaves no half-initialised database [VERIFIED: live spike, P2-F10]. `brain init` still deletes the database it just created if the tx fails (it created it, so it may remove it; no other path deletes).

### Pattern 5: One migration = one schema transaction, version bump inside
```
with driver.transaction(db, SCHEMA, TransactionOptions(schema_lock_acquire_timeout_millis=30_000, transaction_timeout_millis=120_000)) as tx:
    ver = read schema_version                      # re-read AFTER the exclusive lock is held
    if ver >= N: return                            # a concurrent runner already did it
    tx.query(define/redefine text)                 # additive; `define` of existing items is a no-op
    tx.query(data backfill)                        # allowed in a schema tx
    tx.query("match $m isa brain_meta; update $m has schema_version == N;")
    tx.commit()
```
Facts behind it: `define` of an existing attribute/entity/owns is silently idempotent; adding `owns X @card(0..1)` to a populated type works; adding `@card(1)` to a populated type **fails at commit** with `[CNT5]`; `redefine fun`, `redefine owns @card`, `redefine attribute ... @values(...)` (adding an enum member) work with data present; undefining an `owns` that has data -> `[SVL51]`; changing a vector's dimension with data -> `[SVL50]`; `undefine` takes bare names (`undefine importance;`, not `undefine attribute importance;`) [VERIFIED: live spike, P2-F8]. A schema transaction blocks other schema **and** write transactions (reads continue) until timeout (`[TXN1]`/`[SRV22]` after the configured 1.5 s in the spike) [VERIFIED: live spike, P2-F9]. The "re-read after lock" race handling is logic, not yet exercised with two runners: Assumption A1, must be a test.

### Pattern 6: Embedding-model change = additive new attribute, never in place
`define attribute embedding_b, value vector(32,"float32") @index(hnsw:cosine); note owns embedding_b @card(0..1);` on a populated DB works; backfill by `insert $n has embedding_b == $v`; `cosine_similarity_search(embedding_b, ...)` and the old `embedding` both keep working [VERIFIED: live spike, P2-F8]. Hence `brain_meta.embedding_attribute` names the active attribute and the repository validates it against `^embedding(_[a-z0-9]+)?$` before interpolating it as a type label.

### Pattern 7: Project gate (`open_project`)
Refuses with a specific exception, never creates: DB missing (`databases.contains`), not initialised (query on `brain_meta` fails with `[INF2] Type label 'brain_meta' not found` for both an empty and a foreign-schema database [VERIFIED: live spike, P2-F11]), `schema_version != EXPECTED`, or `(embedding_attribute, embedding_model_id, embedding_dim, embedding_doc_prefix, embedding_query_prefix)` differs from the configured `EmbeddingConfig`. The plugin (Phase 4) calls it from `initialize()` and stays inert on any of these.

### Anti-Patterns to Avoid
- **`put` for anything carrying a clock or other varying attribute** (duplicates, P2-F4).
- **Binding Python `datetime` or the driver's stock `Datetime.utcfromtimestamp`** (TypeError / local-offset shift, P2-F1/F2).
- **`str(e)` or `exc_info=True` in logs** (echoes keys and values, P2-F16).
- **Running Hermes' redactor first** (it masks one half of a split key and destroys the shape, P2-F22).
- **`reduce $k = count` over unnamed relations to count instances**: `match supersession (newer: $x, older: $y); reduce $k = count;` counts role-player pairs, not relation instances. Bind the relation (`$s isa supersession (...)`) when counting instances (this hid a duplicate in my first spike). Export/restore counts must use bound instance variables.
- **Inserting `supersession` through `source`/`target`**: the roles are overridden, so `insert $l isa supersession (source: $x, target: $y)` fails with `[INF11]`. Use `newer`/`older`. Reading through the abstract roles still works and includes supersessions [VERIFIED: live spike, P2-F20].
- **A flag in production code that lets the CLI name arbitrary databases** (use an injected `NamePolicy`).

## Don't Hand-Roll

| Problem | Don't Build | Use Instead | Why |
|---------|-------------|-------------|-----|
| Escaping text into TypeQL | `escape()` | `given` + `given_rows` | Phase 1 F1, P2-F3 |
| UTC datetime binding | `Datetime.utcfromtimestamp(...)` directly | the `UtcDatetime` subclass below | Driver bug (P2-F2) |
| Database snapshot/restore | table-by-table copy | `Database.export_to_file` / `import_from_file` (native) | Counts and vector search identical after restore (P2-F14) |
| JSONL export queries per attribute | per-attribute `match` | `fetch { "attrs": { $n.* } }` | Returns JSON-serialisable dicts incl. vectors and ISO datetimes (P2-F15) |
| Project-level DB isolation | custom ACL | `NamePolicy` + `open_project` gate | Server has no per-DB permissions (Phase 1) |
| Migration locking | file lock / advisory table | the server's exclusive schema lock + re-read inside the tx | Verified lock semantics (P2-F9) |
| Secret detection primitives | entropy-only scanners | pattern list + exact-value layer + window join | Corpus below |

**Key insight:** every dangerous value path has a server-enforced shape (bound row, enum label, validated int) **except** (1) secrets inside free text, which is a pure-Python filter problem, and (2) the driver's datetime handling, which is a driver bug. Those two are where hand-written code is justified.

## Runtime State Inventory

Phase 2 is greenfield (no rename/refactor/migration of existing data): **omitted by design** (there are no pre-existing `hermes_memory_*` databases, no stored data, and the only live artefacts are Phase 1's container/volume/`.env`, which this phase does not rename).

## Common Pitfalls

### Pitfall 1: Local-timezone drift in every timestamp
**What goes wrong:** On a machine whose TZ is not UTC, `valid_from`/`recorded_at` are stored shifted by the local offset (Berlin: 12:30 UTC stored as 11:30; New York: 17:30). Reads return the stored value, so the error is invisible in a naive round-trip test on a UTC CI box. **Why:** `typedb/common/datetime.py` builds a naive datetime at line 67 `self._datetime_of_seconds = datetime.utcfromtimestamp(timestamp_seconds)` and serialises with line 72 `return (int(self._datetime_of_seconds.timestamp()), self._nanos)`; `.timestamp()` on a naive datetime interprets it as local time. **Avoid:** bind only `UtcDatetime`; unit-test it in subprocesses with `TZ=UTC`, `Europe/Berlin`, `America/New_York`, `Asia/Kolkata`, and the DST fold hour (a public-API-only "shift by local offset" workaround mis-stored 60 of 5760 minutes in the autumn window, so it is not acceptable). **Warning signs:** tests green in CI, wrong `recorded_at` on the dev laptop.

### Pitfall 2: `put` duplicates, `count` hides it
See Pattern 2 and the `reduce count` anti-pattern. Retried writes after a crash recompute the clock; with `put` that makes duplicate links. Use a clock port plus Pattern 1, and count instances not pairs.

### Pitfall 3: Driver errors leak data into logs
**What goes wrong:** `str(e)` for a key violation contains the key (`'"n7"'`); a type-mismatch error contains the offending value (`'12345'`); a syntax error contains the whole query text including any interpolated secret [VERIFIED: live spike, P2-F16]. The exception has `.message` and `.args` but no structured code. **Avoid:** `error_code(e)` = first `\[([A-Z]{2,4}\d+)\]` in `e.message`; log `type(e).__name__` + code only; a `logging.Filter` on the package logger that drops any record with `exc_info` or applies the secret filter to the formatted message; test with `caplog` while forcing `[CNT9]`, `[GVN7]`, `[TQL03]`.

### Pitfall 4: Slug regex accepts a trailing newline
`re.match(r"^[a-z0-9][a-z0-9_-]{0,47}$", "taxon\n")` is truthy, `re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,47}", "taxon\n")` is not [VERIFIED: live spike]. Use `fullmatch`, ASCII only.

### Pitfall 5: Filter after NUL strip (or: NUL as an evasion)
A key containing `\x00` evades patterns, and Phase 1's `bindable_text` then strips the NUL, re-forming a valid key in the database. Order must be: strip NUL / reject lone surrogates, **then** secret filter, then bind. Add a corpus case `ANT[:20] + "\x00" + ANT[20:]`.

### Pitfall 6: Split-key detection by deleting all whitespace
Deleting whitespace before matching finds split keys, but prose then looks like one long token after a short prefix (`pa-` followed by 30 token characters). My prototype first flagged `pa-ra-graph and pa-th-finder are normal words` and the `.env`-sentence. Fix that worked: in the squashed pass allow at most 2 separator runs (clip the match at the third) and use the boundary-less pattern subset only; the prose pattern requires a digit/symbol in the value. One contrived benign sentence still changes (see Open Question 4).

### Pitfall 7: Retraction leaves history in the server
`update` of `content` and `delete has $e of $n` remove the value from queries and from search (verified), but MVCC/WAL/checkpoints/exports still hold the old bytes (PITFALLS 20, [CITED: PITFALLS.md]; native export is plaintext, verified). That is exactly why `brain purge` exists; STOR-07 must not claim erasure.

### Pitfall 8: Shared attribute nodes
Attributes are global by value. A note `content` equal to an episode text shares one node; identical vectors share one `embedding` node (verified: two notes with `[1,0,0,0]` shared it and retracting one left search for the other intact). Do not write cleanup logic assuming one vector per note; owner edge = visibility. Use a separate `transcript` attribute for episodes.

### Pitfall 9: Export file collisions and permissions
`export_to_file` refuses existing files (`Cannot create export file ...: File exists (os error 17)`), writes on the **client**, honours `umask` (0600 under `umask(0o077)`, 0644 otherwise) and the data file is plaintext (a note string was found in the uncompressed file). CLI: create a fresh `0700` timestamped directory, set `umask(0o077)` for the duration, never overwrite.

### Pitfall 10: `import_from_file` takes the schema as a string, not a path
`import_from_file(name, schema: str, data_file_path)`. Read `schema.typeql` yourself. It fails with `[DBC6] Database 'x' already exists`, and a schema that does not match the data fails with `[SYR8]` **without leaving a partial database** [VERIFIED: live spike, P2-F14].

### Pitfall 11: `@card(1)` additions to populated types
Fail at commit (`[CNT5]`). Any future migration adding a required attribute must backfill in the same schema transaction before commit (A2: untested combination) or add it as `@card(0..1)` first.

## Code Examples

### `UtcDatetime` (verified in 4 time zones, including the DST fold hour)
```python
# Source: live spike tz3.py; driver bug at typedb/common/datetime.py:67,72 (3.16.0rc0)
import calendar, datetime as dtm
from typedb.driver import Datetime

class UtcDatetime(Datetime):
    """Naive-UTC `datetime` value that binds correctly whatever the process TZ is."""
    def __init__(self, dt: dtm.datetime):
        if dt.tzinfo is not None:
            dt = dt.astimezone(dtm.timezone.utc).replace(tzinfo=None)
        self._epoch = calendar.timegm(dt.timetuple())
        super().__init__(self._epoch, dt.microsecond * 1000)
    def _to_seconds_and_nanos(self):            # overrides the buggy local-time conversion
        return (self._epoch, self._nanos)
```
Reads need no fix: the returned `Datetime.isoformat()` is the server value (`'2026-12-13T12:30:45.123456000'`); `datetime.fromisoformat(v.isoformat())` parses it on 3.14 [VERIFIED: live spike]. Public API rule: repository accepts only aware datetimes (or naive treated as an error), converts to UTC, stamps `recorded_at` from an injectable `Clock`. Test: for each TZ in a subprocess, insert via `UtcDatetime`, then assert the server value with a literal `match $e isa ev, has ts == 2026-12-13T12:30:45.123456;`.

### Validated schema v1 migration `0001` (applied and exercised live)
```typeql
define
  attribute note_id,             value string;
  attribute concept_name,        value string;
  attribute session_id,          value string;
  attribute episode_id,          value string;
  attribute meta_key,            value string;
  attribute content,             value string;
  attribute transcript,          value string;
  attribute content_hash,        value string;
  attribute origin,              value string @values("extraction", "memory_write", "agent_tool", "user", "cli", "import");
  attribute external_ref,        value string;
  attribute valid_from,          value datetime;
  attribute recorded_at,         value datetime;
  attribute last_used_at,        value datetime;
  attribute decision,            value string @values("accepted", "rejected");
  attribute decided_at,          value datetime;
  attribute decided_by,          value string;
  attribute retracted_at,        value datetime;
  attribute retracted_by,        value string;
  attribute retraction_reason,   value string;
  attribute extraction_version,  value string;
  attribute model_id,            value string;
  attribute schema_version,      value integer;
  attribute embedding_attribute, value string;
  attribute embedding_model_id,  value string;
  attribute embedding_dim,       value integer;
  attribute embedding_doc_prefix,   value string;
  attribute embedding_query_prefix, value string;
  attribute embedding,           value vector(__EMBEDDING_DIM__, "float32") @index(hnsw:cosine);

  entity note @abstract,
    owns note_id @key, owns content @card(1), owns content_hash @card(1),
    owns valid_from @card(1), owns recorded_at @card(1), owns origin @card(1),
    owns last_used_at @card(0..1), owns embedding @card(0..1), owns external_ref @card(0..),
    plays supersession:newer, plays supersession:older,
    plays note_link:source, plays note_link:target,
    plays mention:note, plays derivation:note,
    plays review:note @card(0..1), plays retraction:note @card(0..1);
  entity user_preference    sub note;
  entity project_fact       sub note;
  entity architectural_rule sub note;
  entity learned_workflow   sub note;

  entity concept, owns concept_name @key, plays mention:concept;
  entity session, owns session_id @key, owns recorded_at @card(1),
    plays session_episode:session, plays derivation:source;
  entity episode, owns episode_id @key, owns transcript @card(1), owns recorded_at @card(1),
    plays session_episode:episode, plays derivation:source;
  entity brain_meta, owns meta_key @key,
    owns schema_version @card(1), owns embedding_attribute @card(1), owns embedding_model_id @card(1),
    owns embedding_dim @card(1), owns embedding_doc_prefix @card(1), owns embedding_query_prefix @card(1),
    owns recorded_at @card(1);

  relation session_episode, relates session @card(1), relates episode @card(1);
  relation mention,    relates note @card(1), relates concept @card(1);
  relation derivation, relates source @card(1), relates note @card(1),
    owns extraction_version @card(0..1), owns model_id @card(0..1);
  relation review,     relates note @card(1),
    owns decision @card(1), owns decided_at @card(1), owns decided_by @card(1);
  relation retraction, relates note @card(1),
    owns retracted_at @card(1), owns retracted_by @card(1), owns retraction_reason @card(0..1);

  relation note_link @abstract, relates source @card(1), relates target @card(1),
    owns recorded_at @card(1), owns origin @card(1);
  relation supports     sub note_link;
  relation refines      sub note_link;
  relation contradicts  sub note_link;
  relation related      sub note_link;
  relation supersession sub note_link, relates newer as source, relates older as target;
```
The runner substitutes `__EMBEDDING_DIM__` from an `int` validated `1 <= n <= 65535` (the server rejects 0 and 65536 with `[SYR18]`; 768 and 65535 accepted [VERIFIED: live spike, P2-F18]); the exported schema text then contains the concrete `vector(8, "float32")`, so restore needs no template. Design notes: no `valid_to` (derived from the superseding note's `valid_from`); no `status` attribute (candidate/accepted = absence/presence of `review`); `concept` has no timestamp (YAGNI, additive later); `episode` has no turn index (episode ids are deterministic caller keys; add `turn_index` additively if Phase 4/5 need it).

Verified behaviours of this exact schema [VERIFIED: live spike]: all four subtypes insert with embedding + `external_ref`; one cosine search over `embedding` returns notes of any subtype; `note_id` is unique **across** subtypes (`[CNT9]` on the same id as `user_preference` and `project_fact`); inserting the abstract `note` directly fails `[INF11]`; omitting a `@card(1)` attribute fails `[CNT5]` at commit; bad `decision`/`origin` fails `[CNT8]`; a second `review` or `retraction` on one note fails `[CNT5]`; polymorphic read `$l isa! $t, links (source: $x, target: $y)` with `fetch { "kind": label($t) }` returns all five kinds.

### Allow-listed link insert (identifier position) and supersession
```python
class LinkKind(str, Enum):           # memory_link(a, b, kind) accepts only these four
    SUPPORTS = "supports"; REFINES = "refines"; CONTRADICTS = "contradicts"; RELATED = "related"

def link_query(kind: LinkKind) -> str:     # raises TypeError for a plain str: no coercion
    if not isinstance(kind, LinkKind): raise TypeError("kind must be LinkKind")
    k = kind.value                          # the ONLY interpolation; a member of a closed enum
    return (f"given $a: string, $b: string, $ra: datetime, $o: string; "
            f"match $x isa note, has note_id == $a; $y isa note, has note_id == $b; "
            f"not {{ $l isa {k} (source: $x, target: $y); }}; "
            f"insert $l isa {k} (source: $x, target: $y), has recorded_at == $ra, has origin == $o;")
# supersession is NOT a LinkKind: separate function, roles `newer`/`older`, refuses newer == older in Python.
```
Hostile-input test: every `str` that is not an enum member (including `"supports; delete $n isa note;"`) is rejected by a repository wrapped around a **fake driver that raises on any call**, proving "rejected before any query is sent".

### Touch (the only mutating query on notes)
```typeql
given $i: string, $t: datetime;
match $n isa note, has note_id == $i;
update $n has last_used_at == $t;
```
Works with no prior value and replaces an existing one [VERIFIED: live spike, P2-F13]. Concurrent updates of the same note conflict (`[STC2]`, Phase 1 F20), so Phase 6 coalescing stays valid. Structural test: the string `update` or `delete` appears in the query modules only inside this query (Phase 5 adds retraction to an explicit allow-list in the test).

### Retraction mechanics (schema room only; operation ships in Phase 5)
```typeql
given $i: string, $c: string, $h: string;
match $n isa note, has note_id == $i, has embedding $e;
update $n has content == $c, has content_hash == $h;     # c = "[retracted]"
delete has $e of $n;
# then: insert $r isa retraction (note: $n), has retracted_at == $at, has retracted_by == $by;
```
After this the note has no embedding, similarity search no longer returns it (a second note sharing the identical vector still does), and the second retraction is rejected by `@card(0..1)` [VERIFIED: live spike, P2-F12]. `external_ref` and mentions stay (they are metadata); decide in Phase 5 whether concept `mention`s of a redacted note should be removed.

### Error code and log hygiene
```python
import re
_CODE = re.compile(r"\[([A-Z]{2,4}\d+)\]")
def error_code(e: BaseException) -> str:
    msg = getattr(e, "message", "") or ""
    m = _CODE.search(msg)
    return m.group(1) if m else type(e).__name__      # never the message
# logging: log.warning("write failed code=%s", error_code(e))   # no exc_info, no str(e)
```

### Local secret layer (prototype that passed the corpus; not repo code)
```python
_PATTERNS = [re.compile(p) for p in (
  r"sk-ant-[A-Za-z0-9_-]{20,}", r"sk-(?:proj|svcacct|admin)-[A-Za-z0-9_-]{20,}", r"sk-[A-Za-z0-9]{32,}",
  r"\bpa-[A-Za-z0-9_-]{30,}",                      # Voyage dashboard key  [CITED: docs.litellm.ai/docs/providers/voyage]
  r"\bal-(?:[a-z]{2}-)?[A-Za-z0-9_-]{30,}",        # MongoDB Atlas model key [CITED: mongodb.com/docs/voyageai/management/api-keys/]
  r"\b(?:AKIA|ASIA|AGPA|AIDA|AROA)[0-9A-Z]{16}\b", r"gh[pousr]_[A-Za-z0-9]{30,}", r"github_pat_[A-Za-z0-9_]{40,}",
  r"xox[abprs]-[A-Za-z0-9-]{10,}", r"AIza[A-Za-z0-9_-]{30,}", r"\b(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{16,}",
  r"\bhf_[A-Za-z0-9]{30,}", r"\bnpm_[A-Za-z0-9]{30,}", r"\bglpat-[A-Za-z0-9_-]{20,}",
  r"eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{5,}",
  r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)",
  r"(?i)\b(?:bearer|token)\s+[A-Za-z0-9._~+/=-]{24,}", r"://[^/\s:@]+:[^/\s@]{3,}@",
  r"(?i)aws_secret_access_key\W{1,5}[A-Za-z0-9/+=]{40}",
  r"(?i)\b[A-Z0-9_]*(?:API_?KEY|SECRET|TOKEN|PASSWORD|PASSWD|CREDENTIAL)[A-Z0-9_]*\s*[=:]\s*['\"]?[^\s'\"]{6,}",
  r"(?i)\b(?:password|passwort|passwd|secret|api[ -]?key|token)\s+(?:is|ist|=|:)\s+['\"]?(?=[^\s'\"]*[0-9!@#$%^&*_])[^\s'\"]{6,}",
)]
_PATTERNS_SQ = [re.compile(p.pattern.replace("\\b", "")) for p in _PATTERNS[:20]]   # prefix-shaped subset, no word boundary
_SEP = set("\u200b\u200c\u200d\u2060\ufeff\u00ad\"'+")   # zero-width chars + soft hyphen (+ whitespace); also add \x00 and C0 controls

def _squash(t):                       # drop separators between token chars, keep map back to raw offsets
    idx = [i for i, ch in enumerate(t) if not (ch.isspace() or ch in _SEP)]
    return "".join(t[i] for i in idx), idx

def _squashed_spans(t, exact):
    sq, idx = _squash(t); out = []
    for s, e in _spans(sq, exact, _PATTERNS_SQ):
        runs, end = 0, e
        for k in range(s, e - 1):
            if idx[k + 1] != idx[k] + 1:
                runs += 1
                if runs > 2: end = k + 1; break          # a split key has <=2 separator runs; clip the rest
        if end - s >= 20: out.append((idx[s], idx[end - 1] + 1))
    return out
# redact(text, exact=()) = replace merged spans of _spans(text) + _squashed_spans(text) with "[REDACTED]"
# redact_window(parts) = join parts with "\n\n", find spans on the joined text, cut each part by the overlapping spans
# exact = values of env vars whose NAME matches KEY|TOKEN|SECRET|PASSWORD|PASS|CREDENTIAL and len >= 8 (callable, passed in)
```

### Secret corpus test skeleton (what "passes" means)
```python
def leaked(out, secret):                  # whole secret, or any 16-char window of it, survives
    return secret in out or any(secret[i:i+16] in out for i in range(0, max(1, len(secret) - 15), 4))
# SINGLE cases (28): ant-api03/admin01/oat01 (bare, env, json), openai proj/legacy, voyage (env, bare, curl Bearer), atlas,
#   AKIA, aws secret, github ghp_/github_pat_, slack, google, stripe, JWT, PEM (assert body lines gone), postgres URI, prose
#   password (EN + DE), .env block, opaque Bearer.
# SPLIT cases (26): for ant/openai/voyage/ghp/akia split into halves across: two chunks, newline, space, zero-width, `"a" + "b"`;
#   plus a 3-way split. ADD: NUL-split (after bindable_text), CRLF split, fullwidth/homoglyph NOT required (documented non-goal).
# BENIGN cases (14): sha256 hex, git sha, uuid, paths, German tax prose with Umsatzsteuer-ID, "token budget", code with get_token.
# Assertions: no SINGLE/SPLIT secret leaks; len(changed benign) == 0 (or the documented allow-list); filter exception => FilterRefused;
#   Hermes-layer stub returning "[redaction-unavailable]" => FilterRefused; layered order LOCAL->HERMES loses nothing.
```
Fakes in the spike were generated as random strings in real formats (`sk-ant-api03-` + 93 chars + `AA`, `sk-proj-` + 60 + `T3BlbkFJ` + 60, `pa-` + 43, `AKIA` + 16, `ghp_` + 36, ...). Do not commit anything that looks like a real key from a real provider; random fakes only, generated with a fixed seed in the test.

### `CleanText` choke point
```python
class CleanText(str):
    __slots__ = ()
    def __new__(cls, value, *, _token=None):
        if _token is not _CLEAN_TOKEN: raise TypeError("use SecretFilter.clean()")
        return super().__new__(cls, value)
class SecretFilter:
    def __init__(self, *, exact_values=lambda: (), egress=None): ...     # egress: Callable[[str], str] | None (Hermes layer)
    def clean(self, text: str) -> CleanText:                              # raises FilterRefused; never returns raw
        text = bindable_text(text)                                        # Phase 1: strip NUL, reject lone surrogate
        text = redact(text, tuple(self.exact_values()))
        if self.egress is not None:
            text = self.egress(text)
            if text == "[redaction-unavailable]": raise FilterRefused
        return CleanText(text, _token=_CLEAN_TOKEN)
# Repository: every free-text parameter is annotated CleanText and checked `type(x) is CleanText`; future Embedder/LLM ports do the same.
```
Forgeable by determined code; it is a guard against mistakes, not malice (shortcut noted, acceptable at ASVS L1).

### Fresh-server restore (verified sequence)
```python
db = driver.databases.get(name)
db.export_to_file(str(out/"schema.typeql"), str(out/"data.typedb"), FileCompression.ZSTD)      # fresh 0700 dir, umask 0o077
schema_text = (out/"schema.typeql").read_text()
driver.databases.import_from_file(name, schema_text, str(out/"data.typedb"))                    # zstd detected automatically
```
Result on a **new container with no volume**: 300 notes, 50 supersessions, 300 mentions, review/retraction/brain_meta counts identical; a similarity query gave identical ids and scores before and after. Plain export 277,592 bytes vs zstd 39,148 bytes for 300 notes x 16 dims [VERIFIED: live spike, P2-F14].

### JSONL records (via `fetch`, verified round trip)
```
{"rec":"header","format":"typedb-brain-jsonl/1","schema_version":1,"server":"3.16.0-rc1","driver":"3.16.0rc0","embedding":{...brain_meta...},"vectors":true}
{"rec":"note","kind":"project_fact","attrs":{"note_id":"n7","content":"...","content_hash":"...","valid_from":"2026-12-13T12:30:45.123456000","recorded_at":"...","origin":"user","embedding":[...16 floats...],"external_ref":["taxon-kg:abc"]}}
{"rec":"mention","note":"n7","concept":"c7"}   {"rec":"supersession","newer":"n1","older":"n0","recorded_at":"...","origin":"user"}
{"rec":"derivation","source_kind":"episode","source_id":"e1","note":"n1","extraction_version":"v1","model_id":"..."}
{"rec":"footer","counts":{"note":300,"concept":20,"mention":300,"supersession":50,...}}
```
Export queries used (all verified): `match $n isa! $t; $t sub note; fetch { "kind": label($t), "attrs": { $n.* } };`, `match $m isa mention, links (note: $n, concept: $c); fetch {...}`, `match $s isa supersession, links (newer: $x, older: $y), has recorded_at $ra, has origin $o; fetch {...}`, derivation with `$s isa! $st; fetch { "source_kind": label($st), "source_id": { $s.* }, ... }`. Import: parse ISO strings with `datetime.fromisoformat` -> `UtcDatetime`, group notes by `kind` (enum-checked) into `given_rows` batches, run the Pattern 1 queries. Re-importing the same file left counts unchanged; counts, content and a vector search matched the source [VERIFIED: live spike, P2-F15]. Vectors survive JSON exactly (floats read from the server are exact float32 values as doubles, Phase 1 F9).

## State of the Art

| Old Approach | Current Approach | When Changed | Impact |
|--------------|------------------|--------------|--------|
| Escape strings into TypeQL | `given` + `given_rows` | server 3.12 | Escaping is a backstop; identifiers via allow-list |
| Mutable `status` for review | `review` relation + `plays @card(0..1)` | this design | Append-only audit trail |
| `link_kind` string attribute | relation subtypes with role override | ARCHITECTURE, verified here | Type-checked kinds; `supersession` has its own roles |
| In-place embedding change | new vector attribute + backfill | verified here | `SVL50` forbids in-place dimension change |
| "RC bump = in-place upgrade" | export -> new container -> restore -> verify -> swap | PITFALLS 15 | rc1 changed WAL/storage/properties-file versions vs rc0 [CITED: PITFALLS.md, not re-verified] |

**Deprecated/outdated:** CLAUDE.md "no bound parameters"; ARCHITECTURE finding 9 "NUL is a syntax error ... must be stripped" (with `given` rows NUL is silently truncated instead, Phase 1 F2); ARCHITECTURE schema's `episode ... owns content` (replaced by `transcript`); ARCHITECTURE's `plays review:note` without a cardinality.

## Assumptions Log

| # | Claim | Section | Risk if Wrong |
|---|-------|---------|---------------|
| A1 | Two concurrent `brain migrate` runners are race-safe by re-reading `schema_version` after the schema lock is acquired | Pattern 5 | Medium: a data-backfill migration could run twice. Must be an integration test (two threads) |
| A2 | A `@card(1)` addition to a populated type works if the backfill runs in the same schema transaction before commit | Pitfall 11 | Low now (no such migration in v1); matters for later migrations |
| A3 | Default embedding model/dim `google/embeddinggemma-300m`, 768, doc prefix `title: none \| text: `, query prefix `task: search result \| query: ` [CITED: STACK.md] stays the default | `brain init` defaults | Medium: Phase 3 research may change the default; only affects newly initialised DBs |
| A4 | `redact_for_egress` at v1.0.2 (`750c82d`) = the file I extracted and ran; v1.0.3 `redact.py` not diffed | Secret filter | Low: local layer is primary anyway |
| A5 | Voyage keys are `pa-` + ~43 url-safe chars, Atlas keys `al-`; Anthropic key lengths differ across sources (86/93/95-char bodies), so patterns are deliberately loose (`{20,}`) | Secret filter | Medium: a new provider format slips through; keep a false-negative list and expand |
| A6 | zstd export is also plaintext-equivalent for purge purposes (only the uncompressed file was inspected for plaintext) | Pitfall 9 | Low: compression is not protection anyway |
| A7 | rc0 -> rc1 storage incompatibility (WAL/storage/properties-file version) per PITFALLS release-note quote | State of the Art | Low-medium: affects only how loud the runbook is |
| A8 | `CleanText` (type + runtime check) is sufficient as the "one choke point" for ASVS L1 | Secret filter | Low |
| A9 | The Phase 1 helpers keep the names in 01-01-PLAN.md (`bindable_text`, `bindable_key`, `threshold_literal`, `Settings`, `connect`, `Scratch`) | Structure | Low: planner must align when 01-02/01-03 land |
| A10 | Concept `mention`s of a retracted note should stay or go is undecided | Retraction | Low: Phase 5 decision |

## Open Questions (RESOLVED)

1. **NUL: success criterion 3 says "NUL ... stored and read back byte-exact".**
   - Known: impossible through this driver (Phase 1 F2); Phase 1 decided strip (free text) / reject (keys).
   - Recommendation: the Phase 2 test asserts the documented behaviour (stripped, not byte-exact) and the ROADMAP wording is read as "bound parameters, with NUL handled at the boundary". Mention to the user at verification.
   - RESOLVED: 02-CONTEXT.md "Decided autonomously" [NUL] keeps the Phase 1 behaviour (docs/driver-facts.md F2: stripped from free text, rejected in keys); 02-04 asserts it and flags the ROADMAP wording at verification.
2. **Recall policy functions in Phase 2 or 3?** Recommendation: Phase 3 as migration `0002_policy_functions.tql` (F14 proved the shape works). Phase 2 should still ship a **test-only** migration `0002` (additive attribute + `fun`) run on a populated DB to prove the runner. Cheap, and it exercises "migrate without wiping".
   - RESOLVED: 02-CONTEXT.md "Decided autonomously" [Migrations]: a test-only 0002 proves the runner in 02-03; recall policy functions ship in Phase 3 as their own migration.
3. **Is `brain restore` a second database creator?** ISOL-01 says "no other code path creates databases". `import_from_file` creates one. Recommendation: treat `lifecycle.py` (init + restore) as the single creator, same naming policy, and word the structural test as "only `lifecycle.py` references `databases.create`/`import_from_file`".
   - RESOLVED: 02-CONTEXT.md "CLI and database lifecycle": only lifecycle.py creates databases, covering init and restore, with the same naming policy and a structural test (02-02, 02-05).
4. **Over-redaction tolerance.** The prototype still changes the contrived benign sentence `pa-ra-graph and pa-th-finder are normal words, as is al-ready a-lot` (squash pass). Fail-closed bias says accept; the planner should keep it as a documented expected change or tighten (e.g. require a digit in the squashed body). PII (tax IDs, IBAN) is **not** covered by a secret filter and is out of scope here; note for TaxOn.
   - RESOLVED: 02-CONTEXT.md "Secret filter": tighter matching (a key body must contain a digit or symbol, squashed pass included) with a documented accepted-false-negative list; credentials only, no PII patterns (02-01).
5. **Cross-turn splits already stored.** `redact_window` protects extraction windows and any caller that passes `[previous_tail, current]`. A per-turn episode written before the second half arrives can hold the first half (halves are only matched when a pattern or the squash join sees enough of them). Phase 4 (`sync_turn`) must pass a rolling tail and, on a span that reaches into the previous episode, redact that episode (episode `transcript` is updatable). Phase 2 only provides the primitive and the corpus.
   - RESOLVED: hand-off to Phase 4 (sync_turn passes a rolling tail to redact_window, 02-CONTEXT.md Specific Ideas); Phase 2 ships the primitive and the corpus (02-01).
6. **Default `brain init` flags.** Recommend `--embedding-model`, `--dim`, `--doc-prefix`, `--query-prefix` with defaults from one `DEFAULT_EMBEDDING` constant (A3).
   - RESOLVED: 02-CONTEXT.md "Claude's Discretion" (CLI flags, default embedding constant per A3): 02-02 defines DEFAULT_EMBEDDING, 02-03 adds the four init flags.
7. **RC-bump enforcement.** Runbook + `manifest.json` (server version, driver version, digest from `versions.toml`, per-type counts, sha256 of files) is the minimum. An optional guard (`scripts/brain-up` refusing a digest change without a matching manifest) is discretionary.
   - RESOLVED: 02-CONTEXT.md "Decided autonomously" [Export]: docs/runbooks/rc-bump.md plus manifest.json, no brain-up guard (02-05, 02-06).

## Environment Availability

| Dependency | Required By | Available | Version | Fallback |
|------------|------------|-----------|---------|----------|
| Docker | integration tests, rehearsal | yes | engine running | none needed |
| `typedb/typedb:3.16.0-rc1` image | all integration | yes (local) | digest `sha256:48bfd0d2...` (Phase 1) | `docker pull` by digest |
| Brain server on 127.0.0.1:1760 | integration tests | not running yet (Phase 1 provides it) | - | start with `scripts/brain-up` (Phase 1) |
| uv, Python 3.14 | toolchain | yes | uv 0.13.15, Python 3.14.8 | `uv python install 3.14` |
| Hermes checkout containing `750c82d` | optional `hermes` marker tests | yes, read-only via `git -C ~/.hermes/hermes-agent` (that checkout's HEAD is v1.0.0; the commit object exists) | - | stub egress layer with the same contract |
| Free port for a restore rehearsal | INFR-03 manual rehearsal | yes (`17610` used in research, then removed) | - | any free loopback port |

**Missing dependencies with no fallback:** none. Note the `phase3-spike-typedb` container belongs to another research run; do not touch it.

## Validation Architecture

Skipped: `workflow.nyquist_validation` is `false` in `.planning/config.json` (read this session). Test commands for the planner: unit `uv run pytest`; integration `uv run --env-file .env pytest -m integration`; lint `uv run ruff check . && uv run ruff format --check .`. Suggested test inventory per requirement:

| Req | Unit (no Docker) | Integration (`-m integration`) |
|-----|------------------|--------------------------------|
| SAFE-01 | corpus (single/split/benign/NUL-split), layer order, fail-closed (filter raises; Hermes stub returns placeholder), `CleanText` forgery rejected, log hygiene via `caplog` | **wire spy**: wrap `Transaction.query` and assert no secret appears in any query text or `given_rows` while writing the corpus through the repository; then fetch every stored string and assert none contains a secret |
| SAFE-02 | allow-list enums reject hostile strings with a fake driver that raises on any call; `error_code` | payload round trip through the repository (quotes, backslash, `;`, backticks, `$x isa note`, TypeQL-looking text, NUL stripped); `UtcDatetime` in 4 TZ subprocesses incl. DST fold |
| ISOL-01 | slug accept/reject table incl. `"taxon\n"`; `NamePolicy`; structural test (only `lifecycle.py` mentions `databases.create`/`import_from_file`; only `adapters/typedb` imports `typedb.driver`) | `init` creates only the named DB; re-init refused; gate refuses a missing DB without creating it |
| STOR-01..05 | schema file lints (balanced, no `__` left after substitution) | apply 0001 in a `test_<hex>` DB; the verified behaviours listed under the schema (subtypes, key across subtypes, card, values, review/retraction card, link kinds, supersession leaves old note, only `touch` mutates) |
| STOR-04/06 | `EmbeddingConfig` equality | gate refuses on wrong dim/model/prefix/schema_version; migration 0002 (test-only) on a populated DB keeps counts and bumps version; two concurrent runners (A1) |
| INFR-03 | manifest builder, runbook file exists and orders "export" before "bump" | native export -> import under a second `test_` name -> equal counts per type + identical similarity ranking; JSONL export -> import into a fresh `test_` DB -> same; replay idempotent; **manual checkpoint**: fresh-container restore rehearsal on a spare port |

### Wave 0 Gaps
- [ ] `tests/unit/test_secrets_corpus.py`, `tests/unit/test_identifiers.py`, `tests/unit/test_project.py`, `tests/unit/test_values_tz.py`, `tests/unit/test_structural.py`
- [ ] `tests/integration/test_schema_v1.py`, `test_gate.py`, `test_writes.py`, `test_migrate.py`, `test_export_restore.py`
- [ ] A `brain_db` fixture that calls the lifecycle `create_project_db` with a `NamePolicy("test_")` and drops the database at teardown (extends Phase 1's `scratch` guard)
- [ ] `src/typedb_brain/adapters/typedb/schema/0001_initial.tql` as package data (declare in `pyproject.toml` build include if `uv_build` needs it; check with `uv build` + `importlib.resources`)

## Security Domain

`security_enforcement` is enabled (ASVS level 1, block on high).

### Applicable ASVS Categories

| ASVS Category | Applies | Standard Control |
|---------------|---------|-----------------|
| V2/V3 Authentication, Session | no (Phase 1 owns the brain user) | n/a |
| V4 Access Control | yes | `NamePolicy` prefix guard, single creator module, repository bound to one database; server has no per-DB permissions (Phase 1) so this is code-level |
| V5 Input Validation | yes | `given_rows` for values; closed enums for labels; regex-validated ids (`note_id`, `session_id`, `episode_id`, `external_ref`); validated ints for vector dim; `bindable_text` (NUL, surrogates) |
| V6 Cryptography | no | no crypto in this phase (hashes `content_hash` = sha256 are integrity/dedup, not security) |
| V7 Error handling and logging | yes | log only `[CODE]`; never `str(e)`/`exc_info`; log filter; counters instead of content |
| V8 Data protection | yes | filter before store/embed/extract; exports are plaintext: `0700` directory, `0600` files, documented as purge scope; `.env` handled in Phase 1 |
| V14 Configuration | partial | pins in `versions.toml` (Phase 1); migrations only via `brain migrate` |

### Known Threat Patterns for this stack

| Pattern | STRIDE | Standard Mitigation |
|---------|--------|---------------------|
| TypeQL injection through an identifier position (`memory_link` kind from an LLM/tool arg) | Tampering | `LinkKind`/`NoteKind` enums, `TypeError` on `str`; test with a raising fake driver |
| Secret persisted in TypeDB/WAL/exports | Information disclosure | local layer first + Hermes layer, fail closed, `CleanText` choke point, wire-spy test; purge path (Phase 6) |
| Secret echoed into logs via driver exception text | Information disclosure | `error_code()` only; log filter; `caplog` tests (P2-F16) |
| Wrong-project write (typo in slug creating a stray DB) | Tampering | `open_project` never creates; `brain init` is explicit; restore refuses existing names (`[DBC6]`) |
| Wrong timestamps (TZ bug) corrupting bitemporal history | Tampering/Repudiation | `UtcDatetime` + 4-TZ tests |
| Schema lock held by a runaway migration blocks all writes | Denial of service | `schema_lock_acquire_timeout_millis`, one short tx per migration, `brain migrate` explicit |
| Export directory readable by others | Information disclosure | `umask(0o077)`, `0700` directory, exclusive create |
| Evasion by control characters inside a key | Tampering | strip/squash NUL, zero-width and soft hyphen before matching |
| Importing a tampered JSONL (injection via `kind`) | Tampering | `kind` enum-checked, all values bound, footer count check |

## Sources

### Primary (HIGH confidence)
- Live spikes this session (`typedb/typedb:3.16.0-rc1`, `typedb-driver==3.16.0rc0`, Python 3.14.8; scratchpad `phase2/`): schema apply/exercise (`0001_final.tql`, `final.py`, `final2.py`), datetime bug (`tz.py`, `tz2.py`, `tz3.py`, `fold.py`), idempotency and `put` (`a1.py`..`a5.py`, `pr.py`, `race.py`, `ep.py`), migration semantics (`m1.py`, `m2.py`, `v1.py`, `v2.py`), export/restore on a fresh container (`e1.py`..`e4.py`), JSONL (`j1.py`, `j2.py`, `jl.py`), links (`k1.py`, `k2.py`), init/gate (`g1.py`), error echo (`l1.py`), DB naming limits, secret corpus runs (`runcorpus.py`, `secretfilter.py`, `corpus.py`)
- Driver source in the spike venv: `typedb/common/datetime.py` lines 67 and 72; `Database.export_to_file` / `DatabaseManager.import_from_file` signatures and docstrings via `inspect`
- Pinned Hermes redactor: `git archive 750c82d8c6ea29fe0d431cd71d4baef86692eb64` of `agent/`, `hermes_cli/`, etc. into the scratchpad (read-only), run in plain Python: `REDACTION_UNAVAILABLE = "[redaction-unavailable]"` (line 1772 of the extracted `agent/redact.py`); `redact_for_egress` docstring (fails CLOSED)
- Project files read: ROADMAP.md, REQUIREMENTS.md, PROJECT.md, STATE.md, `.claude/CLAUDE.md`, `.planning/research/SUMMARY.md`, `ARCHITECTURE.md`, `PITFALLS.md` (pitfalls 6, 14, 15, 20, 29-33), `STACK.md` (via CLAUDE.md), Phase 1 `01-CONTEXT.md`, `01-RESEARCH.md`, `01-01-PLAN.md`, `.planning/config.json`
- Global skills read: `~/.claude/skills/typeql/SKILL.md`, `~/.claude/skills/modeling/SKILL.md`

### Secondary (MEDIUM confidence)
- WebSearch (standard) on key formats: Voyage `pa-` / MongoDB Atlas `al-` prefixes (docs.litellm.ai/docs/providers/voyage, mongodb.com/docs/voyageai/management/api-keys/, mongodb.com/docs/voyageai/tutorials/migrate-to-atlas); Anthropic key shapes from GitLab MR 319, Semgrep write-up, secretlint rule (lengths disagree, hence loose patterns)

### Tertiary (LOW confidence)
- PITFALLS.md's release-note quote about rc1 WAL/storage versions (not re-verified)

## Metadata

**Confidence breakdown:**
- Standard stack: HIGH, nothing new is added.
- Schema, idempotency, migration, export/restore: HIGH, each claim was run live against rc1 (shapes tested, not arbitrary shapes).
- Secret filter: MEDIUM-HIGH. Measured on 28 + 26 + 14 cases built from random fakes; real-world key variety is larger (A5).
- Hermes behaviour: HIGH for the pinned redactor file as run; the Phase 4 wiring is untested here.
- Pitfalls: HIGH for those with a live reproduction (1, 2, 3, 4, 8, 9, 10, 11).

**Research date:** 2026-12-13
**Valid until:** about 7 days or the next RC (re-run the integration suite on every RC bump; the rc1 line may be replaced by rc2/GA and the driver by a newer pre-release).
