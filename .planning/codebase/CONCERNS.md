---
last_mapped_commit: 78cc0b68496b20383c02efcb9c7be8a368dfcc48
last_mapped_at: 2026-12-16
---
# Codebase Concerns

**Analysis Date:** 2026-12-16

## Tech Debt

**Pinned TypeDB RC stack (vectors exist only on an RC):**
- Issue: The server is pinned to `typedb/typedb:3.16.0-rc1` (digest in `docker-compose.yml`) and the driver to `typedb-driver==3.16.0rc0` (`pyproject.toml`). There is no `3.16.0rc1` driver on PyPI. Vector storage and `cosine_similarity_search` exist only in this RC line; `.planning/STATE.md` records that vectors live on unmerged upstream PR #8014.
- Files: `docker-compose.yml`, `pyproject.toml`, `src/typedb_brain/infra/pins.py`, `docs/driver-facts.md`, `docs/runbooks/rc-bump.md`
- Impact: A server RC bump, a GA release, or a storage-format change can break schema, vector insert, or recall. The database format is not guaranteed stable before GA, so an in-place upgrade of an RC data volume is not safe.
- Fix approach: Run the driver-facts suite and export before every bump (`docs/runbooks/rc-bump.md`). `infra/pins.py` already fails with `PinMismatch` on driver or server drift. Keep that check on in every integration run. Plan a driver move to the matching rc1 or GA as soon as it is published.

**Schema v3 migration is a manual deploy step:**
- Issue: Existing project databases must be exported and then migrated with `brain migrate <slug>` before the Phase 5 plugin will use them. Until then memory stays off with a notice.
- Files: `src/typedb_brain/adapters/typedb/migrate.py`, `src/typedb_brain/adapters/typedb/queries.py`, `src/typedb_brain/adapters/typedb/schema/0003_extraction.tql`
- Impact: Any project database not yet migrated silently provides no recall. The migration runs one schema query per migration file, and `migrate.py:34` notes that a data backfill inside one file is untested (A2).
- Fix approach: Add a `brain status` check that lists databases below the current schema version. Test a migration that includes a data backfill before shipping one.

**Known shortcuts recorded in code (documented limits):**
- `src/typedb_brain/backend.py:164`: one given row per note; paging needed past a few thousand notes.
- `src/typedb_brain/backend.py:203`: steering ids are re-read per call; cache if prefetch latency shows it.
- `src/typedb_brain/adapters/typedb/export.py:401`: one transaction per record; batch when exports reach 10^4 notes (EVAL-07).
- `src/typedb_brain/adapters/typedb/export.py:120`: `umask` is process-wide. Acceptable for the CLI; the plugin must never call export.
- `src/typedb_brain/core/review.py:64`: an edited or reviewed note carries no concept mentions, so the graph leg misses it. The vector leg still finds it.
- `src/typedb_brain/core/tools.py:28` and `:65`: the reply check is a keyword test over the whole reply (DE and EN). The head...tail mask shape also refuses prose such as "abcdef...wxyz".
- `src/typedb_brain/extraction/schema.py:95` and `:219`: a tiny DE+EN stopword set with no stemming, and a run bound of 3x the text length in words.
- `src/typedb_brain/core/reconcile.py:85`: spelled-out numbers ("zwei", "drei") and antonyms are not guarded.
- `src/typedb_brain/adapters/typedb/queries.py:519`: session-sourced derivations only; episode-sourced ones from Phase 3 fixtures are not shown.
- Fix approach: Each entry is a conscious limit with an upgrade trigger in its comment. Re-check the triggers when the corpus or the eval numbers change.

**Eval tooling shortcuts:**
- `eval/runner.py:101`: `_onnx_hashes` hashes every `*.onnx*` file in the model directory, not only the run's model. Two models in one cache would be listed together.
- `eval/fixtures.py:404`: `lower()` rather than `casefold()`, so "STRASSE" does not match "Straße". Upgrade if a fixture needs it.
- `eval/cache.py:32`: a torn last line from an interrupted run is treated as a cache miss.
- Fix approach: Scope the hash to the run's model before a second model is cached.

