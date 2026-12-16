# Phase 5: Extraction & Review - Pattern Map

**Mapped:** 2026-12-15
**Files analyzed:** 22 (new or modified; module split is the planner's choice, names below are proposals)
**Analogs found:** 20 / 22 (the host-LLM adapter and the interactive CLI loop have no analog)

All analog paths are git-tracked under `src/` or `tests/`. `.hermes-ref/` is gitignored; it is Hermes upstream at 750c82d. Cite it only as an external API, never as a file to edit.

## File Classification

| New/Modified File | Role | Data Flow | Closest Analog | Match |
|---|---|---|---|---|
| `src/typedb_brain/__init__.py` (mod: register aux task) | config/entry | request-response | itself, lines 4-10 | exact |
| `src/typedb_brain/hermes_plugin.py` (mod: hooks, tools, idempotent initialize, `_ctx` gating) | provider | event-driven + queue | itself (`sync_turn`, `_write_loop`, `_get_backend`) | exact |
| `src/typedb_brain/extraction/spool.py` (window copy, secret-filter, JSONL 0600) | service | file-I/O | `sync_turn` filter chain (hermes_plugin.py 493-536) | role-match |
| `src/typedb_brain/extraction/worker.py` (off-thread job, commit plan) | service | batch / event-driven | `_drain` / `_write_loop` (538-609) | role-match |
| `src/typedb_brain/extraction/schema.py` + `prompt.py` (versioned prompt, JSON schema, validator) | utility | transform | `core/render.py` regex-validation style; no LLM analog | partial |
| `src/typedb_brain/extraction/llm.py` (`PluginLlm` wrapper) | adapter | request-response | none (host API only) | none |
| `src/typedb_brain/core/reconcile.py` (hash, bands, token guard, supersede gates) | service | transform | `core/rank.py`, `core/recall.py` | role-match |
| `src/typedb_brain/core/canon.py` (`canon_concept`) | utility | transform | `repository._canon` (98-103) | exact (move it) |
| `src/typedb_brain/core/review.py` (`ReviewService`) | service | CRUD | `Backend` (backend.py 49-104) + `Repository.record_review` | role-match |
| `src/typedb_brain/core/tools.py` (tool schemas, `handle_tool_call` dispatch) | controller | request-response | `get_tool_schemas` stub (225-226); `Backend.recall` | partial |
| `src/typedb_brain/adapters/typedb/repository.py` (mod: `retract`, batch marker, extraction state, canonical assert) | repository | CRUD | itself (`record_review`, `restore_retraction`, `add_episode`) | exact |
| `src/typedb_brain/adapters/typedb/queries.py` (mod: new query shapes) | query module | CRUD | itself (`INSERT_REVIEW`, `insert_retraction_record`, `insert_derivation`) | exact |
| `src/typedb_brain/adapters/typedb/schema/0003_extraction.tql` | migration | schema | `0002_recall_policy.tql`; `migrate.py` | exact |
| `src/typedb_brain/adapters/typedb/recall_read.py` (mod: neighbour lookup, pending list) | repository (read) | CRUD | itself | exact |
| `src/typedb_brain/backend.py` (mod: facade methods for the new ops) | service facade | request-response | itself (`add_episode`, `recall`) | exact |
| `src/typedb_brain/core/render.py` (mod: pending nudge, unverified workflow mark) | utility | transform | itself (`render_recall`) | exact |
| `src/typedb_brain/cli/__init__.py` (mod: `status`, `notes`, `review`) | CLI | request-response | itself (`_recall`, `_migrate`, `main`) | exact |
| `tests/hermes_contract/fakes.py` (mod: fake extraction/review methods) | test fake | n/a | itself (`FakeBackend`, `FakeHandle`, `backend_factory`) | exact |
| `tests/hermes_contract/test_*.py` (hooks, tools, collector forwarding, PluginLlm pin) | test | request-response | `test_sync_turn.py` | exact |
| `tests/hermes_e2e/fixture_llm.py` (mod: structured JSON replies) | test fixture | request-response | itself | exact |
| `tests/integration/test_extraction_writes.py`, `test_retract.py`, `test_migrate` update | test | CRUD | `test_writes.py` | exact |
| `tests/unit/test_structural.py` (mod: new rules) + `test_reconcile.py`, `test_extraction_schema.py` | test | transform | `test_structural.py`, `test_rank.py` | exact |

## Pattern Assignments

### `hermes_plugin.py` new hooks (`on_pre_compress`, `on_session_end`, `on_memory_write`, periodic window in `sync_turn`)

**Analog:** `sync_turn` (lines 493-536). Hook signatures from `.hermes-ref/agent/memory_provider.py` lines 176, 204, 215, 233: `handle_tool_call(tool_name, args, **kwargs) -> str` returning JSON, `on_session_end(messages)`, `on_pre_compress(messages) -> str` (return `""`), `on_memory_write(action, target, content, metadata=None)`.

**Gate and filter chain to copy** (lines 505-521): early return on `_closed` or `_filter is None`, then `strip_fences`, then `clean_window([tail, ...])`, catch `FilterRefused`, count `refused`.
```python
if self._closed or self._writer is None or self._filter is None:
    return
u, a = strip_fences(user_content or ""), strip_fences(assistant_content or "")
...
tail, self._tail = self._tail, body[-_TAIL_CHARS:]
try:
    _, cu, ca = self._filter.clean_window([tail, u, a])  # the tail part is never stored
    clean = self._filter.clean(f"user: {cu}\n\nassistant: {ca}")
except FilterRefused:
    self._count("refused", "filter")
    return
```
**Changes the planner must apply:**
- Gate every new hook on `self._ctx == "primary"` as well (the existing `sync_turn` only checks `_writer`, which is `None` for non-primary, so it is implicitly primary; the new hooks must check `_ctx` explicitly). Initialize sets `_ctx` verbatim at line 187; use the exact-string rule from line 210.
- `initialize()` is not idempotent today: it overwrites state and spawns a second writer and warm thread (lines 183-223). Guard with `if self._writer is not None and self._writer.is_alive(): return` before spawning, and rebind `_session_id` only.
- Queue-full handling (lines 528-536): copy the `queue.Full` to `_count("dropped", ...)` plus `_post_notice(_DROPPED, ...)` pattern for the extraction queue. Use a separate bounded `queue.Queue` and a separate worker thread for the LLM; commits go through the existing writer (D-"no second graph writer"). Add a work item type to `_write_loop`'s tuple unpack at line 570 (currently a fixed 4-tuple `eid, sid, text, recorded_at`); change the item to a tagged tuple or small dataclass.
- Never raise into the host: wrap each hook body in `try/except Exception` and log `error_code(e)` only, as in `_warm` (368-373).

**Writer retry/outage pattern to reuse for commit plans** (lines 572-608): `_get_backend("write")`, `poison` counter, `is_outage_code(code)` to keep retrying, `_pause(delay)` with doubling backoff, `_MAX_POISON_ATTEMPTS` drop. An extraction commit that is a deterministic failure must mark the episode extraction state `failed` rather than just drop.

**Backend per role** (lines 230-257): the extraction worker's reads (neighbour lookup) and the LLM must not use `"read"` if that blocks recall; do not open a third shared role on the recall thread. Per CONTEXT CR-01, use `_get_backend("write")` only inside the writer thread; for worker-thread neighbour reads add a new role string (for example `"extract"`) with the write timeout branch at line 237 (`RECALL_TIMEOUT_MS if role == "read" else WRITE_TIMEOUT_MS`), and `_drain`-style cleanup in the worker's `finally` (lines 538-546).

**Tools** (replace stub at 225-226): `get_tool_schemas` returns `[]` for non-primary; otherwise OpenAI function schemas. `handle_tool_call` must return a JSON string, accept `**kwargs`, and catch all exceptions into `json.dumps({"error": code})`. Recall tool: reuse `RecallRequest` + `backend.recall(self._embedder, request)` (lines 410-419, 449-450) and `render_recall` (line 450); it needs the same `_filter.clean` on the query (lines 399-402).

**Per-session state for review tools** (accept/reject only on ids from this session's list): copy `_injected_for` (lines 377-383) with its `_MAX_SESSIONS` cap; no class-level mutable state (instance dicts only, set in `__init__`).

**Notices:** add new fixed-text keys beside `_DOWN`/`_PROJECT` (56-58); texts contain no query, address or exception (`_post_notice`, 261-274).

---

### `src/typedb_brain/__init__.py` (register)

**Analog:** itself (lines 4-10). Add the auxiliary task before or after `register_memory_provider`, via the collector's forwarded method (`__getattr__` forwards other `register_*`; see `.hermes-ref/plugins/memory/__init__.py` 444-520, which defines `register_hook`, `register_tool`, `register_skill` explicitly and delegates the rest via `__getattr__`).
```python
def register(ctx) -> None:
    from .hermes_plugin import TypeDBBrainProvider
    ctx.register_auxiliary_task(
        "typedb_brain_extraction",
        display_name="TypeDB Brain extraction",
        description="...",
        defaults={"model": "claude-sonnet-5-5"},
    )
    ctx.register_memory_provider(TypeDBBrainProvider())  # a new instance per call (D-13)
```
Signature verified at `.hermes-ref/hermes_cli/plugins_context.py` 751-755 (`key, *, display_name, description, defaults=None, inherit_from=None`; raises `ValueError` for a built-in or foreign key). Wrap in try/except so a refused registration does not stop the provider (the spike decides what to do when it fails). Hermes is imported only in `hermes_plugin.py`; `register_auxiliary_task` is a call on `ctx`, not an import, so this file stays Hermes-free.

---

### Host LLM adapter (`extraction/llm.py` or inside `hermes_plugin.py`)

**No analog.** Hermes import rule (CLAUDE conventions, D-13): only `hermes_plugin.py` imports Hermes, and `test_structural.py` enforces it, so either build `PluginLlm` in `hermes_plugin.py` and pass a callable into the extraction module, or extend the structural rule. Prefer the first (inject a `complete(instructions, input, json_schema) -> parsed | None` callable, as `open_backend` and `make_embedder` are injected at lines 86-90).

API at 750c82d:
- `PluginLlm(*, plugin_id, policy_loader=None, sync_caller=None, async_caller=None)` (`.hermes-ref/agent/plugin_llm.py` 476-484). The `sync_caller` hook is the seam for contract tests.
- `complete_structured(*, instructions, input, json_schema=None, json_mode=False, schema_name=None, system_prompt=None, ..., max_tokens=None, timeout=None, task=None, purpose=None) -> PluginLlmStructuredResult` (lines 500-514). Use `task="typedb_brain_extraction"`. Result has `.parsed` (set only if JSON was valid) and `.text`. `parsed is None` or any exception maps to "keep pending, retry later". Validation is optional on the host side (only with `jsonschema` installed), so own validator is mandatory.
- Construct lazily inside the worker thread (like `_default_make_embedder` at lines 67-71, which defers a heavy import to a worker thread), not in `register()`.

Contract test to pin: constructor kwargs, `complete_structured` signature, collector forwarding of `register_auxiliary_task`. Copy the loader-test style of `tests/hermes_contract/test_loader.py`.

---

### `adapters/typedb/schema/0003_extraction.tql` and `migrate.py`

**Analog:** `0002_recall_policy.tql` (starts with `define`, adds functions) and `migrate.py` lines 33-47. `queries.load_migrations()` globs `(\d{4})_([a-z0-9_]+)\.tql` (queries.py 156-187), so adding the file is enough; `SCHEMA_VERSION` is derived. `migrate()` runs one SCHEMA transaction per file and bumps `schema_version` inside it; the shortcut comment at line 34 says a data backfill needs separate steps. 0003 is define-only (no backfill), so it fits. Check `tests/unit/test_migrations.py` and `tests/integration/test_migrate.py` for hard-coded version numbers (`2`) that must become `3`. Check `COUNTED_TYPES` (queries.py 200) and the export module (`export.py`, `queries.EXPORT_*`) for new types: new relations such as `extraction_batch` should be included in export/restore or explicitly excluded with a comment, since `restore` verifies counts against the manifest.

---

### `repository.py` new methods: `retract`, batch/commit plan, extraction state

**Analog:** `record_review` (268-285) and `restore_retraction` (287-305), `add_episode` (229-247) for multi-statement single-transaction work.

**Core pattern** (lines 242-247): one `_write(work)` with several `q(query, rows)` calls shares one transaction; this is how a commit plan inserts notes, mentions, links, derivations and the `extraction_batch` marker atomically.
```python
def work(q):
    q(queries.INSERT_SESSION, [{"s": session_id, "ra": ra}])
    row = {"e": episode_id, "s": session_id, "t": str(text), "ra": ra}
    return q(queries.INSERT_EPISODE, [row])
return self._write(work) > 0
```
Constraints: `add_note` opens its own transaction (line 158), so the commit plan needs a `_note_work(q, ...)` helper factored out of `add_note` that both call. Keep `ensure_clean` on every free-text value (lines 137, 165, 303), `parse_id` on every id, `label(x, Enum)` for every enum in query text, and idempotency via `not { ... }` guards in the query (see `insert_link` 58-67).

**`retract`**: the docstring at line 295-296 names it. It needs three effects in one transaction: set content to a fixed placeholder, delete the embedding attribute, insert the retraction record. `queries.py` allows only `TOUCH_LAST_USED` and `SET_SCHEMA_VERSION` as mutations (`_ALLOWED_MUTATIONS` in `test_structural.py` line 59, `_MUTATION` regex line 58). Add the new mutation names to `_ALLOWED_MUTATIONS` deliberately, and note the immutable-note claim in `add_note`'s docstring ("Notes are immutable afterwards") changes. Keep `content_hash` untouched so re-extraction cannot resurrect.

**Canonical concept assert** (closes AR-04): move `_canon` (98-103) to `core/canon.py` as `canon_concept`, call it before `SecretFilter.clean` in the extractor, and in `Repository.add_concept`/`add_mention` replace the silent fold with `if name != canon_concept(name): raise ValueError`. Update `tests/unit/test_repository_guards.py`.

---

### `queries.py` new query shapes

**Analog:** `INSERT_REVIEW` (128-132) and `insert_retraction_record` (135-146): `given` header, `match` existing note, `not { ... }` guard, `insert`. Every new shape gets a regression test in `tests/integration` (per #8061-#8063 convention) and a row in the structural checks (keyword scanning at `test_structural.py` 56-60). Values go in via `given_rows`; the only interpolations allowed are `label()` outputs and validated ints.

```python
INSERT_REVIEW = (
    "given $i: string, $d: string, $da: datetime, $by: string; "
    "match $n isa note, has note_id == $i; not { $r isa review (note: $n); }; "
    "insert $r isa review (note: $n), has decision == $d, has decided_at == $da, has decided_by == $by;"
)
```
Read shapes (neighbours, pending list, hash lookup including retracted and rejected notes): copy `NOTE_DETAILS`/`NEIGHBOURS`/`EXCLUDED_*` style at queries.py 314-369, executed through `recall_read.py` (see its fetch/`as_concept_documents` handling), not through `Repository`.

---

### `core/review.py` (`ReviewService`) and `backend.py` facade

**Analog:** `Backend` (backend.py 49-104): a Hermes-free wrapper that holds a `Repository` and converts failures to code-only `BrainError`. Add the new operations as thin methods there (as `add_episode` at 91-100 does). `ReviewService` takes a repository-like port (see `core/ports.py` for the protocol style) so the provider and the CLI share it; `decided_by` is passed by the caller (`cli:<os user>` via `os.getlogin`/`getpass.getuser`, `agent:<session>` for tools) and goes through `parse_id` in `record_review` (line 282), so it must match the id pattern in `core/identifiers.py` (check that `:` is permitted before choosing the format; test it).

First decision wins (`INSERT_REVIEW` refuses a second), so `record_review` returning False means "already decided"; surface that in tool and CLI output.

---

### `core/reconcile.py`

**Analog:** `core/rank.py` and `core/recall.py` (pure functions, dataclass config, `RecallConfig.for_model(model_id)` per-model thresholds, backend-free). Copy `for_model` for `T_dup`/`T_rel` seeds per embedding model. Keep it Hermes-free and driver-free (structural tests enforce that). Embedding neighbours come from `RecallReader` vector queries (`queries.vector_candidates`, 292-302).

---

### `cli/__init__.py` new commands (`status`, `notes list|show|edit|retract`, `review`)

**Analog:** the `_parser`/`main` dispatch (lines 32-232).

**Add subparsers** like `recall` (lines 69-83): `slug` positional with `type=parse_slug`. Nested `notes` subparser needs `add_subparsers(dest="notes_command", required=True)`.

**Dispatch** (lines 215-224): add branches in `main`'s `if/elif` chain; keep the shared `try/except (BrainError, SettingsError, ProvisionError)` plus the code-only generic catch (lines 225-232) so driver text never prints (D-13).

**Gate** (lines 135-139): for any command that writes or reads notes use `inspect_project` then `open_project(driver, naming, args.slug, embedding=meta.embedding)` (the version gate), then `Repository(driver, project)`.

**Secret filter on typed text** (line 160): `SecretFilter().clean(args.query)`; use the same for `notes edit` input.

**`main` signature** takes injectable `settings` and `embedder` (lines 191-197) so tests avoid real models; add an injectable `input_fn` for the interactive `review` loop (stdin) so `tests/unit/test_cli.py` can script it. Interactive loop itself has no analog.

---

### Tests

**Contract tier, `tests/hermes_contract/fakes.py`:** `FakeBackend` records calls and has failure knobs (`store_fail_n`, `store_fail_code`, `store_exc`, `store_block`); `FakeHandle` wraps it per open and enforces `_guard()` after close; `backend_factory` counts opens and records thread names. Extend `FakeBackend` with the new methods (commit plan, review, retract, neighbour lookup) following the exact knob pattern, and extend `FakeHandle` with matching `_guard()` wrappers. `role` property (lines 100-102) derives role from `timeout_ms`; a new `"extract"` role needs an extra case here.

**Hook tests:** copy `test_sync_turn.py` lines 1-40 (imports, `pytestmark = pytest.mark.hermes`, `wait_for`, `stored`, `sync` helpers) and drive hooks through the real `MemoryManager` as that file does (`h.manager.sync_all`, `flush_pending`). Harness is built by the `make`/`build` fixture in `tests/hermes_contract/conftest.py` (around lines 88-140), with scratch HOME/HERMES_HOME (autouse `scratch_home`, lines 65-77).

**Secret tests:** reuse `secret_corpus` (`ANT`, `SPLIT_WINDOWS`, `leaked`) for spool and prompt payloads.

**E2E:** `tests/hermes_e2e/fixture_llm.py` always replies `REPLY = "FIXTURE REPLY"` (lines 51-52, 66-72). Add a mode keyed on a request body marker (such as `response_format` or a system-prompt sentinel) that returns a JSON extraction payload, and make it configurable per test like `requests` is (list recorded at line 14, 21). `drive_agent.py` (lines 16-45) wraps `sync_turn`/`prefetch` for event emission; extend it to emit pre-compress/session-end events if needed. `AgentRun` (conftest 141-230) provides `say`, `quit`, `kill`.

**Integration:** copy `test_writes.py` header (`pytestmark = pytest.mark.integration`, fixtures `repo`, `db`, `secret_filter` from `tests/conftest.py` 150-170, raw read queries as module constants, `add()` helper, byte-exact round-trip with adversarial text `TEXT`). Only `test_` databases at 127.0.0.1:1760.

**Unit/structural:** `test_structural.py` scans `src/` with `ast` for forbidden imports (lines 22-48), network modules (`_NETWORK_MODULES`, line 60), TypeQL keywords outside `queries.py` (lines 55-60) and mutations. Update: new `extraction/` package must not import network modules (LLM goes through the injected host callable), must not import the driver, and new mutation names added to `_ALLOWED_MUTATIONS`. Also `test_relative_imports.py`: relative imports only.

---

## Shared Patterns

### Never raise into the host; codes only in logs
**Source:** `hermes_plugin.py` 368-373, 586-587; `adapters/typedb/errors.py` (`error_code`, `BrainError`)
**Apply to:** every hook, tool handler, worker thread
```python
except Exception as e:  # noqa: BLE001 - nothing may escape a worker thread
    self._backend_error(error_code(e), type(e), "read", backend, drop=isinstance(e, BrainError))
    self._count_failure(type(e))
```
Log with `log.warning("typedb_brain ... code=%s", error_code(e))`; never the text, query or address.

### Secret filtering before any storage, spool or LLM prompt
**Source:** `core/secrets.py` `SecretFilter.clean`/`clean_window` (471-508), `CleanText` (41-58), `ensure_clean`; `Repository` calls `ensure_clean` on every free-text arg.
**Apply to:** spool writer, extraction prompt input, `memory_remember` text, `notes edit` text, `on_memory_write` content (and `previous_content`), retraction reason, concept names.
Filter failure (`FilterRefused`) means drop and count, never store. The same text must be filtered before it reaches `PluginLlm`.

### Fence stripping on conversation input
**Source:** `core/render.py` `strip_fences` (44), `_INTERNAL_CONTEXT_RE`/`_INTERNAL_NOTE_RE` (22-28)
**Apply to:** every message copied from `messages=`; also drop Hermes summary and continuation rows (by role/marker) and `api_content` before spooling.

### Bound values and enum labels only
**Source:** `queries.py` (header docstring, `insert_link` 58-67), `core/identifiers.py` `label`, `parse_id`
**Apply to:** all new TypeQL; no f-string values.

### Single writer, per-role Backends
**Source:** `hermes_plugin.py` 117-121, 230-257, 538-546
**Apply to:** commit plans (writer thread only); reads for neighbours on their own role; no Backend shared across roles.

### Fixed-text user notices
**Source:** `hermes_plugin.py` `_post_notice` (261-274), key constants (56-58)
**Apply to:** extraction disabled/unavailable, repeated failures, spool dropped.

### No module or class-level mutable state; Hermes imports only in `hermes_plugin.py`
**Source:** `hermes_plugin.py` lines 1-14 docstring and `__init__` (84-139); `tests/unit/test_structural.py` import rules.

## No Analog Found

| File | Role | Data Flow | Reason |
|---|---|---|---|
| host-LLM adapter around `PluginLlm.complete_structured` | adapter | request-response | No LLM call exists yet; use the Hermes API at `.hermes-ref/agent/plugin_llm.py` 476-514 and inject it like `make_embedder` |
| extraction JSON schema + own validator | utility | transform | No JSON validation code exists; keep dependency-free (stdlib only), version string stored on `derivation` via `add_derivation(extraction_version=...)` (repository 249-266) |
| interactive `brain review` loop | CLI | request-response | Existing CLI commands are one-shot; design an injectable `input_fn` |
| spool JSONL + ledger under `plugin_data_dir` | utility | file-I/O | No file spool exists. `plugins/plugin_storage.py` in `.hermes-ref` mentions `plugin_data_dir`; its signature was not read, verify in the spike. The Phase 4 model dir is the only on-disk precedent (`_model_dir`, hermes_plugin.py 205) |

## Metadata

**Analog search scope:** `src/typedb_brain/**`, `tests/**`, plus Hermes-side `plugins/memory/__init__.py`, `hermes_cli/plugins_context.py`, `agent/plugin_llm.py`, `agent/memory_provider.py` in `.hermes-ref`.
**Files read in full or in part:** hermes_plugin.py, repository.py, migrate.py, `__init__.py`, backend.py, cli/__init__.py, queries.py (partial), secrets.py/render.py/identifiers.py (partial), tests/hermes_contract/fakes.py, conftest files, fixture_llm.py, test_structural.py (head), test_writes.py (head), test_sync_turn.py (head).
**Not read:** `recall_read.py`, `core/ports.py`, `core/recall.py` bodies, `0001_initial.tql`, `test_loader.py`, `drive_agent.py` bodies, `plugin_storage.py`.
**Pattern extraction date:** 2026-12-15
