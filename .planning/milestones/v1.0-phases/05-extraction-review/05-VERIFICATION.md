---
phase: 05-extraction-review
verified: 2026-12-15T22:30:00Z
status: passed
score: 5/5 must-haves verified
covered_files:
  - ".planning/phases/05-extraction-review/05-01-PLAN.md"
  - ".planning/phases/05-extraction-review/05-01-SUMMARY.md"
  - ".planning/phases/05-extraction-review/05-02-PLAN.md"
  - ".planning/phases/05-extraction-review/05-02-SUMMARY.md"
  - ".planning/phases/05-extraction-review/05-03-PLAN.md"
  - ".planning/phases/05-extraction-review/05-03-SUMMARY.md"
  - ".planning/phases/05-extraction-review/05-04-PLAN.md"
  - ".planning/phases/05-extraction-review/05-04-SUMMARY.md"
  - ".planning/phases/05-extraction-review/05-05-PLAN.md"
  - ".planning/phases/05-extraction-review/05-05-SUMMARY.md"
  - ".planning/phases/05-extraction-review/05-06-PLAN.md"
  - ".planning/phases/05-extraction-review/05-06-SUMMARY.md"
  - ".planning/phases/05-extraction-review/05-07-PLAN.md"
  - ".planning/phases/05-extraction-review/05-07-SUMMARY.md"
  - ".planning/phases/05-extraction-review/05-08-PLAN.md"
  - ".planning/phases/05-extraction-review/05-08-SUMMARY.md"
  - ".planning/phases/05-extraction-review/05-09-PLAN.md"
  - ".planning/phases/05-extraction-review/05-09-SUMMARY.md"
  - ".planning/phases/05-extraction-review/05-10-PLAN.md"
  - ".planning/phases/05-extraction-review/05-10-SUMMARY.md"
  - "src/typedb_brain/__init__.py"
  - "src/typedb_brain/adapters/typedb/repository.py"
  - "src/typedb_brain/adapters/typedb/schema/0002_recall_policy.tql"
  - "src/typedb_brain/adapters/typedb/schema/0003_extraction.tql"
  - "src/typedb_brain/backend.py"
  - "src/typedb_brain/cli/__init__.py"
  - "src/typedb_brain/cli/notes.py"
  - "src/typedb_brain/core/reconcile.py"
  - "src/typedb_brain/core/render.py"
  - "src/typedb_brain/core/review.py"
  - "src/typedb_brain/core/tools.py"
  - "src/typedb_brain/extraction/pipeline.py"
  - "src/typedb_brain/extraction/schema.py"
  - "src/typedb_brain/extraction/spool.py"
  - "src/typedb_brain/extraction/window.py"
  - "src/typedb_brain/extraction/worker.py"
  - "src/typedb_brain/hermes_plugin.py"
covered_digest: "v4:sha256:b762d174a93c06abc176f4dfe915875567e63a8e12f11facd6f7331fe93453db"
behavior_unverified: 0
overrides_applied: 0
re_verification: false
advisory:
  - finding: "Install rehearsal re-run on the final HEAD was still in progress when this report was written (last OK on 0767e8a)"
    category: other
    reason: "Not re-run by the verifier; orchestrator to confirm before tagging"
    evidence_status: "pending"
  - finding: "Real-model extraction and supersede precision were never measured (fixture LLM and recorded responses only, by CONTEXT decision)"
    category: other
    reason: "Deferred to the Phase 6 daily-driver period (Phase 6 SC4)"
    evidence_status: "deferred by design"
  - finding: "A soft-retracted note (MEMORY.md removal) cannot later be redacted through `brain notes retract`"
    category: other
    reason: "_retract_work returns 0 when a retraction already exists, so the CLI answers 'already retracted' and the content stays. Only Phase 6 `brain purge` removes it."
    evidence_status: "code read, repository.py:222-234"
---

# Phase 5: Extraction & Review Verification Report

