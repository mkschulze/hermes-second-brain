---
slug: extraction-commit-typeerror
status: resolved
created: 2026-12-17
updated: 2026-12-17
---

# Debug: extraction commit fails with TypeError

## Trigger

DATA_START
Extraction commit fails with TypeError on a real Hermes install. Hermes v1.0.3, typedb_brain v0.1.3 installed at ~/.hermes (pinned b8605f2), project steuerkauz, extraction model gpt-6.2-sol via openai-codex. agent.log 2026-12-17 01:12:16: plugin_llm.complete_structured ok (tokens=8108), then 'typedb_brain turn dropped code=TypeError' + 'turns dropped reason=malformed total=1' from the writer loop: ExtractionWorker._commit's write closure -> backend.commit(plan) raised TypeError. brain status steuerkauz: extraction pending 1, done 0. The LLM reply was not saved.
DATA_END

## Symptoms

- **Expected:** a spooled extraction job, after a successful structured LLM reply, commits its CommitPlan through the writer; `brain status steuerkauz` shows `done 1` and notes.
- **Actual:** the writer loop drops the commit write as malformed: `typedb_brain turn dropped code=TypeError`, `turns dropped reason=malformed total=1` (`hermes_plugin._write_loop` catches TypeError/ValueError from `write(backend)`). The job stays `pending` (attempt counted via `_mark_best_effort`).
- **Errors:** only the exception type is logged (no traceback by design: driver text never logged). LLM call itself succeeded: `plugin_llm.complete_structured plugin=typedb_brain provider=openai-codex model=gpt-6.2-sol task=typedb_brain_extraction ... tokens=8108` at 01:12:16.478; TypeError at 01:12:16.664.
- **Timeline:** first real-world extraction ever. Earlier attempt at 00:59 failed before the LLM (claude-sonnet-5-5 refused by Codex; fixed in v0.1.3). Integration tests with fake LLMs (tests/fake_llm.py) and a real TypeDB pass, so the failing input likely depends on the real model's reply shape or on this job's data (job spooled by v0.1.1 in an older session that was later reset).
- **Reproduction:** start a Hermes session on ~/.hermes (memory.project steuerkauz); the extract thread picks the pending job from ~/.hermes/plugin-data/typedb_brain/jobs/ and calls gpt-6.2-sol; the commit TypeErrors. Not reproduced locally yet.

## Constraints

- Experiments only on `test_`-prefixed databases on 127.0.0.1:1760 (never write to hermes_memory_steuerkauz).
- Never read or print `.env`; `uv run brain ...` and `uv run pytest --load-brain-env` read it internally.
- The spool job is a secret-filtered real conversation: it may be loaded by code, but its text must not be printed into the conversation (print shapes, types and lengths only).
- Never log driver text or tracebacks in shipped code (tests/unit/test_structural.py).
- Candidate TypeError sources: repository `_utc` (expects datetime), `_vector`, `external_refs`, `core/boundary.bindable_text`/`bindable_key` (non-str), `core/secrets` CleanText guards, `parse_id`.

## Current Focus

bug_class: Bohrbug (deterministic: any extraction reply with >=1 kept concept)
known_pattern_candidate: none (no knowledge-base.md yet)
hypothesis: H1 CONFIRMED — pipeline._concepts returns plain `str` (`out[str(cleaned)]`), Repository.commit calls `ensure_clean(c)` on each concept, which requires `type(value) is CleanText` and raises TypeError("free text must come from SecretFilter.clean()"). Every real reply that names a concept fails the commit; fakes used `concepts: []` end to end and FakeGraph.commit does not check CleanText.
next_action: none — fixed and self-verified (orchestrator: no human checkpoint). Real-world confirmation needs a release + install; the installed v0.1.3 keeps failing this job and spends one attempt per session.

