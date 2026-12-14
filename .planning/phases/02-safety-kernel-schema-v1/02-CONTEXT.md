# Phase 2: Safety Kernel & Schema v1 - Context

**Gathered:** 2026-12-14
**Status:** Ready for planning

<domain>
## Phase Boundary

Every write into a project database is safe by design: secrets are filtered at one choke point (fail closed), conversation text and vectors are bound (`given_rows`), and identifiers (database names, type labels, link kinds) come from allow-lists. Each project has its own database `hermes_memory_<slug>`, created only by `brain init` (and `brain restore`, through the same single creator module). Schema v1 is applied as versioned migration `0001`; `brain migrate` applies later migrations without wiping data. Notes keep bitemporal history; only `last_used_at` mutates. `brain_meta` records the embedding config and `schema_version`, and opening a mismatched database is refused. Export (native + JSONL + manifest) and restore on a fresh server with identical counts, plus an RC-bump runbook that requires an export first. No recall engine, embedder, Hermes plugin, extraction or review UX in this phase; schema room only for retraction (operation in Phase 5) and purge (Phase 6).

</domain>

<decisions>
## Implementation Decisions

### Schema v1
- A note has at most one review decision (`plays review:note @card(0..1)`); a later change of mind is a new note that supersedes the old one, so history stays in the graph — **Reversibility:** costly — persisted in every project database; relaxing the cardinality later is a migration plus a change to the review UX contract in Phase 5
- The `retraction` relation is part of schema v1 now (`plays retraction:note @card(0..1)`); the retract operation itself ships in Phase 5 — **Reversibility:** costly — persisted schema in every project database; removal would need a migration
- Raw turn text lives in its own `transcript` attribute on `episode`, separate from note `content`, so identical note and turn text never share one attribute node — **Reversibility:** costly — persisted schema; matters for retraction (Phase 5) and purge (Phase 6), which redact one without the other

### Secret filter (SAFE-01)
- Tighter matching over fail-closed bias for ambiguous text: a suspected key body must contain a digit or symbol (the squashed split-key pass included), so benign hyphenated prose such as 'pa-ra-graph and pa-th-finder' is not masked; the corpus keeps a documented list of accepted false negatives (oddly shaped real keys) to extend as new formats appear
- Amendment 2026-12-14 (code review WR-01, user decision): tighter matching applies to ambiguous text only (prefix keys such as pa-/sk-, split-key squash pass, prose 'the password is ...'); an EXPLICIT assignment after a secret keyword with `=` or `:` (password, secret, token, api key, ...) masks any value of 8+ characters, letters-only included (e.g. `password: correcthorsebatterystaple`)
- Credentials only: the filter does not mask personal identifiers (German tax ID / Steuer-ID, IBAN); they may be stored and recalled in the project database

### CLI and database lifecycle
- The command is `brain` with subcommands `init`, `migrate`, `export`, `restore` (`[project.scripts] brain = "typedb_brain.cli:main"`) — **Reversibility:** costly — user-facing command named in ROADMAP, docs, runbooks and TaxOn's later integration plan
- Only `lifecycle.py` creates databases, covering both `init` and `restore`; a structural test asserts no other file references `databases.create` or `import_from_file`; restore applies the same naming policy — **Reversibility:** costly — ISOL-01 contract that Phase 4 (plugin never creates databases) relies on
- Project slugs match `^[a-z][a-z0-9_]{0,47}$` via `re.fullmatch` (a trailing newline cannot pass), giving database names `hermes_memory_<slug>` — **Reversibility:** one-way — slugs become permanent database names; loosening later is possible, tightening would orphan existing databases