**Spool and filesystem shortcuts (`src/typedb_brain/extraction/spool.py`):**
- `spool.py:285`: one ledger file per session holds every covered key; rotate beyond about 50,000 keys.
- `spool.py:308`: `requeue` uses exists-then-replace and can race a writer of the same job id. Accepted because it is a single-user CLI.
- Fix approach: Rotate the ledger when a session passes the threshold. Keep the single-user assumption documented.

## Known Bugs

**Open review findings from the final Phase 6 review (all Info, none blocking):**
- `IN-01` `eval/heldout_gate.py:77-79` vs `:215`: `predict` compares the raw value to the target, while the verdict compares values rounded to 4 places. A dev point of 0.71628 against 0.7163 is predicted "fail" but would pass. This matters because the pre-run report is what the user decides on.
  - Fix: apply the same rounding in `predict`.
- `IN-02` `src/typedb_brain/cli/spool.py:41-61`: `brain spool --retry` resets the graph state before it knows the file can move. If `spool.requeue` returns False, the state was reset while the failed file stays.
  - Fix: check `jobs/<name>` before the graph write, or requeue first and mark second.
- `IN-03` `README.md:16,28` and `tests/unit/test_readme.py:12`: the install command contains the absolute path of the developer's checkout, and a test asserts that exact string. Fine without a remote; it will break when one exists.
  - Fix: use `git rev-parse --show-toplevel` in the README and assert the `file://` prefix and `#src/typedb_brain` suffix.
- `IN-04` `docs/runbooks/purge.md:36-40`: the runbook says to `brain restore` after a failed purge in all cases. If the database still exists, `restore_project_db` raises `ProjectExists`, and the correct action is `brain purge SLUG --rebuild`.
  - Fix: split the bullet on whether the database still exists.
- `IN-06` `src/typedb_brain/hermes_plugin.py:424-430` (drain), `:431`, `:542`: the project-switch latch discards queued episodes and tool writes (`remember`, `review`, `link`) without a count, a log line, or a `dropped` entry. Items that were accepted with `queued: true` vanish silently. `initialize()` replaces `_notice` before the latch runs, so a second `initialize()` without a callback makes the latch silent.
  - Fix: count the drained items under `dropped` and log the latch unconditionally.
- `IN-07` `hermes_plugin.py:443-446`: a lost slug (config or secret read failure) latches as hard as a changed slug, so one transient read failure ends memory for the session and discards the queue. This is a deliberate, stricter rule, rated Info.
  - Fix: decide and document; see the finding for the non-latching alternative.
- `IN-08` `hermes_plugin.py:1640-1648` and `:448`: two benign check-then-act races. `_extract_one` can rebuild an `ExtractionWorker` after the latch (bound to the old slug and unreachable). A concurrent second `initialize()` can clear `_disabled` after the latch.
  - Fix: re-check `_latched` after `_get_backend`; make the `_disabled` assignment `problem is not None or self._latched`.
- Fix approach: Address IN-06 first; it is the only one where user-accepted data disappears without a trace.

**Stray test database on the brain server:**
- Symptoms: A test database `test_eval0530b8f2a37a` remains on the brain TypeDB server from an aborted orchestrator run.
- Files: server state only (no repo file). Recorded in `.planning/STATE.md`.
- Trigger: An integration run aborted during Phase 6.
- Workaround: Drop it through the project driver. Only `test_`-prefixed databases may be dropped by tests (see the Patterns section of `.planning/RETROSPECTIVE.md`).

## Security Considerations

