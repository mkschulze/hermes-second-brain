# Phase 4: Hermes Plugin Read Path - Pattern Map

**Mapped:** 2026-12-15
**Files analyzed:** 17 new/modified
**Analogs found:** 15 / 17 (all analogs git-tracked; verified by `git ls-files` listing)

## Name reconciliation (plan-check iteration 2)

The plans are authoritative where names differ from this map: `tests/unit/test_plugin_yaml.py` is `tests/unit/test_plugin_manifest.py`; `tests/hermes/` is `tests/hermes_contract/`; `tests/unit/test_sanitize_parity.py` is `tests/hermes_contract/test_sanitize_parity.py` (it imports Hermes, so it lives in the contract tier).

## File Classification

| New/Modified File | Role | Data Flow | Closest Analog | Match |
|---|---|---|---|---|
| `src/typedb_brain/__init__.py` (add `register(ctx)`) | config/entry | request-response | itself (1-line docstring today) | n/a, RESEARCH skeleton |
| `src/typedb_brain/plugin.yaml` | config | static | none in repo; RESEARCH.md L182 | no analog |
| `src/typedb_brain/hermes_plugin.py` (TypeDBBrainProvider, only Hermes importer) | provider | request-response + event-driven | `core/recall.py` RecallEngine (`__slots__`, no module state) + `cli/__init__.py` `_recall` wiring | role-match |
| recall rendering (inside wrapper or `core/render.py`) | utility | transform | `core/budget.py` / `core/recall.py` pure functions | role-match |
| writer queue class (wrapper) | service | event-driven/batch | none (no threads yet) | no analog |
| breaker + deadline wrapper | service | request-response | none | no analog |
| warm-up/model provisioning | service | file-I/O | `adapters/embedder/fastembed_embedder.py` (`fetch_model`, `load`, `default_model_dir`) | exact |
| settings/config read | config | request-response | `infra/settings.py` + `cli/__init__.py::_settings` | exact |
| `scripts/hermes-ref-up` | script | file-I/O | `scripts/brain-up` | role-match |
| `tests/hermes/` contract tier (marker `hermes`) | test | request-response | `tests/unit/test_recall_engine.py`, `tests/fake_embedder.py` | role-match |
| `tests/hermes_e2e/` E2E tier | test | request-response | `tests/integration/test_recall_cli.py` | partial |
| `tests/unit/test_plugin_yaml.py` (deps agree with pyproject) | test | transform | `tests/unit/test_manifest.py` / `test_relative_imports.py` | role-match |
| `tests/unit/test_sanitize_parity.py` | test | transform | `tests/unit/test_secrets.py` + `tests/secret_corpus.py` | role-match |
| `pyproject.toml` (marker `hermes`, `hermes_e2e`, dev dep `ruamel.yaml==0.18.16`; add to `addopts` exclusion) | config | static | existing `[tool.pytest.ini_options]` | exact |
| `.gitignore` (`.hermes-ref/`) | config | static | existing entries | exact |
| `tests/conftest.py` (register markers is in pyproject; add hermes fixtures) | test | static | itself | exact |
| CLAUDE.md / PROJECT.md layout fix | docs | static | n/a | n/a |

## Pattern Assignments

### `src/typedb_brain/hermes_plugin.py` (provider)

**Analog A: `core/recall.py`** (engine wiring, no module state).

```python
class RecallEngine:
    __slots__ = ("_config", "_embedder", "_reader")
    def __init__(self, reader: NoteReader, embedder: Embedder, config: RecallConfig) -> None:
```
`RecallConfig.for_model(model_id)` picks calibrated floors (L105-109); `budget_chars=3000`, `max_notes=8`. `RecallRequest(query: CleanText, context: CleanText|None, already_injected: frozenset[str], now (tz-aware, else ValueError))` L116-127. `RecallResult.notes: tuple[RecalledNote(note_id, kind, content, valid_from, score, chars)]`, `.empty_reason` ("empty_query", "embedder_not_ready" ...). The engine calls `ensure_clean(request.query)`, so the query must come from `SecretFilter.clean()` first. Note `RecalledNote` has no status or category field beyond `kind`; CONTEXT wants "status" in each line, which the planner must source (check `NoteDetails` in `core/ports.py`) or derive.

