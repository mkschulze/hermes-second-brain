# Phase 3: Recall Engine & Dev Baseline - Context

**Gathered:** 2026-12-14
**Status:** Ready for planning

<domain>
## Phase Boundary

A pure-Python, read-only recall engine runs over a project database seeded with fixture notes. It works in four steps:

- it finds candidates by cosine similarity, concept keyword match and 1-2 hop graph expansion;
- it applies the approval/supersession/retraction policy in TypeDB;
- it fuses and ranks the candidates (RRF times recency, staleness and link factors), gates them on an absolute floor and cuts them to a character budget;
- on request, it returns a trace that explains every candidate.

An eval harness measures recall on a fixture dev set (≥100 queries) and records the first dev baseline, from which the target hit@5 is set. A sealed heldout set (≥60 queries) is authored but never run. Out of scope:

- Hermes wiring, query formation and the rendering fence (Phase 4);
- extraction and the review UX (Phase 5);
- the `last_used_at` touch and the heldout run (Phase 6).

</domain>

<decisions>
## Implementation Decisions

### Embedding & policy schema
- New runtime dependency `fastembed==0.9.1` (onnxruntime and numpy come with it); `uv.lock` must resolve it from PyPI before the first `uv add` (package-legitimacy checkpoint) — **Reversibility:** costly — enters the shared Hermes venv dependency union and the plugin's published dependency set
- The default embedder is `google/embeddinggemma-300m` (768-d). The adapter adds Gemma's prefixes itself: `task: search result | query: ` for queries, `title: none | text: ` for notes. Vectors are L2-normalised. Model id, dimension and prefixes are stored in `brain_meta`. A dev-set comparison against `jinaai/jina-embeddings-v2-base-de` is recorded, and if jina ties or wins within the intervals, the user chooses — **Reversibility:** costly — the dimension is fixed in the schema, and changing the model means a new attribute plus re-embedding every note
- Recall policy is defined as schema functions shipped in migration 0002: `is_approved($n)` and `is_recallable($n)`. Both take the note as an argument; a zero-argument set function is 1000x slower.
  - A note is a candidate when it is a `user_preference` or `architectural_rule` without an accepted review. Such notes are not approved.
  - Rejected and retracted notes are never approved.
  - A note is superseded only if its newer note is itself approved.
  - If the nested-function form fails on rc1, fall back to inline TypeQL, with a test that the inline and function forms return identical sets.

  **Reversibility:** costly — persisted in every project database and bumps `schema_version`; a later change is `redefine fun` through another migration
- Hosted embedder: Phase 3 ships the `Embedder` port and a config switch only. The switch refuses unknown providers, and the default is local. No hosted adapter is written in this phase.

### Eval sets
- 8 categories: `direct`, `paraphrase`, `cross-lingual` (DE↔EN), `anaphora` (evaluated with an optional `context` string on the request), `temporal-current`, `multihop`, `gated` and `negative`. `negative` reports two sub-lines, off-domain and near-domain, with ≥5 each per set. Each category has 14 dev and 10 heldout queries, 112 and 80 in total. The split is by whole session cluster, so no cluster is in both sets. The cross-project canary is separate and not scored — **Reversibility:** one-way — the heldout set is sealed once authored, and the category plan defines the Phase 6 gate
- Query phrasings are synthetic only. Claude authors every query in the repo, and no private Hermes session text is used. A token-Jaccard overlap check between each query and its gold notes is reported per category, and values above 0.30 are flagged.
- The target hit@5 is the first dev baseline's hit@5 point estimate minus a fixed 10 points. It is written to `eval/target.toml` in a separate commit after the baseline result, together with the zero-leak invariants (stale-leak 0, cross-project leaks 0).

