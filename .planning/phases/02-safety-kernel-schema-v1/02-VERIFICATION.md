---
phase: 02-safety-kernel-schema-v1
verified: 2026-12-14T13:00:00Z
status: passed
score: 5/5 must-haves verified
covered_files:
  - ".planning/phases/02-safety-kernel-schema-v1/02-01-PLAN.md"
  - ".planning/phases/02-safety-kernel-schema-v1/02-01-SUMMARY.md"
  - ".planning/phases/02-safety-kernel-schema-v1/02-02-PLAN.md"
  - ".planning/phases/02-safety-kernel-schema-v1/02-02-SUMMARY.md"
  - ".planning/phases/02-safety-kernel-schema-v1/02-03-PLAN.md"
  - ".planning/phases/02-safety-kernel-schema-v1/02-03-SUMMARY.md"
  - ".planning/phases/02-safety-kernel-schema-v1/02-04-PLAN.md"
  - ".planning/phases/02-safety-kernel-schema-v1/02-04-SUMMARY.md"
  - ".planning/phases/02-safety-kernel-schema-v1/02-05-PLAN.md"
  - ".planning/phases/02-safety-kernel-schema-v1/02-05-SUMMARY.md"
  - ".planning/phases/02-safety-kernel-schema-v1/02-06-PLAN.md"
  - ".planning/phases/02-safety-kernel-schema-v1/02-06-SUMMARY.md"
  - "docs/runbooks/rc-bump.md"
  - "pyproject.toml"
  - "src/typedb_brain/adapters/typedb/connection.py"
  - "src/typedb_brain/adapters/typedb/errors.py"
  - "src/typedb_brain/adapters/typedb/export.py"
  - "src/typedb_brain/adapters/typedb/lifecycle.py"
  - "src/typedb_brain/adapters/typedb/migrate.py"
  - "src/typedb_brain/adapters/typedb/queries.py"
  - "src/typedb_brain/adapters/typedb/repository.py"
  - "src/typedb_brain/adapters/typedb/schema/0001_initial.tql"
  - "src/typedb_brain/adapters/typedb/values.py"
  - "src/typedb_brain/cli/__init__.py"
  - "src/typedb_brain/core/boundary.py"
  - "src/typedb_brain/core/identifiers.py"
  - "src/typedb_brain/core/project.py"
  - "src/typedb_brain/core/secrets.py"
  - "src/typedb_brain/infra/settings.py"
covered_digest: "v4:sha256:c409a2f083d80051bd5af6f596efb3a08c2c87ce28429c879a40d074868aea9c"
behavior_unverified: 0
overrides_applied: 0
---

# Phase 2: Safety Kernel & Schema v1 Verification Report

**Phase Goal:** Every write into a project database is safe by design. Secrets are filtered, values are bound and identifiers are allow-listed. Each project has its own database, and a versioned schema never overwrites knowledge.
**Verified:** 2026-12-14
**Status:** passed
**Re-verification:** Yes, regenerated after commit 02930c5 (lifecycle cleanup re-check, settings error text); previous result passed 5/5, no gaps

## Goal Achievement

### Observable Truths (ROADMAP Success Criteria)

