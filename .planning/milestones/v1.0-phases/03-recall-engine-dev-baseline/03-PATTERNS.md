# Phase 3: Recall Engine & Dev Baseline - Pattern Map

**Mapped:** 2026-12-14
**Files analyzed:** 22 new/modified
**Analogs found:** 20 / 22
All analog paths are git-tracked (checked via `git ls-files src tests`). Line numbers refer to the files as of dee8cb1.

## File Classification

| New/Modified File | Role | Data Flow | Closest Analog | Match |
|---|---|---|---|---|
| `src/typedb_brain/adapters/typedb/schema/0002_recall_policy.tql` | migration | schema define | `schema/0001_initial.tql` + `SHAPE_SCHEMA` in `tests/integration/test_negation_shapes.py` (lines 14-46: verified `is_approved`/`is_recallable` form) | exact |
| `adapters/typedb/queries.py` (modify: recall queries) | query module | request-response (read) | itself: `READ_BRAIN_META`, `NOTE_EXISTS`, `export_links()`; shapes from `test_vectors.py` `SEARCH`, `test_negation_shapes.py` `BASE`/`fn_join` | exact |
| `adapters/typedb/recall_read.py` (new read repo; READ tx, error wrapping) | repository | request-response | `connection.py::read_meta` (READ tx + `error_code`) and `repository.py::run_write` (error handling) | role-match |
| `core/recall.py` (RecallEngine) | service | request-response | none in core; use `connection.py::open_project` for the gate | partial |
| `core/rank.py`, `core/budget.py`, `core/trace.py` | utility (pure) | transform | `core/boundary.py` (small pure validated functions, docstring cites facts) | role-match |
| `core/ports.py` (`Embedder` Protocol) | port | request-response | `core/project.py::EmbeddingConfig` (frozen dataclass and validation) | partial |
| `adapters/embedder/fastembed_embedder.py` | adapter | transform | no analog (see below) | none |
| `core/project.py` (modify: embedder switch/config) | config | n/a | `EmbeddingConfig` + `DEFAULT_EMBEDDING` (lines 56-84) | exact |
| `cli/__init__.py` (modify: `recall`) | CLI | request-response | `_migrate` / `_export` and the `main` dispatch | exact |
| `tests/unit/test_migrations.py` (modify) | test | n/a | itself: `test_package_ships_exactly_migration_one` hard-codes `[(1,"initial")]` and `SCHEMA_VERSION == 1`, which breaks when 0002 lands | exact |
| `tests/unit/test_structural.py` (modify) | test | n/a | itself: `_QUERIES`, `_SCHEMA = 0001_initial.tql`, `_ALLOWED_MUTATIONS` | exact |
| `tests/integration/test_recall_shapes.py` (S1 parity vs numpy, policy mirror, no `or`) | test | request-response | `test_negation_shapes.py` + `test_vectors.py` | exact |
| `tests/integration/test_recall_readonly.py` (READ tx only) | test | request-response | `test_transactions.py` and `test_writes.py` (use the `repo`/`db` fixtures) | role-match |
| `tests/integration/test_canary.py` (cross-project) | test | request-response | `test_lifecycle.py`, with `create_project_db` from `conftest.project_slug` | role-match |
| `tests/unit/test_embedder_input.py` (only CleanText) | test | n/a | `tests/unit/test_secrets.py` | role-match |
| `eval/runner.py`, `eval/stats.py`, `eval/fixtures.py`, `eval/loader.py` | dev tool | batch | `tests/populate.py` (deterministic seeding through Repository only) | role-match |
| `eval/fixtures/*.jsonl`, `eval/heldout/MANIFEST.json`, `eval/target.toml` | data | file-I/O | `versions.toml` (repo-level TOML) / `tests/secret_corpus.py` | partial |
| `tests/unit/test_eval_manifest.py` | test | file-I/O | `tests/unit/test_manifest.py` | role-match |
| `docs/runbooks/rc-bump.md` (modify) | doc | n/a | itself; `tests/unit/test_runbook.py` guards it | exact |
| `pyproject.toml`, `uv.lock` (modify: fastembed==0.9.1) | config | n/a | existing pins | exact |

### Name reconciliation (plan-check iteration 2)

The PLAN files are authoritative for file names. This map links the names above to the plan names, and gives the analog for plan files the table does not list.