**Wiring pattern** (provider `initialize` / worker thread, mirror `cli/__init__.py::_recall`; read it before planning):
```python
driver = connect(settings)                       # infra/settings.py, timeout_ms=5000 default
project = open_project(driver, naming, slug, embedding=embedding)   # raises ProjectMissing/SchemaMismatch/EmbeddingMismatch
engine = RecallEngine(RecallReader(driver, project), embedder, RecallConfig.for_model(embedding.model_id))
```
`open_project` (connection.py L71-100) needs the expected `EmbeddingConfig`; get it from `inspect_project(driver, naming, slug).embedding` (L62-68) to avoid hardcoding. `is_available()` can use `inspect_project` only in a worker thread, since CONTEXT says `initialize()` does no network I/O. `PRODUCTION_NAMING` is in `cli/__init__.py`.

**Driver import rule:** `typedb.*` may be imported only under `infra/` and `adapters/typedb/` (`test_only_adapter_and_infra_import_the_driver`). The wrapper must call `connect()` and catch `BrainError` subclasses, never `TypeDBDriverException`. Exception: `hermes_plugin.py` sits at the package root, so it must not `import typedb`.

**Error handling pattern** (`adapters/typedb/recall_read.py` L184-192, `repository.py::run_write`): driver errors become `ReadFailed(code)` / `WriteFailed(code)` carrying `code` only.
```python
except TypeDBDriverException as e:
    code = error_code(e); log.warning("read failed code=%s", code); raise ReadFailed(code) from None
```
Prefetch absorbs `EmbedderNotReady, ValueError, ReadFailed` (from `adapters/typedb/errors.py`, `fastembed_embedder.py`), logs `exc.code` only, counts a breaker failure.

**Structural guards that bind this file** (`tests/unit/test_structural.py`):
- `test_driver_errors_are_never_formatted_or_logged_with_tracebacks` only scans `adapters/core/cli`, but follow it anyway: no `exc_info`, no `.exception(`, no bound-exception use except `error_code`/`type`/`isinstance`.
- `test_package_imports_no_network_module` scans the WHOLE package (`_NETWORK_MODULES = {urllib, http, socket, ssl, httpx, requests, aiohttp}`): the wrapper must not import these. `threading`, `queue`, `time` are fine. Hermes imports are `agent.*`, `hermes_cli.*`, `plugins.*` (not in the set).
- `test_only_lifecycle_creates_databases`: no `databases.create` text anywhere else.
- `test_typeql_text_lives_only_in_queries_py`: no TypeQL-looking literals (`match`/`insert` with `$x`) in the wrapper, including rendered header text. Keep the header wording free of those keyword plus `$` shapes.
- `test_relative_imports`: `from .core.recall import ...`; `from typedb_brain...` anywhere under `src/typedb_brain` fails.

### Embedder / model provisioning (warm-up thread)

**Analog:** `adapters/embedder/fastembed_embedder.py` + `adapters/embedder/__init__.py`.
```python
def default_model_dir() -> Path: return Path.home() / ".local/share/typedb_brain/models"
def fetch_model(model_id, cache_dir=None) -> Path   # the only download path; mkdir 0o700
class FastembedEmbedder:  .ready (property, model is not None) ; .load() -> bool, never downloads, local_files_only=True
select_embedder(config, provider="fastembed", cache_dir=None) -> FastembedEmbedder (unloaded)
```
Warm-up thread: `embedder = select_embedder(cfg, cache_dir=dir)`; `if not embedder.load(): fetch_model(...); embedder.load()`. Override dir via `TYPEDB_BRAIN_MODEL_DIR` (get_secret). `ready` stays False until load, and the engine returns `empty_reason="embedder_not_ready"`, so no extra flag logic beyond the warm-up. `fetch_model` raising on download failure: catch broadly in the thread (`# noqa: BLE001`, same style as `load()` L56-60) and log without the message.

### Settings / project / credentials

