---
last_mapped_commit: 78cc0b68496b20383c02efcb9c7be8a368dfcc48
last_mapped_at: 2026-12-16
---
# Testing Patterns

**Analysis Date:** 2026-12-16

## Test Framework

**Runner:**
- pytest 9.2.0 (dev dependency in `[dependency-groups] dev`, `pyproject.toml`)
- Config: `[tool.pytest.ini_options]` in `pyproject.toml`
- `testpaths = ["tests"]`, `pythonpath = ["."]`

**Assertion Library:**
- Plain `assert` statements; `pytest.raises` for exceptions; `pytest.approx` is available but rarely used (16 `pytest.raises` uses, 0 `approx` in `tests/`)

**Default selection (important):**
`addopts` in `pyproject.toml` deselects every heavy tier by default:
```
-m 'not integration and not rehearsal and not model and not hermes and not hermes_e2e and not slow'
```
A bare `uv run pytest` therefore runs only the unit tier, plus any test with no marker.

**Markers (registered in `pyproject.toml`):**

| Marker | Needs | Command |
|--------|-------|---------|
| (none) | Nothing: pure unit tests | `uv run pytest` |
| `model` | Embedding model in local cache | `uv run python -m eval.models fetch`, then `uv run pytest -m model` |
| `integration` | Live TypeDB server on 127.0.0.1 | `scripts/brain-up`, then `uv run --env-file .env pytest -m integration` |
| `rehearsal` | Docker (throwaway TypeDB containers on free loopback ports) | `uv run pytest -m rehearsal` |
| `hermes` | Pinned Hermes checkout | `scripts/hermes-ref-up`, then `uv run pytest -m hermes` |
| `hermes_e2e` | Hermes venv, brain server, cached model | `scripts/hermes-ref-up --venv && uv run pytest --load-brain-env -m hermes_e2e` |
| `slow` | Live server, 15-25 minutes | `uv run pytest --load-brain-env -m "integration and slow"` |

**Run commands:**
```bash
uv run pytest                                  # Unit tier (default, no services)
uv run --env-file .env pytest -m integration   # Live TypeDB tier
uv run pytest -m rehearsal                     # Docker-backed fresh-server tier
uv run pytest -m hermes                        # Hermes contract tier
uv run ruff check . && uv run ruff format --check .   # Lint + format
```

**Do not run as routine verification:**
- `eval/heldout` and `eval/heldout_gate.py` are a single-use gate. Only the user confirms and runs it. Unit tests about the gate (`tests/unit/test_eval_heldout_gate.py`) use `tmp_path` copies and do not execute the real heldout set.

## Test File Organization

**Location:**
- Separate tree: all tests live under `tests/`, not co-located with source.
- Tiers are subdirectories: `tests/unit/` (default), `tests/integration/` (live TypeDB), `tests/rehearsal/` (Docker), `tests/hermes_contract/`, `tests/hermes_e2e/`.
- `tests/hermes_e2e/conftest.py` tags every collected test in its directory with `pytest.mark.hermes_e2e` via `pytest_collection_modifyitems`.

**Naming:**
- `test_<area>.py`: `tests/unit/test_rank.py`, `tests/unit/test_recall_engine.py`
- Eval tests are prefixed `test_eval_`: `tests/unit/test_eval_metrics.py`, `tests/unit/test_eval_heldout.py`
- Integration tests by behaviour: `tests/integration/test_transactions.py`, `tests/integration/test_incident_purge.py`

**Structure:**
```
tests/
├── conftest.py              # session settings/driver, scratch DB, repo/db fixtures
├── fake_*.py                # in-memory doubles (embedder, graph, LLM)
├── secret_corpus.py         # shared secret strings (must not appear in output)
├── unit/                    # default tier, no services
├── integration/             # needs live TypeDB, error (not skip) when absent
├── rehearsal/               # Docker containers
├── hermes_contract/         # Hermes MemoryProvider ABC contract
└── hermes_e2e/              # real agent, fixture LLM
```

## Test Structure

**Suite Organization:**
Flat module-level `test_` functions with `@pytest.mark.parametrize`. Classes are not used (0 `class Test*` in `tests/`).

