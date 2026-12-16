---
last_mapped_commit: 78cc0b68496b20383c02efcb9c7be8a368dfcc48
last_mapped_at: 2026-12-16
---
# Coding Conventions

**Analysis Date:** 2026-12-16

## Naming Patterns

**Files:**
- Modules are `snake_case.py`: `src/typedb_brain/core/secrets.py`, `src/typedb_brain/adapters/typedb/recall_read.py`, `src/typedb_brain/extraction/worker.py`
- Tests mirror the module area with a `test_` prefix: `tests/unit/test_secrets.py`, `tests/unit/test_extraction_worker.py`, `tests/integration/test_recall_policy.py`
- Eval modules keep the `eval/` root flat: `eval/heldout_gate.py`, `eval/runner.py`, `eval/metrics.py`
- Shared test helpers are plain modules in `tests/` (not `conftest`): `tests/fake_embedder.py`, `tests/fake_graph.py`, `tests/fake_llm.py`, `tests/secret_corpus.py`, `tests/populate.py`

**Functions:**
- `snake_case`; private helpers are prefixed with a single underscore: `_unit` in `tests/fake_embedder.py`, `_cos` in `tests/fake_graph.py`, `_note_stmt` and `_retract_work` in `src/typedb_brain/adapters/typedb/repository.py`
- Query-building helpers return a `dict` of given-row values alongside a query text, e.g. `_review_stmt`, `_retraction_row` in `src/typedb_brain/adapters/typedb/repository.py`
- Test functions are descriptive sentences in `snake_case`: `test_label_rejects_anything_but_a_member_of_the_expected_enum` in `tests/unit/test_identifiers.py`, `test_only_lifecycle_creates_databases` in `tests/unit/test_structural.py`

**Variables:**
- `snake_case`; constants are `UPPER_SNAKE`: `REDACTED`, `MAX_TEXT_CHARS` in `src/typedb_brain/core/secrets.py`, `TEST_EMBEDDING` in `tests/conftest.py`, `STEERING` in `tests/fake_graph.py`
- Module-level logger is always named `log`: `log = logging.getLogger(__name__)` in `src/typedb_brain/extraction/worker.py` and `src/typedb_brain/adapters/typedb/repository.py`

**Types:**
- Classes are `PascalCase`: `FakeEmbedder`, `FakeGraph`, `Scratch` (`tests/conftest.py`), `CleanText`, `FilterRefused` (`src/typedb_brain/core/secrets.py`)
- Closed vocabularies are `Enum` classes whose values are the exact schema labels: `NoteKind`, `LinkKind`, `Origin`, `Decision` in `src/typedb_brain/core/identifiers.py`. Test `test_enum_values_are_exactly_the_schema_labels` in `tests/unit/test_identifiers.py` pins the values.
- Value objects are `@dataclass(frozen=True)`: `BatchMark`, `PlannedNote` in `src/typedb_brain/core/extraction_model.py`; `NamedTuple` for small immutable records: `_Family` in `src/typedb_brain/core/secrets.py`
- Protocols for ports: `typing.Protocol` in `src/typedb_brain/core/ports.py` and `src/typedb_brain/core/extraction_model.py` (e.g. the graph port used by adapters and fakes)
- Free text is a distinct type: `CleanText(str)` may only be constructed by `SecretFilter.clean()`. Use `ensure_clean(value)` at boundaries (`src/typedb_brain/core/secrets.py`).

## Code Style

**Formatting:**
- Formatter and linter: `ruff` 0.17.7, pinned in `[dependency-groups] dev` in `pyproject.toml`
- Line length: ruff default (88). Long string literals are split with implicit concatenation inside parentheses (see `tests/integration/test_negation_shapes.py`)
- Double quotes in code; single quotes only inside TypeQL/SQL-like strings that contain double quotes
- Ruff excludes planning and tool directories: `extend-exclude = [".planning", ".gsd", ".claude"]` in `pyproject.toml`

**Linting:**
- No `[tool.ruff.lint]` section: ruff runs with its defaults (pyflakes `F` and pycodestyle error subset `E4`/`E7`/`E9`)
- Targeted suppressions are inline with a reason: `# noqa: BLE001 - any failure here means "server unusable"` in `tests/conftest.py`
- Recommended for new code: `uv run ruff check . && uv run ruff format --check .`

**Type hints:**
- Modern syntax throughout: `list[str]`, `X | None`, `Self` from `typing`. There is no `from __future__ import annotations` in `src/typedb_brain/`.
- Return annotations are used on public functions (about 500 `->` annotations across `src/typedb_brain/`). Test functions are not annotated.

## Import Organization

**Order (observed):**
1. Standard library (`ast`, `re`, `subprocess`, `pathlib`, `dataclasses`)
2. Third-party (`pytest`, `typedb.driver`, `fastembed`)
3. First-party (`typedb_brain.*`, `eval.*`) and test-local helpers (`secret_corpus`)

**Within the package, always use relative imports.** Hermes loads `src/typedb_brain/` under a different module name, so absolute self-imports break. Enforced by `tests/unit/test_relative_imports.py` (`test_package_never_imports_itself_absolutely`). Examples: `from .boundary import bindable_text` in `src/typedb_brain/core/secrets.py`, `from .identifiers import (...)` in `src/typedb_brain/core/extraction_model.py`.

**Driver isolation:** Only `src/typedb_brain/adapters/typedb/` and `src/typedb_brain/infra/` may import `typedb.*`. Enforced by `test_only_adapter_and_infra_import_the_driver` in `tests/unit/test_structural.py`.