**Secret filter is the only egress gate, and its optional layer is absent in some paths:**
- Risk: `SecretFilter` in `src/typedb_brain/core/secrets.py` takes an optional `egress` callable (`:496`, `shortcut:` note). When it is `None`, only the local layer runs: exact values from the environment plus a handful of regexes. The Hermes layer (`redact_for_egress`) is passed only by the plugin. Standalone CLI paths (`brain review`, `brain notes`, `brain purge` preview) therefore use the weaker local layer.
- Files: `src/typedb_brain/core/secrets.py:496`, `src/typedb_brain/cli/notes.py`, `src/typedb_brain/cli/__init__.py`, `src/typedb_brain/cli/purge.py`
- Current mitigation: Fail-closed at `secrets.py:521` and `:531` (any exception is a refusal). `EGRESS_UNAVAILABLE` in text raises `FilterRefused`. Exact-value redaction of known secrets runs everywhere. The known false negative (prose "the password is <letters only>", and bearer tokens under 24 characters followed by a keyword) is logged under the triage policy in `.planning/milestones/v1.0-phases/02-safety-kernel-schema-v1/02-REVIEW-FIX.md`.
- Recommendations: Document which CLI commands accept free text and state which filter layer they use. Add a test that each CLI write path calls `clean` with the egress layer or that its absence is refused.

**Secrets appear in pytest temp output:**
- Risk: IN-05 in `.planning/milestones/v1.0-phases/04-hermes-plugin-read-path/04-REVIEW-DISPOSITION.md` records that the end-to-end test writes the real password into pytest's temp directory. Those files can persist after a run.
- Files: `tests/hermes_contract/` and `tests/` end-to-end fixtures (see phase 4 review for the exact test).
- Current mitigation: `.env` is git-ignored (`.gitignore`), and the file on disk is mode 0600 (existence checked, contents not read here).
- Recommendations: Use a generated, test-only password for the e2e test, or clear pytest temp directories after the run.

**Residual leak risks from the Phase 6 security register:**
- `R-1` (T-06-10): `mask_preview` (purge preview) collapses whitespace before its containment check. A value with internal whitespace that matches only by casefold prints with whitespace collapsed. Narrow: single-line getpass input in the operator's terminal. Source: `.planning/milestones/v1.0-phases/06-hardening-release-gates/06-SECURITY.md`.
  - Fix: also check `" ".join(value.split())`, and add a test.
- `R-2` (T-06-24, T-06-32): only a `finished` heldout record blocks a repeat run. After a `failed` run or a hard kill after load, a second confirmed run goes ahead without `--again`. Each run is still logged. See the heldout concern below.

**Credential-error detection by string match:**
- Risk: `src/typedb_brain/infra/provision.py:75` decides "invalid credential" by checking `"Invalid credential" in str(e)`. A driver message change makes a rejected login look like an unreachable server and retries for the full deadline (`provision.py:81`, 1 s sleeps), then fails with a misleading message. The same risk applies to any later code that keys on driver text.
- Files: `src/typedb_brain/infra/provision.py:70-84`
- Current mitigation: Error codes are used elsewhere (`src/typedb_brain/adapters/typedb/errors.py`, `error_code`).
- Recommendations: Match on the driver error code where one exists. Re-check this string on every RC bump (the STATE.md note covers it, review item IN-04 of Phase 1).

**Default admin credential on the local server:**
- Risk: TypeDB ships with a default admin login. The brain user is created on `brain-up` and `provision` rotates the admin password (`src/typedb_brain/infra/provision.py`). The `docker-compose.yml` port binding is `127.0.0.1` only, which is correct, but the server has TLS off (`docs/driver-facts.md`: the default container logs "TLS NOT ENABLED"; the driver connection is plain).
- Files: `docker-compose.yml`, `src/typedb_brain/infra/provision.py`, `src/typedb_brain/adapters/typedb/connection.py`
- Current mitigation: Loopback-only binding; the brain user is separate from admin; `provision` refuses `TYPEDB_BRAIN_USERNAME=admin`.
- Recommendations: Keep the loopback binding. Do not expose ports 1760 or 1761 on a non-loopback interface without enabling TLS first.

## Performance Bottlenecks

