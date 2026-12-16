# Phase 6: Hardening & Release Gates - Research

**Researched:** 2026-12-16
**Domain:** TypeDB 3.16.0-rc1 data removal (purge), Python writer-queue batching, fault/volume test mechanics, Hermes plugin release
**Confidence:** HIGH for purge/TypeDB behaviour (probed live), HIGH for Hermes pin/update behaviour (source read), MEDIUM for volume extrapolation to 50k (measured to 20k only)

<user_constraints>
## User Constraints (from 06-CONTEXT.md)

### Locked Decisions

**Purge (STOR-08)**
- Target is a secret value read from a no-echo prompt (`getpass`), never from argv, so it never lands in shell history or the process list. Purge finds every note, episode transcript, concept name and extraction spool file (including `failed/`) containing it, shows masked previews (head/tail only), and requires typing the project slug to confirm. Reversibility: one-way.
- Matching notes are hard-deleted together with their relations (mentions, links, review, retraction, derivation). Transcripts and concept names keep their node; the value is replaced by a fixed placeholder. This is the only delete path and is documented as such.
- After the in-place deletion, the database is rebuilt (export, delete database, re-import, counts checked against the manifest) so the value no longer sits in TypeDB WAL or SST files. A failed re-import must leave the clean export on disk and stop with a clear restore command, never lose data.
- Old export directories that contain the value are deleted only after a fresh clean export has been written and verified. Hermes' own session store is out of scope; the purge runbook says to clear it separately.
- Purge is rehearsed on a `test_` database (seed a secret past the filter, purge, then audit-secrets and a raw grep of the export, spool and database files find nothing).

**Release (EVAL-06)**
- Distribution via a local `file://` URL: tag in this repo, TaxOn pins `file:///Users/cell/dev_local/hermes-second-brain#src/typedb_brain` at the 40-char sha. No remote is created and nothing is pushed.
- Tag `v0.1.0`, matching pyproject `0.1.0`.

**Gate order**
- Tag first, then daily-drive: build, drills, volume, purge rehearsal and the heldout gate run before the tag. The daily-driver period (EVAL-05) runs on the tagged release; phase 6 verification stays `human_needed` until the user confirms recall of facts from earlier sessions. Fixes found in daily use go into a later patch tag.

**Decided autonomously (locked)**
- Drills: pytest integration tests, one per fault (TypeDB stopped mid-session via tcp_forwarder, embedder hang, extractor raise), each asserting p95 turn latency equals the no-fault baseline within a fixed margin. Tests only.
- Volume: dev fixtures plus the seeded `eval/background.py` generator scaled to N, real embeddings cached in `.eval-cache/`; report p50/p95 prefetch latency and hit@5; assert p95 under the deadline at 50k. A slow-marked integration test plus a JSON result in `eval/results/volume-*.json`, not in the default test run (one marker).
- Batching: an in-memory note_id to last-recall-time map in the provider, flushed by the existing writer queue once per interval (default 10 min) and on shutdown; at most one write per note per interval; the recall path never writes.
- Audit: `brain audit-secrets <slug>` runs SecretFilter detection over note content, transcripts and concept names; prints id, field and pattern kind, never the value; exit 1 on findings; a test seeds secrets past the filter. Additive read-only CLI command.
- Heldout: `python -m eval.heldout_gate`; without `--confirm-heldout` it prints the pre-run report (dev vs target 0.7163, weakest categories, predicted pass/fail) and exits; the plan runs it as a human checkpoint, never autonomously. Append-only `runs.jsonl` next to the sealed set (0600) plus a result file in `eval/results/`.
- Hardening in scope: IN-09 writer head blocking, IN-05 scratch `.env` retention, the Phase 5 SECURITY follow-ups, a real hermes update over an installed plugin, and re-running `scripts/hermes-install-rehearsal` at the release HEAD.
- README data flow: extraction sends secret-filtered conversation text to Hermes' host/auxiliary LLM (Anthropic by default), not to Anthropic directly; also the Gemma Terms of Use for embeddinggemma-300m and how to turn extraction off.

### Claude's Discretion
Module split for purge and audit-secrets, the purge placeholder text, the flush interval default, the drill latency margin, and the volume-test deadline report layout.

### Deferred Ideas (OUT OF SCOPE)
- Hosted git remote for the release (later pin change)
- Dashboard and Desktop config-save round trips for `memory.project` and real-model supersede precision: observed during the daily-driver period, not built
- Roadmap wording fixes (Phase 2 criterion 3 NUL "byte-exact"; Phase 6 criterion 5 "sends to Anthropic" should name the host LLM)
</user_constraints>

<phase_requirements>
## Phase Requirements

| ID | Description | Research Support |
|----|-------------|------------------|
| EVAL-03 | Heldout runs only via a confirmed command, logged; pre-run report | `eval/heldout.py` already refuses without `confirm=True` and a matching sha256; gate command is new `eval/heldout_gate.py` (see Heldout gate) |
| EVAL-04 | Fault drills: TypeDB killed, embedder hung, extractor raising; latency unchanged | Phase 4 e2e already drills stop/hang of TypeDB; contract tier has hung recall/hung LLM tests; two new drills + a shared latency assertion (see Fault drills) |
| EVAL-05 | Daily-driver recall of earlier-session facts | Human-verified, on the tagged release; no code beyond the release |
| EVAL-06 | Tagged release installable with `--ref <sha>`; README data flow + license | `scripts/hermes-install-rehearsal` already does exactly the install command; add tag, README, re-run at HEAD |
| EVAL-07 | Volume 1k/10k/50k; prefetch within deadline at 50k | `eval.runner.run_eval(background=N)` already scales; measured vector stage 38 ms at 10k, 89 ms at 20k (production floor) |
| EVAL-08 | `brain audit-secrets` | New read-only CLI command; needs a kind-reporting scan in `core/secrets.py` (see Audit) |
| EVAL-09 | Batched `last_used_at` | Provider map + writer-loop flush + one multi-row `TOUCH_LAST_USED` transaction (see Batching) |
| STOR-08 | `brain purge` | Delete shapes, ownerless-attribute behaviour and the rebuild proven live (see Purge) |
</phase_requirements>

## Summary

The purge design in CONTEXT is confirmed and necessary. On TypeDB 3.16.0-rc1, an in-place `delete` removes the note, its relations and (automatically) its now-ownerless attributes from query results, but the plaintext stays in the database's WAL file. Deleting the database removes its whole directory (WAL, SST, `checkpoint/`) from the data volume, and re-importing a clean export does not bring the value back. The rebuild step is therefore the only thing that makes "removed from the database" true on disk. Two non-obvious traps found by probing: (1) a grep for the full secret string in the data directory is unreliable because TypeDB splits strings across key segments (a verification must grep several windows of the secret); (2) a bare `delete $n` of a note that plays a `@card(1)` role fails at commit, so relations must be deleted first.