| Name in this map | Plan file name(s) | Plan | Analog |
|---|---|---|---|
| `tests/unit/test_embedder_input.py` | `tests/unit/test_embedder.py` | 03-02 | `tests/unit/test_secrets.py` |
| `tests/integration/test_recall_readonly.py` | `tests/integration/test_recall_read.py` | 03-05 | `test_transactions.py`, `test_writes.py` |
| `tests/unit/test_eval_manifest.py` | `tests/unit/test_eval_heldout.py` (loader and seal, tmp files) and `tests/unit/test_eval_heldout_manifest.py` (committed manifest) | 03-04, 03-09 | `tests/unit/test_manifest.py` |
| `eval/loader.py` | no such file: `eval/fixtures.py` (`load`, dev set) and `eval/heldout.py` (`load_heldout`, refusing loader) | 03-04 | `tests/populate.py`; `adapters/typedb/export.py::read_manifest` for the hash check |
| `eval/fixtures/*.jsonl` | `eval/fixtures/dev/part-a.jsonl`, `part-b.jsonl`; sample `tests/data/eval_sample.jsonl` | 03-06, 03-07, 03-04 | `tests/secret_corpus.py` |
| (not listed) `tests/fake_embedder.py` | same | 03-02 | `tests/populate.py::_unit` |
| (not listed) `eval/models.py` | same | 03-02 | `core/project.py` (`EmbeddingConfig`, `DEFAULT_EMBEDDING`) and the `cli/__init__.py` subparser block |
| (not listed) `tests/unit/test_recall_engine.py`, `test_rank.py`, `test_budget.py` | same | 03-03 | `tests/unit/test_boundary.py` |
| (not listed) `eval/metrics.py`, `eval/compare.py` | same | 03-04 | `core/boundary.py` (pure validated functions) |
| (not listed) `eval/background.py`, `eval/heldout.py` | same | 03-04 | `tests/populate.py`; `export.py::read_manifest` |
| (not listed) `tests/unit/test_eval_fixtures.py`, `test_eval_metrics.py`, `test_eval_stats.py`, `test_eval_background.py` | same | 03-04 | `tests/unit/test_manifest.py` (fixtures), `tests/unit/test_boundary.py` (the rest) |
| `eval/heldout/MANIFEST.json` | same | 03-09 | `versions.toml` |

## Pattern Assignments

### Recall queries in `adapters/typedb/queries.py`
This is the only module that may hold TypeQL text. The structural test `test_typeql_text_lives_only_in_queries_py` flags any string literal outside it that has a TypeQL keyword plus `$x` or `isa`. Reads use `given` rows. Enum labels and validated ints are the only interpolations. Everything else follows the style of the existing module.

**Style** (queries.py 1-8, 120-136): module constants for fixed queries and builder functions for variable ones.
```python
NOTE_EXISTS = "given $i: string; match $n isa note, has note_id == $i; select $n;"
def export_links(kind: LinkKind) -> str:
    k = label(kind, LinkKind)
    return (f"match $l isa! {k}, links (source: $x, target: $y); ... "
            'fetch { "source": $a, "target": $b, "attrs": { $l.* } };')
```

**S1 vector shape** (test_vectors.py 17-24 and test_negation_shapes.py 49-53, 62). Put the search in its own match stage with the threshold as a validated literal and the vector bound. Join `is_recallable` in the next stage:
```python
SEARCH = ('given $q: vector(4,"float32"); '
  "match let $e,$s in cosine_similarity_search(embedding,$q,{thr}); "
  "$n isa note, has embedding $e, has note_id $i; select $i,$s; sort $s desc;")
# thr from threshold_literal(x); fn_join shape (verified):
BASE + "let $r in is_recallable($n); $r is $n; select $i;"
```
- Dim: use `f'vector({embedding.dim}, "float32")'` as `insert_note` does (queries.py 33-36). Never hard-code 4.
- Limit: validated int only. Copy the `type(ref_count) is not int or not 0 <= ...` check (queries.py 28-29).
- No `or` inside recall queries. The positive-or form is the one the shapes test marks problematic. Do not use `fn_call` with `let $n, $s in sim($q)` unless a test proves it.
- Never add the #8063 shape. Per the docstring in test_negation_shapes.py it must not appear under `tests/` or `src/`.

**Concept leg:** the reverse `contains` form, never `like`. This has no analog, so add its own regression test (new shapes need one).
**Expansion:** reuse the `export_links` / `EXPORT_MENTIONS` role-pattern `links (source: $x, target: $y)`. Add `let $r in is_recallable($n)` to neighbours.
**Mutation guard:** `test_only_touch_and_schema_version_mutate` uses the `_ALLOWED_MUTATIONS` names. Recall adds no `update` or `delete`.

