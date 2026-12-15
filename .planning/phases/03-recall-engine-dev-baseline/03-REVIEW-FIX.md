---
phase: 03-recall-engine-dev-baseline
fixed_at: 2026-12-15T00:00:00Z
review_path: /Users/cell/dev_local/hermes-second-brain/.planning/phases/03-recall-engine-dev-baseline/03-REVIEW.md
iteration: 1
findings_in_scope: 5
fixed: 5
skipped: 0
status: all_fixed
---

# Phase 3: Code Review Fix Report

**Fixed at:** 2026-12-15
**Source review:** 03-REVIEW.md
**Iteration:** 1

**Summary:**
- Findings in scope: 5 (fix_scope critical_warning: WR-01..WR-05; the 7 Info findings are out of scope)
- Fixed: 5
- Skipped: 0

**Verification ran in the main checkout** (not an isolated worktree), per the orchestrator's instruction, because the integration gate needs the main checkout's `.env` and the container on 127.0.0.1:1760. After each fix: `uv run pytest -q`, `uv run ruff check .` and `uv run ruff format --check .` were green. For the integration-affecting fixes (WR-02, WR-03, WR-04) `uv run pytest --load-brain-env -m integration -q` also passed (205 passed, 1 xfailed). Final default unit run: 633 passed.

## Fixed Issues

### WR-01: Half of the 2000 background distractors could never be recalled

**Files modified:** `eval/background.py`, `tests/unit/test_eval_background.py`
**Commit:** d608269
**Applied fix:** `generate()` now cycles only over the auto-approved kinds (`project_fact`, `learned_workflow`). The RNG stream is untouched, so texts, dates and concepts are unchanged and only `kind` differs. The pinned hash in the unit test moved from `b7b349ff...` to `db4af2f3c7c31740271a5939f958510e200159b94cfc45437c2a3168ec7752c6`. `test_shape` pins the new kind cycle. New test `test_every_background_note_is_recallable_under_the_policy_mirror` asserts `Dataset.recallable_ids()` equals all 2000 ids.
**Requires re-baseline (orchestrator):** `eval/results/*`, `eval/target.toml` and the floors derived from them were NOT touched or re-run, so they are now stale. The old hash is also quoted in `03-04-SUMMARY.md` (historical record, not edited). The `MDE_NOTE` text in `eval/runner.py` has hard-coded numbers (IN-05) that the re-baseline may need to revisit.

### WR-02: Concept leg never fired for non-lower-case stored concept names

**Files modified:** `src/typedb_brain/adapters/typedb/repository.py`, `tests/unit/test_repository_guards.py`
**Commit:** 2723dbf
**Applied fix:** New `_canon(CleanText)` folds a name to NFKC, lower-case and stripped, and rejects an empty result with `ValueError`. `Repository.add_concept` and `add_mention` call `_canon(ensure_clean(name))`, so the server-side case-sensitive `contains` stays unchanged. `ensure_clean` stays in each method to satisfy `test_repository_cleans_every_free_text_parameter`. New unit test checks that `"  ELSTER "` and fullwidth `"ＴａｘＯｎ"` reach the driver as `elster` and `taxon`, and that a blank name is refused. Existing stored data is not migrated: only new writes (including export restore through these methods) are folded.
**Status:** fixed: requires human verification (behaviour change at a data boundary; the folding rule is a judgement call).

### WR-03: `load_heldout` hashed one read of the file and parsed a second

**Files modified:** `eval/fixtures.py`, `eval/heldout.py`, `tests/unit/test_eval_heldout.py`
**Commit:** 8fc3867
**Applied fix:** `fixtures.load` now shares a `_parse_bytes` helper with the new `fixtures.load_bytes(data, label)`. `load_heldout` and `seal` read the file once, hash those bytes, and parse the same bytes. The unused `_sha256` helper was removed. New test swaps the file during the first read and asserts the loader still parses the verified bytes and reads once. Only tmp_path files are used; the real heldout was not touched.

### WR-04: `RecallConfig.__post_init__` left fields unvalidated

**Files modified:** `src/typedb_brain/core/recall.py`, `tests/unit/test_recall_engine.py`
**Commit:** 4e82560
**Applied fix:** Floors, half-lives, stale settings and leg weights must be real `int`/`float` and finite. Half-lives, `stale_after_days` and `stale_factor` must be > 0. `vector_limit` is capped at construction by `VECTOR_LIMIT_CAP = 1000`; core cannot import the adapter, so the constant mirrors `queries.MAX_VECTOR_LIMIT` and a unit test pins them equal. Eight new parametrized invalid-config cases plus the equality test.
**Status:** fixed: requires human verification (new rejection rules, for example `stale_factor > 0` only, not capped at 1).

### WR-05: `test_load_never_downloads` was wall-clock bound and loaded the real library

**Files modified:** `tests/unit/test_embedder.py`
**Commit:** df66d80
**Applied fix:** Marked the test `@pytest.mark.model` (it passes there), removed the 10 s timing assertion, the inert `HF_HUB_OFFLINE` env and the unused `time` import. The default unit run no longer loads real fastembed. The offline guarantee remains covered by the existing Recorder test `test_load_is_offline_and_fetch_is_not`.

---

_Fixed: 2026-12-15_
_Fixer: Claude (gsd-code-fixer)_
_Iteration: 1_