### Decided autonomously
- [Writes] Q: "Idempotent write pattern" → Selected: "match not {...}; insert for anything carrying attributes; put only for concepts and attribute-less relations (put with a different recorded_at on retry inserts a duplicate, research P2-F3..F7)" — query text lives in one module
- [Writes] Q: "Timestamps" → Selected: "UtcDatetime wrapper; the driver's Datetime shifts stored times by the local UTC offset (research P2-F1/F2), verified in 4 time zones incl. the DST fold hour" — one helper
- [Secrets] Q: "Filter layer order" → Selected: "local layer first and primary; Hermes redact_for_egress second when importable; local layer alone when it is not (Hermes' head/tail masking destroys the split-key shape the local layer needs)" — filter internals
- [Secrets] Q: "Choke point" → Selected: "one CleanText type; the repository accepts nothing else; forgery rejected at runtime" — one type plus a structural test
- [Logs] Q: "Driver errors in logs" → Selected: "log only the leading [CODE], never str(e) or exc_info; driver errors echo keys, values and whole queries" — one logging helper
- [Lifecycle] Q: "Re-init of an existing database" → Selected: "refused; the gate also refuses a missing database without creating it" — one check
- [Migrations] Q: "How to prove the runner" → Selected: "a test-only migration 0002 (additive attribute plus fun) applied to a populated database; real recall policy functions ship in Phase 3 as their own migration" — test fixture
- [Export] Q: "RC-bump enforcement" → Selected: "docs/runbooks/rc-bump.md plus manifest.json (server and driver version, image digest, per-type counts, sha256 of files); no brain-up guard yet" — docs and one file
- [NUL] Q: "Success criterion 3 says NUL is read back byte-exact" → Selected: "assert the Phase 1 behaviour instead: NUL stripped from free text, rejected in keys (the driver truncates at NUL, Phase 1 F2); flag the wording at verification" — already locked in Phase 1

### Claude's Discretion
- Exact module split (research's recommended structure is the starting point), query text, JSONL record layout, error-code taxonomy, CLI flags beyond the four subcommands, default export directory (outside the repo, 0700 directory, 0600 files) and the default embedding config constant (research A3: google/embeddinggemma-300m, 768, with its doc/query prefixes; dimension is a validated template slot).

</decisions>

<code_context>
## Existing Code Insights

### Reusable Assets
- `typedb_brain.core.boundary`: `bindable_text` (strips NUL, rejects lone surrogates), `bindable_key` (rejects NUL and surrogates), `threshold_literal`
- `typedb_brain.infra.settings`: `Settings` (password repr=False; `from_env` rejects non-loopback addresses), `connect`
- `typedb_brain.infra.provision.read_env_file` (strict dotenv-compatible parser) and `pins.check`
- `tests/conftest.py`: scratch-database fixtures (`test_` + uuid4 hex, prefix asserted before create and delete), `--load-brain-env` option, error-not-skip when the server is unreachable
- `docs/driver-facts.md`: F1-F24, including REP257 (threshold and limit are not bindable), STC2 retryable vs CNT9, `databases.create` on an existing name returns None, missing database raises SRV3

### Established Patterns
- Relative imports only inside `src/typedb_brain` (enforced by `tests/unit/test_relative_imports.py`)
- TDD: failing test committed first, then the implementation
- Unit tests run without Docker; integration tests carry `@pytest.mark.integration` and run with `uv run pytest --load-brain-env -m integration`
- Errors never echo secret values (name the line or field, not the value)

### Integration Points
- New `src/typedb_brain/adapters/typedb/` (the only package that imports `typedb.driver`), `core/secrets.py`, `core/identifiers.py`, `core/project.py`, `cli/`
- Schema file `adapters/typedb/schema/0001_initial.tql` as package data (check `uv build` + `importlib.resources`)
- `pyproject.toml` gains the `brain` console script

</code_context>

<specifics>
## Specific Ideas

- Hermes' `redact_for_egress` misses Voyage `pa-`, Atlas `al-`, prose passwords and every key split across two chunks (research): the local layer is the real gate.
- Phase 4 (`sync_turn`) must pass a rolling tail to `redact_window`; Phase 2 provides the primitive and the corpus only.

</specifics>

<deferred>
## Deferred Ideas

- PII masking (Steuer-ID, IBAN): not in Phase 2 by user decision; revisit if TaxOn needs it
- Optional `brain-up` guard that refuses an image-digest change without a matching export manifest
- (done 2026-12-14, aebf75e) Loopback guard moved into `Settings.__post_init__`: every Settings construction rejects non-loopback hosts

</deferred>
