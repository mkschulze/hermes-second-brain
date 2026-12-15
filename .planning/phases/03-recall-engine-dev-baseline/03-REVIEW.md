---
phase: 03-recall-engine-dev-baseline
reviewed: 2026-12-15T00:00:00Z
depth: standard
files_reviewed: 55
files_reviewed_list:
  - .gitignore
  - docs/runbooks/rc-bump.md
  - eval/__init__.py
  - eval/background.py
  - eval/cache.py
  - eval/canary.py
  - eval/compare.py
  - eval/fixtures.py
  - eval/heldout.py
  - eval/heldout/MANIFEST.json
  - eval/metrics.py
  - eval/models.py
  - eval/runner.py
  - eval/seed.py
  - eval/stats.py
  - eval/target.toml
  - pyproject.toml
  - src/typedb_brain/adapters/embedder/__init__.py
  - src/typedb_brain/adapters/embedder/fastembed_embedder.py
  - src/typedb_brain/adapters/typedb/errors.py
  - src/typedb_brain/adapters/typedb/queries.py
  - src/typedb_brain/adapters/typedb/recall_read.py
  - src/typedb_brain/adapters/typedb/schema/0002_recall_policy.tql
  - src/typedb_brain/cli/__init__.py
  - src/typedb_brain/core/budget.py
  - src/typedb_brain/core/ports.py
  - src/typedb_brain/core/rank.py
  - src/typedb_brain/core/recall.py
  - src/typedb_brain/core/trace.py
  - tests/fake_embedder.py
  - tests/integration/test_canary.py
  - tests/integration/test_cli.py
  - tests/integration/test_eval_runner.py
  - tests/integration/test_export_restore.py
  - tests/integration/test_lifecycle.py
  - tests/integration/test_migrate.py
  - tests/integration/test_recall_cli.py
  - tests/integration/test_recall_policy.py
  - tests/integration/test_recall_read.py
  - tests/integration/test_recall_shapes.py
  - tests/unit/test_budget.py
  - tests/unit/test_cli.py
  - tests/unit/test_embedder.py
  - tests/unit/test_eval_background.py
  - tests/unit/test_eval_dev_set.py
  - tests/unit/test_eval_fixtures.py
  - tests/unit/test_eval_heldout_manifest.py
  - tests/unit/test_eval_heldout.py
  - tests/unit/test_eval_metrics.py
  - tests/unit/test_eval_runner_cli.py
  - tests/unit/test_eval_stats.py
  - tests/unit/test_eval_target.py
  - tests/unit/test_migrations.py
  - tests/unit/test_rank.py
  - tests/unit/test_recall_engine.py
  - tests/unit/test_runbook.py
  - tests/unit/test_structural.py
findings:
  critical: 0
  warning: 5
  info: 7
  total: 12
  necessity: 0
status: issues_found
---

# Phase 3: Code Review Report

**Reviewed:** 2026-12-15
**Depth:** standard
**Files Reviewed:** 55 (source and eval modules read in full; the large integration and unit test files were skimmed for assertion quality and timing sensitivity, not read line by line)
**Status:** issues_found

## Summary

The recall path holds up against the project rules I was asked to check:

- Recall is READ-only. `RecallReader.snapshot` opens `TransactionType.READ` and never commits. `test_recall_snapshot_is_read_only` proves a write fails with TSV9.
- The embedder only accepts `CleanText`. The engine re-checks it with `ensure_clean`, and `FastembedEmbedder` checks again.
- Every value is bound through `given`/`given_rows`. The only interpolations are `embedding.dim` and `embedding.attribute` (both validated), the `limit` (validated int, at most 1000), and `threshold_literal(...)`.
- `is_recallable` sits in the second stage of S1, never beside `cosine_similarity_search`. No recall query uses `or`, `like` or `not {}`.
- Driver errors on the read path are reduced to the `[CODE]`: `ReadFailed` carries only the code, and the log line is `read failed code=%s`.
- The engine has no module or class state (`__slots__`, and a structural test).
- The heldout has no run path: `--set` only accepts `dev`, `eval.runner` never imports `eval.heldout`, and `load_heldout` needs `confirm is True` plus modes plus a hash match.

No Critical findings. Five Warnings:

- **WR-01** weakens the validity of the dev baseline, and so of the heldout target derived from it.
- **WR-02** is a silent contract gap that disables the concept leg.
- **WR-03** is a TOCTOU gap in the heldout hash check.
- **WR-04** is unvalidated `RecallConfig` fields.
- **WR-05** is a wall-clock, real-library unit test, the best candidate for the post-`uv sync` flake the orchestrator saw (I could not reproduce it: the test took about 10 ms on an uncontended run).