```python
# tests/unit/test_identifiers.py
@pytest.mark.parametrize("ok", ["n1", "20261214_123456_abc", "note:abc-1.2"])
def test_parse_id_accepts_strict_shapes(ok):
    assert parse_id(ok) == ok

@pytest.mark.parametrize(
    "bad",
    ["supports", "supports; delete $n isa note;", NoteKind.PROJECT_FACT, None, 1],
)
def test_label_rejects_anything_but_a_member_of_the_expected_enum(bad):
    with pytest.raises(TypeError):
        label(bad, LinkKind)
```

**Patterns:**
- Parametrize with adversarial inputs (injection strings, wrong types) rather than one happy-path case.
- Module docstring states what the file guarantees (e.g. `"""Closed allow-lists and strict id shapes: nothing else may reach query text (SAFE-02)."""`).
- Structural tests read source via `ast` and `Path.read_text()` and assert on offender lists, e.g. `tests/unit/test_structural.py`. Each asserts `offenders == []` and a non-vacuity check (`assert "databases.create" in (_PKG / _LIFECYCLE).read_text()`).
- Setup: `tmp_path` (382 uses) for files; `monkeypatch` for env and module attributes (about 30 files).

**Setup and teardown:**
- Session scope for expensive shared resources: `settings`, `driver` in `tests/conftest.py`
- Function scope with `yield` for per-test cleanup: `scratch`, `fresh_slug` in `tests/conftest.py`. Databases are named `test_<uuid>` and deleted in `finally`.
- Do not sweep existing databases; a concurrent run may own them (comment in `tests/conftest.py`).

## Fixtures (shared, `tests/conftest.py`)

| Fixture | Scope | Provides |
|---------|-------|----------|
| `settings` | session | `Settings.from_env()`; fails (not skips) with a start hint |
| `driver` | session | Connected TypeDB driver, timeout 20 s |
| `scratch` | function | `Scratch` on a fresh `test_<uuid>` database |
| `fresh_slug` | function | Unique project slug; its DB is dropped afterwards |
| `project_slug` | function | Slug with schema v1 and `TEST_EMBEDDING` |
| `secret_filter` | function | `SecretFilter(exact_values=tuple)`: local layer only, no environment values |
| `repo` | function | `Repository` bound to `project_slug` |
| `db` | function | Raw `Scratch` on the project database |

Tier-specific fixtures: `tests/hermes_contract/conftest.py` (`hermes_src`, `scratch_home`, `plugin_home`, `make`), `tests/hermes_e2e/conftest.py` (`hermes_venv_python`, `gemma`, `e2e_project`, `make_home`, `agent_run`, `llm`, `forwarder`).

**Command-line option:** `--load-brain-env` (defined in `tests/conftest.py`) loads `TYPEDB_BRAIN_*` from the repo-root env file. Tests never read `.env` contents into output.

## Mocking

**Framework:** no `unittest.mock`/`MagicMock` in practice (1 file). Use hand-written fakes plus `monkeypatch`.

**Fakes (preferred):**
- `tests/fake_embedder.py` — `FakeEmbedder(config, ready=True)`. Deterministic vectors seeded by `sha256(text)`; prefixes ignored on purpose so identical text has cosine 1.0. Raises `EmbedderNotReady` when not loaded.
- `tests/fake_graph.py` — `FakeGraph`, an in-memory `GraphPort` with `Repository` status semantics. Failure injection knobs are attributes: `read_error`, `touch_error`.
- `tests/fake_llm.py` — fixture LLM for extraction and agent runs.

```python
# tests/fake_graph.py: failure injection via attribute knob
self.read_error: Exception | None = None  # knob: raised by every read
```

**Patterns:**
```python
def test_x(monkeypatch, tmp_path):
    monkeypatch.setenv("TYPEDB_BRAIN_ADDRESS", "127.0.0.1:1760")   # env: monkeypatch, never os.environ
    monkeypatch.setattr(module, "function_name", fake)             # module attribute swap
```

**What to Mock:**
- Embedding model (use `FakeEmbedder`; the real model is `@pytest.mark.model`)
- LLM calls (use `tests/fake_llm.py`)
- Graph in unit tests (use `FakeGraph`); real graph only in `integration`
- Hermes internals in `hermes_e2e` run via a fixture LLM, not a live provider

**What NOT to Mock:**
- The secret filter in tests that prove redaction: use real `SecretFilter` with `secret_corpus.py` strings
- TypeDB behaviour in `integration`: TypeQL semantics (negation, vectors, `given`) are only trusted against a live server. `tests/integration/test_negation_shapes.py` and `test_vectors.py` exist for this.