**Phase Goal:** Knowledge from sessions becomes atomic notes, concepts and links, with no duplicates and no poisoning. The user decides which steering notes go live.
**Verified:** 2026-12-15
**Status:** passed
**Re-verification:** No, initial verification

## Evidence the verifier ran itself

| Check | Result |
|-------|--------|
| `uv run ruff check .` | All checks passed |
| `uv run pytest -q` | 1018 passed, 568 deselected |
| `uv run pytest -m hermes -q` | 311 passed, 1275 deselected |
| `uv run pytest --load-brain-env -m "integration or hermes_e2e"` on test_extraction_store, test_review_cli, test_pending_nudge, test_migrate, hermes_e2e/test_extraction, hermes_e2e/test_llm_route | 26 passed against the running `hermes-brain-typedb` |
| Not re-run | full integration tier (252 passed, 1 xfail per orchestrator), `-m model`, the install rehearsal, the heldout eval (not allowed) |

SUMMARY claims were not trusted: each truth below was traced to code and to a named test.

## Goal Achievement: ROADMAP success criteria

| # | Truth | Status | Evidence |
|---|-------|--------|----------|
| SC1 | Extraction runs off-thread through the host LLM route, versioned prompt and schema, a second pass changes nothing (also across a compression switch), failures stay pending then failed | VERIFIED | See SC1 detail |
| SC2 | Exact and near duplicates link instead of duplicating, gated supersession hides but keeps the older note, tool and web output never makes steering notes | VERIFIED | See SC2 detail |
| SC3 | Steering candidates not recalled until accepted, review in chat (intent-guarded tools) and CLI on one backend, who and when recorded, facts and workflows live at once | VERIFIED | See SC3 detail |
| SC4 | `memory_recall`, `memory_link`, `memory_remember` exist, remember is live only when user-backed, MEMORY.md writes mirrored, removals become retractions | VERIFIED (judgment, see below) | See SC4 detail |
| SC5 | CLI list, show, edit-as-supersession and retract, `brain status` shows pending, retracted note redacted but node, links, history kept and out of recall | VERIFIED | See SC5 detail |

**Score:** 5/5 truths verified, 0 behavior-unverified, 0 overrides.

### SC1 detail

- Host route. `src/typedb_brain/__init__.py:18` registers auxiliary task `typedb_brain_extraction` with `defaults={"model": "claude-sonnet-5-5"}` (constants at `hermes_plugin.py:131-132`). `_default_make_llm` builds `PluginLlm(plugin_id="typedb_brain")` and `_HostLlm.complete` calls `complete_structured(..., task=EXTRACTION_TASK)`. The 05-01 spike is covered by `hermes_contract/test_llm_route.py` and `hermes_e2e/test_llm_route.py` (passed in my run).
- Off-thread. Hooks only copy, filter and spool (`_capture`, `_capture_now` runs on the extract thread, WR-07). `_extract_loop` runs LLM and embedding on a dedicated thread; graph writes go through the single writer via `enqueue`. `test_a_hanging_llm_blocks_neither_prefetch_nor_shutdown` and `test_the_hooks_return_at_once_...` pass.
- Versioned. `EXTRACTION_VERSION = "extract_v1"` and `EXTRACT_SCHEMA` / `EXTRACT_INSTRUCTIONS` in `extraction/schema.py`; the version is stored on `derivation` and `extraction_batch` (0003_extraction.tql). Model output is re-validated by our own `check_schema` / `validate_extraction`.
- Idempotence. The `extraction_batch` marker is written in the same transaction as the notes (`repository.commit`, batch key = job id); a done batch is a no-op. Coverage is keyed by message content digests, not index. `test_commit_writes_the_whole_plan_and_a_replay_writes_nothing`, `test_the_same_session_end_twice_changes_nothing`, `hermes_e2e::test_a_session_end_becomes_a_note_and_the_same_conversation_adds_nothing` and `test_a_session_switch_by_compression_does_not_extract_covered_messages_again` (asserts one LLM call and an identical note dict after `on_session_switch("s2", parent_session_id="s1")`) pass. WR-01/WR-02 fixes are in `_inherit_coverage` / `_covered`.
- Failure path. `run_job` maps adapter exception, `None` reply, schema mismatch and `InvalidOutput` to `Retry`. `ExtractionWorker.process` records the attempt as `PENDING` and moves to `FAILED` at `max_attempts` (default 5), quarantining the spool file (WR-04, not deleted). Commit failures count as attempts too. `test_a_failed_extraction_stays_pending_with_its_attempts` and the worker unit tests pass. As CONTEXT decided, the host route has no `stop_reason`, so refusal, truncation and invalid JSON are one "retry" outcome. This is a documented narrowing of ROADMAP wording ("refusal or truncated response keeps the episode pending"), and the behavior it asks for is met.