| # | Truth | Status | Evidence |
|---|-------|--------|----------|
| 1 | `brain init <project>` creates `hermes_memory_<slug>` with schema v1 (note + 4 subtypes, concept, session, episode, mention, derivation, typed links incl. supersession newer/older, review, external_ref, HNSW embedding); `brain migrate` applies versioned migrations without wiping data; no other code path creates databases | VERIFIED | `schema/0001_initial.tql` defines every listed type (abstract `note`, 4 subtypes, `concept`, `session`, `episode`, `mention`, `derivation`, `review`, `retraction`, `note_link` family with `supports/refines/contradicts/related`, `supersession` with `newer`/`older`, `external_ref @card(0..)`, `embedding vector(N,"float32") @index(hnsw:cosine)`). `lifecycle.create_project_db` is the single creator (schema + brain_meta in one SCHEMA transaction, with concurrency arbitration). `grep` over `src/`, `scripts/` finds `databases.create` and `import_from_file` only in `lifecycle.py` (the test fixture in `tests/conftest.py` creates `test_` databases); `tests/unit/test_structural.py::test_only_lifecycle_creates_databases` enforces it. `migrate.migrate` applies versions > current in one schema tx each, re-checks the version under the lock, never undefines; `tests/integration/test_migrate.py` covers populated data kept, replay no-op, concurrent runners applying exactly once, newer-than-code refused. Console script `brain = typedb_brain.cli:main` in `pyproject.toml`. |
| 2 | Secret-filter corpus passes; real-format keys (incl. `sk-ant-`) and secrets split across turns never reach TypeDB, embedder input, extraction input or logs; filter error refuses the write (fail closed) | VERIFIED | Own probe: `sk-ant-` key masked in plain, newline-split and NUL-split text; `clean_window` masks a key split across two chunks in both parts; an egress layer that raises gives `FilterRefused`; `CleanText` cannot be constructed directly; `Repository` accepts only `CleanText` (`ensure_clean`). `tests/unit/test_secrets.py` (corpus, split, window, exact-value, bounded-time, over-limit refusal) passes. `tests/integration/test_safe_wire.py` wire-spies every query and bound value over the corpus, checks stored content, and asserts driver errors and `caplog` leak nothing (log only the leading `[CODE]`). Embedder and extraction do not exist yet; the choke point they must call (`ensure_clean`) is in place. See Notes on Phase 4 wiring. |
| 3 | Injection tests pass: quotes, backslashes, NUL, TypeQL payloads stored and read back through bound parameters; a database name, type label or link kind off the allow-list is rejected before any query | VERIFIED (NUL wording differs, see Notes) | `test_bound_params.py` and `test_safe_wire.py::test_hostile_text_round_trips_inertly` round-trip 12 hostile payloads (quotes, backslashes, an injection payload, `$x isa note`, braces/backticks, U+2028/2029, emoji) byte-exact and assert no `pwn` note exists. Only interpolations in `queries.py` are enum labels via `identifiers.label()` (rejects plain `str`), validated ints (`ref_count`, dim) and the embedding attribute from `SCHEMA_EMBEDDING_ATTRIBUTES`; `test_structural.py` forbids TypeQL text outside `queries.py` and allows only two mutating queries. `NamePolicy.db_name` / `parse_slug` use `fullmatch` and raise `ValueError` before any driver call. NUL: stripped from free text, rejected in keys (locked decision, Phase 1 F2), pinned by `test_nul_is_stripped_not_stored`. |
| 4 | History kept: UTC `valid_from`/`recorded_at`; supersession leaves older note intact and only `last_used_at` can change; `external_ref` stored never dereferenced; `brain_meta` records embedding model id, dim, prefix config and opening with mismatched embedding config or `schema_version` is refused | VERIFIED | `UtcDatetime` binds UTC regardless of process zone; `test_history.py` verifies the stored instant in four zones plus the DST fold hour, aware non-UTC input, supersession leaves the old note intact, `test_touch_is_the_only_change`. Note inserts are `match not {...}; insert` (immutable, idempotent); `TOUCH_LAST_USED` and `SET_SCHEMA_VERSION` are the only mutating queries (structural test). `external_ref` is an opaque string validated by `parse_external_ref`; nothing in `src/` performs a network call to dereference it. `brain_meta` holds `schema_version`, `embedding_attribute/model_id/dim/doc_prefix/query_prefix`; `connection.open_project` raises `SchemaMismatch` (both directions) and `EmbeddingMismatch` (naming the differing field), `ProjectMissing`, `NotInitialised`; `test_lifecycle.py` covers each. |
| 5 | Export (native + JSONL) and restore on a fresh server with identical counts; RC-bump runbook requires an export first | VERIFIED | `export.py` writes a 0700 directory with `manifest.json` (sha256 of files, per-type counts, server/driver version), native `data.typedb` + `schema.typeql`, and `data.jsonl`; `restore_project_db` checks every sha256 before creating anything, restores native through `import_from_file` or JSONL through `create_project_db` plus the repository (secret-filtered), then compares counts to the footer and manifest. I ran the rehearsal: `uv run pytest -m rehearsal` passed (two throwaway containers on free loopback ports, real `brain` script, init, export `--all`, native and JSONL restore on the second server with identical counts and vector ranking); no `brain-rehearsal-*` container remains. `docs/runbooks/rc-bump.md` puts `uv run brain export --all` at step 1, before any pin change and before `docker compose down`; `tests/unit/test_runbook.py` enforces the order. |

**Score:** 5/5 truths verified (0 present but behavior-unverified)

### Required Artifacts