I did not find a Phase 3 test with the `leaked` 4-gram weakness from `tests/secret_corpus.py`. Necessity (#4100): no findings. The one guard that might look impossible, `assert name.startswith(TEST_PREFIX)` before a database delete, is deliberate defense in depth and is excluded by the rubric.

## Warnings

### WR-01: Half of the 2000 background "distractors" can never be recalled, so the dev baseline and heldout target are optimistic

**File:** `eval/background.py:181,195` (effect visible in `eval/runner.py:221`, `eval/seed.py:71-80`)
**Issue:** `generate()` assigns `kind=kinds[i % len(kinds)]` over all four `NoteKind`s. `user_preference` and `architectural_rule` are candidates until a review accepts them (`is_approved`, `0002_recall_policy.tql`). Background notes get no review records, because `seed()` only writes `ds.reviews` from the fixtures. So 1000 of the 2000 background notes are non-recallable. `is_recallable` removes them in the S1 second stage, and they never compete in ranking.

The documented intent is "plausible distractors around the hand-written clusters" with `db_notes` 2231. The effective recallable distractor density is about half of that. `eval/results/dev-baseline-gemma.json` reports `background: 2000`, so the dev baseline hit@5 of 0.8163 is measured against a lighter corpus than it claims. `eval/target.toml` sets the heldout target (0.7163) from that baseline. If the heldout run (Phase 6) or production has denser recallable noise, the target is easier to miss. `test_shape` pins `[n.kind for n in notes[:4]] == list(NoteKind)`, so the cycle is locked in deliberately. It may still be unintended.
**Fix:** Decide explicitly. Either restrict background kinds to the auto-approved ones, or add accepted reviews for the review-gated kinds so they are recallable.
```python
kinds = [NoteKind.PROJECT_FACT, NoteKind.LEARNED_WORKFLOW]  # recallable without review
```
Changing this alters the pinned hash and invalidates the baseline files and `target.toml`. If the current corpus is kept, record in `MDE_NOTE`/`trials.md` that effective background is about 1000 recallable notes.

### WR-02: Concept leg silently never fires for any stored concept name that is not already lower-case NFKC

**File:** `src/typedb_brain/core/recall.py:350` and `142-147`, `src/typedb_brain/adapters/typedb/queries.py:330-333`, `src/typedb_brain/adapters/typedb/repository.py:164-179`
**Issue:** The engine NFKC-lowercases the query text, then asks the server for `$q contains $cn`. TypeQL `contains` is case-sensitive. The client-side `_normalise(n)` re-check only filters names that already came back. A concept stored as "ELSTER" or "TaxOn" is never returned by `CONCEPTS_IN_TEXT`, so the concept leg, hub accounting and shared-concept expansion silently do nothing for it.

The invariant "concept names are lower-case NFKC" is enforced only in `eval/fixtures.py:285-297` (fixtures), not at the store boundary. `Repository.add_mention` accepts any clean text, and `PUT_CONCEPT` keys on the raw string. The dev set passes because the fixtures are validated. A production writer (Phase 5 extraction) will not be, so recall quality degrades with no error or trace signal.
**Fix:** Normalise at the single write point, so reads and writes share one rule:
```python
# repository.add_mention
text = ensure_clean(concept_name)
canon = unicodedata.normalize("NFKC", str(text)).lower().strip()
# put/lookup with canon
```
Alternatively, document and test the invariant on `PUT_CONCEPT` and add a unit test that a mixed-case concept is rejected or folded.

### WR-03: `load_heldout` hashes the file, then parses a second read of it (TOCTOU)

**File:** `eval/heldout.py:149-151` (same pattern in `seal`, lines 69 and 83)
**Issue:** `_sha256(path)` calls `path.read_bytes()`. After the comparison passes, `fixtures.load([path])` calls `p.read_bytes()` again. The bytes that are parsed are therefore not necessarily the bytes that were verified against the manifest. The single-use gate's integrity check ("hash match") can be defeated by a file swap between the two reads. The window is local and the file is mode 0600 in a 0700 directory, but the check exists to guarantee exactly this property.
**Fix:** Read once, hash and parse the same bytes. `fixtures.load` would need a variant that accepts bytes, or `heldout.py` can parse the bytes itself.
```python
data = path.read_bytes()
if hashlib.sha256(data).hexdigest() != manifest["sha256"]:
    raise HeldoutRefused("heldout file does not match the manifest sha256")
return fixtures.load_bytes(data, name=path.name)
```
`seal()` has the same two-read pattern: `fixtures.load` first, then `_sha256`, so the manifest can describe a file other than the one validated.

### WR-04: `RecallConfig.__post_init__` leaves several fields unvalidated; bad values fail at recall time or corrupt scores

**File:** `src/typedb_brain/core/recall.py:51-75`, `src/typedb_brain/core/rank.py:43`, `src/typedb_brain/adapters/typedb/queries.py:278-283`
**Issue:**
- `half_life_project_fact_days` / `half_life_learned_workflow_days` are not checked. A value of `0` (reachable through `--set-config half_life_project_fact_days=0`) raises `ZeroDivisionError` inside `recency_factor` on the first recall that touches a project fact. A negative value makes `0.5 ** (age/negative)` exceed 1 before the clamp.
- `w_vector` / `w_concept` accept NaN: `min(nan, x)` is `nan`, and `nan < 0` is false, so the check passes and RRF scores become NaN. Ordering then depends on NaN comparison behaviour.
- `stale_after_days` and `stale_factor` are not validated at all.
- `vector_limit` has no upper bound here. The 1000 cap lives in `queries._vector_search_stage`, so `RecallConfig(vector_limit=5000)` constructs fine and raises `ValueError` only on the first recall.
- `threshold_literal` does `float(x)`, so a `str` such as `"0.5"` passes validation and then breaks `c >= cfg.floor` with a `TypeError`.

All are reachable from the dev tooling (`parse_set_config`); the shipped defaults are fine.
**Fix:** Validate in `__post_init__`:
```python
for name in ("half_life_project_fact_days", "half_life_learned_workflow_days", "stale_after_days"):
    v = getattr(self, name)
    if not (isinstance(v, (int, float)) and math.isfinite(v) and v > 0):
        raise ValueError(f"{name} must be finite and > 0")
if not all(math.isfinite(w) for w in (self.w_vector, self.w_concept)):
    raise ValueError("leg weights must be finite")
if self.vector_limit > 1000:
    raise ValueError("vector_limit must be <= 1000")
```
Also require `type(...) in (int, float)` for the floors.

### WR-05: `test_load_never_downloads` is wall-clock bound, drives the real fastembed, and its offline safety net is ineffective

**File:** `tests/unit/test_embedder.py:80-87`
**Issue:** This unit test (not marked `model`) calls the real `FastembedEmbedder.load()` against an empty directory and asserts `time.monotonic() - start < 10`. The `monkeypatch.setenv("HF_HUB_OFFLINE", "1")` comment says "safety net only", and it is effectively inert. `huggingface_hub` reads `HF_HUB_OFFLINE` into its constants at import time, and `fastembed` is already imported at module top via `fastembed_embedder`. The test therefore depends on `local_files_only=True` being honoured to avoid a network fetch.

Two risks:
- If the library ignores the flag, or the machine is cold or loaded right after `uv sync` (disk cache, bytecode compile, resolver probing), the 10 s wall-clock assertion can fail with no code change. This is the only new unit test I found with a wall-clock assertion, so it is the most likely candidate for the 2 transient failures the orchestrator saw after `uv sync`.
- If `local_files_only` is ever dropped, the test would start a multi-hundred-MB download instead of failing fast.

**Fix:** Drop the timing assertion and use the existing `Recorder` pattern to assert `local_files_only is True` (already covered by `test_load_is_offline_and_fetch_is_not`). If a real-library check is wanted, mark it `@pytest.mark.model`. Alternatively patch `huggingface_hub.constants.HF_HUB_OFFLINE` directly instead of the env var.

## Info

### IN-01: `HELDOUT_PATH` is dead and contradicts the docstring on the function it calls

**File:** `eval/heldout.py:37-42`
**Issue:** `heldout_path()` documents "computed per call so a changed HOME is honoured", then `HELDOUT_PATH = heldout_path()` freezes the value at import and calls `Path.home()` as an import side effect. Nothing in the repository references `HELDOUT_PATH`.
**Fix:** Delete the module constant.

### IN-02: Manifest check and mode check are not total

**File:** `eval/heldout.py:53-63, 96-129`
**Issue:**
- `check_manifest` returns a problem list for every shape except `clusters`. `clusters == sorted(set(clusters))` raises `TypeError` for unhashable or mixed-type entries (for example `[[1]]`). `load_heldout` would then leak a `TypeError` instead of `HeldoutRefused`.
- `m["file"]` is never compared to `path.name`.
- `_check_modes` uses `stat()`, which follows symlinks, and does not check ownership. A symlink to an elsewhere 0600 file passes.

None is exploitable without local write access.
**Fix:** Guard `clusters` with `all(isinstance(c, str) for c in clusters)` before the sort. Compare `manifest["file"] == path.name`. Use `lstat()` and `st_uid == os.getuid()`.

### IN-03: `SecretFilter(exact_values=tuple)` relies on `tuple()` returning `()`

**File:** `eval/runner.py:220`, `tests/integration/test_recall_cli.py:21`
**Issue:** The parameter is `Callable[[], Iterable[str]]`. Passing the `tuple` type works only because `tuple()` is empty, and it reads like a type annotation slip. Other call sites use `lambda: ()`.
**Fix:** Use `exact_values=lambda: ()` consistently.

### IN-04: Cleanup in `finally` can mask the original error, and uses `assert`

**File:** `eval/runner.py:271-274`, `eval/canary.py:97-100`
**Issue:** If `driver.databases.contains(name)` or `.delete()` raises inside `finally`, for example because the run failed on a dead server, the secondary error replaces the primary one. The `assert name.startswith(TEST_PREFIX)` is stripped under `python -O`. It is redundant with the prefix check at function entry but harmless.
**Fix:** Wrap the cleanup in `try/except Exception: log.warning(...)`, or use `contextlib.suppress`, so the real failure surfaces. Use a real `if ... raise` for the prefix guard.

### IN-05: Small robustness gaps in eval helpers

**File:** `eval/metrics.py:186`, `eval/background.py:187`, `eval/cache.py:19-25,34-37`, `eval/runner.py:91-95`
**Issue:**
- `choose_floor` raises `ZeroDivisionError` (`Fraction(best - h, n)`) if a row has `n == 0`, that is, a dataset with no positive queries.
- `generate()` retries `while text in seen` with no bound, so a very large `--background N` (greater than the template space) never terminates.
- `EmbeddingCache` defaults to the cwd-relative `.eval-cache`, so it lands in whatever directory the runner is started from. The `.gitignore` entry covers only the repo root. It also keys vectors by model id and prefix fingerprint only. Weights that change under the same id would silently reuse stale vectors, and the runner records `onnx_sha256` but does not feed it into the key.
- `MDE_NOTE` hard-codes "112 dev queries" and "about 6 percentage points", and will be wrong if the dev set changes.
**Fix:** Guard `n == 0` and cap `--background`. Anchor the cache root on `_ROOT`. Generate `MDE_NOTE` from `len(dataset.queries)`.

### IN-06: `empty_reason is None` with zero notes is ambiguous

**File:** `src/typedb_brain/core/recall.py:430-457`
**Issue:** When seeds exist but every candidate is excluded as `already_injected`, `duplicate`, `budget` or `max_notes`, `recall()` returns `notes == ()` and `empty_reason is None`. The Phase 4 status indicator and the eval metrics cannot tell "nothing relevant" (`no_seed`) from "everything was already injected". The eval treats any empty injection as `empty_correct` for negatives, so this is harmless there.
**Fix:** Return a distinct reason, for example `"all_excluded"`, when `run.injected` is empty after seeds were found.

### IN-07: Engine propagates embedder and read exceptions; the adapter boundary must absorb them

**File:** `src/typedb_brain/core/recall.py:344-349`, `src/typedb_brain/adapters/typedb/recall_read.py:189-192`
**Issue:** The engine converts only "not ready" and "empty query" into empty results. `embed_query` raising `ValueError` (zero or NaN vector) or `EmbeddingMismatch`, and `ReadFailed` from a dead TypeDB, all propagate out of `recall()`. This is consistent with the code-only error design, but the project constraint is "TypeDB down -> no recall, no crash". The Phase 4 `prefetch` wrapper must catch `BrainError`/`Exception` around `recall()`, and nothing in Phase 3 pins that contract in a test.
**Fix:** Note this as a hard requirement on the Phase 4 `prefetch` boundary, or make the engine return `empty_reason="read_failed"` / `"embed_failed"`.

---

_Reviewed: 2026-12-15_
_Reviewer: Claude (gsd-code-reviewer)_
_Depth: standard_