## Fixtures and Factories

**Test Data:**
- `tests/secret_corpus.py` — constants such as `ANT` used across unit and integration tests. Secret-shaped values in test data are fake; never paste real keys.
- `tests/fence_corpus.py`, `tests/past_filter.py` — data for filter/fence edge cases
- `tests/populate.py` — bulk note generation for integration and volume tests
- `tests/data/eval_sample.jsonl` — sample evaluation data
- `tests/conftest.py` `TEST_EMBEDDING = EmbeddingConfig(model_id="test/fake-8", dim=8, doc_prefix="d: ", query_prefix="q: ")` — 8-dimension fake config, so tests never need the 768-dim model

**Location:**
- Shared constants and fakes: `tests/` top level
- Per-tier fixtures: that tier's `conftest.py`

## Coverage

**Requirements:** None enforced. No `pytest-cov` in the dev group and no `fail_under` setting.

**View Coverage:** not configured. Add `pytest-cov` to dev dependencies if coverage numbers are needed.

## Test Types

**Unit Tests (`tests/unit/`, about 50 files):**
- Pure logic: identifiers, secrets, rank, recall engine, extraction schema/window/worker, budget, breaker, spool, CLI parsing
- Repository guard tests run without a server (`tests/unit/test_repository_guards.py`)
- Source-rule tests (`test_structural.py`, `test_relative_imports.py`, `test_plugin_manifest.py`, `test_readme.py`)
- Eval logic tests (`test_eval_*.py`); the heldout gate is tested with copies only

**Integration Tests (`tests/integration/`, about 35 files):**
- Live TypeDB via `driver` and `scratch`. The tests error rather than skip when the server is absent (see the module docstring in `tests/conftest.py`).
- Covers writes, transactions, vectors, recall shapes, purge/restore, export, migrations, CLI end-to-end, server behaviour, volume.
- `tests/integration/test_volume.py` is marked `slow` (1k/10k/50k notes).

**Rehearsal (`tests/rehearsal/`):** fresh Docker TypeDB container on free loopback ports; `tests/tcp_forwarder.py` helps port routing.

**Hermes contract (`tests/hermes_contract/`):** tests against the pinned Hermes `MemoryProvider` ABC via `tests/hermes_ref.py` (path to the Hermes checkout).

**Hermes E2E (`tests/hermes_e2e/`):** real agent run; `drive_agent.py`, `drive_llm.py`, `fixture_llm.py` drive it.

**E2E Tests:** Covered by `hermes_e2e`, not a separate browser/UI framework.

**Expected failures:**
- `@pytest.mark.xfail(strict=True, raises=AssertionError, reason=...)` in `tests/integration/test_negation_shapes.py` tracks upstream TypeDB issue #8061. XPASS means the upstream bug is fixed and the policy must be re-evaluated. Keep `strict=True`.

## Common Patterns

**Async Testing:** Not applicable. No `pytest-asyncio`; the package is synchronous and uses threads and a worker queue (`src/typedb_brain/extraction/worker.py`).

**Error Testing:**
```python
@pytest.mark.parametrize("bad", [...])
def test_rejects_...(bad):
    with pytest.raises(TypeError):
        function(bad)
```
Assert the exception type; check that error messages contain no input text when secrets are involved.

**Source-structure checks:**
```python
offenders = [f"{rel}:{n}" for rel, text in _sources() if ... ]
assert offenders == []
assert "<expected marker>" in (...).read_text()  # not vacuous
```

**Time and IDs:** Use fixed datetimes in fixtures (`datetime(..., tzinfo=UTC)`) and generated IDs with `uuid.uuid4().hex` for database and slug names.

## Adding New Tests

1. Pure logic: add `tests/unit/test_<area>.py`, use `FakeGraph`/`FakeEmbedder`, no marker.
2. Needs real TypeQL semantics: add to `tests/integration/` with `pytestmark = pytest.mark.integration` or the decorator form, and use `scratch`/`repo`.
3. Secret handling: parametrize over `tests/secret_corpus.py` and assert the full secret string is absent from stored and embedded text.
4. New rule about package layout: add an `ast`-based check to `tests/unit/test_structural.py` with a non-vacuity assert.
5. Run the default tier before committing: `uv run pytest` and `uv run ruff check .`

---

*Testing analysis: 2026-12-16*