| Artifact | Status | Details |
|----------|--------|---------|
| `core/secrets.py`, `core/identifiers.py`, `core/boundary.py`, `core/project.py` | VERIFIED | Substantive (508 / 75 / 44 / 84 lines), imported by the adapter layer, exercised by unit and integration tests. |
| `adapters/typedb/lifecycle.py`, `connection.py`, `migrate.py`, `queries.py`, `repository.py`, `export.py`, `values.py`, `errors.py` | VERIFIED | `verify.artifacts` passed for all six plans (22/22 declared artifacts exist and are substantive); relative imports checked by hand. |
| `adapters/typedb/schema/0001_initial.tql` | VERIFIED | Loaded by `queries.load_migrations` through `importlib.resources`; dimension slot filled once. |
| `cli/__init__.py` | VERIFIED | `init`, `migrate`, `export`, `restore`; driver errors print the code only. |
| `docs/runbooks/rc-bump.md`, `tests/rehearsal/test_fresh_server.py`, `tests/unit/test_runbook.py` | VERIFIED | See truth 5. |

### Key Link Verification

`gsd-tools verify.key-links` reported 1/23 verified. These are tool false negatives: the tool searches for the target's full path string, while the package uses relative imports only (enforced by `test_relative_imports.py`). Checked by hand instead:

| From | To | Status | Details |
|------|----|--------|---------|
| `repository.py` | `core/secrets.py`, `core/identifiers.py`, `values.py`, `connection.py` | WIRED | Imports `ensure_clean`, `label/parse_id/parse_external_ref`, `UtcDatetime`, `OpenProject` and uses them in every write method. |
| `queries.py` | `core/identifiers.py` | WIRED | `label()` for every interpolated type or link kind. |
| `lifecycle.py` | `queries.py`, `migrate.py`, `export.py`, `repository.py` | WIRED | Creator runs `initial_schema` + `INSERT_BRAIN_META`, then `migrate.migrate`; JSONL restore replays through `Repository`. |
| `cli/__init__.py` | `lifecycle.py`, `migrate.py`, `export.py` | WIRED | Each subcommand dispatches to its module; entry point in `pyproject.toml`. |
| `export.py` | `repository.py` | PARTIAL (by design) | `load_jsonl` receives the `Repository` as an argument from `lifecycle._restore_jsonl` instead of importing it; behavior is covered by the JSONL round-trip tests. |
| `tests/conftest.py` | `lifecycle.create_project_db` | WIRED | Fixture creates `test_` databases through the single creator. |

### Data-Flow Trace (Level 4)

Not applicable beyond the write path: there is no render layer. Write path traced: `SecretFilter.clean` -> `CleanText` -> `Repository.add_*` -> `given_rows` -> TypeDB, read back in integration tests.

### Behavioral Spot-Checks