### Developer interface
- `brain recall SLUG "query" [--trace]` is a new subcommand of the existing `brain` CLI and prints JSON. The trace follows research Pattern 5: one entry per candidate, with legs, factors, decision and reason. The eval is a dev-only module, run as `uv run python -m eval.runner --set dev`; it is not shipped and is not a `brain` subcommand — **Reversibility:** costly — a user-facing command named in docs and later phases

### Decided autonomously
- [Recall] Q: "Vector query shape" → Selected: "S1: cosine_similarity_search in its own match stage, is_recallable in the next stage (exact plan); parity test against a numpy brute force that fails on any missing row" — one query module plus one test
- [Recall] Q: "Fusion and ranking defaults" → Selected: "RRF k=60, leg weights 1.0, hop decay 0.6, recency/staleness/link factors clamped to [0.5, 1.2], tuned on dev one change at a time" — config values
- [Recall] Q: "Relevance floor" → Selected: "start floor 0.42 and floor_low 0.35. The final values come from a dev sweep: the largest floor that keeps hit@5 within 2 points of its maximum. The near-domain negative leak rate is reported on its own line, and the floors are stored with the embedder id" — config plus calibration
- [Recall] Q: "Budget" → Selected: "3,000 chars, max 8 notes, greedy fill that skips a note that does not fit and continues; cost per note = len(content) + 80; exact-duplicate content dropped" — config
- [Recall] Q: "Embedder not ready (cold or model missing)" → Selected: "engine returns empty and never downloads on the recall path; the model download is an explicit step" — one flag
- [Recall] Q: "Session de-duplication" → Selected: "caller passes already_injected; the engine holds no module or class state; any cache is keyed by database name" — one argument
- [Recall] Q: "Writes on the recall path" → Selected: "READ transaction only (the server rejects writes with TSV9), asserted in an integration test; last_used_at is not touched (Phase 6)" — structural
- [Safety] Q: "Embedder input" → Selected: "only secret-filtered text (CleanText / ensure_clean) reaches the embedder, both for query and seed text (STATE handoff from Phase 2)" — one type at the port
- [Trace] Q: "Reasons for policy-filtered notes" → Selected: "diagnostic-only lookups run only when trace=True; the production query stays free of them" — separate code path
- [Eval] Q: "Statistics" → Selected: "stdlib only: Wilson intervals, 2,000-resample cluster bootstrap, exact McNemar for paired config comparisons; no scipy/pandas/ranx" — a few lines each
- [Eval] Q: "Distractors and embedding cache" → Selected: "hand-written near-miss notes per cluster plus a seeded generated background of about 2,000 notes (hashed in a unit test); embeddings cached in gitignored .eval-cache/ keyed by sha256(model_id|prefix_fp|text)" — fixture tooling
- [Eval] Q: "Cross-project canary" → Selected: "databases A and B created via the Phase 2 lifecycle path; marker note in A; exact, paraphrase and full dev query set run on B; a control query on A must return the marker; 0 leaks" — one test

### Claude's Discretion
- Heldout sealing (the user said "You decide"). Chosen: plaintext out of tree. The file is `~/.local/share/typedb_brain/heldout/heldout-v1.jsonl`, in a 0700 directory with mode 0600. The repo holds only `eval/heldout/MANIFEST.json`: sha256, per-category counts, cluster ids and authoring date. A unit test checks that the manifest is well formed without reading the plaintext. The eval loader refuses the heldout set unless it gets an explicit `--confirm-heldout` flag and the hash matches the manifest. No Phase 3 code path runs the heldout set. This avoids a passphrase prompt during autonomous execution; the barrier guards against accidental reads, not an adversary. Amendment 2026-12-14 (plan-check W4): in Phase 3 the confirmation is the loader's Python keyword `confirm=True`. The `--confirm-heldout` CLI flag belongs to the Phase 6 gate command (EVAL-03), and the Phase 3 eval runner has no heldout run path at all.
- The exact module split follows research's recommended structure: `core/recall.py`, `rank.py`, `budget.py`, `trace.py`, `ports.py`; `adapters/embedder/`; and the typedb query modules. Also at Claude's discretion: fixture JSONL layout, trace field names beyond Pattern 5, the eval result file layout and the model cache directory parameter.