The volume risk is real but manageable. The recall vector stage is an exact scan (the ANN path is deliberately avoided, queries.py), so latency grows roughly linearly with note count: at the production floor (0.42) 10k notes cost 38 ms and 20k cost 89 ms; with floor 0.0 it was about 19 microseconds per note (6000 notes: 112 ms). Extrapolating, 50k is roughly 0.2 to 0.45 s at the production floor against a 1.5 s deadline, but this is an extrapolation and the 50k run must be the real measurement. Seeding costs about 8 to 11 ms per note via `Repository.add_note`, so a 50k database takes about 8 minutes to write plus embedding time.

`hermes plugins update` refuses `--ref`-pinned installs by design, so "real hermes update over an installed plugin" is rehearsed as `install --force --ref <new sha>`, not as `update`. The existing rehearsal script already runs the release install command against `file://$REPO_ROOT#src/typedb_brain`.

**Primary recommendation:** Build purge as scan, in-place delete/redact, clean export, verified rebuild (delete DB + native import), then old-export deletion, using bound `given` queries and a window-based residue grep; do the rest of the phase as small additions to existing fixtures (hermes_contract fakes, `run_eval(background=N)`, the rehearsal script).

## Architectural Responsibility Map

| Capability | Primary Tier | Secondary Tier | Rationale |
|------------|-------------|----------------|-----------|
| purge orchestration, audit-secrets | CLI (`cli/`) | adapters/typedb (queries, lifecycle) | Operator action, never in the Hermes process; TypeQL only in `queries.py` |
| Database drop + rebuild | adapters/typedb/lifecycle.py | CLI | Only lifecycle creates/imports databases (test_structural) |
| Spool and export scrubbing | extraction/spool.py + export root (filesystem) | CLI | Plain files, owner-only |
| last_used_at batching | Provider (`hermes_plugin.py`) writer thread | Backend/Repository (write) | Recall path stays read-only; writes only on the single writer |
| Fault drills | tests (hermes_contract fakes; hermes_e2e + tcp_forwarder) | provider | Provider must absorb faults without turn latency |
| Volume test | eval tooling (`eval/`) + slow integration test | TypeDB | Test tooling, not shipped |
| Heldout gate | eval tooling (`eval/heldout_gate.py`) | `eval.heldout` loader | Not shipped; human checkpoint |
| Release | repo (tag, README), `scripts/hermes-install-rehearsal` | Hermes PM | Install is Hermes' |

## Standard Stack

No new runtime or dev packages are needed. [VERIFIED: pyproject.toml dependencies are `fastembed==0.9.1`, `typedb-driver==3.16.0rc0`; everything below is stdlib or already present]

| Need | Use | Notes |
|------|-----|-------|
| Hidden secret prompt | stdlib `getpass.getpass` | Never argv; test with injected `input_fn`-style callable (the CLI already passes `input_fn`) |
| Residue grep in tests | `grep -rlaF -f patterns` on host dirs and `docker exec hermes-brain-typedb grep ...` | `grep` exists in the container; `strings`, `zstd`, `python` do not [VERIFIED: probe] |
| Decompress native export in tests | `compression.zstd` (stdlib, Python 3.14 only) | Dev interpreter is 3.14; pyproject allows >=3.11, so keep it in tests only and note it [VERIFIED: probe decoded `data.typedb`, magic `28b52ffd`] |
| Latency stats | `statistics` | p95 via `statistics.quantiles(n=20)` |
| Slow marker | add one pytest marker `slow`, exclude in `addopts` | pyproject addopts currently excludes `integration, rehearsal, model, hermes, hermes_e2e` |

### Package Legitimacy Audit
No external packages are installed in this phase. Packages removed: none. Packages flagged: none.

## Architecture Patterns

### Purge: system flow

```
getpass secret -> bindable_text(secret)
   |
   v
SCAN (READ tx, given $s, contains is case-INSENSITIVE)
   notes(content) / episodes(transcript) / concepts(concept_name)   + spool jobs,failed,.tmp + export dirs (data.jsonl)
   |  preview: id, field, head/tail mask only ; user types project slug
   v
IN-PLACE (one WRITE tx per batch)
   1 delete every relation the matched notes play  ->  2 delete matched notes
   3 update episode.transcript = placeholder      4 update concept_name = unique placeholder
   |   (ownerless content / content_hash / embedding attributes vanish by themselves)
   v
EXPORT clean (export_project)  -> read_manifest (sha256) -> scan new data.jsonl for residue
   |   fail here: stop, keep DB as is, print the export path
   v
DROP DB (new lifecycle.drop_project_db) -> restore_project_db(native) -> counts == manifest
   |   fail here: stop, keep clean export, print `brain restore <slug> --from <dir>`
   v
DELETE old exports that contained it (only now) ; rewrite/delete spool files ; residue grep ; runbook: clear Hermes session store
```

### Live findings that shape the design (probes against `hermes-brain-typedb`, `test_*` databases only, all deleted afterwards)

| # | Finding | Evidence |
|---|---------|----------|
| P1 | `databases.get(name).delete()` removes the whole database directory. Before: `.../<db>/wal/wal-000...`, `storage/OptimisedPrefix*`; after delete the data dir lists only `_import _reporting_disabled _server_id _system` and a recursive `grep -rlaF` for every marker returns nothing. Server `docker logs` contain none of the markers. [VERIFIED: live probe] | purge_probe2 stage D |
| P2 | After an in-place delete of the note (committed, queries no longer see it), the note's text is STILL in `wal/wal-0000000000000000000000000`. The rebuild is justified. [VERIFIED: live probe] | stage B |
| P3 | Attributes whose owners are all deleted disappear: `content` 3->2, `content_hash` 3->2, `embedding` 2->1 after deleting one note; `match $c isa content; $c contains <marker>` returns 0. No explicit attribute delete needed. A vector search after the delete no longer returns the note. [VERIFIED: live probe] This also closes Phase 5 SECURITY follow-up 1 (HNSW entry GC): the embedding instance count drops. | stage B |
| P4 | A bare `match $n isa note, has note_id == $i; delete $n;` on a note that plays `retraction:note` FAILS at commit: `[CNT5] Constraint '@card(1..1)' has been violated: found 0 instances. ... [DVL11] ... relation type 'retraction' has a relates constraint violation`. Relations must be deleted first. [VERIFIED: live probe] | stage "bare delete" |
| P5 | Working delete pair, one transaction, with `given_rows`: `given $i: string; match $n isa note, has note_id == $i; $r isa $t, links ($n); delete $r;` then `given $i: string; match $n isa note, has note_id == $i; delete $n;`. It removed derivation, review, both note_links (related + supersession) and the note; the other note's mention and the episode, session, concept stayed. 6 ms. [VERIFIED: live probe] | stage B counts |
| P6 | Concept names are `@key`. `update $c has concept_name == $p` works, but two concepts renamed to the SAME placeholder fail with `[CNT9] Constraint '@unique' has been violated`. The placeholder must be unique per concept (random suffix, not derived from the secret). Transcript `update $e has transcript == $p` works (card 1 attribute). [VERIFIED: live probe] | purge_probe3 |
| P7 | `$c contains $s` accepts a `given $s: string` binding with quotes, backslash, `$()`, braces and umlauts in the value, for note content, episode transcript and concept name. `contains` is case-INSENSITIVE (`"HAS"` matched `"has"`). An empty `given` row list raises `[QEX23] The given rows are missing the required variable`: never run a batch with zero rows. [VERIFIED: live probe] | contains_probe |
| P8 | Native export (`data.typedb`) is zstd (`28b52ffd`); a raw grep on it never matches, but decompressed it contains plaintext of surviving notes and NOT the deleted note. `data.jsonl` in the same directory is plaintext and contains every surviving value, so any export of the project is in purge scope. [VERIFIED: live probe] | stage C |
| P9 | `import_from_file` leaves the re-imported database with a `checkpoint/<ts>/OptimisedPrefix*/*.sst` copy next to `storage/`; both live inside the database directory and vanish with a database delete. The deleted note's value was absent from the rebuilt database (WAL, SST and checkpoint). `_import/` stayed empty. [VERIFIED: live probe] | stage E |
| P10 | TypeDB splits strings across storage key segments: a 24-char marker in a 28-char note was found in the WAL only through its tail (`fact ZQP` and `ROBEONE...` are separate); a marker at the end of a 2.9 kB value was found by its last 12 chars but NOT by its first 5. A full-string `grep -F` can therefore report "clean" while residue exists. Verification must grep several fixed-length windows of the secret and treat any hit as residue. [VERIFIED: live probe, mechanism not documented upstream] | purge_probe1/3 |

