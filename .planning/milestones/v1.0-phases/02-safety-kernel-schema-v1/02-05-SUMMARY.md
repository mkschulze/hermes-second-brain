---
phase: 02-safety-kernel-schema-v1
plan: 05
subsystem: typedb-export-restore
tags: [export, restore, jsonl, manifest, sha256, umask, secret-filter-on-import]
requires:
  - phase: 02-02
    provides: lifecycle.create_project_db, inspect_project/open_project gate, UtcDatetime, test fixtures
  - phase: 02-03
    provides: brain CLI (init, migrate), single-source settings
  - phase: 02-04
    provides: Repository write path, SecretFilter choke point
provides:
  - "adapters.typedb.export: DEFAULT_EXPORT_ROOT, MANIFEST_FORMAT, JSONL_FORMAT, NATIVE_FILES, count_instances, export_project, read_manifest, read_jsonl_header, load_jsonl"
  - "adapters.typedb.lifecycle.restore_project_db(driver, naming, slug, export_dir, *, fmt, secret_filter)"
  - "adapters.typedb.queries: COUNTED_TYPES, count_query, count_owned, EXPORT_* and export_derivations/export_links"
  - "adapters.typedb.values.parse_server_datetime; errors.RestoreFailed"
  - "brain export SLUG | --all [--out DIR]; brain restore SLUG --from DIR [--format native|jsonl]"
  - "tests/populate.py: populate(repo, secret_filter, *, seed=11)"
affects: [02-06-rehearsal-and-runbook, phase-6-purge, phase-6-audit-secrets]
tech-stack:
  added: []
  patterns: ["umask 0o077 + exclusive mkdir(0o700) + open('x')", "sha256 of every file checked before anything is created", "JSONL replay through the repository, not through the native importer", "one READ transaction for JSONL records, footer counts and manifest counts"]
key-files:
  created:
    - src/typedb_brain/adapters/typedb/export.py
    - tests/populate.py
    - tests/integration/test_export_restore.py
  modified:
    - src/typedb_brain/adapters/typedb/lifecycle.py
    - src/typedb_brain/adapters/typedb/queries.py
    - src/typedb_brain/adapters/typedb/errors.py
    - src/typedb_brain/adapters/typedb/values.py
    - src/typedb_brain/cli/__init__.py
key-decisions:
  - "A manifest that omits a file the chosen format needs is refused (RestoreFailed), so dropping a hash entry cannot smuggle in an unchecked file"
  - "A native restore validates the manifest's embedding attribute shape before the database exists; count mismatches leave the database in place for inspection (never deleted)"
  - "JSONL uses one fixed key 'embedding' whatever the project's embedding attribute is called; the header carries the real attribute"
  - "JSONL records are flat except note (kind + attrs); within a record type they are sorted, so the same data yields the same file"
patterns-established:
  - "Round-trip proof by comparing a re-export of the restored project to the source export line by line (header excluded)"
duration: n/a
completed: 2026-12-14
status: complete
commits: 2
plan_head_before: dc59b32cb39f7c53dd2110cbb53598594e8f9d6b
plan_head_after: 0a8a18d185cf538e2e6286243b0d4dc70358cae2
actuals:
  tokens: 40000
  tasks: 2
  commits: 2
---

# Phase 2 Plan 05: Export and restore Summary

Every project database now exports into a private, checksummed directory (native zstd snapshot, JSONL copy, manifest) and restores under any slug, natively or by replaying the JSONL through the repository, with identical per-type counts and identical similarity ranking.

## What was built

