# Phase 6: Hardening & Release Gates - Context

**Gathered:** 2026-12-15
**Status:** Ready for planning

<domain>
## Phase Boundary

The brain is shown to be robust and accurate at recall, is used daily, and ships as a tagged release that can be pinned. This phase delivers fault drills, volume tests at 1k/10k/50k notes, batched `last_used_at` writes, `brain audit-secrets`, `brain purge` (the single documented exception to never-delete) with a rehearsal, the single-use heldout gate command and its run, a README, and the tagged release `v0.1.0` installable via `hermes plugins install … --ref <40-char sha>`. The daily-driver period (EVAL-05) runs on the tagged release and is human-verified. Requirements: EVAL-03..EVAL-09, STOR-08.

Out of scope: new recall features, new extraction features, Obsidian export, a public remote.

</domain>

<decisions>
## Implementation Decisions

### Purge (STOR-08)
- Target is a secret value read from a no-echo prompt (`getpass`), never from argv, so it never lands in shell history or the process list. Purge finds every note, episode transcript, concept name and extraction spool file (including `failed/`) containing it, shows masked previews (head/tail only), and requires typing the project slug to confirm — **Reversibility:** one-way — it deletes data; the input path decides whether the secret leaks again during the purge itself
- Matching notes are hard-deleted together with their relations (mentions, links, review, retraction, derivation). Transcripts and concept names keep their node; the value is replaced by a fixed placeholder — **Reversibility:** one-way — deleted knowledge cannot be restored; this is the only delete path and is documented as such
- After the in-place deletion, the database is rebuilt (export, delete database, re-import, counts checked against the manifest) so the value no longer sits in TypeDB WAL or SST files — **Reversibility:** one-way — dropping the old database is irreversible; a failed re-import must leave the clean export on disk and stop with a clear restore command, never lose data
- Old export directories that contain the value are deleted only after a fresh clean export has been written and verified. Hermes' own session store is out of scope; the purge runbook says to clear it separately — **Reversibility:** one-way — deleted exports are gone; ordering protects against losing the only copy
- Purge is rehearsed on a `test_` database (seed a secret past the filter, purge, then audit-secrets and a raw grep of the export, spool and database files find nothing)

### Release (EVAL-06)
- Distribution via a local `file://` URL: tag in this repo, TaxOn pins `file:///Users/cell/dev_local/hermes-second-brain#src/typedb_brain` at the 40-char sha. No remote is created and nothing is pushed — **Reversibility:** costly — the URL is part of TaxOn's pin and the install docs; moving to a hosted remote later means a new pin
- Tag `v0.1.0`, matching pyproject `0.1.0` (signals an RC-backed first release on TypeDB 3.16 RC) — **Reversibility:** costly — a published tag and TaxOn pin; retagging breaks the pin

### Gate order
- Tag first, then daily-drive: build, drills, volume, purge rehearsal and the heldout gate run before the tag. The daily-driver period (EVAL-05) runs on the tagged release; phase 6 verification stays `human_needed` until the user confirms recall of facts from earlier sessions. Fixes found in daily use go into a later patch tag