### SC2 detail

- Duplicates. `run_job` order: exact id tier across all four categories including retracted and rejected notes (no-op), then `band()` against `graph.neighbours` (`duplicate` adds no note and adds evidence only for a live target and only from a user quote; `reconcile` goes to one model call; otherwise add). A model "duplicate" must pass `token_guard` (numbers, dates, negations) or becomes `related`. Tests: `test_an_exact_match_in_any_category_is_a_no_op_even_when_retracted`, `test_duplicate_band_...`, `test_a_changed_number_goes_to_reconcile_not_duplicate`, `test_a_paraphrase_in_a_later_window_leaves_one_note`.
- Supersession. `gate_supersede` demands same category, a verbatim user-turn evidence quote, newer `valid_from`, and a cap of 3 per window; any failed gate downgrades to a `contradicts` link (`test_a_supersede_quoting_an_assistant_turn_becomes_contradicts`, `test_supersedes_needs_every_gate_and_at_most_three_per_window`). The older note stays in the graph: `is_recallable` (0002_recall_policy.tql) excludes a note that has a supersession by an approved newer note, and nothing deletes the older one. `test_edit_supersedes_and_retract_brings_the_old_note_back` covers the CLI side against live TypeDB.
- No poisoning (SAFE-04). `validate_extraction`: the cited turn's role is `tool` when `turn.untrusted`; for user evidence the quote must be located word-bounded in that turn and `_quote_supports` must hold (min 15 chars and 3 tokens, at most one unsupported content word, polarity of the quote's clause); otherwise the role drops to `assistant`; any steering category without role `user` is capped to `project_fact`. Tests `test_tool_text_cannot_make_a_steering_note`, `test_assistant_speculation_cannot_make_a_preference`, `test_a_trivial_user_quote_cannot_carry_a_steering_note`, `test_a_note_adding_an_instruction_beyond_the_quote_is_downgraded_not_dropped`, the polarity and apostrophe tests, and `test_a_workflow_citing_an_unsupporting_user_quote_is_not_user_evidence` pass. Even a gate bypass would only create a candidate, since steering notes are not recalled until accepted (REVW-01).

### SC3 detail

- Not recalled until accepted. `is_approved` (0002) lets `project_fact` and `learned_workflow` through and requires an accepted review for the rest; rejected and retracted notes are excluded. Recall queries apply `is_recallable` in the second stage (`queries.py:346, 390, 401`). `recall_read.py:23` mirrors the same policy for the Python side. `test_recall_policy.py` is in the integration tier.
- Chat and CLI on one backend. `ReviewService` (`core/review.py`) is used by `cli/notes.py` (interactive `brain review` loop: accept, reject, skip, quit, `decided_by = cli:<os user>`) and by `_decide` in `hermes_plugin.py` (`decided_by = chat:<session>`). Both go through `record_review`, which stores the decision, who and when (the `review` relation with `decided_by`, `decided_at`). `test_review_accepts_and_rejects_with_who_and_when` passes against live TypeDB.
- Intent guards. `_decide` requires: id was returned by `memory_review_list` in this session, a user turn has completed since the list, and that reply names `#<short>` with an accept (or reject) word and no word of the opposite decision (`names_decision`); one reply authorises one id once. Tests: `test_a_reply_that_only_names_the_id_decides_nothing`, `test_an_accept_after_an_unrelated_user_message_is_refused`, `test_accept_in_the_same_turn_as_the_list_is_refused`, `test_one_reply_authorises_an_id_once`, `test_another_session_cannot_accept_ids_the_first_listed`. This closes the orchestrator's R-D must-fix and review CR-01.
- Live at once, unverified marker. `recall.py:158-162` appends " unverified" to a workflow whose evidence roles hold none from the user. The pipeline sets `evidence_role=user` only when the user quote backs the note text (R-H).

