---
phase: 06-hardening-release-gates
reviewed: 2026-12-16T00:00:00Z
depth: standard
files_reviewed: 49
files_reviewed_list:
  - .gitignore
  - README.md
  - docs/runbooks/purge.md
  - eval/heldout_gate.py
  - pyproject.toml
  - scripts/hermes-install-rehearsal
  - src/typedb_brain/adapters/typedb/export.py
  - src/typedb_brain/adapters/typedb/incident.py
  - src/typedb_brain/adapters/typedb/lifecycle.py
  - src/typedb_brain/adapters/typedb/queries.py
  - src/typedb_brain/adapters/typedb/repository.py
  - src/typedb_brain/backend.py
  - src/typedb_brain/cli/__init__.py
  - src/typedb_brain/cli/purge.py
  - src/typedb_brain/cli/spool.py
  - src/typedb_brain/core/secrets.py
  - src/typedb_brain/extraction/pipeline.py
  - src/typedb_brain/extraction/schema.py
  - src/typedb_brain/extraction/spool.py
  - src/typedb_brain/hermes_plugin.py
  - tests/fake_graph.py
  - tests/hermes_contract/fakes.py
  - tests/hermes_contract/test_drills.py
  - tests/hermes_contract/test_extraction_hooks.py
  - tests/hermes_contract/test_last_used.py
  - tests/hermes_contract/test_sync_turn.py
  - tests/hermes_e2e/conftest.py
  - tests/integration/test_audit_secrets.py
  - tests/integration/test_extraction_store.py
  - tests/integration/test_heldout_gate.py
  - tests/integration/test_incident_purge.py
  - tests/integration/test_purge.py
  - tests/integration/test_purge_rehearsal.py
  - tests/integration/test_spool_cli.py
  - tests/integration/test_volume.py
  - tests/integration/test_writes.py
  - tests/past_filter.py
  - tests/unit/test_cli.py
  - tests/unit/test_cli_purge.py
  - tests/unit/test_cli_spool.py
  - tests/unit/test_eval_heldout_gate.py
  - tests/unit/test_extraction_schema.py
  - tests/unit/test_migrations.py
  - tests/unit/test_pipeline.py
  - tests/unit/test_readme.py
  - tests/unit/test_runbook.py
  - tests/unit/test_secrets.py
  - tests/unit/test_spool.py
  - tests/unit/test_structural.py
findings:
  critical: 0
  warning: 4
  info: 4
  total: 8
status: issues_found
---

# Phase 6: Code Review Report

**Reviewed:** 2026-12-16
**Depth:** standard
**Files Reviewed:** 49
**Status:** issues_found

## Summary