| Behavior | Command | Result | Status |
|----------|---------|--------|--------|
| Unit suite | `uv run pytest -q` | 448 passed | PASS |
| Integration suite (shared server, `test_` databases only) | `uv run pytest --load-brain-env -m integration` | 160 passed, 1 xfailed (the strict #8061 canary, expected) | PASS |
| Fresh-server rehearsal | `uv run pytest -m rehearsal` | 1 passed; no `brain-rehearsal-*` container left | PASS |
| Lint | `uv run ruff check src tests` | All checks passed | PASS |
| Filter probe (own) | `sk-ant-` plain, newline-split, NUL-split, window-split; raising egress; forged `CleanText` | masked / masked / masked / both parts masked / `FilterRefused` / `TypeError` | PASS |

### Probe Execution

No `probe-*.sh` scripts declared or present for this phase. SKIPPED.

### Requirements Coverage

Every requirement ID in the PLAN frontmatter was cross-referenced against `.planning/REQUIREMENTS.md`; the ten IDs in the ROADMAP match the union of the plans' IDs, and none is orphaned.

| Requirement | Source Plan(s) | Description | Status | Evidence |
|-------------|---------------|-------------|--------|----------|
| SAFE-01 | 02-01, 02-04 | Secret filter, one choke point, fail closed, corpus | SATISFIED | `secrets.py`, `test_secrets.py`, `test_safe_wire.py` |
| SAFE-02 | 02-01, 02-04 | Bound parameters, allow-listed identifiers | SATISFIED | `queries.py`, `identifiers.py`, structural and bound-param tests |
| ISOL-01 | 02-02, 02-03 | Own database per project, created only by `brain init` | SATISFIED | `lifecycle.py` sole creator; structural test |
| STOR-01 | 02-02 | Schema v1 types | SATISFIED | `0001_initial.tql`, `test_lifecycle.py` schema tests |
| STOR-02 | 02-04 | UTC `valid_from`/`recorded_at`; `last_used_at` only mutable | SATISFIED | `values.py`, `test_history.py`, structural mutation test |
| STOR-03 | 02-02, 02-04 | Typed links, supersession newer/older, nothing overwritten | SATISFIED | schema + `test_history.py` |
| STOR-04 | 02-02 | Vector embedding with HNSW cosine; config in `brain_meta`; mismatch refused | SATISFIED | schema, `connection.open_project`, `test_vectors.py`, `test_lifecycle.py` |
| STOR-05 | 02-02, 02-04 | `external_ref` stored, never dereferenced | SATISFIED | schema (`@card(0..)`), `parse_external_ref`, no network code in `src/` |
| STOR-06 | 02-02, 02-03 | Versioned migration runner; schema-version check | SATISFIED | `migrate.py`, `test_migrate.py` (the plugin-side "stays inert" check belongs to Phase 4; the gate it will use exists) |
| INFR-03 | 02-05, 02-06 | Export native + JSONL, restore on fresh server, RC-bump runbook | SATISFIED | `export.py`, rehearsal, `rc-bump.md` |

REQUIREMENTS.md still shows these ten as `[ ]` / `Pending`; the orchestrator should tick them on phase completion.

### Anti-Patterns Found

None blocking. `grep` for TBD/FIXME/XXX in `src`, `tests` and `docs` finds nothing. The only `xfail` is the intentional strict upstream canary (#8061). Documented known limits (02-REVIEW-FIX.md): prose "the password is <letters only>" and a bearer token under 24 characters directly followed by a second keyword are accepted false negatives, logged under the triage policy. Residuals recorded in 02-REVIEW-DISPOSITION.md: WR-04 (an init that cannot prove it created the database leaves it; rerun gets `ProjectExists` until deleted) and WR-05 (non-editable install needs `pin_file=`; no CLI flag).

### Human Verification Required

None.

### Re-verification after commit 02930c5

- **`lifecycle.create_project_db` cleanup (T-02-15, criteria 1 and 2/ISOL-01):** before deleting a database after a failed init, the code now opens a READ transaction and re-reads `brain_meta`. If a concurrent init completed it, the database is left in place and `InitFailed` is raised. The `except InitFailed: raise` clause keeps that exit from being rewrapped as a failed cleanup. A failed re-read falls into the existing "removing it failed" path, which also leaves the database, so every error path errs toward keeping data. Still the single creator; the structural test passes. Residual (accepted as AR-04 in 02-SECURITY.md): a sub-millisecond window between the check and the delete. The new branch has no dedicated test; the existing concurrent-init and failed-cleanup tests still pass.
- **`infra/settings.py`:** the not-loopback error no longer echoes the address (a malformed `user:pw@host` value can carry a password); `_host` removed; the loopback check is unchanged. A regression test was added in `tests/unit/test_provision.py`. This tightens SAFE-01's no-secret-in-output intent and does not affect the five criteria.
- Re-run: `uv run pytest -q` 448 passed; `uv run pytest --load-brain-env -m integration` 160 passed, 1 xfailed (the #8061 canary); `ruff` clean. Rehearsal not re-run (as instructed); no container left.
- `02-SECURITY.md` exists: `threats_open: 0`, 31 threats, T-02-15 closed with accepted residual AR-04.

### Notes for the user

1. **ROADMAP criterion 3 wording ("NUL ... byte-exact").** The code strips NUL from free text and rejects it in keys, per the locked decision (CONTEXT "Decided autonomously [NUL]", Phase 1 F2: the driver silently truncates at NUL). Judged against the locked decision: met. The ROADMAP sentence should be reworded, for example "NUL is stripped from free text and rejected in keys; everything else is byte-exact".
2. **Split-key coverage depends on Phase 4.** `clean()` on one isolated turn cannot see a key whose halves arrive in separate calls (my probe: a fragment of under 20 body characters with words in between passes a single `clean()`). `clean_window` / `redact_window` masks it, and the corpus proves it, but Phase 4's `sync_turn` must pass a rolling tail (already recorded in CONTEXT "Specific Ideas"). Likewise Phase 3's embedder and Phase 5's extractor must call `ensure_clean` on their input.
3. `gsd-tools verify.key-links` cannot follow relative imports and reports 1/23; this is a tool limit, not a wiring gap.

---

_Verified: 2026-12-14_
_Verifier: Claude (gsd-verifier)_