**Residue grep rule (planner: implement as a helper used by the CLI's own post-check and by the rehearsal test).** For a secret `s`, build the set of every 8-character window at stride 1 (use the whole string when shorter than 8; a secret under 8 characters is too short to check meaningfully, say so). Write one pattern file and run `grep -rlaF -f patterns <dir>` once per tree: database directory (inside the container), fresh export dir (`data.jsonl` plus decompressed `data.typedb`), spool root, old export root. Any hit fails. High-entropy secrets make false positives negligible; for short PII-like values accept some noise and show the file names. [ASSUMED: window length 8 is enough to defeat the split; P10 shows splits near byte 8 and one unexplained boundary in a long string, so the rehearsal test must include a long note, a head-position secret and an end-position secret]

### Delete/update query shapes (all values bound; add to `queries.py` and to `_ALLOWED_MUTATIONS`)

```typeql
# 1. find (READ). One query per field; secret via given. contains is case-insensitive.
given $s: string;
match $n isa note, has note_id $i, has content $c; $c contains $s; select $i;

given $s: string;
match $e isa episode, has episode_id $i, has transcript $t; $t contains $s; select $i;

given $s: string;
match $c isa concept, has concept_name $n; $n contains $s; select $n;

# 2. relations of a note (WRITE, one row per note id; never an empty row list)
given $i: string;
match $n isa note, has note_id == $i; $r isa $t, links ($n); delete $r;

# 3. the note
given $i: string;
match $n isa note, has note_id == $i; delete $n;

# 4. redact
given $i: string, $p: string;
match $e isa episode, has episode_id == $i; update $e has transcript == $p;

given $o: string, $p: string;
match $c isa concept, has concept_name == $o; update $c has concept_name == $p;
```
[VERIFIED: queries 2, 3 and the update forms ran against rc1; the `contains $s` forms ran in READ transactions]

`tests/unit/test_structural.py` pins `_ALLOWED_MUTATIONS` (currently `TOUCH_LAST_USED, SET_SCHEMA_VERSION, SET_BATCH_STATE, RETRACT_CONTENT, DROP_EMBEDDING`) and asserts `seen == len(_ALLOWED_MUTATIONS)`; the new mutating constants must be added there on purpose, and a new structural test should confine `.delete()` of a database to `lifecycle.py` (add `drop_project_db` there; it is the natural home beside `restore_project_db`). [VERIFIED: tests/unit/test_structural.py:67-73,139-161]

### Rebuild reuse
`export_project(driver, naming, slug, root=...)` then `read_manifest(dir)` (checks every sha256) then `driver.databases.get(name).delete()` then `restore_project_db(driver, naming, slug, dir)` (native; it already runs `_check_counts` against `manifest["counts"]` and `inspect_project`, and refuses to overwrite). [VERIFIED: export.py, lifecycle.py read this session] If restore fails, `restore_project_db` leaves a partially restored database "in place for a person to inspect" only for count mismatches; for an import failure `[SYR8]` leaves none (comment in code). The purge CLI must catch `RestoreFailed`, print the export directory and `brain restore <slug> --from <dir>`, and exit non-zero.

Quiesce: `export_project` takes the JSONL and the native snapshot at different moments and the plugin's writer retries into a vanished database. The purge command must say "stop Hermes sessions that use this project" before the confirmation prompt (same rule as `docs/runbooks/rc-bump.md` step 0).

### Placement of the other scrub targets
- **Spool** root is `<hermes home>/plugin-data/typedb_brain/` with `jobs/<xb|xm>-<40 hex>.jsonl`, `failed/<same names>`, `ledger/<32 hex>.json`, and temp files `.<name>.<uuid>.tmp` in the same directory. [VERIFIED: spool.py, `plugin_storage.plugin_data_dir`] The CLI does not import Hermes, so take `--spool-root` (repeatable, default `$HERMES_HOME/plugin-data/typedb_brain` else `~/.hermes/plugin-data/typedb_brain`; profiles live elsewhere, so list the roots scanned in the output). Each job file's first line carries `"project"`; scan only the target project's files (reuse `Spool._project_of`), include `failed/` and orphan `.tmp` files, and for unreadable files report instead of deleting. Rewrite a matching job with `_atomic_write` (placeholder in the text lines, keep header and `job_id`; `load()` checks `head["job_id"] == job_id`, not a content hash, so a rewritten job still loads) or delete it. `ledger/` holds only message-key hashes (no text). [VERIFIED: spool.py lines read]
- **Exports**: default root `~/.local/share/typedb-brain/exports` (dash, not the underscore data dir), directories `<db_name>-<UTC stamp>`, containing `schema.typeql`, `data.typedb`, `data.jsonl`, `manifest.json`. Scan `data.jsonl` (plaintext, same data as the native file) and delete whole directories only after the clean export verifies. Accept `--export-root` for exports made with `--out`. [VERIFIED: export.py]
- **Backups**: the plugin implements no `backup_paths()` (grep found none), so "backups" means export directories plus whatever the user copied; the runbook says so. Host-level snapshots (Time Machine, Docker volume copies) are out of reach: document.
- **Retracted notes** keep `content_hash` of the original text (D-19). A purged note is deleted entirely, so its hash goes too. A previously retracted note whose original text contained the secret keeps only a sha256 of that whole text; not removable and not reversible for a high-entropy value: state in the runbook. [ASSUMED: acceptable residual]

### Supersession side effect of a hard delete (needs a decision, see Open Questions)
Deleting a purged note also deletes `supersession` relations where it was `newer`; the older note is then no longer superseded and becomes recallable again. Preview must count these.

## Don't Hand-Roll

| Problem | Don't build | Use instead | Why |
|---------|-------------|-------------|-----|
| Clean copy of the database | a new dump format | `export_project` + `read_manifest` + `restore_project_db` | Checksummed, count-checked, 0700/0600 already |
| Secret detection for audit | new regexes | `core/secrets.py` families; add a read-only function that returns `(family.name, start, end)` | `_scan` returns spans only, kind is on `_FAMILIES[i].name`; one source of patterns |
| Writer-thread scheduling | a second timer thread | the existing `_write_loop` (check "flush due" each 0.5 s iteration) | One writer = one place with the backoff, backend and shutdown budget |
| Latency stats / reports | custom histogram | `eval.metrics`/`statistics` and `run_eval` per-query `timings_ms` | Already produced per query |
| Hermes install check | a new script | `scripts/hermes-install-rehearsal` | Already runs `install ... --ref <sha> --enable --yes-deps` from `file://` |
| Heldout loading | a second loader | `eval.heldout.load_heldout(..., confirm=True)` | Already checks modes, manifest and sha256 |

## Fault drills (EVAL-04)

Existing coverage to reuse, not rewrite: `tests/hermes_e2e/test_resilience.py` (real `AIAgent` in a Hermes venv, `tcp_forwarder.Forwarder.stop()/hang()/start()`, constants `MARGIN_S = 0.5`, `DEADLINE_S = 1.5`, per-turn `seconds` from `drive_agent.py`) covers TypeDB stopped and hung with a no-fault baseline. `tests/hermes_contract/test_prefetch.py` covers hung recall (`h.fake.hang`), stopped server (`ReadFailed`) and the one-stall-per-cool-off rule; `test_extraction_hooks.py:446` covers a hanging LLM with prefetch under 1.5 s and shutdown under 4 s. [VERIFIED: files read this session]

What is missing and is the new work:
1. **Embedder hang**: a `FakeEmbedder` subclass whose `embed_query` blocks on an `Event` (the recall thread runs the embedder: `backend.recall(self._embedder, request)` inside `prefetch`'s worker thread, so it behaves like a hung recall: one bounded stall <= 1.5 s deadline, then breaker open). Second variant: `embed_documents` hanging inside the extraction worker must not touch turn latency at all.
2. **Extractor raising**: `RecordedLlm([RuntimeError(...)])` / an `ExtractionLlm` that raises; assert `sync_turn` and `prefetch` latency unchanged and shutdown clean (`tests/fake_llm.py` already supports Exception items).
3. **One latency assertion helper** used by all three: measure what the host sees per turn, which is `prefetch(...)` plus `sync_turn(...)` wall time (contract tier) or the agent's turn `seconds` (e2e). Compare the p95 of N turns under fault with the baseline p95 of N turns with no fault plus `MARGIN_S` (0.5 s, existing). Treat the single breaker-tripping turn as the documented bounded stall (<= baseline + deadline 1.5 s + margin, exactly as `test_resilience.py` does): "unchanged" cannot mean zero for the first call on a connection that just died (measured earlier in Phase 4: the first call after the server went away waits the 2.0 s request timeout, capped by the 1.5 s recall deadline). Assert the stall happens at most once per cool-off window and every other turn is within margin. [CITED: comments in tests/hermes_e2e/test_resilience.py:111-117]
4. Prefer the **contract tier** (fakes, deterministic, seconds) for embedder-hang and extractor-raise, and keep the TypeDB-kill drill in the e2e tier because it needs a real socket; the e2e tier needs `.hermes-ref/.venv`, the cached gemma model and the brain server (all present on this machine). A "real container-stop latency check" (STATE concern, F-A) is optional; the forwarder is the accepted proxy. [VERIFIED: `.hermes-ref/.venv/bin/hermes` and `~/.local/share/typedb_brain/models` exist]

**IN-09 (writer head blocked by an item that always times out).** `_write_loop` treats every code starting `CXN` as an outage (`is_outage_code`: `code.startswith("CXN") or code == "STC2"`), resets `poison = 0` and retries the same item forever; `CXN39` is a request timeout, so a write that is too big or too slow on a healthy server blocks the queue head indefinitely (queue then fills at 256 and turns are dropped). Fix with the least change: inside the inner `while True`, remember whether `self._get_backend("write")` returned successfully before `write(backend)` raised. If it did and the code is `CXN39` (open and meta read worked, only this write timed out), count it in a separate `slow` counter and drop the item after a small cap (3 attempts, counted as `dropped` reason `write_timeout`); if opening itself failed, keep today's unbounded outage retry. [VERIFIED: hermes_plugin.py:847-898 read; the fix itself is ASSUMED and needs its own contract test with a fake backend that times out only on write]

## Batching `last_used_at` (EVAL-09)

- Today nothing writes `last_used_at` from the plugin: `grep` finds `touch_last_used` only in `repository.py`, export restore and eval seed. `rank.py` reads it for the stale factor (`stale_after_days` 90, `stale_factor` 0.9). [VERIFIED: grep this session]
- Hook point: in `prefetch`, after `notes = box["result"].notes` (already computes `injected.update(n.note_id for n in notes)`), call a new `self._note_used(ids)` that, only when `self._ctx == "primary"` and a writer exists, stores `self._used[note_id] = now` under a lock. No TypeDB call on the recall path.
- Flush: at the top of each `_write_loop` iteration (and on the `queue.Empty` branch, since `get(timeout=0.5)` wakes every 0.5 s) if `monotonic() >= self._next_flush`, swap the map out and write it through the writer's own `Backend`. On failure put the entries back (keep the newer time) and retry at the next interval. Run one last flush in the shutdown final-drain budget (`_final_by`).
- Write shape: `Backend` has no touch pass-through (only commit/mark_batch/record_review/retract/add_episode). Add `Backend.touch_last_used_many(items)` -> `Repository.touch_last_used_many` using the existing `TOUCH_LAST_USED` constant with a multi-row `given` list in one `run_write` transaction, chunked (for example 200 rows) and never called with an empty list (P7). `TOUCH_LAST_USED` is already in `_ALLOWED_MUTATIONS`. [VERIFIED: queries.py:156-160, repository.py:412-415, backend.py:228-280]
- Cap the map (for example 10,000 entries, drop oldest) so an unreachable TypeDB cannot grow memory; a missing note (purged) makes the update match zero rows, which is fine.
- Test (contract tier, injected clock and a counting fake backend): a burst of 50 recalls hitting 8 notes yields at most 8 touches per interval; recall path never calls the backend write; shutdown flushes once; a failed flush keeps entries.

## Volume test (EVAL-07)

- Reuse `eval.runner.run_eval(driver, dataset, embedder, ..., background=N, cache=EmbeddingCache(...))`: it seeds a throwaway `test_eval<hex>` database from the dev dataset plus `generate(N)`, recalls every dev query and returns per-query `timings_ms` (keys `embed, vector, concept, expand, rank, total`), then deletes the database. `--background N` already exists on the CLI. For total notes of 1k/10k/50k pass `background = target - len(dataset.notes)`. [VERIFIED: runner.py read]
- `eval.background.generate(50000)` yields 50,000 unique texts and ids in 0.8 s, and smaller counts are prefixes of larger ones (deterministic). [VERIFIED: ran it]
- Cost, measured on this machine: `Repository.add_note` with a 768-d vector takes 8 to 11 ms per note (about 8 to 9 minutes for 50k). Embedding 50k texts with gemma on CPU is about 8.6 ms per text single (about 7 minutes) the first time; later runs are cache hits. [VERIFIED: probe; embed time from STACK table in CLAUDE.md]
- **Cache size warning**: `EmbeddingCache` stores each vector as JSON text (about 14 kB per 768-float line) and loads the whole file into Python lists on construction: roughly 700 MB on disk and over 1 GB in RAM at 50k. `.eval-cache/` is gitignored. This machine has 64 GB RAM and 39 GB free disk, so it works; say so in the plan. [ASSUMED: sizes computed from float formatting, not measured]
- **Latency measured** (random unit vectors, fake embedder, same TypeDB container, `RecallReader` + `RecallEngine`):

| Notes | Floor | Vector stage p50 | Engine total p50 |
|-------|-------|------------------|------------------|
| 500 | 0.0 | 14.7 ms | 24.7 ms |
| 2,000 | 0.0 | 45.5 ms | 54.2 ms |
| 6,000 | 0.0 | 112.0 ms | 120.4 ms |
| 10,000 | 0.42 | 36.7 ms | 37.3 ms |
| 20,000 | 0.42 | 88.6 ms | 89.3 ms |

[VERIFIED: live probe, 15 recalls per size; random vectors are mostly below the 0.42 floor so downstream stages ran empty; real clustered embeddings add concept/expand/rank time, which was 1 to 3 ms in the floor-0 runs] Scaling is linear (exact scan, by design: queries.py `vector_candidates` docstring says moving `is_recallable` into the search stage flips the planner to the lossy ANN path). Extrapolation to 50k at floor 0.42 is about 0.2 to 0.45 s; at floor 0.0 it would be near 1 s. [ASSUMED: extrapolation]. If the real 50k run shows p95 near the 1.5 s deadline, the plan needs a contingency (raise floor, lower `vector_limit`, or accept and document), so make the 50k assertion's failure a visible report, not a silent flake.
- What "within its deadline" must measure: engine `total` (includes embed) is the main signal, plus the plugin-level `prefetch()` wall time in one 50k smoke check (adds filter, thread spawn, render). The deadline is `deadline_s = 1.5` in `TypeDBBrainProvider.__init__`. [VERIFIED: hermes_plugin.py:254]
- Also report hit@5 at each N (`metrics["overall"]["hit@5"]`) so the 50k number can be compared with the dev 0.8265; assert cross-project leaks 0 via the existing canary (the runner raises on it).
- Marker: add `slow` to `pyproject.toml` markers and to the `addopts` exclusion list so `uv run pytest` and `-m integration` stay fast (a test marked both `integration` and `slow` is deselected by the existing `not slow`). Write `eval/results/volume-<N>.json` (not committed unless wanted).
- Batch seeding option (not required): `Repository.commit(CommitPlan)` writes many notes in one transaction; if 50k seeding is too slow, a bulk seed helper in `eval/seed.py` that uses multi-row `given` for `insert_note` could cut it, but that is unmeasured. [ASSUMED]

## Audit secrets (EVAL-08)

- Reads: note `content` (all, including retracted placeholder text), episode `transcript`, concept `concept_name`; for each, run detection and print `id`, `field`, family name; exit 1 on findings, 0 otherwise; never print the value. Use fetch/select reads in a READ transaction; at 50k notes a Python loop is fine.
- `core/secrets.py` has no detection API with kinds: `_scan(text)` returns `(start, end)` only, families carry `.name` (`_Family(name, regex, ...)`). Add one pure function (for example `detect(text, exact=()) -> list[str]` of family names) next to `redact`, reusing `_scan`/`_literal_spans`; do not duplicate patterns. The shortest correct finding test is `redact(text) != text`; family names are for reporting. [VERIFIED: secrets.py read]
- Use `exact_values=env_secret_values` (the default) so this process's own secret env values are also flagged, and report that the environment layer was on.
- A masked value (`[REDACTED]`, or Hermes' head...tail mask) must not be a finding: `redact` leaves already-masked text unchanged by construction; add a regression test with `core.tools.is_masked`-shaped text.
- The test seeds a secret past the filter by writing raw TypeQL through the test `Scratch`/`db` fixture (the Repository refuses non-`CleanText`) into a `test_` database, runs `main(["audit-secrets", slug], ...)` and asserts exit 1, the id and kind in stdout and the value absent from stdout and stderr.
- CLI wiring: `_parser()` in `cli/__init__.py` adds a subcommand; `_curate`-style gate (`inspect_project` + `open_project`) for the version check; `main()` already prints only codes on unexpected errors.

## Heldout gate (EVAL-03)

- Target and invariants: `eval/target.toml` (`value = 0.7163` hit@5, `stale_leak = 0`, `cross_project_leaks = 0`). [VERIFIED: file read]
- `eval/heldout.py` already has `load_heldout(path, manifest_path, *, confirm=False)` which refuses without `confirm=True`, checks 0600/0700 modes, the manifest shape and the sha256. `eval/runner.py` states it never imports `eval.heldout`; the gate module is the only caller (D-21). Heldout plaintext is `~/.local/share/typedb_brain/heldout/heldout-v1.jsonl`; research did NOT open it.
- Gate command design: `python -m eval.heldout_gate [--confirm-heldout]`. Without the flag: print the pre-run report and exit 0 without touching the plaintext (read only `eval/results/dev-calibrated.json`, `eval/target.toml`, `eval/heldout/MANIFEST.json`). With the flag: append a `started` line to `runs.jsonl` (0600, next to the sealed set) BEFORE loading, run, append the outcome, write `eval/results/heldout-<date>.json`. A second `--confirm-heldout` run must still be allowed but logged (it is a gate, not a lock); add an extra refusal when `runs.jsonl` already has a completed run unless `--again` (planner's call).
- **Pre-run report content (from `eval/results/dev-calibrated.json`, dated 2026-12-15):** dev overall hit@5 0.8265 against target 0.7163 (margin +0.110); stale_leak 0. Weakest categories by hit@5: paraphrase 0.5714, gated 0.7143, anaphora 0.7857, then cross-lingual 0.8571 and multihop 0.8571; direct and temporal-current 1.0. Injected-irrelevant is 0.8406 overall, near-domain negative leak 5/7 (STATE). [VERIFIED: dev-calibrated.json metrics read; STATE blockers] Predicted pass: likely, on the overall hit@5 metric, because dev leads the target by 0.11, but the heldout is smaller (>=60 queries, >=10 per category) so the confidence interval is wide, and paraphrase (0.57) and gated (0.71) sit at or below the target on dev; the invariant "0 cross-project leaks" is enforced by the canary, but "0 stale leak" on heldout is unmeasured. [ASSUMED: prediction; the user decides]
- Global rule (user CLAUDE.md): the plan MUST make the gate run a `checkpoint:human-verify` step that shows this report and waits for explicit confirmation. Never run it autonomously.

## Release (EVAL-06)

- `scripts/hermes-install-rehearsal` already runs `"$hermes" plugins install "file://$REPO_ROOT#src/typedb_brain" --ref "$SHA" --enable --yes-deps` in a scratch `HOME`/`HERMES_HOME`, checks `plugin.yaml`, `memory.provider`, `plugins validate`, loads on pinned v1.0.2 and v1.0.3. It requires `git status --porcelain -- src/typedb_brain` clean and network (github clones for `hermes-ref-up`, pypi for PM). [VERIFIED: script read]
- `--ref` takes only a 40-hex SHA (`_normalize_exact_revision`); resolve the tag with `git rev-parse v0.1.0^{commit}` (an annotated tag's own object id would be rejected). Currently no tags exist; HEAD is `6f4fa484107c2d9b0c65394e49ff2254306c548c`, which will change after the README, gate and code commits. Order: finish all commits, run rehearsal at final HEAD, then tag that commit, record the SHA in the README install line and the runbook. A README edit after tagging means the tag is not the README commit: the README may print `git rev-parse v0.1.0^{commit}` instead of a literal SHA, or tag after the README commit. [VERIFIED: tags empty; ASSUMED: order recommendation]
- **Pinned installs reject `hermes plugins update`**: `_pull_plugin_update` raises `Plugin '<name>' is pinned to <rev>. To move it, run hermes plugins install <source> --force --ref <40-character commit SHA>`, and `check-updates` reports `pinned @ <sha12>`. So the plan's "real update over an installed plugin" is: install v0.1.0 SHA, then in a scratch clone create a trivial second commit, run `install --force --ref <new sha>` and `plugins list`/load check, and also assert that `hermes plugins update typedb_brain` refuses with the pinned message (documented behaviour TaxOn relies on). A literal core `hermes update` modifies the Hermes checkout itself and should not be run against `.hermes-ref`; the rehearsal's existing step 8 (load on v1.0.3 without reinstall) is the accepted proxy. [VERIFIED: `.hermes-ref/hermes_cli/plugins_cmd_update.py:23-35,117-122`, `plugins_updates.py:116-120`]
- **Rehearsal cleanup race** (SECURITY follow-up 6): `cleanup()` runs `rm -rf "$SCRATCH"` while a Hermes child may still hold files; add a wait or kill of the child process group before the `rm` (the script already retries `rm` once). [VERIFIED: script lines 31-35]
- **README** exists (75 lines, install command still uses `https://github.com/<owner>/<repo>`). Update for: `file://` install line with the tag SHA; data flow; Gemma license; extraction off switch; `brain purge` and `brain audit-secrets`; spool and export locations. Facts verified in code: extraction runs through the host `PluginLlm(plugin_id="typedb_brain")` under auxiliary task `typedb_brain_extraction` (user repoints it in `auxiliary.typedb_brain_extraction`); `memory.extraction` in config.yaml switches it off (`false/off/no/0`), unreadable config fails closed (off); extraction input is secret-filtered before spooling and before the host call; embeddings are local (fastembed, `google/embeddinggemma-300m`, Gemma Terms of Use, about 1.2 GB download). [VERIFIED: hermes_plugin.py:113,130-131,198-202,1175-1189; CLAUDE.md STACK table for the license text "gemma"] There is no LICENSE file in the repo; the README should state the repository's own license intent or "none yet" so TaxOn does not assume one. [ASSUMED]
- IN-05 (scratch `.env` retention): `tests/hermes_e2e/conftest.py` writes the profile `.env` with the real brain password under pytest `tmp_path`, which pytest keeps (default retention keeps the last 3 basetemps). Fix by `pytest_configure` `tmp_path_retention_policy = "none"` for the e2e tier or an explicit `shutil.rmtree` in the fixture teardown. Not re-read this session; the fix shape is [ASSUMED].

## Common Pitfalls

### Pitfall 1: verifying purge with a full-string grep
**What goes wrong:** the grep reports clean while the value sits in WAL/SST split across key segments (P10). **Avoid:** window grep (8 chars, stride 1) and include a head-position, long-note and end-position secret in the rehearsal fixture. **Warning:** a control grep run BEFORE the purge fails to find the seeded secret: the test must assert the control finds it first, otherwise the final "nothing found" is vacuous.

### Pitfall 2: `delete $n` without deleting its relations first
Fails at commit with `[CNT5]` for notes in `retraction`/`review`/`mention` (roles `@card(1)`). Delete relations first, in one transaction with the note.

### Pitfall 3: same placeholder for two concepts
`[CNT9]` key violation. Use a per-concept random placeholder such as `[purged-<8 hex>]` (do not derive it from the secret or from the old name).

### Pitfall 4: empty given rows
`[QEX23]`. Skip the query when there are no matches.

### Pitfall 5: `contains` is case-insensitive
Matches over-select (and under-report nothing). The preview lists exactly what will be removed; do the Python re-check with `casefold()` for the preview mask and do not claim an exact match.

### Pitfall 6: purge while the plugin is running
The writer retries into a database that vanishes during the rebuild window; sessions must be stopped. State it in the confirmation text and the runbook.

### Pitfall 7: exports made between the in-place delete and the clean export
Order is fixed by CONTEXT: old exports are deleted only after the new clean export verifies; the new export is taken after the in-place delete so it never contains the value (P8).

### Pitfall 8: the secret enters purge through the shell
`getpass` only; also never log the value, never put it in exceptions (the CLI prints only codes for unexpected errors: keep that); pass it only as a `given` row.

### Pitfall 9: volume cache memory
50k vectors cached as JSON text is about 700 MB and loads fully into RAM (see Volume).

### Pitfall 10: heldout run counted twice
The loader checks nothing about prior runs; the gate command owns the log and the refusal.

## Code Examples

```python
# Window patterns for the residue grep (sketch; planner/executor writes the real helper + tests)
def windows(secret: str, n: int = 8) -> list[str]:
    s = secret
    return [s] if len(s) <= n else sorted({s[i:i + n] for i in range(len(s) - n + 1)})
# host:      subprocess.run(["grep", "-rlaF", "-f", patterns_file, str(tree)])
# container: docker exec hermes-brain-typedb grep -rlaF -f /tmp/p /var/lib/typedb/data   (copy patterns in with docker cp)
```

```python
# Source: probed this session; same shapes as repository.run_write usage
def purge_notes(driver, db_name, note_ids):
    rows = [{"i": i} for i in note_ids]
    if not rows:
        return
    run_write(driver, db_name, lambda q: (q(DELETE_NOTE_RELATIONS, rows), q(DELETE_NOTE, rows)))
```

```toml
# pyproject.toml addopts, extended (one new marker)
addopts = "-m 'not integration and not rehearsal and not model and not hermes and not hermes_e2e and not slow'"
```

## State of the Art

| Old approach | Current | Impact |
|--------------|---------|--------|
| Native TypeDB delete assumed to clear storage | In-place delete leaves the value in the WAL (P2) | Rebuild required |
| `hermes plugins update` | Pinned installs refuse it; move with `install --force --ref` | Release docs must say so |

## Runtime State Inventory (purge treats removal as a data migration)

| Category | Items found | Action |
|----------|-------------|--------|
| Stored data | TypeDB `note.content`, `episode.transcript`, `concept.concept_name`, vectors, WAL/SST/checkpoint of the project database | in-place delete/redact then rebuild |
| Live service config | none (no UI-held config); Hermes session store holds raw text outside this tool | runbook: clear separately |
| OS-registered state | none | none |
| Secrets/env vars | the purged value may also be in a user's `.env`; `SecretFilter` exact-values layer | runbook mention |
| Build artifacts | export directories (`data.jsonl` plaintext, `data.typedb`), spool `jobs/` `failed/` `.tmp`, eval cache (embedding vectors keyed by text hash, no text) | scan and delete/rewrite; `.eval-cache` holds no text |

## Assumptions Log

| # | Claim | Section | Risk if Wrong |
|---|-------|---------|---------------|
| A1 | 8-char stride-1 windows are enough to catch every residue split | Purge | A residue could pass; mitigate with the three-position rehearsal fixture |
| A2 | 50k prefetch p95 lands well under 1.5 s at floor 0.42 (extrapolated from 20k) | Volume | The EVAL-07 assertion may fail; needs a contingency decision |
| A3 | Seeding is the dominant cost; batch seeding could cut it | Volume | Longer test runtime only |
| A4 | The IN-09 fix (open succeeded + CXN39 => bounded retries) is right | Drills | A real outage mid-write could be dropped after 3 timeouts; the open-first check limits this |
| A5 | e2e `.env` retention fix shape (tmp_path retention) | Release | Secret stays on disk |
| A6 | Retained sha256 of retracted-note text is an acceptable residual | Purge | Low-entropy secret could be guessed from the hash |
| A7 | Heldout will likely pass | Heldout | Prediction only; user decides |
| A8 | Embedding cache size 700 MB / 1 GB RAM at 50k | Volume | Disk/RAM surprise |
| A9 | Repo licence statement in README | Release | Misread terms |

## Open Questions (RESOLVED)

1. **Supersession after a purge.** Deleting a note that superseded an older note resurrects the older note. Recommendation: the preview prints the count of notes that become current again, and the purge records nothing extra (never invent knowledge); the user can retract them with `brain notes retract` afterwards. Planner/user to confirm.
   - **RESOLVED (O-1):** the purge preview prints the count of un-superseded notes (notes that become current again); the purge records nothing extra and the user can retract them afterwards with `brain notes retract`. Planned in 06-03 (database side) and 06-10 (preview).
2. **Heldout re-run policy.** Refuse a second confirmed run unless an extra flag, or only log it? Recommend refuse-by-default (`--again`).
   - **RESOLVED (O-2):** the heldout gate refuses a second confirmed run unless `--again` is passed. Planned in 06-06 (`eval/heldout_gate.py`).
3. **Spool rewrite or delete?** Recommend rewrite with placeholder for `jobs/` (keeps unextracted turns) and delete for `failed/` and `.tmp`; the planner may simplify to delete-all-matching.
   - **RESOLVED (O-3):** matching spool files in `jobs/` are rewritten with the placeholder; matching `failed/` and `.tmp` files are deleted. Planned in 06-04.
4. **Volume floor.** If 50k at the production floor is slow on real vectors, which knob (floor, `vector_limit`) is allowed to change? Out of this phase's "no new recall features" unless the user agrees.
   - **RESOLVED (O-4):** a 50k miss (total recall p95 above the 1.5 s prefetch deadline) stops at a user checkpoint; floor and `vector_limit` never change silently, and any change goes through the user's choice at that checkpoint. Planned in 06-06 Task 3.

## Environment Availability

| Dependency | Required by | Available | Version | Fallback |
|------------|-------------|-----------|---------|----------|
| Docker + `hermes-brain-typedb` | all integration, purge, volume | yes | Docker 29.8.2, `typedb/typedb:3.16.0-rc1` on 127.0.0.1:1760 | none |
| uv / Python | everything | yes | uv 0.13.15, Python 3.14.8 | none |
| `.hermes-ref/.venv/bin/hermes` | e2e drills, rehearsal | yes | pinned v1.0.2 | `scripts/hermes-ref-up --venv` |
| `.hermes-ref-v1.0.3` | rehearsal step 8 | yes | v1.0.3 | `scripts/hermes-ref-up` |
| gemma model cache | volume with real embeddings, e2e | yes | `~/.local/share/typedb_brain/models` | `python -m eval.models fetch` |
| Network (github, pypi) | rehearsal (`hermes-ref-up`, PM) | not probed | | skip clone steps if refs exist; PM still needs pypi |
| `grep` in TypeDB container | purge rehearsal | yes | `/usr/bin/grep` | host-side copy via `docker cp` |
| `strings`, `zstd`, `python` in container | | no | | use `tr`/`grep -a`; decompress on host |
| Disk / RAM | 50k volume + cache | 39 GB free / 64 GB | | |
| `.env` for brain credentials | integration tests | exists (not read) | | `--load-brain-env` |

Note: reading `.env` from a Bash command is blocked by a project hook; integration commands that need it go through `uv run --env-file .env pytest` run by the user's tooling or the pytest `--load-brain-env` option (the conftest reads it in-process).

## Validation Architecture

(`workflow.nyquist_validation` is false in config; included because the request asked for it.)

### Test Framework
| Property | Value |
|----------|-------|
| Framework | pytest 9.2.0 (`pyproject.toml`), markers `integration`, `rehearsal`, `model`, `hermes`, `hermes_e2e`, new `slow` |
| Config | `pyproject.toml` `[tool.pytest.ini_options]` |
| Quick run | `uv run pytest -q` (unit only) |
| Integration | `uv run pytest --load-brain-env -m integration` |
| Contract | `uv run pytest -m hermes` |
| E2E | `uv run pytest --load-brain-env -m hermes_e2e` |

### Phase Requirements to Test Map
| Req | Behaviour | Type | Command | Exists |
|-----|-----------|------|---------|--------|
| STOR-08 | purge deletes notes+relations, redacts transcript/concept, rebuilds, counts match, old exports gone, spool clean; control grep finds before, window grep finds nothing after (long note, head, end positions); failed restore keeps clean export and prints restore command | integration | `uv run pytest --load-brain-env -m integration tests/integration/test_purge.py` | Wave 0 |
| STOR-08 | structural: new mutations allow-listed; DB `.delete()` only in lifecycle | unit | `uv run pytest tests/unit/test_structural.py` | update |
| STOR-08 | secret read via getpass not argv; slug confirmation; masked preview | unit | `uv run pytest tests/unit/test_cli_purge.py` | Wave 0 |
| EVAL-08 | audit-secrets finds seeded secret, prints id/field/kind only, exit 1; clean db exit 0; masked text not flagged | integration + unit | `uv run pytest --load-brain-env -m integration tests/integration/test_audit_secrets.py` | Wave 0 |
| EVAL-09 | burst of recalls gives at most one touch per note per interval; recall never writes; shutdown flush; failed flush retained | contract | `uv run pytest -m hermes tests/hermes_contract/test_last_used.py` | Wave 0 |
| EVAL-04 | embedder hang, extractor raise: p95 turn latency within margin of baseline, one bounded stall | contract | `uv run pytest -m hermes tests/hermes_contract/test_drills.py` | Wave 0 |
| EVAL-04 | TypeDB stopped/hung mid-session | e2e | `uv run pytest --load-brain-env -m hermes_e2e tests/hermes_e2e/test_resilience.py` | exists |
| EVAL-04 (IN-09) | write that always times out does not block the queue head | contract | `uv run pytest -m hermes tests/hermes_contract/test_sync_turn.py -k timeout` | Wave 0 |
| EVAL-07 | volume 1k/10k/50k: p50/p95, hit@5, canary 0 leaks, p95 under deadline at 50k | integration slow | `uv run pytest --load-brain-env -m "integration and slow" tests/integration/test_volume.py` | Wave 0 |
| EVAL-03 | gate without flag prints report and exits, no plaintext read; with flag logs started+outcome; refuses missing/changed manifest | unit | `uv run pytest tests/unit/test_eval_heldout_gate.py` | Wave 0 |
| EVAL-03 | the actual heldout run | manual (human checkpoint) | `uv run python -m eval.heldout_gate --confirm-heldout` | human only |
| EVAL-06 | install at tag SHA, validate, load; pinned update refusal; force-reinstall at new SHA | rehearsal | `scripts/hermes-install-rehearsal` | extend |
| EVAL-06 | README states data flow, licence, off switch | unit | `uv run pytest tests/unit/test_readme.py` (greps required phrases) | Wave 0 |
| EVAL-05 | recall of earlier-session facts over the daily-driver period | manual | user confirmation | human only |

### Sampling Rate
- Per task commit: `uv run pytest -q` plus the touched module's contract/integration file.
- Per wave merge: `uv run pytest -q && uv run pytest -m hermes && uv run pytest --load-brain-env -m integration`.
- Phase gate: all of the above, `-m hermes_e2e`, `-m "integration and slow"`, `scripts/hermes-install-rehearsal` at release HEAD, then the human-checkpoint heldout run, then the tag.

### Wave 0 Gaps
- [ ] `tests/integration/test_purge.py`, `test_audit_secrets.py`, `test_volume.py`
- [ ] `tests/hermes_contract/test_last_used.py`, `test_drills.py`
- [ ] `tests/unit/test_cli_purge.py`, `test_eval_heldout_gate.py`, `test_readme.py`
- [ ] `slow` marker in `pyproject.toml`; `_ALLOWED_MUTATIONS` update in `test_structural.py`

## Security Domain

| ASVS category | Applies | Control |
|---------------|---------|---------|
| V2 Authentication | no (TypeDB creds already handled) | n/a |
| V4 Access Control | yes | purge only for the named project database; confirm by typing the slug; only `test_` databases in tests |
| V5 Input Validation | yes | secret and slug validated (`parse_slug`), values only via `given` rows; never string-built TypeQL |
| V6 Cryptography | no new | sha256 manifest check reused |
| V7 Error handling and logging | yes | no secret in argv, logs, exceptions or previews beyond head/tail mask |
| V8 Data protection | yes | 0700/0600 for exports, spool, `runs.jsonl`; residue verification on disk |

| Threat | STRIDE | Mitigation |
|--------|--------|------------|
| Secret leaks through the purge input path (argv, history, ps, logs) | Information disclosure | `getpass`, error codes only, test that stdout/stderr never contain it |
| Residue in WAL/SST/exports/spool/Docker logs | Information disclosure | rebuild + window grep + old export deletion; logs checked clean (P1) |
| Data loss on a failed rebuild | Denial/Tampering | clean export verified before drop; restore command printed; old exports deleted last |
| Purge run against the wrong project | Tampering | slug confirmation, version gate via `inspect_project` |
| Heldout leakage (plaintext read or repeat runs) | Information disclosure | never opened in research; gate logs; manifest sha check |
| Hung/raising components degrade turns | DoS | drills above |

## Sources

### Primary (HIGH)
- Live probes against `hermes-brain-typedb` (typedb 3.16.0-rc1, driver 3.16.0rc0) on 2026-12-15/16, all in `test_*` databases that were deleted: purge_probe2/3, contains_probe, scale_probe (scripts kept only in the session scratchpad)
- Repository files read this session: `adapters/typedb/export.py`, `lifecycle.py`, `repository.py`, `queries.py` (relevant parts), `schema/0001_initial.tql`, `0003_extraction.tql`, `extraction/spool.py`, `hermes_plugin.py` (writer, prefetch, shutdown, extraction switch), `core/secrets.py`, `cli/__init__.py`, `eval/runner.py`, `eval/heldout.py`, `eval/seed.py`, `eval/cache.py`, `eval/target.toml`, `eval/results/dev-calibrated.json`, `tests/hermes_e2e/test_resilience.py`, `tests/hermes_contract/test_prefetch.py`, `tests/unit/test_structural.py`, `scripts/hermes-install-rehearsal`, `pyproject.toml`, `plugin.yaml`
- Hermes v1.0.2 source in `.hermes-ref`: `hermes_cli/plugins_cmd_update.py`, `plugins_updates.py`, `plugins_cmd_git.py`, `plugins/plugin_storage.py`
- TypeQL skill (delete/update/given syntax)

### Secondary (MEDIUM)
- `.planning/phases/05-*/05-SECURITY.md` follow-ups; STATE.md blockers

## Metadata

**Confidence breakdown:**
- Purge mechanics: HIGH (executed)
- Writer/batching design: MEDIUM-HIGH (code read, design not executed)
- Volume at 50k: MEDIUM (measured to 20k, extrapolated)
- Release flow: HIGH for pin/update semantics (source), MEDIUM for ordering advice

**Research date:** 2026-12-16
**Valid until:** until the next RC bump (storage/WAL behaviour can change) or 30 days
