# Phase 5 — items for code review / verification / security audit

Residuals reported by executors (orchestrator-collected, 2026-12-15):

- R-A (05-07): `job_id_for(project, version, keys)` ignores the session, so two sessions with identical windows share one job id; the second session gets no derivation (notes unaffected).
- R-B (05-07): a commit that fails deterministically on the writer is retried once per later session and never reaches `failed`.
- R-C (05-07): after a host compression the first surviving live message has no preceding context for the split-key rolling tail (`eligible_turns(lead=)` covers the 512 KiB cap boundary only).
- R-D (05-09): chat accept/reject requires any later user turn after `memory_review_list`, not an affirmative one (D-04 as written); an injected instruction after an unrelated user message could approve a listed candidate.
- R-E (05-09): the pending nudge line (~230 chars) is added after the 3,000-char recall budget, once per session.
- R-F (05-09): `is_masked` refuses host-masked secrets (`head...tail`, `***`, `«redacted`, `[REDACTED]`) — also refuses prose shaped like `abcdef...wxyz`.
- R-G (05-03/05-06): SAFE-04 steering-gate heuristics (quote coverage, word-bounded match, clause polarity, Unicode apostrophes, contraction check) were hardened over several automated security-review rounds; further heuristic gaps are an accepted risk because a steering note is only a candidate until the user accepts it (REVW-01). Record as an AR in 05-SECURITY.md.
- R-H (05-06, orchestrator fix 38b1854): `evidence_role=user` only when the user quote backs the note text (D-22 unverified marker cannot be bypassed).
- R-I (05-05): `details()` adds one READ (NOTE_EVIDENCE) on the recall path; `list_notes`/`status_counts` issue one given row per note (paging shortcut). E2E latency still within bounds (05-07, 05-09 measurements).
- User step after deploy: `brain migrate <slug>` on every existing project database (schema v3); until then the plugin keeps memory off with its schema notice.
