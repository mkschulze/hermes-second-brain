---
phase: 03-recall-engine-dev-baseline
reviewed: 2026-12-15T00:00:00Z
depth: standard
files_reviewed: 20
files_reviewed_list:
  - eval/background.py
  - eval/fixtures.py
  - eval/heldout.py
  - eval/runner.py
  - eval/seed.py
  - eval/canary.py
  - src/typedb_brain/adapters/typedb/repository.py
  - src/typedb_brain/adapters/typedb/queries.py
  - src/typedb_brain/adapters/typedb/recall_read.py
  - src/typedb_brain/adapters/embedder/fastembed_embedder.py
  - src/typedb_brain/core/recall.py
  - src/typedb_brain/core/rank.py
  - src/typedb_brain/core/budget.py
  - src/typedb_brain/core/trace.py
  - src/typedb_brain/cli/__init__.py
  - tests/unit/test_embedder.py
  - tests/unit/test_eval_background.py
  - tests/unit/test_eval_heldout.py
  - tests/unit/test_recall_engine.py
  - tests/unit/test_repository_guards.py
findings:
  critical: 0
  warning: 0
  info: 8
  total: 8
  necessity: 0
status: clean
---

# Phase 3: Code Review Report (fix-loop iteration 2)

**Reviewed:** 2026-12-15
**Depth:** standard
**Files Reviewed:** 20
**Status:** clean (no Critical or Warning findings; 8 Info items remain)

## Summary

I re-read the diff `847738f..HEAD` (five fix commits) and the surrounding code. I also ran `uv run pytest -q` (633 passed, 210 deselected), `ruff check` and `ruff format --check`; all are green. I did not run the integration suite, so the TypeDB-backed claims in the fix report are taken from it, not re-verified.

All five prior Warnings are fixed and I found no regression that rises to Warning:

- **WR-01 (fixed).** `generate()` now cycles only `project_fact` and `learned_workflow`. These match `_AUTO_APPROVED` in `eval/fixtures.py` and `is_approved` in `0002_recall_policy.tql`. The new test asserts `Dataset.recallable_ids()` covers all 2000 ids. The RNG stream is untouched, so only `kind` changed and the pinned hash was updated with it. Stale baselines and `target.toml` are expected (user-approved re-baseline).
- **WR-02 (fixed).** `_canon` (NFKC, `.lower()`, `.strip()`) is applied in `add_concept` and `add_mention`, the only two concept writers. The export restore handlers and `eval/seed.py` both go through them. `recall._normalise` applies the same NFKC then `lower()` to the query, so the write and read rules agree. See IN-08 for two residual notes.
- **WR-03 (fixed).** `load_heldout` and `seal` now read the file once, hash those bytes and parse those same bytes through `fixtures.load_bytes`. The new test swaps the file during the first read and fails if a second read happened. `load()` keeps its error behaviour: `OSError` and non-UTF-8 still raise `FixtureError`. `seal` no longer wraps a read `OSError` as `FixtureError`, but `main` already catches `OSError`.
- **WR-04 (fixed).** The numeric fields are type-checked and finite, the half-lives and stale settings are `> 0`, and `vector_limit` is capped at construction. `VECTOR_LIMIT_CAP` is pinned equal to `queries.MAX_VECTOR_LIMIT` by a test. `parse_set_config` converts with `float()`/`int()` and wraps `ValueError`, so the stricter checks surface as clean CLI errors. `RecallConfig.for_model` and the CLI use defaults and floats, so nothing existing is rejected.
- **WR-05 (fixed).** `test_load_never_downloads` is now under `@pytest.mark.model`, which `addopts` excludes by default. The wall-clock assertion and the inert env var are gone. The offline guarantee stays covered by `test_load_is_offline_and_fetch_is_not`, which asserts `local_files_only is True`.

Carried-forward Info findings are listed below. I dropped the old IN-03 (`SecretFilter(exact_values=tuple)`): it is the idiom used across the tests and conftest, so flagging only `eval/runner.py:220` adds noise. Two new Info items (IN-08, IN-09) come from the fixes. No new Critical or Warning findings, and no necessity findings.

## Info

### IN-01: `HELDOUT_PATH` is dead and contradicts the docstring on the function it calls

**File:** `eval/heldout.py:37-42`
**Issue:** `heldout_path()` is documented as "computed per call so a changed HOME is honoured". `HELDOUT_PATH = heldout_path()` then freezes the value at import and calls `Path.home()` as an import side effect. Nothing in `src`, `eval` or `tests` references `HELDOUT_PATH` (confirmed by grep).
**Fix:** Delete the module constant.

### IN-02: Manifest check and mode check are not total

**File:** `eval/heldout.py:49-58, 124`
**Issue:**
- `clusters == sorted(set(clusters))` raises `TypeError` for unhashable or mixed-type entries (for example `[[1]]`). `load_heldout` would then leak a `TypeError` instead of `HeldoutRefused`.
- `manifest["file"]` is never compared to `path.name`.
- `_check_modes` uses `stat()`, which follows symlinks, and does not check ownership.

