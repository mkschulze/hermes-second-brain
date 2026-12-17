# GSD Debug Knowledge Base

Resolved debug sessions. Used by `gsd-debugger` to surface known-pattern hypotheses at the start of new investigations.

---

## extraction-commit-typeerror — extraction commit dropped as malformed (TypeError) when the model reply names concepts
- **Date:** 2026-12-17
- **Error patterns:** typedb_brain turn dropped code=TypeError, turns dropped reason=malformed, extraction pending stays, done 0, writer loop, backend.commit, ensure_clean, free text must come from SecretFilter.clean(), CleanText, concepts
- **Root cause(s):** extraction/pipeline.py `_concepts` stored `str(cleaned)` (plain str) while Repository.commit requires `type(c) is CleanText` for every concept (`_canonical_name(ensure_clean(c))`); AND only replies with >=1 kept concept trigger it, which no fake reached at the real Repository
- **Fix:** `_concepts` keeps the CleanText object (`out[cleaned] = None`); `PlannedNote.concepts: tuple[CleanText, ...]`; FakeGraph.commit applies ensure_clean to concepts
- **Files changed:** src/typedb_brain/extraction/pipeline.py, src/typedb_brain/core/extraction_model.py, tests/fake_graph.py, tests/unit/test_pipeline.py
- **Why not caught:** test gate — pipeline tests committed only to FakeGraph (no CleanText check); every worker/contract test that reached a real Repository used `concepts: []`; no test fed run_job output into Repository.commit. General lesson: a str() / f-string / join on a CleanText silently drops the type, and only the real Repository notices.
- **Recurrence guard:** tests/unit/test_pipeline.py::test_a_plan_with_concepts_passes_the_repository_write_boundary (run_job plan -> real Repository.commit, 0/1/2 concepts); tests/fake_graph.py FakeGraph.commit enforces ensure_clean on concepts, so every FakeGraph-based pipeline test fails on a plain-str concept
---