**Recall thread is abandoned on a stalled server:**
- Problem: `prefetch` runs the recall in a thread and joins with a deadline of 1.5 s (deadline parameter near `src/typedb_brain/hermes_plugin.py:262`, join at `:728`). If the thread is still alive, the breaker trips and an empty result is returned, but the thread keeps running until the driver's request timeout.
- Files: `src/typedb_brain/hermes_plugin.py:672-731`, `src/typedb_brain/hermes_plugin.py` (driver request timeouts, around `:173-187`)
- Cause: Driver calls cannot be cancelled. A stopped TypeDB makes each abandoned thread wait for its own timeout. Deferred item F-A in `.planning/milestones/v1.0-phases/04-hermes-plugin-read-path/deferred-items.md` records a recall stall on a stopped server.
- Improvement path: Keep the in-flight guard (`_inflight`) so at most one recall thread exists. Measure the thread count during an outage drill. Lower the driver's request timeout for reads.

**Writer resume delay after an outage:**
- Problem: After an outage the writer waits through backoff before resuming. Deferred item F-B in `.planning/milestones/v1.0-phases/04-hermes-plugin-read-path/deferred-items.md`.
- Files: `src/typedb_brain/hermes_plugin.py` (writer loop, `_pause`), `src/typedb_brain/adapters/typedb/repository.py:74` (backoff)
- Cause: Exponential backoff sleeps per attempt. The writer sleeps in `_pause` up to `retry_max_s`.
- Improvement path: Wake the writer when the breaker's cool-off ends, not only on the timer.

**Export and backend work is one transaction per item:**
- Problem: `export.py:401` writes one transaction per record. `backend.py:164` builds one given row per note.
- Files: `src/typedb_brain/adapters/typedb/export.py`, `src/typedb_brain/backend.py`
- Cause: Simplicity while the corpus is small. The 50k-note volume test in `eval/results/volume-50k.json` is the measured reference.
- Improvement path: Batch when exports reach about 10^4 notes, as the code comment says. Check `volume-50k.json` before changing the batch size.

**Hot-path embedding model:**
- Problem: `prefetch` runs before every model call. The first recall after start needs the embedding model loaded (`src/typedb_brain/adapters/embedder/fastembed_embedder.py`). The plugin warms it in a background thread, and until it is ready prefetch returns an empty string (see `_warm`/`prefetch` in `src/typedb_brain/hermes_plugin.py`, around line 672).
- Files: `src/typedb_brain/adapters/embedder/fastembed_embedder.py`, `src/typedb_brain/hermes_plugin.py`
- Cause: Model load is about 12 s in the research measurements (`.planning/research/STACK.md`).
- Improvement path: Keep the warm-up path. Measure first-call behaviour in the Hermes e2e tier.

## Fragile Areas

**`hermes_plugin.py` is a 1,725-line module:**
- Files: `src/typedb_brain/hermes_plugin.py`
- Why fragile: It holds the writer, extraction, recall, the project-switch latch, breaker, spool and notices. The latch added in Phase 6 touches `_get_backend`, the writer, `_extract_one`, `_enqueue_pending`, and `shutdown` together. The final review found check-then-act races (IN-08) in exactly those seams.
- Safe modification: Change one thread's behaviour at a time, and run `tests/hermes_contract/test_reinitialize.py` and the contract tier (`uv run pytest -m hermes`) after each change. Keep every hook wrapped in the existing `except Exception` guard, since nothing may escape into the host.
- Test coverage: Contract tests cover the latch and retry paths (5 passing in the final review). The races in IN-08 are not covered by a test.

**Threading model with shared mutable state:**
- Files: `src/typedb_brain/hermes_plugin.py` (`_backend_lock`, `_counts_lock`, `_inflight`, `_queue`, `_xqueue`, `_cqueue`, `_disabled`, `_latched`, `_worker`)
- Why fragile: Several threads (writer, extraction, capture, warm-up, recall, shutdown) read and set the same flags. The Phase 6 review traced correctness by reading, not by a concurrency test.
- Safe modification: Keep flag writes under `_backend_lock`. Add a concurrent-use test as the STATE.md note for driver thread-safety requires; it is not yet run.
- Test coverage: No stress or concurrency test in the suite for the latch.