### `0002_recall_policy.tql`
**Analog:** `SHAPE_SCHEMA` (test_negation_shapes.py 14-46). It is the form the shapes test already runs.
```
fun is_approved($n: note) -> { note }:
  match { $n isa project_fact; } or { review (note: $n) has decision "accepted"; };
  return { $n };
fun is_recallable($n: note) -> { note }:
  match let $a in is_approved($n);
    not { supersession (older: $n, newer: $m); let $b in is_approved($m); };
    not { review (note: $n) has decision "rejected"; };
  return { $n };
```
Phase 3 must adapt the test schema to the real schema:
- `user_preference` and `architectural_rule` need an accepted review. The other kinds are approved by default.
- Add `not { retraction (note: $n); }`.
- Check the real kinds against 0001 lines 36-45.
- The migration contains no `__EMBEDDING_DIM__` slot (`load_migrations` rejects the slot in any file except migration 1).
- It is applied by `migrate.py` in one SCHEMA transaction, then `SET_SCHEMA_VERSION`. Use `define fun ...`.
- Fallback: if nested functions fail on rc1, use inline TypeQL with an equal-sets test.

**Must update:**
- `tests/unit/test_migrations.py::test_package_ships_exactly_migration_one` (expects `[(1,"initial")]`, `SCHEMA_VERSION == 1`).
- `test_structural.py::_SCHEMA` and any test that reads only the 0001 file.
- Tests that assert schema_version 1 after `create_project_db`. Grep `schema_version` in tests/integration (`test_migrate.py`, `test_lifecycle.py`, `test_cli.py`).
- `open_project` requires an exact version match (connection.py 71-85), so `expected_version` flows from `queries.SCHEMA_VERSION`. `create_project_db` must apply 0002 or tests will hit `SchemaMismatch`. Check `lifecycle.py`, which is the only db creator.

### Read-path repository (new, in `adapters/typedb/`)
**Analog:** `connection.py::read_meta` (lines 32-47) for READ transaction usage, plus `errors.py::error_code`.
```python
try:
    with driver.transaction(db_name, TransactionType.READ) as tx:
        docs = list(tx.query(queries.READ_BRAIN_META).resolve().as_concept_documents())
except TypeDBDriverException as e:
    if error_code(e) == "INF2": raise NotInitialised(...) from None
    raise
```
For rows use `.as_concept_rows()` as in `run_write.q`. Pass vectors as `given_rows=[{"q": vec}]` (the `Scratch.read` helper in conftest does this).
**Error handling:** catch `TypeDBDriverException`, log only `error_code(e)` (`log.warning("read failed code=%s", code)`), and raise a `BrainError` subclass. Do not add a `WriteFailed` equivalent that carries the message (D-13). `test_structural` has `_BROAD`/`_SAFE_USES`, which restricts broad `except` handlers to ones that use `error_code`, so follow it.
**Read-only:** no `tx.commit()` and no write queries. The server rejects writes with TSV9.

### `core/` pure modules (rank, budget, trace)
**Analog:** `core/boundary.py`. Pure functions, a module docstring that cites the facts, validation that raises `ValueError` and `TypeError`. Frozen dataclasses with `__post_init__` validation, as `EmbeddingConfig` does. Config values (RRF k=60, floors, budget) go in a frozen dataclass of the same style. No module or class state. `core/` must not import `typedb` (test `test_only_adapter_and_infra_import_the_driver`).

### `core/ports.py` and the fastembed adapter
**Port input type:** `CleanText` (secrets.py 41-55). `ensure_clean(value)` raises unless `type(value) is CleanText`. At the port, call `ensure_clean(text)` before embedding. The prefix comes from `EmbeddingConfig.query_prefix` or `doc_prefix` (project.py 56-84). Do not hard-code the Gemma prefixes in the adapter. Read them from the config in `brain_meta`.
**Imports:** relative only (`from ..core.secrets import ensure_clean`). `test_relative_imports.py` fails on `typedb_brain.` absolute imports.
**Network guard:** `test_structural.py` has `_NETWORK_MODULES` (urllib, http, socket, httpx, ...). Check whether it applies to `adapters/embedder` before importing fastembed, because model download touches the network. The download must be an explicit step and never on the recall path.
**No analog:** fastembed use. Follow RESEARCH.md. Embedding cache `.eval-cache/` needs a `.gitignore` entry.

