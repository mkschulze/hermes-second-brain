---
phase: 05-extraction-review
plan: 08
subsystem: review-cli
tags: [cli, review, curation, retraction, supersession]
requires: [05-04, 05-05]
provides:
  - core/review.py ReviewService (pending, notes, show, accept, reject, edit, retract, status) and STEERING
  - brain review (interactive loop, injectable input_fn)
  - brain notes list/show/edit/retract and brain status
affects: [05-09]
tech-stack:
  added: []
  patterns: [one ReviewService shared by CLI and chat tools, handlers return exit codes, control characters stripped from every printed line]
key-files:
  created:
    - src/typedb_brain/core/review.py
    - src/typedb_brain/cli/notes.py
    - tests/unit/test_review.py
    - tests/integration/test_review_cli.py
  modified:
    - src/typedb_brain/cli/__init__.py
    - tests/unit/test_cli.py
decisions:
  - "decided_by and retracted_by are actor_id('cli', getpass.getuser()); an unreadable user name falls back to 'unknown' so the actor is always a valid id"
  - "A text that is only the redaction mask (or empty) after SecretFilter is refused by notes edit with exit 1"
  - "_load_embedder() is shared by recall and edit; the never-downloads error now reads 'this command never downloads' (recall test still matches)"
  - "review takes no --model-dir: it needs no embedder (the plan's interface line listed one; nothing uses it)"
metrics:
  duration: ~40min
  completed: 2026-12-15
status: complete
actuals:
  tokens: 21000
  tasks: 3
  commits: 1
plan_head_before: 9f0f1f64a5b37b9d0011c41e6dd51e0f3c825dbc
plan_head_after: 427b3eb
---

# Phase 5 Plan 08: Review CLI Summary

`brain review`, `brain notes list/show/edit/retract` and `brain status` run over one Hermes-free ReviewService on the Backend from 05-05, so Plan 05-09's chat tools can reuse the same accept/reject/edit/retract semantics.

## What was built

- **core/review.py**: `ReviewService`. accept/reject act only on candidates ("accepted"/"rejected", "already decided", "not a candidate", "unknown note"; first decision wins). `edit` plans one commit: new note of the same kind (origin cli, id `note_id_for(project, kind, text)`, embedding of the cleaned text) plus a supersession, plus an accepted review when the kind is steering; retracted and unknown notes are refused, identical text is "unchanged". `retract` redacts through `Backend.retract`.
- **cli/notes.py**: review loop (a/r/s/q, unknown key re-asks, EOF is quit, summary line), list, show, status, edit (SecretFilter on TEXT, refused when nothing remains), retract (SecretFilter on `--reason`). Every printed line drops C0/C1 control characters except newline and tab.
- **cli/__init__.py**: subcommands `status`, `review`, `notes {list,show,edit,retract}` (nested subparser, required); `_curate` opens only an existing project through inspect_project + open_project and shares main's code-only error handling and driver close; `main(..., input_fn=input)`.

## Verification

- Worktree: `pytest -q` 977 passed (unit tier), `ruff check .` and `ruff format --check .` clean, `brain review --help` and `brain notes --help` exit 0 and list the arguments and subcommands.
- Integration tier run from this worktree against the test_ databases on 127.0.0.1:1760 (`--load-brain-env`): `tests/integration/test_review_cli.py`, `test_cli.py`, `test_recall_cli.py` 11 passed. Covers review accept/reject with who and when, second run "no pending candidates", all five statuses in list, `--pending`, show, status (pending review 1, failed 0 in the seeded counts), edit as supersession, retract and un-supersede, secret masking, empty refusal, the steering pair rejected, and no database created for an unknown project.
- Deferred to the orchestrator post-merge gate (main checkout): `uv run pytest --load-brain-env -m integration -q` full tier.

## Deviations from Plan

None that change behaviour. Process note: the three tasks share files (cli/notes.py, cli/__init__.py, core/review.py), so they were built together and committed as one commit (`427b3eb`) instead of three.

## Known shortcuts (commented in code)

- Edited notes carry no concept mentions; the vector leg still finds them.

## Known Stubs

None.

## Threat Flags

None. No new endpoint or auth path; the CLI writes through the existing Repository on an existing project database.

## Self-Check: PASSED

- Files present: core/review.py, cli/notes.py, tests/unit/test_review.py, tests/integration/test_review_cli.py.
- Commit 427b3eb is an ancestor of HEAD.