### Plan-check amendments (user, 2026-12-16)
- `brain spool` has no `--clear`: it lists and retries only. Failed extraction jobs stay until `brain purge` or a manual `rm`, so "brain purge is the only command that deletes knowledge" stays exact
- The real core `hermes update` is not run. The accepted proxy: pinned `hermes plugins update` refuses, `hermes plugins install --force --ref <new sha>` moves the pin, then the plugin loads. No network and no Hermes version drift
- Purge keeps its 8-character minimum for the search value. Short PII is handled by `brain notes retract <id>`, and the runbook says so
- "Exports and backups" in STOR-08 means `brain export` directories plus the extraction spool. The runbook lists the other copies (Time Machine, Docker volume snapshots, user copies, Hermes' session store) to clear by hand; the requirement wording may be reworded to match

### Decided autonomously
- [Drills] Q: "Fault drill form" → Selected: "pytest integration tests, one per fault (TypeDB stopped mid-session via tcp_forwarder, embedder hang, extractor raise), each asserting p95 turn latency equals the no-fault baseline within a fixed margin" — tests only
- [Volume] Q: "Corpus at 1k/10k/50k" → Selected: "dev fixtures plus the seeded eval/background.py generator scaled to N, real embeddings cached in .eval-cache/; report p50/p95 prefetch latency and hit@5; assert p95 under the deadline at 50k" — test tooling only
- [Volume] Q: "Where it runs" → Selected: "a slow-marked integration test plus a JSON result in eval/results/volume-*.json, not in the default test run" — one marker
- [Batching] Q: "last_used_at" → Selected: "an in-memory note_id to last-recall-time map in the provider, flushed by the existing writer queue once per interval (default 10 min) and on shutdown; at most one write per note per interval; the recall path never writes" — internal, behind the writer
- [Audit] Q: "brain audit-secrets" → Selected: "brain audit-secrets <slug> runs SecretFilter detection over note content, transcripts and concept names; prints id, field and pattern kind, never the value; exit 1 on findings; a test seeds secrets past the filter" — additive read-only CLI command
- [Heldout] Q: "Gate command" → Selected: "python -m eval.heldout_gate; without --confirm-heldout it prints the pre-run report (dev vs target 0.7163, weakest categories, predicted pass/fail) and exits; the plan runs it as a human checkpoint, never autonomously" — eval tooling, not shipped
- [Heldout] Q: "Run log" → Selected: "append-only runs.jsonl next to the sealed set (0600) plus a result file in eval/results/" — a file location
- [Hardening] Q: "STATE Phase 6 concerns" → Selected: "in scope: IN-09 writer head blocking, IN-05 scratch .env retention, the Phase 5 SECURITY follow-ups, a real hermes update over an installed plugin, and re-running scripts/hermes-install-rehearsal at the release HEAD" — planner scope already assigned to Phase 6
- [Release] Q: "README data flow" → Selected: "extraction sends secret-filtered conversation text to Hermes' host/auxiliary LLM (Anthropic by default), not to Anthropic directly; also the Gemma Terms of Use for embeddinggemma-300m and how to turn extraction off" — docs text

### Claude's Discretion
- Module split for purge and audit-secrets, the purge placeholder text, the flush interval default, the drill latency margin, and the volume-test deadline report layout.

</decisions>

<code_context>
## Existing Code Insights

### Reusable Assets
- `adapters/typedb/export.py`: `export_project` (native snapshot + checksummed manifest, 0700/0600, default root `~/.local/share/typedb-brain/exports`), `count_instances`, `read_manifest`, `load_jsonl`; `restore_project_db` in the CLI path. Purge's rebuild reuses these.
- `adapters/typedb/repository.py`: retraction (`RETRACTED_CONTENT` placeholder), `run_write` (STC2 retry). Schema `0001_initial.tql`: `note` owns `last_used_at @card(0..1)`; relations mention, derivation, review, retraction, note_link subtypes.
- `core/secrets.py` (`SecretFilter`, `ensure_clean`) for audit-secrets detection; `extraction/spool.py` (owner-only JSONL under the plugin data dir) for purge's spool scan.
- `eval/runner.py`, `eval/heldout.py` (loader refuses without confirm=True and matching manifest hash), `eval/background.py`, `eval/cache.py`, `eval/target.toml` (target 0.7163, 0 stale/cross-project leaks).
- `tests/tcp_forwarder.py` for outages; `tests/fake_embedder.py`, `tests/fake_llm.py`; `scripts/hermes-install-rehearsal`.

### Established Patterns
- TypeQL only in query modules, values bound via `given_rows`; each new query shape gets a regression test. Purge's deletes and redactions follow this.
- Hermes imported only in `hermes_plugin.py`; never raise into the host; logs carry codes and counts only.
- Only `test_` databases on 127.0.0.1:1760; scratch HOME and HERMES_HOME in tests.
- `rank.py` already consumes `last_used_at` (stale factor); `recall_read.py` reads it. Recall runs in READ transactions only.

### Integration Points
- CLI `brain` (`cli/__init__.py` `_parser`): add `purge` and `audit-secrets`.
- Provider writer queue (`hermes_plugin.py` `_enqueue_write` / `_write_loop`) gets the `last_used_at` flush; prefetch records recalled ids.
- New `README.md` at repo root; tag on `main`.

</code_context>

<specifics>
## Specific Ideas

- Dev recall weaknesses to report before the heldout gate: injected-irrelevant 0.84, near-domain negative leak 5/7, paraphrase hit@5 0.57.
- The heldout plaintext exists only at `~/.local/share/typedb_brain/heldout/heldout-v1.jsonl` (no backup).
- Global rule: before the heldout run, compare the dev-gate result to the threshold, list the weakest query categories, say whether a pass is expected, and wait for user confirmation.

</specifics>

<deferred>
## Deferred Ideas

- Hosted git remote for the release (later pin change)
- Dashboard and Desktop config-save round trips for `memory.project` and real-model supersede precision: observed during the daily-driver period, not built
- Roadmap wording fixes (Phase 2 criterion 3 NUL "byte-exact"; Phase 6 criterion 5 "sends to Anthropic" should name the host LLM)

</deferred>