### `cli/__init__.py`: `brain recall SLUG "query" [--trace]`
**Analog:** `_migrate` (lines 108-113) and the subparser block (lines 40-60).
```python
migrate_cmd = sub.add_parser("migrate", help="...")
migrate_cmd.add_argument("slug", type=parse_slug)
...
elif args.command == "migrate": _migrate(driver, args, naming)
```
Add:
```python
recall = sub.add_parser("recall", ...); recall.add_argument("slug", type=parse_slug)
recall.add_argument("query"); recall.add_argument("--trace", action="store_true")
```
The `main` dispatch has a final `else: _restore`, so insert a `recall` branch before the `else`, or the new command will run restore. Print JSON with `print(json.dumps(...))`. Errors flow through the existing `except (BrainError, SettingsError, ProvisionError)` and `except Exception` code-only handlers. Update the docstring `"""The brain command (D-06): init, migrate, export, restore."""` and `tests/unit/test_cli.py`.

### Tests
**Integration shape tests:** copy the `pytestmark = pytest.mark.integration` and `scratch` fixture usage (conftest 119-130). `scratch.define(schema)`, `scratch.write(q, rows)`, `scratch.read(q, rows)`. Use `repo`/`db` fixtures (conftest 156-166) for tests on the real schema, since they run `create_project_db` with `TEST_EMBEDDING` and prefix `test_`. The parity test needs a real-dim embedding config for the numpy comparison. `TEST_EMBEDDING` is small, so check its dim in conftest. The parity test fails on any missing row (set equality, not subset).
**Seeding:** `tests/populate.py::populate(repo, secret_filter, seed=11)`: deterministic RNG vectors via `_unit`, and notes added via `Repository` and `SecretFilter.clean`. Use the same approach for eval fixtures (`secret_filter` fixture is `SecretFilter(exact_values=tuple)`).
**Canary:** two databases via `create_project_db(driver, TEST_NAMING, slug, TEST_EMBEDDING)`. Use the `fresh_slug` fixture for cleanup. It deletes only `test_`-prefixed names.
**Structural tests:** `test_typeql_text_lives_only_in_queries_py` also scans `eval/`? No, it scans only `src/typedb_brain`. Keep eval TypeQL-free anyway and go through the engine.

### `eval/` (dev-only)
Top-level package, not shipped, not imported by the plugin. Check the `pyproject.toml` packaging (`[tool.hatch]` or similar) so that `eval` is excluded from the wheel and importable for `python -m eval.runner`. `tests/populate.py` is the closest analog for deterministic seeding. Stats use stdlib only. The heldout loader refuses without `--confirm-heldout` plus a hash match against `MANIFEST.json` (superseded by the 03-CONTEXT W4 amendment of 2026-12-14: in Phase 3 the loader takes the Python keyword `confirm=True`; `--confirm-heldout` belongs to the Phase 6 gate command). No code path runs heldout. Per the user's global rules, the heldout run is a single-use gate that needs user confirmation. Phase 3 never runs it.

## Shared Patterns

### Query safety
**Source:** `core/boundary.py` (`bindable_text`, `bindable_key`, `threshold_literal`) and `queries.py`.
Values only via `given_rows`. Concept names and query text go through `bindable_text`. The threshold is a validated literal. Apply to every recall query.

### Error and log hygiene
**Source:** `errors.py::error_code`; `repository.py` lines 54-66.
```python
except TypeDBDriverException as e:
    code = error_code(e)
...
log.warning("write failed code=%s", code)
```
Never log a driver message, query or note text. Apply to the read repo and the CLI.

### Gate before use
**Source:** `connection.py::open_project`. Version and embedding-config mismatch raise `SchemaMismatch` and `EmbeddingMismatch`. The recall engine opens a project through this gate. The floors and embedder id are stored with the embedder.

### Datetimes
**Source:** `adapters/typedb/values.py` (`UtcDatetime`, `utc_now`). Use for recency and staleness inputs and for anything bound as a datetime.

### Imports
Relative only inside `src/typedb_brain` (`from ...core.identifiers import ...`). Only `adapters/typedb` and `infra` import `typedb.*`.

## No Analog Found

| File | Role | Reason |
|---|---|---|
| `adapters/embedder/*` | adapter | No embedder or ML dependency exists yet; use RESEARCH.md |
| `core/recall.py` orchestration | service | No existing read-side service; compose from `open_project`, the read repo, rank, budget, and trace |
| Concept contains-leg query | query | No analog; needs its own regression test |

## Metadata

**Analog search scope:** `src/typedb_brain/**`, `tests/**`, repo root files.
**Files read:** about 12. 03-RESEARCH.md was not read (not requested in this pass; the planner should read it for fusion, trace Pattern 5 and S1 details).
**Not checked:** the exact enum members of `NoteKind` and whether `lifecycle.create_project_db` already loops over all migrations (check before the 0002 plan).