Production source (purge, incident, export, spool, plugin, secrets, heldout gate, rehearsal script) was read in full and traced; the Phase 6 diff against 86591ee was read line by line. Tests were skimmed for reliability (sleeps, skips, tautologies) and spot-read where they pin behaviour; only the two test findings below matter. No injection, SQL/TypeQL, path-traversal or hardcoded-secret problem was found: every TypeQL value goes through given rows, identifiers come from enums, and no printed text in purge carries the value (the audit's R-1/R-2 residuals were not re-raised).

The real defects are behavioural: one silent extraction-loss bug in the spool (confirmed by running it), one purge CLI/runbook mismatch that can make purge report success while a plaintext copy remains in the default spool or export directory, one latent project-isolation hole on re-`initialize()`, and a heldout-gate provenance gap. Candidates for the v0.1.1 patch: WR-01 and WR-02 first.

Ruff (F, B) is clean on src/ and eval/; two B905 (`zip` without `strict`) in tests/past_filter.py-style test helpers only.

## Warnings

### WR-01: Spool jobs containing U+2028, U+2029 or U+0085 can never be loaded (silent, permanent loss of that extraction window)

**File:** `src/typedb_brain/extraction/spool.py:131,200` (writer at 180-194)
**Issue:** `Spool.write` serialises each line with `json.dumps(..., ensure_ascii=False)`, which does not escape U+0085, U+2028 or U+2029. `Spool.load` and `scrub_job` then read with `str.splitlines()`, which does split on those three characters. A turn whose text contains one of them (common in text pasted from web pages, PDFs, JS/JSON source) is cut mid-string into an invalid JSON fragment. Reproduced:

```
s.write(Job(..., turns=(Turn(0,"user","hello\u2028world ...", ...),)))
s.load(job_id)   # -> None
```

`load` returns `None`, `ExtractionWorker.process` maps that to `"missing"` without adding the id to `_attempted`, the file stays in `jobs/`, and `_enqueue_pending` re-queues it every 30 s for the life of the session. Nothing is logged, the window is never extracted, and because `job_id_for(keys)` is deterministic, `Spool.write` ("same id means same content") never replaces it. The same `splitlines()` in `scrub_job` makes purge raise "not a job file", so a poisoned job is deleted rather than rewritten (safe, but a side effect of the same bug).
**Fix:** read line-wise on `\n` only, e.g. `path.read_text(encoding="utf-8").split("\n")` (drop the trailing empty element), in both `Spool.load` and `scrub_job`; add a unit test with a turn text of `"a\u2028b\u2029c\x85d"` that round-trips through `write`/`load`.

### WR-02: `--export-root` / `--spool-root` replace the default locations, but the runbook tells the user to add them; purge can exit 0 with plaintext left behind

**File:** `src/typedb_brain/cli/__init__.py:382-383`, `docs/runbooks/purge.md:25`
**Issue:** `export_roots=args.export_root or [DEFAULT_EXPORT_ROOT]` and `spool_roots=args.spool_root or default_spool_roots()` drop the default when any flag is given. The runbook says "Add `--export-root DIR` for every directory you wrote exports into with `brain export --out`, and `--spool-root DIR` ... for the extraction spool of every other Hermes profile; the default spool is ...", which reads as additive. A user following it with a custom `--out` directory (and never the default root) will not scan or clean `~/.local/share/typedb-brain/exports`; a user with a second profile who passes `--spool-root other` will not scan the active profile's spool. Both cases finish with "purged ... files: ..." and exit 0 while the secret remains on disk in the unscanned root. The clean export also lands in `export_roots[0]`, i.e. the custom directory, not the default. The scanned roots are printed, but only before the confirm prompt, and nothing warns that the default root was skipped.
**Fix:** make the flags additive: `export_roots = [DEFAULT_EXPORT_ROOT, *(args.export_root or [])]` (keep the clean-export target explicit, e.g. first user-given root else the default) and `spool_roots = [*default_spool_roots(), *(args.spool_root or [])]`; update the `--help` text to say "in addition to the default". If the replace semantics are intended, change the runbook to say so and print a warning line when the default root is not among the scanned roots.

### WR-03: A second `initialize()` that fails to resolve config leaves the provider writing, and a changed slug keeps writing to the old project's database

**File:** `src/typedb_brain/hermes_plugin.py:402-411, 847-853, 1312-1320, 456-476`
**Issue:** `initialize()` sets `self._slug, self._settings, problem = self._resolve()` and returns early when `problem` is set, but it leaves `self._filter`, `self._writer`, `self._ctx` and the cached `self._backends` untouched. The gates in `sync_turn` and `_hooks_ready` (capture, mirror) check `_filter`/`_writer`/`_ctx` but not `_disabled`, whereas `prefetch`, `on_turn_start` and `handle_tool_call` do. Consequences if Hermes re-initialises the same instance (the code comments cite D-21 "initialize may run again"): (a) after a failed re-resolve, turns keep being enqueued and spooled with `project=None` / `self._slug=None`; (b) if the re-resolve succeeds with a different slug, `_get_backend` returns the already cached backend, which is bound to the previous project's database, so new turns go to the wrong project. That is the one property the project calls its core value (no cross-project leakage). Whether Hermes actually re-initialises an instance with a changed `memory.project` was not verified; the contract notes say a new instance per load, so this is latent.
**Fix:** at the top of `initialize()`, if the resolved slug/settings differ from the current ones, close and clear `self._backends` (under `_backend_lock`); add `self._disabled` to the `sync_turn` and `_hooks_ready` guards.

### WR-04: The heldout gate records HEAD but not whether the working tree is dirty

**File:** `eval/heldout_gate.py:122-131, 178-179, 222-230`
**Issue:** The gate guards against recall-config drift (`config_matches`) but `_head()` only runs `git rev-parse HEAD`. A confirmed run on a tree with uncommitted retrieval, extraction or embedding changes is logged as if it ran on that commit, in both `runs.jsonl` and the committed result file. For a single-use measure whose docstring says "the heldout measures; it never trains", the provenance of what was measured is the evidence. (The v0.1.0 run is already done; this is for any `--again` run and for the audit trail.)
**Fix:** also run `git status --porcelain -- src eval` and either refuse a confirmed run on a dirty tree or record `"dirty": true` in `base` and in `result["gate"]`.

## Info

### IN-01: Verdict rounds to 4 places, prediction does not

**File:** `eval/heldout_gate.py:77-79 vs 215`
**Issue:** `predict` compares the raw point value to the target (`point < target` -> "fail"), while the gate passes when `round(hit5, 4) >= round(target, 4)`. A dev point of 0.71628 against 0.7163 is predicted "fail" but would pass on the heldout at the same value. Boundary only, but the pre-run report is what the user decides on.
**Fix:** apply the same rounding in `predict`.

### IN-02: `brain spool --retry` resets the batch before it knows the file can be moved

**File:** `src/typedb_brain/cli/spool.py:41-61`
**Issue:** `backend.mark_batch(... PENDING, attempts=0)` runs first; if `spool.requeue` then returns False (a job with that id is already pending) the graph state was reset but the failed file stays, and the output says "not moved". Harmless today (the pending job will process the same batch) but the order is the wrong way round for a retry that is meant to be idempotent.
**Fix:** check `not (spool_root/"jobs"/name).exists()` before the graph write, or requeue first and mark second.

### IN-03: Hard-coded personal absolute path in the README and pinned by a test

**File:** `README.md:16,28`, `tests/unit/test_readme.py:12`
**Issue:** The documented install command contains `/Users/cell/dev_local/hermes-second-brain`, and `test_readme_names_the_release_data_flow_licenses_and_commands` asserts that exact string, so the test cannot pass for any other checkout of the doc (and enshrines a user-specific path). Fine while there is no remote; it will have to be edited the day one exists.
**Fix:** use `"$(git rev-parse --show-toplevel)"` in the README and assert the `file://` prefix and `#src/typedb_brain` suffix instead of the full path.

### IN-04: Runbook step 4 tells the user to `brain restore` in a case where it must refuse

**File:** `docs/runbooks/purge.md:36-40`
**Issue:** "restore failed, or the process died after `clean export: DIR`: restore from that directory" is only right when the database was already dropped. If the process died between the clean export and the drop (or the drop failed), the database still exists and `restore_project_db` raises `ProjectExists`; the right action is `brain purge SLUG --rebuild` (the next bullet). The purge command's own failure messages do distinguish the cases; the runbook merges them.
**Fix:** split the bullet: "database gone -> `brain restore`; database present -> `brain purge SLUG --rebuild`".

---

_Reviewed: 2026-12-16_
_Reviewer: Claude (gsd-code-reviewer)_
_Depth: standard_