reasoning_checkpoint:
  hypothesis: "Repository.commit raises TypeError because pipeline._concepts converts each cleaned concept to plain str, and the Repository's write boundary requires the exact type CleanText (ensure_clean) for concept names."
  confirming_evidence:
    - "Regression test (run_job plan -> real Repository.commit) fails at repository.py:514 ensure_clean(c), value='ruff', TypeError."
    - "Differential: identical pipeline+commit with concepts=[] commits True; with one concept raises TypeError; planned concept types are ['str']."
    - "Real job data shape is valid (session id parses, captured_at aware, keys valid), so the job file cannot be the TypeError source; the extraction schema requires a concepts array and the prompt asks for concepts, so a real reply carries them."
  falsification_test: "If the TypeError came from elsewhere, the regression test would still fail after _concepts returns CleanText, or a plan with concepts=[] would also fail; neither happens (checked after fix)."
  fix_rationale: "The producer violates the write-boundary contract; returning the CleanText the filter already produced satisfies ensure_clean without weakening the Repository guard (D-12) and without changing values (CleanText is a str subclass, equality unchanged)."
  blind_spots: "The real gpt-6.2-sol reply was not saved, so it is inferred (not observed) that it contained >=1 concept surviving canon+filter; a second, independent TypeError in that specific reply cannot be fully excluded without the reply. Every other TypeError raise in commit was traced and is unreachable for a run_job plan."
  candidate_causes:
    - "code: _concepts returns str instead of CleanText (CONFIRMED)"
    - "data: spool job written by v0.1.1 with an invalid session id / naive captured_at / bad keys (ELIMINATED by shape check; would be ValueError anyway)"
    - "environment: real fastembed returns numpy float32 -> _vector TypeError (ELIMINATED: adapter converts to float)"
    - "data: model id 'gpt-6.2-sol' rejected by parse_id (ELIMINATED: _model_id swallows TypeError/ValueError to None; pattern accepts it)"
  and_gate: "yes, two conditions are both necessary: code (str concepts) AND data (a reply with >=1 concept that survives canon_concept + secret filter). Fakes never satisfied the data condition at a real Repository. Fixing the code condition removes the failure for all data."

## Evidence

- timestamp: 2026-12-17
  checked: every TypeError raise reachable from Backend.commit -> Repository.commit for a plan built by run_job
  found: _utc(plan.at / valid_from) gets aware datetimes; ensure_clean(n.content) gets CleanText from SecretFilter.clean; parse_id/label/_vector/_attempts get str/enum/float-tuple/int; external_refs=(). The one mismatch: mentions = [(parse_id(n.note_id), _canonical_name(ensure_clean(c))) for c in n.concepts] while pipeline._concepts builds `out[str(cleaned)] = None` -> plain str. ensure_clean is `type(value) is not CleanText -> TypeError`.
  implication: any planned note with >=1 concept makes Repository.commit raise TypeError before the transaction opens; Backend._write re-raises TypeError unchanged; _write_loop logs "turn dropped code=TypeError" / dropped reason=malformed. Matches the symptom exactly.

- timestamp: 2026-12-17
  checked: test coverage of concepts across the pipeline -> real Repository seam
  found: tests/unit/test_pipeline.py asserts pref.concepts == ("ruff", "taxon") (plain str) and commits only to FakeGraph (no CleanText check). tests/unit/test_repository_guards.py and tests/integration/test_extraction_store.py build concepts with CLEAN_FILTER(...)/clean(...) (CleanText). Every worker/contract test that reaches a commit uses `"concepts": []` (test_extraction_worker.py:32, hermes_contract/test_extraction_hooks.py:29). No integration test runs run_job.
  implication: the seam pipeline-output -> Repository.commit with concepts was never exercised; explains why fakes pass and the first real reply fails.

- timestamp: 2026-12-17
  checked: real embedder output type (alternative TypeError source in _vector)
  found: fastembed_embedder converts to `[float(x) for x in raw]`
  implication: numpy float32 elements cannot reach _vector; not a TypeError source.

- timestamp: 2026-12-17
  checked: shape of the real spool job (Spool.load, read-only; shapes only, no text printed)
  found: 1 pending job, kind window, version extract_v1, session_id matches ID_PATTERN and parse_id accepts it (len 24), captured_at timezone-aware, 30 turns with valid hex keys and bool untrusted flags, worth_extracting True
  implication: the job's own data (batch key, session id, message keys, valid_from fallback) cannot raise TypeError in Repository.commit; the failing input is the model reply, i.e. data-category cause eliminated for the job file, leaving the concept type mismatch (code) triggered by reply data.

- timestamp: 2026-12-17
  checked: regression test tests/unit/test_pipeline.py::test_a_plan_with_concepts_passes_the_repository_write_boundary (run_job plan -> real Repository.commit on the unit FakeDriver), before any fix
  found: FAILED — repository.py:514 `_canonical_name(ensure_clean(c))`, value='ruff', TypeError: free text must come from SecretFilter.clean()
  implication: H1 reproduced deterministically at the real write boundary.