**Spool and ledger writes:**
- Files: `src/typedb_brain/extraction/spool.py`
- Why fragile: Crash-safety depends on ordering (ledger first, then unlink, `spool.py` `done`). Non-atomic exists-then-replace is used in `requeue` (`:308`).
- Safe modification: Keep the ledger-first order. Any new spool operation needs a crash-between-steps test.

**Timing-sensitive tests:**
- Files: tests with latency or deadline bounds (secret-filter bound, contract latency, post-merge unit run, see `deferred-items.md` in phases 03 and 05)
- Why fragile: They flaked under load several times in v1.0 (`.planning/RETROSPECTIVE.md`).
- Safe modification: Use generous bounds, or run them serially before a merge gates on them.
- Test coverage: Known flaky; acknowledged at milestone close (`.planning/STATE.md`, Deferred Items).

**Integration marker selection:**
- Files: `pyproject.toml` (`addopts` marker filter)
- Why fragile: A bare `-m` replaces the default marker filter. An explicit `-m integration` once started the slow 50k volume test, which overwrote result files and left a stray database (`.planning/RETROSPECTIVE.md`).
- Safe modification: Always run `-m "integration and not slow"` for routine checks, and keep the slow tier explicit.

## Scaling Limits

**Corpus size and recall latency:**
- Current capacity: The heldout database had 2,136 notes (`eval/results/heldout-20261216T095828Z.json`, `db_notes`). Measured volume runs at 1k, 10k and 50k notes are in `eval/results/volume-1k.json`, `volume-10k.json`, `volume-50k.json`.
- Limit: Single-note write transactions and per-call steering reads (`backend.py:203`) grow with the graph. Limits are recorded in the volume results, not in the code.
- Scaling path: Re-read the 50k results before changing batch sizes. Re-measure the vector search at the real corpus size.

**Spool ledger:**
- Current capacity: One ledger file per session, rotated beyond about 50,000 keys (`spool.py:285`).
- Limit: Above that the ledger file grows and each `done` rewrites all keys.
- Scaling path: Rotate the ledger file or move the keys into a SQLite index.

**Single-user assumption:**
- Current capacity: One user, one machine, one local TypeDB container.
- Limit: The `spool` and file-based state (`requeue`, `ledger`, `export` umask) assume no concurrent operator.
- Scaling path: Revisit these when a second operator or host is added.

## Dependencies at Risk

**`typedb-driver==3.16.0rc0`:**
- Risk: An exact RC pin against an RC server. The driver's documented behaviour is limited, and thread-safety of one `Driver` is not documented (`.planning/STATE.md` and the research notes).
- Impact: Any API change in the driver breaks the writer, the reads and the provisioning code at once.
- Migration plan: Move to the matching rc1 or GA driver when published. Re-run `docs/driver-facts.md` and the integration tier on the new pin. Keep the exact pin until then.

**TypeDB server `3.16.0-rc1`:**
- Risk: Storage format and TypeQL syntax can change before GA. The rc1 server adds a per-database properties file that tracks storage version (`.planning/research/STACK.md`).
- Impact: A new RC image can refuse existing data or change query results.
- Migration plan: Export every database (`brain export`) before a bump, then import into the new image and run the driver-facts suite. Never rely on an in-place upgrade of an RC volume.

**`fastembed==0.9.1` and the embedding model:**
- Risk: The model is downloaded once to a local cache; the recall path never downloads (`fastembed_embedder.py`, D-13). The model's license terms (Gemma terms for the default model, per `.planning/research/STACK.md`) need a README line.
- Impact: A missing cache disables recall (no network fallback by design). A changed model file changes vectors, which is why the database stores `embedding_model_id` and `dim`.
- Migration plan: Keep the stored model identity check (`src/typedb_brain/adapters/typedb/connection.py`, `EmbeddingMismatch`). Re-embed on any model change.

