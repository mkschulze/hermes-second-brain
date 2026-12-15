---
phase: 05-extraction-review
plan: 03
subsystem: extraction
tags: [extraction, secrets, spool, schema, safe-04]
requires: [core.secrets, core.render, core.identifiers]
provides:
  - extraction.window (Turn, eligible_turns, split_windows, message_key, job_id_for, worth_extracting, is_summary_row)
  - extraction.spool (Job, MirrorOp, mirror_job_id, Spool)
  - extraction.schema (EXTRACTION_VERSION, EXTRACT_SCHEMA, EXTRACT_INSTRUCTIONS, render_transcript, check_schema, Draft, DraftLink, InvalidOutput, validate_extraction)
  - core.canon (canon_concept, actor_id)
affects: [05-06, 05-07, 05-08, 05-09, 05-10]
tech-stack:
  added: []
  patterns: [filter-then-cap, fail-closed window filter, content-keyed job ids]
key-files:
  created:
    - src/typedb_brain/extraction/__init__.py
    - src/typedb_brain/extraction/window.py
    - src/typedb_brain/extraction/spool.py
    - src/typedb_brain/extraction/schema.py
    - src/typedb_brain/core/canon.py
    - tests/unit/test_extraction_window.py
    - tests/unit/test_spool.py
    - tests/unit/test_extraction_schema.py
    - tests/hermes_contract/test_extraction_markers.py
  modified: []
key-decisions:
  - "Tool rows are capped after the secret filter, never before (security review)"
  - "validate_extraction checks shape against the schema without enums, so an unknown category or link kind drops one item instead of the whole reply"
status: complete
commits: 4
plan_head_before: 86278b50cf1b123db253861379ed360413ecc5c4
plan_head_after: cdb0e2fb05be4b3d1d75deb6637181afebd403fc
actuals:
  tokens: 22000
  tasks: 3
  commits: 4
---

# Phase 5 Plan 03: Extraction input half Summary

Hermes `messages` become a secret-filtered, fence-free, summary-free list of content-keyed turns, spooled as owner-only JSONL, with a versioned prompt, a portable JSON schema and our own validator that enforces SAFE-04 in code.

## What was built

- `extraction/window.py`: `eligible_turns` reads only `role`, `content` and the `_compressed_summary` key. It drops system rows, summary rows (prefix or marker key), both continuation wordings and merged-carrier prefixes (a carrier keeps only the text after the last END marker). It strips `<memory-context>` fences and runs `SecretFilter.clean_window` once over the whole eligible list, so a key split across messages is masked. `FilterRefused` propagates. Keys are `sha256(role|norm|nth)[:32]`; job ids are `xb-` plus 40 hex over project, version and sorted keys.
- `extraction/spool.py`: atomic JSONL job files (`jobs/` 0700, files 0600, temp file with `O_EXCL`), `done` writes the per-session ledger (`ledger/<sha256(session)[:32]>.json`) before unlinking the job, `discard`, `covered`, `pending` (oldest first), corrupt files load as `None`.
- `extraction/schema.py`: `extract_v1`, schema with only `type/properties/required/additionalProperties/enum/items`, no reasoning field, `check_schema`, `validate_extraction` (SAFE-04 cap: user_preference/architectural_rule without a verified user-turn quote become project_fact with `evidence_role` tool or assistant; unverifiable drafts dropped; 20-note cap, 15..400 chars, 8 concepts, dedupe, link remap).
- `core/canon.py`: `canon_concept` (the exact `repository._canon` body; repository untouched) and `actor_id`.
- Contract test pins the copied Hermes markers and checks `is_summary_row` against Hermes' own predicates.

## Verification

- `pytest -q` (whole non-marked suite): 753 passed. `pytest -m hermes tests/hermes_contract/test_extraction_markers.py`: 2 passed. `ruff check` and `ruff format --check` clean.
- The venv, `.hermes-ref` and the model cache do not exist in the worktree; tests were run with the main checkout's `.venv` python and `PYTHONPATH=src` (worktree sources), using the main checkout's `.hermes-ref` for the contract tier. No server-dependent step was needed.