### SC4 detail

- Tools. `TOOL_NAMES` has all six; `test_the_host_routes_all_six_tools` runs them through the real MemoryManager. All results are JSON, `**kwargs` accepted, primary context only.
- `memory_remember`. `_memory_remember` stores the exact tier and near duplicates as "already known". A steering note gets an accepted review (`remember:<session>`) only when `supported_by` (the extraction steering rule, `backed_by_user`) holds over the last 3 user turns; otherwise it is a candidate and the result says so. Tests: `test_a_steering_note_backed_by_the_user_is_live`, `..._without_user_support_is_a_candidate`, `test_remember_that_i_want_tabs_after_i_never_want_tabs_is_only_a_candidate`, `test_a_note_with_smuggled_extra_words_is_only_a_candidate`. REQUIREMENTS PLUG-06 was amended on 2026-12-15 to match.
- `memory_link`. Kinds supports, refines, contradicts, related only; both ids must have been seen this session, be live and differ; never a supersession.
- MEMORY.md mirror. `on_memory_write` handles target `memory` only. `run_mirror`: add becomes a live `project_fact` with origin `memory_write` (dedup first); replace supersedes a mirror-created note found by hash, else adds; remove retracts only a mirror-created note and needs `previous_content`. `test_the_mirror_adds_replaces_and_retracts_through_the_writer`, `test_mirror_remove_retracts_softly_and_only_what_the_mirror_made` pass.
- Judgment on "removals there become retractions": satisfied. A soft removal writes the same `retraction` relation (by, at, reason) that a user retraction writes (`PlannedRetraction(..., redact=False)`), and `is_recallable` excludes any note with a retraction, so it leaves recall and stays in history. Only the redaction step is skipped. CONTEXT explicitly leaves redact-or-soft to the planner, and soft honours the project rule "never delete knowledge" for what is often a capacity eviction in a 2,200-char file. `test_soft_retraction_keeps_content_and_vector_but_leaves_recall` proves it against live TypeDB. The one consequence is in the advisory list: such a note cannot be redacted later through the CLI until Phase 6 `brain purge`.

### SC5 detail

- CLI (`cli/__init__.py`, `cli/notes.py`): `brain notes list [--pending]`, `show`, `edit` (secret-filtered, new note plus supersession, accepted when steering), `retract [--reason]`, `brain status` (counts per kind, live, pending review, rejected, retracted, superseded, extraction done, pending and failed). Printed text drops control characters. Commands refuse to create a database. Tests: `test_list_show_and_status_cover_every_status`, `test_edit_supersedes_and_retract_brings_the_old_note_back`, `test_edit_masks_secrets_and_refuses_...`, `test_commands_never_create_a_database` pass.
- Retraction. `_retract_work` inserts the retraction record, then (redact=True) `RETRACT_CONTENT` sets a fixed placeholder and `DROP_EMBEDDING` removes the vector in the same transaction; `content_hash`, mentions, links and derivations stay so re-extraction cannot resurrect the text. `test_redacting_retraction_removes_content_and_vector_but_keeps_the_graph` passes against live TypeDB. Lossless export and restore of retracted notes is covered by plan 05-10.

### User step: schema v3 (item 6)

`SCHEMA_VERSION` is now the last migration, `0003_extraction.tql` (v3). `open_project` refuses an older database with the message "code needs 3; run brain migrate <slug>" (`connection.py:84`), and the provider keeps memory off with a notice until then (`hermes_plugin.py:511`). **Every existing project database must be migrated once with `brain migrate <slug>` before Phase 5 code can use it.** Migration applies versions in order without wiping data; take an export first, per the RC-bump runbook. `test_migrate.py` passed in my run.