**Hermes pin and local install:**
- Risk: The project pins Hermes to `v1.0.2` (`750c82d8...`). `.planning/research/STACK.md` records that the local `~/.hermes/hermes-agent` checkout was v1.0.0 at research time. Plugin dependency resolution inside Hermes' venv was not run.
- Impact: The contract tier may test against a different `MemoryProvider` ABC than production uses. Plugin installation may fail to resolve `anthropic`/`fastembed` against Hermes' pins.
- Migration plan: Run `hermes plugins install` on a scratch `HERMES_HOME` at the pinned SHA and read the receipt before each Hermes bump.

## Missing Critical Features

**No automated re-check of the embedding quality after a model change:**
- Problem: Recall quality is judged on one dev set (112 queries) and one heldout set. Nothing runs automatically when the model or prefixes change.
- Blocks: Safe model upgrades. The dev-baseline files (`eval/results/dev-baseline-gemma.json`, `dev-baseline-jina.json`, `embedder-comparison.md`) record the current choice, but not a gate that runs on change.
- Priority: Medium

**No project-switch drop counter:**
- Problem: Queued work discarded by the latch is not counted (IN-06 above).
- Blocks: Trust that every accepted write is either stored or reported.
- Priority: High

## Test Coverage Gaps

**Heldout set is consumed and small:**
- What's not tested: The heldout gate was run once on 2026-12-16 (`eval/results/heldout-20261216T095828Z.json`): hit@5 0.8 against the target 0.7163, verdict "pass", stale leak 0, cross-project leaks 0, canary leaks 0 over 82 queries. The direct metrics come from only 10 queries (hit@5 interval 0.72–1.0). The injected-irrelevant rate is 0.7436 (interval 0.59–0.85). The weakest categories from the dev set are injected-irrelevant notes (0.84 in `.planning/STATE.md`), near-domain negative leaks (5 of 7), and paraphrase hit@5 (0.57). The dev set's minimum detectable effect is about 6 percentage points.
- Files: `eval/heldout_gate.py`, `eval/heldout.py`, `eval/heldout/MANIFEST.json`, `eval/results/heldout-20261216T095828Z.json`
- Risk: The set cannot be reused for tuning or a second confirmation without losing its value. A repeat run after a failed or killed run is allowed (residual R-2). The only plaintext copy is `~/.local/share/typedb_brain/heldout/heldout-v1.jsonl`, with no backup (`.planning/STATE.md`). Losing it means re-authoring a v2.
- Priority: High. Back up the heldout file outside the repo, and do not run another heldout gate without a new explicit confirmation.

**Concurrency and latch races:**
- What's not tested: IN-08 races (worker rebuild after latch; concurrent `initialize()` clearing `_disabled`). Driver thread-safety for one shared `Driver` is listed as an unverified assumption in the research notes.
- Files: `src/typedb_brain/hermes_plugin.py`
- Risk: Rare writes or silent no-ops after a project switch. Recall is protected by `_latched`; the impact is limited to wasted work and noise.
- Priority: Medium

**Reviewer-noted gaps in the CLI:**
- What's not tested: `brain spool --retry` ordering (IN-02); the runbook path for a half-finished purge (IN-04).
- Files: `src/typedb_brain/cli/spool.py`, `docs/runbooks/purge.md`
- Risk: A retry leaves the graph state reset while the file stays in `failed/`.
- Priority: Low

**Tests that depend on the developer's checkout path:**
- What's not tested: The README test asserts the absolute path of this machine (IN-03).
- Files: `tests/unit/test_readme.py`, `README.md`
- Risk: The test fails on any other checkout and enshrines a personal path.
- Priority: Low

**Stop-and-restart of a TypeDB server during recall:**
- What's not tested: Deferred item F-A (recall stall on a stopped TypeDB) and F-B (writer resume delay) were acknowledged at milestone close, not fixed (`.planning/STATE.md`, Deferred Items).
- Files: `src/typedb_brain/hermes_plugin.py`
- Risk: Hermes turns slow down during an outage; a stray thread per call could accumulate.
- Priority: Medium

---

*Concerns audit: 2026-12-16*