**Analog:** `infra/settings.py` and `core/project.py`.
```python
Settings(address, username, password)   # __post_init__ loopback guard, SettingsError, never echoes address
Settings.from_env(mapping)              # requires TYPEDB_BRAIN_ADDRESS/_USERNAME/_PASSWORD
parse_slug(value)                       # fullmatch ^[a-z][a-z0-9_]{0,47}$, TypeError on non-str
```
Plugin: build `mapping = {v: get_secret(v) for v in _VARS}` (get_secret from `agent.secret_scope`, imported lazily in `hermes_plugin.py`) then `Settings.from_env(mapping)`. All three come from one source (same rule as `cli._settings` L81-90: never mix sources). `_VARS` is private in settings.py; import it or re-declare. Missing/invalid slug -> `is_available()` False plus `unavailable_reason()` text containing no address or password.

### Write path: sync_turn, writer queue

**Analog:** `adapters/typedb/repository.py` L106-121, L223-247.
```python
repo = Repository(driver, project)             # project must come from open_project()
repo.add_episode(episode_id, session_id, transcript, *, recorded_at=None) -> bool   # creates session too; one tx
```
`transcript` must be `CleanText` (`ensure_clean` inside). IDs go through `parse_id` (core/identifiers.py; check allowed charset for Hermes session ids, which may fail `parse_id`; planner must verify and hash if needed). Episode id: derive deterministically (e.g. digest of session id, turn index, text) so a retry is idempotent.

**Filter pattern** (`core/secrets.py` L471-508):
```python
f = SecretFilter(exact_values=env_secret_values, egress=redact_for_egress)  # egress is the Phase 4 hook (L473 shortcut comment)
f.clean(text) -> CleanText            # raises FilterRefused (fail closed): drop the turn
f.clean_window(parts) -> list[CleanText]   # rolling tail across turns; split keys caught
```
Use `clean_window([tail, user])`-style so the tail is not stored, only the last element. `EGRESS_UNAVAILABLE` marker in output raises `FilterRefused`. Catch `FilterRefused` -> drop turn, count it, never raise to the host. Construct one `SecretFilter` per provider instance (no module state).

**Writer thread:** no repo analog (no threads exist). Use RESEARCH.md skeleton (`skel/provider.py` described at RESEARCH L196-203); `queue.Queue(maxsize=N)` + `put_nowait` + drop counter, thread via `spawn_context_thread` (Hermes import, wrapper-only). `Repository` write exceptions: catch `WriteFailed` / `BrainError`, log `code`.

### Recall rendering

No renderer exists. Analog for style: pure functions in `core/budget.py` (`fill`, `content_key`) and `core/recall.py`. Put sanitiser and renderer in a pure module (e.g. `core/render.py`, no Hermes import) so unit tests need no Hermes; the parity test imports Hermes' `session_rules.turns.sanitize_context` via `.hermes-ref` sys.path (marker `hermes`). Oracle regexes verbatim at RESEARCH.md "Fence/role-token sanitiser oracle" (from `session_rules/turns.py:23-30`). Per-bullet unique prefix (short id) satisfies the duplicate-line collapse rule.

### `src/typedb_brain/__init__.py` and `plugin.yaml`

Current content: one docstring line `"""TypeDB-backed long-term memory for Hermes Agent."""`. Keep it, add `register(ctx)` as in RESEARCH.md L172-180, with a literal `ctx.register_memory_provider(...)` call and a lazy `from .hermes_plugin import TypeDBBrainProvider` inside the function (the package is also imported by the CLI/tests without Hermes). `plugin.yaml`: copy shape from RESEARCH.md L182-195. `pip_dependencies` must equal `pyproject.toml` `dependencies` (`fastembed==0.9.1`, `typedb-driver==3.16.0rc0`); the new unit test parses both (plugin.yaml via `ruamel.yaml`, which is a dev dep; pyproject via stdlib `tomllib`).

### Test tiers

**Marker pattern** (`pyproject.toml` L18-24): `addopts = "-m 'not integration and not rehearsal and not model'"` plus `markers = [...]`. Add `hermes` and `hermes_e2e` markers; extend `addopts` to exclude `hermes_e2e` (and `hermes` if the `.hermes-ref` clone must not be required for the default run; CONTEXT says contract tier is the gate, so decide whether default-excluded). Match the style: one line per marker with a run hint.