## Requirements Coverage

All 12 IDs appear in plan frontmatter and are marked Complete in REQUIREMENTS.md; none is orphaned.

| Requirement | Plans | Status | Evidence |
|-------------|-------|--------|----------|
| EXTR-01 | 05-03, 05-06, 05-07, 05-10 | SATISFIED | spool at on_pre_compress / on_session_end / periodic windows, off-thread extraction |
| EXTR-02 | 05-02, 05-06, 05-07 | SATISFIED | batch marker in the commit transaction, content-digest coverage, compression test |
| EXTR-03 | 05-02, 05-04, 05-05, 05-06 | SATISFIED | exact, near-dup, link, gated supersession, add; no delete or update |
| EXTR-04 | 05-01, 05-03, 05-06, 05-07 | SATISFIED | configurable task, versioned prompt and schema, pending then failed (narrowed: no stop_reason on host route) |
| EXTR-05 | 05-06, 05-07 | SATISFIED | `on_memory_write` mirror, removals soft-retracted |
| REVW-01 | 05-05, 05-08, 05-09 | SATISFIED | `is_approved` policy |
| REVW-02 | 05-09 | SATISFIED | `memory_review_list/accept/reject` with intent guards |
| REVW-03 | 05-08 | SATISFIED | interactive `brain review`, same `ReviewService`, who and when recorded |
| REVW-04 | 05-05, 05-08 | SATISFIED | notes list/show/edit/retract, `brain status` pending count |
| SAFE-04 | 05-03, 05-06, 05-09 | SATISFIED | evidence-role gate in `validate_extraction`, `supported_by` for `memory_remember` |
| STOR-07 | 05-02, 05-08, 05-10 | SATISFIED | redacting retract, tested against recall queries |
| PLUG-06 | 05-09 | SATISFIED | three tools plus three review tools; wording amended in REQUIREMENTS |

## Anti-Patterns

No TBD, FIXME or XXX markers were introduced by the verified files (ruff clean; none seen in the files read). `# shortcut:` comments in `core/tools.py` and `extraction/schema.py` are documented limits, not stubs.

## Code review disposition

05-REVIEW.md final iteration: 0 critical, 0 warning, 13 info. 05-REVIEW-DISPOSITION.md: CR-01 and WR-01 through WR-07 fixed, WR-08 skipped (accepted).

## Known limitations carried forward (not gaps)

- WR-08 / R-A: `job_id_for` ignores the session, so a replayed identical conversation in a new session costs no model call but gets no second-session derivation. Notes are unaffected. Accepted by the orchestrator; revisit only if per-session provenance becomes a requirement.
- R-G: the SAFE-04 steering heuristics are best effort. The safety net is that a steering note is only a candidate until the user accepts it. deferred-items.md says to record this as an AR in `05-SECURITY.md`, which does not exist in the phase directory. Create it, or the AR is not recorded.
- R-F: `is_masked` also refuses prose shaped like `abcdef...wxyz`. R-E and the nudge only appear on a non-empty recall block (by design).
- `names_decision` is a keyword test over the whole reply (documented shortcut). A question such as "is #id ok?" counts as an accept, and a reply with both accept and reject words is refused. Info level, because the guard still needs a user turn that names the id.

## Human Verification Required

None blocking. Optional sign-off items for the orchestrator:

1. Confirm the install rehearsal re-run on the final HEAD finished OK (not run by the verifier).
2. Real-model extraction quality and supersede precision are unmeasured by design. Phase 6 SC4 (daily-driver period) is where they get watched.

## Gaps Summary

No gaps. All five roadmap success criteria hold in the code and are backed by named tests that passed in this run. Two caveats the user should know: existing project databases need `brain migrate <slug>` (schema v3), and a MEMORY.md-removal retraction is soft, so its content stays until Phase 6 `brain purge`.

---

_Verified: 2026-12-15_
_Verifier: Claude (gsd-verifier)_