**Path Aliases:**
- None. Tests import from `typedb_brain` directly; `pythonpath = ["."]` in `pyproject.toml` makes `eval` and `tests/` helpers importable (`from secret_corpus import ANT` in `tests/unit/test_identifiers.py`).

## Error Handling

**Exception hierarchy:**
- Adapter errors derive from `BrainError(Exception)` in `src/typedb_brain/adapters/typedb/errors.py`: `ProjectMissing`, `ProjectExists`, `NotInitialised`, `SchemaMismatch`, `EmbeddingMismatch`, `InitFailed`, `WriteFailed`, `ReadFailed`, `RestoreFailed`, `ExportFailed`
- Configuration: `SettingsError(ValueError)` in `src/typedb_brain/infra/settings.py`
- Other domain errors: `FilterRefused(Exception)` in `src/typedb_brain/core/secrets.py`, `InvalidOutput(Exception)` in `src/typedb_brain/extraction/schema.py`, `PinMismatch(RuntimeError)` in `src/typedb_brain/infra/pins.py`, `ProvisionError(RuntimeError)` in `src/typedb_brain/infra/provision.py`

**Patterns:**
- Never put driver or user text in an exception message. Messages carry names, numbers and codes only (D-13). Use `error_code(e)` from `src/typedb_brain/adapters/typedb/errors.py` to extract a `[CODE]` or the class name.
- Fail closed for secrets: any filter error raises `FilterRefused` and the text is dropped, not stored (`src/typedb_brain/core/secrets.py`).
- Retry only on known-transient codes: `is_outage_code()` and write-conflict `STC2` in `src/typedb_brain/adapters/typedb/errors.py`; retry loop in `src/typedb_brain/adapters/typedb/repository.py` (`run_write`).
- Hooks called by Hermes must not raise into the agent loop; failures are logged and swallowed at the plugin boundary (`src/typedb_brain/hermes_plugin.py`).

```python
# Pattern from src/typedb_brain/adapters/typedb/repository.py: log code, not message
log.warning("write failed code=%s", code)
```

## Logging

**Framework:** standard `logging`, module logger named `log`.

**Patterns:**
- Structured-ish `key=value` text in the message, passed as `%`-args (never f-strings): `log.warning("write conflict code=STC2 attempt=%d", attempt + 1)`
- Log codes and counts, never content, never driver tracebacks (checked by `test_driver_errors_are_never_formatted_or_logged_with_tracebacks` in `tests/unit/test_structural.py`)
- `print(` is used only in CLI modules under `src/typedb_brain/cli/` and eval reporting

## Comments

**When to Comment:**
- Module docstrings explain the design rule the module enforces (what is forbidden and why). Example: the docstring in `src/typedb_brain/core/secrets.py` lists the decisions D-04, D-05, D-11, D-12.
- Decision IDs (`D-04`, `R-1`, `F15`, `T-05-12`, `SAFE-02`) reference the planning docs. Keep these references when editing the code they annotate.
- Inline comments explain external constraints: `# D-04 amendment`, `# ruff 0.17 formats code blocks in markdown`

**JSDoc/TSDoc:** Not applicable. Python docstrings are triple-quoted, one paragraph of purpose plus rules, e.g. `class FilterRefused`, `class CleanText`.

## Function Design

**Size:** Small query helpers; long functions are avoided, but the repository module keeps per-statement helpers (`_note_stmt`, `_pair_stmt`, `_derivation_stmt`) separate from transaction logic.

**Parameters:**
- Keyword-only parameters for optional or policy arguments: `SecretFilter.clean(text, *, ...)`, `prefetch(query, *, session_id="")` (Hermes contract)
- Free text parameters must be `CleanText`; every repository method that accepts text calls `ensure_clean` (enforced by `test_repository_cleans_every_free_text_parameter` in `tests/unit/test_structural.py`)

**Return Values:**
- Explicit return types; `bool` for idempotent writes that report "already existed" (e.g. `Repository.add_concept`, `add_mention`, `add_link` in `src/typedb_brain/adapters/typedb/repository.py`)
- Dataclasses or `NamedTuple` for multi-value returns; not tuples of unrelated items

## Module Design

**Exports:** Modules expose names directly; no `__all__` convention observed.

**Barrel Files:** `__init__.py` files exist in each package (`src/typedb_brain/core/__init__.py`, `tests/unit/__init__.py`) but hold no re-export layer. Import from the defining module.

**Layering rules (enforced by tests in `tests/unit/test_structural.py`):**
- `core/` is pure: no driver, no network, no Hermes imports (`test_package_imports_no_network_module`)
- Only `adapters/typedb/lifecycle.py` creates or deletes databases (`test_only_lifecycle_creates_databases`, `test_only_lifecycle_deletes_databases`)
- TypeQL text lives only in `src/typedb_brain/adapters/typedb/queries.py` (`test_typeql_text_lives_only_in_queries_py`)

## Query and Data Safety Conventions

- Never build TypeQL with f-strings or `+` from user content. Bind values through `given_rows` and label constants through `label(member, EnumCls)` from `src/typedb_brain/core/identifiers.py`. Ids use `parse_id`, which validates a strict shape.
- Text inserted into the graph must pass `SecretFilter.clean` first; embeddings and extraction calls too.
- Never delete knowledge: updates are additive (supersession, retraction with a timestamp), history is bitemporal.

## Guidance for New Code

- Put new free-text paths behind `SecretFilter.clean` and type them as `CleanText`.
- Add a closed enum in `core/identifiers.py` before adding a new label; keep it equal to the schema label list.
- Use relative imports inside `src/typedb_brain/`.
- Keep driver imports inside `adapters/typedb/` or `infra/`.

---

*Convention analysis: 2026-12-16*