</decisions>

<code_context>
## Existing Code Insights

### Reusable Assets
- `core/boundary.py`: `bindable_text`, `bindable_key` and `threshold_literal`. The threshold and limit cannot be bound and are validated literals; everything else goes through `given_rows`.
- `core/secrets.py`: `ensure_clean`, `CleanText` and `redact`, the one choke point for text before storage or embedding.
- `core/project.py`: `parse_slug`, `NamePolicy.db_name` and `EmbeddingConfig`, which holds the default model, dimension and prefixes.
- `adapters/typedb/repository.py`: `Repository` for fixture seeding (add_note with embedding, add_concept, add_mention, add_link, supersede, record_review, restore_retraction, add_session/add_episode), `run_write` (STC2 retry), plus `touch_last_used`, which is not used by recall.
- `adapters/typedb/lifecycle.py`, `create_project_db`, is the only database creator; the canary and eval databases go through it. `migrate.py` is the migration runner; 0002 adds the policy functions.
- `adapters/typedb/errors.py`: `error_code` and `BrainError`, which log only the leading code. The read path should wrap driver errors the same way (Phase 2 follow-up).
- `cli/__init__.py`: `brain` with init/migrate/export/restore. `_settings()` reads TYPEDB_BRAIN_* from the process environment or from a 0600 env file.
- tests: `conftest.py` provides `--load-brain-env` and throwaway `test_` databases on 127.0.0.1:1760; `tests/populate.py` is a seeding helper; `test_vectors.py` and `test_negation_shapes.py` hold the verified query shapes.

### Established Patterns
- Relative imports only inside `src/typedb_brain` (enforced by `test_relative_imports.py`).
- Structural tests forbid f-string or concatenated TypeQL outside the query modules. Any new query shape needs its own regression test, because of the #8061/#8062/#8063 shape bugs. No `or` inside recall queries.
- Integration tests are marked `@pytest.mark.integration`, use only `test_<uuid>` databases and never touch other containers or ports.
- `UtcDatetime` wrapper for every datetime (the driver shifts times by the local UTC offset).

### Integration Points
- Phase 4 calls `RecallEngine` from `prefetch` with `already_injected`, a session-keyed cache keyed by database, and a 1.5 s hard deadline.
- Schema migration 0002 extends `schema/` and `migrate.py`'s ordered list.
- `brain recall` joins the subcommands in `cli/__init__.py`.
- `eval/` is a top-level dev-only package that imports `typedb_brain`. It is never imported by the plugin.

</code_context>

<specifics>
## Specific Ideas

- Research findings that must hold:
  - the exact-vs-ANN plan sensitivity (S1 shape);
  - reverse `contains` for the concept leg, never `like`;
  - hub concepts capped at 20 mentions or fewer for shared-concept expansion;
  - word-boundary re-check in Python;
  - expansion neighbours also go through `is_recallable`;
  - no seeds means an empty result.
- The ablation in the baseline compares vector only, vector + concept, and vector + concept + expansion.
- The embedder comparison table compares gemma with jina-v2-base-de on the same dev set.
- Each result file records the embedder id, prefix fingerprint, floors, weights, schema version, TypeDB image digest, driver, fastembed and onnxruntime versions, fixture manifest hash and background size.
- The parity test (S1 against a numpy brute force) and the policy-mirror test are added to the RC-bump re-run list in `docs/runbooks/rc-bump.md`.

</specifics>

<deferred>
## Deferred Ideas

- Hosted embedder adapters such as Voyage or OpenAI; only the port and config switch ship now.
- Real-session query phrasings from `~/.hermes`; they get their test in the Phase 6 daily-driver period.
- `brain eval` as a shipped subcommand.

</deferred>