- timestamp: 2026-12-17
  checked: differential — same run_job + Repository.commit, reply notes with concepts=[] vs one concept
  found: no concepts -> commit True; one concept (type str) -> raises TypeError
  implication: the concept list is the sole trigger; the planned concept type is plain str, not CleanText.

- timestamp: 2026-12-17
  checked: production path — temporary integration test (deleted after the run): a copy of the real spool job in a tmp spool, ExtractionWorker.process with the real Backend on a fresh test_ database, FakeEmbedder (8-dim), stub reply with 2 project_fact notes quoting real user turns and concepts ["Steuer Test", "Ruff"]; counts asserted only, no text printed
  found: fix stashed -> FAILED, secrets.py:54 TypeError: free text must come from SecretFilter.clean(); fix applied -> passed: out == "committed", batches {"done": 1}, 2 notes, tmp copy consumed, real ~/.hermes job file still pending and untouched
  implication: the exact worker -> Backend.commit path with the real job data fails only through the concept type and commits once it is fixed.

## Eliminated

- hypothesis: the spool job (written by v0.1.1) carries data that fails parse_id/_utc (session id, captured_at, message keys)
  evidence: shape check — session id parses, captured_at aware, keys match ID_PATTERN; a naive datetime or bad id would be ValueError, not TypeError
  timestamp: 2026-12-17

- hypothesis: real fastembed vectors (numpy float32) fail _vector's isinstance(x, int | float)
  evidence: fastembed_embedder converts every element with float(x)
  timestamp: 2026-12-17

- hypothesis: model id "gpt-6.2-sol" breaks the derivation row
  evidence: pipeline._model_id maps TypeError/ValueError from parse_id to None; the id also matches ID_PATTERN
  timestamp: 2026-12-17

## Resolution

root_cause: "extraction/pipeline.py _concepts built the planned concept names as plain str (`out[str(cleaned)] = None`), but Repository.commit requires each concept to be exactly CleanText (`_canonical_name(ensure_clean(c))`, ensure_clean checks `type(value) is CleanText`). Any model reply with at least one concept that survives canon_concept and the secret filter made commit raise TypeError before the transaction; the writer loop dropped it as malformed. AND-gate: needs that code path AND a reply with >=1 kept concept; all fakes reached a real Repository only with concepts=[], and FakeGraph.commit did not enforce CleanText."
fix: "_concepts keeps the CleanText the filter returned (`out[cleaned] = None`, return type tuple[CleanText, ...]); PlannedNote.concepts annotated tuple[CleanText, ...]; tests/fake_graph.py FakeGraph.commit now applies ensure_clean to concepts like Repository.commit; regression test feeds a run_job plan (0, 1 and 2 concepts per note) into the real Repository.commit."
oracle_type: specified (Repository write-boundary contract: commit accepts run_job's plan and binds every concept as a PUT_MENTION row)
verification:
  target_test: { result: pass }  # tests/unit/test_pipeline.py::test_a_plan_with_concepts_passes_the_repository_write_boundary
  mutation_check: { result: pass, reason_if_skipped: "no Stryker/mutmut in this Python project; hand-seeded mutant instead", mutant_killed: "restoring str(cleaned) at the fix site fails the target test plus 3 FakeGraph-based pipeline tests" }
  no_op_deletion: { result: pass, deletion_justified_by_rca: true }  # the removed str() conversion is the root cause; nothing else deleted
  adjacent_tests: { result: pass, suites_run: ["uv run pytest -q (1090 passed)", "uv run pytest --load-brain-env -m 'integration and not slow' (266 passed, 1 xfailed pre-existing)", "uv run pytest -m hermes tests/hermes_contract/test_extraction_hooks.py test_drills.py test_reinitialize.py (59 passed)", "uv run ruff check / ruff format --check (clean)"] }
  revert_and_reconfirm: { result: pass, bug_returned_on_revert: true, fixed_on_reapply: true }  # unit test and the real-job worker path, via git stash
  guardrail_verdict: accepted
files_changed:
  - src/typedb_brain/extraction/pipeline.py
  - src/typedb_brain/core/extraction_model.py
  - tests/fake_graph.py
  - tests/unit/test_pipeline.py