## Deviations from Plan

**1. [Security review, coordinator request] Redact tool text before truncating**
- **Found during:** after Task 1, flagged MEDIUM by a security review.
- **Issue:** `eligible_turns` capped tool rows to `tool_cap` before the filter ran; a cut through a key left a fragment no regex matches.
- **Fix:** filter the whole window first, then cap the cleaned tool text and re-clean the capped text (so the Turn is still a `CleanText`). Test `test_a_key_crossing_the_tool_cap_leaves_no_fragment` (key straddling the cap; no 12-char substring survives).
- **Files:** `src/typedb_brain/extraction/window.py`, `tests/unit/test_extraction_window.py`
- **Commit:** 0e97d92

**1b. [Security review, coordinator request] Steering evidence must support the note text**
- **Issue:** the SAFE-04 gate only checked that `evidence_quote` is a substring of a user turn, so a model steered by tool text could cite a trivial user quote ("ok") for a note whose text came from tool output.
- **Fix:** a steering category (user_preference, architectural_rule) stays only if the normalised quote is at least 15 chars with at least 3 words (`MIN_QUOTE_CHARS`, `MIN_QUOTE_TOKENS`) and at least `MIN_TEXT_SUPPORT` = 0.5 of the note's content words (lower-case word tokens minus a tiny DE+EN stopword set) occur in the quote. Otherwise it is downgraded to project_fact, the note is kept. Tests: "ok" quote, unrelated long quote, two-word quote, English paraphrase stays steering, German case stays steering.
- **Files:** `src/typedb_brain/extraction/schema.py`, `tests/unit/test_extraction_schema.py`
- **Commit:** see `git log` (`fix(05-03): steering evidence must support the note text (security review)`)
- **Trade-off:** no stemming, so a heavy paraphrase ("preferred" vs "prefers") can be downgraded; that errs toward project_fact, the safe side.

**2. [Rule 2 - Security] `actor_id` also hashes provider-key prefixes**
- **Issue:** `parse_id` does not refuse `sk-ant-` + letters-only (the filter's documented false negative, D-04), so the plan's required case `actor_id("chat", "sk-ant-" + "a"*40)` would have stored the raw value.
- **Fix:** a small prefix regex (`sk-`, `pa-`, `ghp_`, `xoxb-` and similar) forces the hashed form. Side effect: an actor name that starts with such a prefix (e.g. `al-ice`) is hashed too; harmless.
- **Commit:** 0a8cafc

**3. [Design] `Turn.text` is a plain `str` after a spool reload**
- `CleanText` cannot be constructed outside `SecretFilter`, and `Spool(root)` has no filter. The file only ever holds cleaned text; `Spool.write` enforces it with `ensure_clean` on every turn and on `MirrorOp.content` / `previous_content` (raises `TypeError` for plain `str`). **Plans 05-06 and 05-07 must pass `CleanText` into `MirrorOp`.**

**4. [Design] `validate_extraction` shape check ignores enums**
- The plan wants unknown categories and the `supersedes` link kind dropped per item, but also `InvalidOutput` when `check_schema` fails. `validate_extraction` therefore calls `check_schema` against `EXTRACT_SCHEMA` with its enums removed, then drops items by allow-list. `check_schema(obj, EXTRACT_SCHEMA)` itself still enforces enums.

## Known risks

- `SecretFilter.clean_window` refuses inputs over 1 MiB in total (`FilterRefused`). With the cap now applied after filtering, a very long tool output inside a large `messages` list can make the whole window refuse. This fails closed (nothing spooled) but could silently skip extraction for huge sessions; the plugin caller (05-07) should bound the message slice it passes in.
- The rolling tail mentioned in D-08 is not part of `eligible_turns` (the interface has no tail parameter); a key split across two separate windows is not caught by this function.

## Known Stubs

None.

## Threat Flags

None. The extraction package imports no driver, Hermes or network module (AST test).

## Self-Check: PASSED

All nine created files exist; commits 0a8cafc, becf1f9, 0e97d92, cdb0e2f are in the branch history.