None is exploitable without local write access.
**Fix:** Guard with `all(isinstance(c, str) for c in clusters)` before the sort. Compare `manifest["file"] == path.name`. Use `lstat()` and `st_uid == os.getuid()`.

### IN-04: Cleanup in `finally` can mask the original error, and uses `assert`

**File:** `eval/runner.py:271-274`, `eval/canary.py:97-100`
**Issue:** If `driver.databases.contains(name)` or `.delete()` raises inside `finally` (for example on a dead server), the secondary error replaces the primary one. The `assert name.startswith(TEST_PREFIX)` is stripped under `python -O`.
**Fix:** Wrap the cleanup in `try/except Exception: log.warning(...)`. Use a real `if ...: raise` for the prefix guard.

### IN-05: Small robustness gaps in eval helpers

**File:** `eval/metrics.py:186`, `eval/background.py:188`, `eval/cache.py:19-25,34-37`, `eval/runner.py:91-95`
**Issue:**
- `choose_floor` divides by `n`, which is zero for a dataset with no positive queries.
- `generate()` loops on `while text in seen` with no bound, so a `--background N` larger than the template space never terminates.
- `EmbeddingCache` defaults to the cwd-relative `.eval-cache`, and keys vectors by model id and prefix fingerprint only, not by `onnx_sha256`.
- `MDE_NOTE` hard-codes "112 dev queries" and "about 6 percentage points".
**Fix:** Guard `n == 0` and cap `--background`. Anchor the cache root on `_ROOT` and add the weights hash to the key. Generate `MDE_NOTE` from `len(dataset.queries)`.

### IN-06: `empty_reason is None` with zero notes is ambiguous

**File:** `src/typedb_brain/core/recall.py:363` (return site), `430-457`
**Issue:** When seeds exist but every candidate is excluded (`already_injected`, `duplicate`, `budget`, `max_notes`), `recall()` returns `notes == ()` with `empty_reason is None`. The Phase 4 status indicator cannot tell this from a non-empty result with no signal. The eval treats any empty injection as `empty_correct` for negatives, so it is harmless there.
**Fix:** Return a distinct reason such as `"all_excluded"` when `run.injected` is empty after seeds were found.

### IN-07: Engine propagates embedder and read exceptions; the adapter boundary must absorb them

**File:** `src/typedb_brain/core/recall.py:344-349`, `src/typedb_brain/adapters/typedb/recall_read.py:189-192`
**Issue:** `embed_query` raising `ValueError` or `EmbeddingMismatch`, and `ReadFailed` from a dead TypeDB, propagate out of `recall()`. The project constraint is "TypeDB down -> no recall, no crash". Nothing in Phase 3 pins that the Phase 4 `prefetch` wrapper catches them.
**Fix:** Record this as a hard requirement and test for the Phase 4 `prefetch` boundary, or make the engine return `empty_reason="read_failed"` / `"embed_failed"`.

### IN-08: Concept name folding runs after the secret filter, and existing or restored names are not migrated (new, from the WR-02 fix)

**File:** `src/typedb_brain/adapters/typedb/repository.py:98-103, 163-186`, `src/typedb_brain/adapters/typedb/export.py:337-338`
**Issue:**
- `_canon` rewrites the text (NFKC, lower-case) after `ensure_clean`. `SecretFilter` does not normalise, so a fullwidth string such as `ｓｋ－ａｎｔ－...` passes the filter and is stored as the ASCII form, which the filter would have caught. This is not accidental-leak territory (the CleanText contract says "guard against mistakes, not malice"), and concept names are short, so I rate it Info. It does mean the stored bytes are not the bytes that were checked.
- Concepts already stored in mixed case are not migrated, and the concept leg stays blind to them. An export restore now folds every name, so a restored database is not byte-faithful to its source, and two names that differ only by case merge. The fix report acknowledges the first point. Neither matters for the dev DB, which is rebuilt per run.
**Fix:** Fold first, then clean: expose a `canon_concept(name)` helper that callers (`seed`, export restore, the Phase 5 extractor) apply before `SecretFilter.clean`, and have `Repository` assert the name is already canonical. If lossy restore is a concern, add a one-time migration for legacy names before Phase 5 writes.

### IN-09: A few `RecallConfig` fields are still loosely validated (new, from the WR-04 fix)

**File:** `src/typedb_brain/core/recall.py:99-107`
**Issue:**
- `factor_max=inf` passes `0 < factor_min <= factor_max`, so the factor clamp is unbounded.
- `factor_min`, `factor_max` and `hop_decay` are not type-checked. A `str` raises `TypeError` instead of `ValueError`.
- `concept` and `expansion` accept any truthy value.
- `stale_factor` is only required to be `> 0`, so a value above 1 turns the stale penalty into a boost.

All of these are reachable only through hand-built configs. `parse_set_config` converts types, and the shipped defaults are fine.
**Fix:** Reuse the finite/number loop for `factor_min`, `factor_max` and `hop_decay`, require `type(...) is bool` for the two flags, and bound `stale_factor` to `(0, 1]` if a boost is not intended.

---

_Reviewed: 2026-12-15_
_Reviewer: Claude (gsd-code-reviewer)_
_Depth: standard_
