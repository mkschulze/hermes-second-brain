---
phase: 05-extraction-review
plan: 10
subsystem: storage
tags: [typedb, repository, export, restore, secrets, ar-04]
requires:
  - phase: 05-02
    provides: Repository.commit/mark_batch/retract, RETRACTED_CONTENT, add_derivation(evidence_role=)
  - phase: 05-03
    provides: core.canon.canon_concept
provides:
  - Repository refuses non-canonical concept names (AR-04 closed at the write boundary)
  - add_note(content_hash=) for JSONL restore of retracted notes
  - JSONL restore keeps a derivation's evidence_role
  - unit guards that commit, mark_batch and retract bind every value through given rows
affects: [05-extraction-worker, brain review, brain export/restore]
tech-stack:
  added: []
  patterns: ["fold with canon_concept, then SecretFilter.clean, then the repository asserts canonical"]
key-files:
  created: []
  modified:
    - src/typedb_brain/adapters/typedb/repository.py
    - src/typedb_brain/adapters/typedb/export.py
    - eval/seed.py
    - tests/unit/test_repository_guards.py
    - tests/unit/test_eval_fixtures.py
    - tests/integration/test_export_restore.py
    - tests/integration/test_history.py
    - tests/integration/test_safe_wire.py
key-decisions:
  - "Restore passes the file's content_hash only for a note whose content is the retraction placeholder; every other note recomputes it from the filtered text"
  - "Kept ensure_clean(name) at each Repository call site (tests/unit/test_structural.py walks for it) and put only the canonical check in a helper"
patterns-established:
  - "Concept names: canon_concept first, SecretFilter.clean second; a masked name is not canonical, so it is refused rather than stored"
requirements-completed: [STOR-07, EXTR-01]
status: complete
commits: 2
plan_head_before: 3a2407609d42e45ba2d6a5098b3c52efe541bc5b
plan_head_after: 38ca163bb4833fe66e60d9127fab01c5981add0d
actuals:
  tokens: 14000
  tasks: 2
  commits: 2
duration: ~40min
completed: 2026-12-15
---

# Phase 5 Plan 10: Canonical concept names and lossless restore Summary

The repository now refuses any concept name that is not already `canon_concept(name)`, closing 03-SECURITY AR-04, and JSONL export/restore keeps a retracted note's original `content_hash` and every derivation's `evidence_role`.

## Accomplishments

- `repository._canon` is gone. `_canonical_name` (used by `add_concept`, `add_mention` and the mention path in `commit`) raises `ValueError("concept name must be canonical: apply canon_concept before SecretFilter.clean")` and never echoes the name. A fullwidth credential is folded by `canon_concept`, masked by `SecretFilter.clean`, and the masked value fails the canonical check, so neither the secret nor a folded credential is stored.
- Callers fold first: `eval/seed.check_clean` now rejects non-canonical fixture concepts before a database is created (the 229 dev-fixture concepts are all canonical, asserted by a new unit test); `test_history.py` and `test_safe_wire.py` use canonical names, and the safe-wire corpus loop expects `ValueError` for masked names. The leak assertions are unchanged.
- `add_note(content_hash=)` accepts only 64 lowercase hex characters. `export._note` uses it for retracted notes; `_HANDLERS["derivation"]` passes `evidence_role`. A comment records that `extraction_batch` and `batch_session` are deliberately not exported.
- `FakeDriver` gained an `empty` set of query texts that answer with zero rows. New unit tests assert that `commit`, `mark_batch` and `retract` put no note id, content, message key, batch key, session id or actor in query text; each arrives in given rows.
- New integration test `test_retracted_note_and_evidence_role_survive_restore` (native and JSONL): original `content_hash`, `[retracted]` content, no embedding, the retraction record and `evidence_role = user` survive, counts match the manifest, and `add_note` for the retracted id still returns False.

## Task Commits

1. Task 1 (tracer): canonical concept names at the write boundary: `a317161`
2. Task 2: lossless JSONL restore and the given-rows guard: `38ca163`

## Deviations from Plan

**1. [Rule 2 - Security] content_hash passed through only for retracted notes**
- **Found during:** Task 2 (the existing `test_a_secret_in_an_imported_note_is_masked` crafted note has no `content_hash`, and a literal `attrs["content_hash"]` would also store an unsalted digest of a secret the filter just masked).
- **Fix:** `_note` passes `attrs["content_hash"]` only when the stored content is `RETRACTED_CONTENT`; otherwise the default (sha256 of the filtered text) applies. The retracted-note round trip still keeps the original hash.
- **Files modified:** `src/typedb_brain/adapters/typedb/export.py`
- **Commit:** `38ca163`

**2. [Rule 3 - Blocking] `ensure_clean(name)` kept at the call sites**
- `tests/unit/test_structural.py::test_repository_cleans_every_free_text_parameter` requires `ensure_clean(<param>)` in every Repository method that takes free text, so the canonical helper takes a `CleanText` instead of doing the cleaning itself.

**3. [Scope] `tests/unit/test_eval_fixtures.py` modified** (not in `files_modified`) to hold the dev-fixture canonical-concept assertion the plan's behavior section calls for.

## Verification

- `uv`-equivalent in the worktree (main checkout venv, `PYTHONPATH=src`): `pytest -q` 828 passed; `ruff check .` and `ruff format --check .` clean.
- Integration tier run from the worktree against the test_ databases on 127.0.0.1:1760 (`--load-brain-env`): 222 passed, 1 xfailed (typedb#8061), including the full `test_export_restore.py`.
- Acceptance greps: `_canon(` count 0; `canon_concept` count 5 (needs >= 2).

## Deferred to orchestrator post-merge gate

- `tests/integration/test_safe_wire.py::test_driver_errors_leak_nothing[CNT9]` and `[GVN7]` fail only from this worktree path (the traceback carries the path; the `leaked()` check finds an 8-gram of the corpus key in it, the same worktree-path artifact as the unit-tier one). I deselected that one test (all other integration tests passed); confirm in the main checkout: `uv run pytest --load-brain-env -m integration -q` (expect 1 known xfail).

## Known Stubs

None.

## Threat Flags

None. T-05-08, T-05-46 and T-05-47 are mitigated as planned.

## Self-Check: PASSED

- `src/typedb_brain/adapters/typedb/repository.py`, `export.py`, `eval/seed.py`, and the five test files exist and are committed.
- Commits `a317161` and `38ca163` are ancestors of HEAD.