**Fakes:** `tests/fake_embedder.py` `FakeEmbedder(config, *, ready=True)` (deterministic unit vectors; supports a not-ready state) is the stand-in for contract tests; vector dim from `EmbeddingConfig`. `tests/conftest.py` provides `TEST_NAMING = NamePolicy("test_")`, `TEST_EMBEDDING`, `Scratch` DB, `--load-brain-env`; integration tests use `test_` databases only on 127.0.0.1:1760. Plugin tests that touch TypeDB must pass `naming=TEST_NAMING`-style injection, so the provider needs an injectable `NamePolicy` (as `cli.main(naming=...)` does at L190-196) or a test seam; production uses `PRODUCTION_NAMING`.

**AST guard style** (copy for any new guard): `tests/unit/test_relative_imports.py` (whole file, 21 lines) and `test_structural.py::_sources/_trees/_literals`.

## Existing tests/guards that this phase affects

| Test | Effect |
|---|---|
| `tests/unit/test_relative_imports.py` | Already enforces relative imports. New files must comply. No change needed. |
| `tests/unit/test_structural.py::test_only_adapter_and_infra_import_the_driver` | `hermes_plugin.py` and `__init__.py` must not import `typedb`. No change if wrapper uses `infra.settings.connect`. |
| `...::test_package_imports_no_network_module` | Covers whole package, including the wrapper. Wrapper must avoid `http/socket/urllib/httpx/...`. No change needed; E2E fixture HTTP server lives under `tests/`, not `src/`. |
| `...::test_typeql_text_lives_only_in_queries_py` | Wrapper string literals (header, notices) must not look like TypeQL. |
| `...::test_repository_cleans_every_free_text_parameter` | Check if it iterates `Repository` only; no change expected. |
| Any "wheel contents" check | None found: grep of `tests/unit` for `wheel|namelist|.yaml|plugin` returned nothing. But `uv_build` wheel must now ship `plugin.yaml`: uv_build includes non-Python files under the module root by default, but add a wheel-content test or manual `uv build` check (planner decision). |
| `tests/unit/test_manifest.py`, `test_runbook.py`, `test_infra.py` | Not read in full; check for assertions on the file list of `src/typedb_brain` or `pyproject.toml` content (e.g. dependency sets or markers) before editing `pyproject.toml`. |
| `uv.lock` | Changes with `ruamel.yaml==0.18.16` (human-verify checkpoint first, per CONTEXT). |
| `pyproject.toml` `addopts` | Must exclude the new markers so the default `uv run pytest` stays green with no `.hermes-ref`. |

## Shared Patterns

- **Fail closed on secrets:** every free text reaching `Repository`/`RecallEngine` is `CleanText` from `SecretFilter`; `FilterRefused` means drop, not store.
- **Driver errors reduced to `[CODE]`:** `ReadFailed.code`, `WriteFailed.code`, `error_code(e)`. Never log `str(e)` or `exc_info`.
- **No module/class mutable state; `__slots__` on engine-like classes;** one `Driver` per provider instance, closed on shutdown (`driver.close()`).
- **Loopback-only Settings;** never echo address/password in `unavailable_reason()` or logs.
- **Relative imports only;** Hermes imports only in `hermes_plugin.py`, lazily (so `import typedb_brain` works without Hermes).
- **Logging:** module `log = logging.getLogger(__name__)` with `code=%s` style (`recall_read.py` L184-192).

## No Analog Found

| File | Role | Data Flow | Reason |
|---|---|---|---|
| `plugin.yaml` | config | static | First YAML in repo; use RESEARCH.md L182. |
| Writer queue / writer thread | service | event-driven | No threading code exists; use RESEARCH skeleton. |
| Circuit breaker + deadline thread | service | request-response | None exists; use RESEARCH skeleton. |
| E2E fixture HTTP LLM server | test | request-response | Copy from Hermes `evals/output_caps_local_capture.py` (in `.hermes-ref`). |

## Metadata

**Analog search scope:** `src/typedb_brain/**`, `tests/**`, `scripts/`, `pyproject.toml`, `.gitignore`
**Files read:** about 14 (several partially); `scripts/brain-up`, `tests/unit/test_manifest.py`, `cli/_recall` body, `core/ports.py`, `core/identifiers.py::parse_id` were NOT read and should be checked by the planner.
**Extraction date:** 2026-12-15