- `export.py`: `export_project` creates `<db_name>-<UTC microseconds>` exclusively (0700) under umask 0o077, writes `schema.typeql` and `data.typedb` (zstd) via the driver, then `data.jsonl` and `manifest.json` (both opened `"x"`). Everything is 0600. The default root is `~/.local/share/typedb-brain/exports`. `read_manifest` recomputes every sha256 and refuses missing, renamed or modified files naming the file only.
- `lifecycle.restore_project_db`: the second (and last) way a database is created. Native: sha256 check, `import_from_file` with the schema as a string, per-type count comparison against the manifest, `inspect_project` confirms `brain_meta`. JSONL: header `schema_version` must equal this code's, the project is created through `create_project_db`, records replay through `Repository` with the original `recorded_at`/`valid_from`/`decided_at`/`retracted_at`, and counts must equal the footer. Existing database: `ProjectExists` before any file is read for import. Nothing is ever deleted.
- `queries.py`: `COUNTED_TYPES` (15 types plus the note attribute pairs), `count_query` (`isa!` over a bound variable, `reduce $total = count($x)`), `count_owned`, and the export fetch queries (links and derivations one query per kind, so no new `not {}` shape).
- CLI: `brain export` (slug or `--all`, `--out`) and `brain restore` (`--from`, `--format`), with explicit dispatch in `main`; `--env-file` stays global. The cli module does not import `typedb.driver`.
- `tests/populate.py` and `tests/integration/test_export_restore.py` (26 tests).

## Verification

- `uv run pytest`: 354 passed (unit incl. structural; `import_from_file` and `databases.create` still only in lifecycle.py).
- `uv run pytest --load-brain-env -m integration tests/integration/test_export_restore.py`: 26 passed, 0 skipped.
- `uv run ruff check .` and `uv run ruff format --check .` clean.
- Native and JSONL round trips: same per-type counts, same ids and order for a cosine search over 24 vectors (threshold -1.0, limit 10) with scores within 1e-9; the JSONL re-export of the restored project is line-for-line equal to the source export (only the header's project differs).

## Export sizes and counts (populated test project, dim 8)

| File | Bytes |
|------|-------|
| data.typedb (zstd) | 8634 |
| data.jsonl | 18943 |
| schema.typeql | 3571 |
| manifest.json | 1371 |

Counts: user_preference 7, project_fact 6, architectural_rule 6, learned_workflow 6, concept 5, session 2, episode 4, brain_meta 1, session_episode 4, mention 10, derivation 12, review 2, retraction 1, supports 1, refines 1, contradicts 1, related 1, supersession 3; note.embedding 24, note.external_ref 12, note.last_used_at 5.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 2 - Missing critical check] Manifest could omit a needed file**
- **Found during:** Task 1
- **Issue:** `read_manifest` only hashes files the manifest lists; a manifest without `data.typedb` would let an unchecked file through.
- **Fix:** `restore_project_db` refuses when the manifest does not list the files the chosen format needs; a test covers it.
- **Files modified:** lifecycle.py, tests/integration/test_export_restore.py
- **Commit:** 063b729

**2. [Rule 1 - Bug in own test] Similarity threshold 0.0 returned 9 of 24 notes**
- **Fix:** the ranking test uses threshold -1.0 so the limit of 10 is what truncates.
- **Commit:** 063b729

### Other notes

- The plan's behaviour list had no test for `--all`; one was added using a unique `test_<hex>_` NamePolicy so it exports only its own two projects and never touches other `test_` databases on the shared server.
- Task 1 holds the retrieval-side pieces for Task 2 only where they share a file: the export fetch queries sit in queries.py from the Task 1 commit, `parse_server_datetime` and the JSONL writer/loader came with Task 2.
- Tests and implementation were committed together per task (conftest-style imports would otherwise break collection), not as separate RED/GREEN commits.
- A JSONL restore that fails midway (a crafted record, a count mismatch) leaves the partly filled database in place, by design: a person inspects it, the code never deletes. Refused-before-create cases (sha256, schema_version, unknown format, existing project) create nothing.
- The Bash guard in this environment rejects some multi-line `python3 -` heredocs as "too complex"; edits were made with the Edit tool instead. No effect on the result.

## Known Stubs

None.

## Threat Flags

None beyond the plan's register. Exports are plaintext copies of the memory (T-02-28, transferred to Phase 6 purge/audit): 0700/0600, outside the repo by default. The manifest itself is not checksummed (it holds the hashes); a person who can rewrite the export directory can rewrite both, which is outside what a local checksum can defend.

## Self-Check: PASSED

Files present: export.py, tests/populate.py, tests/integration/test_export_restore.py, lifecycle.py, queries.py, errors.py, values.py, cli/__init__.py. Commits 063b729 and 0a8a18d are ancestors of HEAD.
