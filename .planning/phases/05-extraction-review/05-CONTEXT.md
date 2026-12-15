# Phase 5: Extraction & Review - Context

**Gathered:** 2026-12-15
**Status:** Ready for planning

<domain>
## Phase Boundary

Knowledge from primary Hermes sessions becomes atomic notes, concepts and links. Extraction is spooled at `on_pre_compress`, `on_session_end` and periodic windows, then runs off-thread through the host LLM. A code-gated reconcile stage turns each draft into an add, a duplicate (no new note), a link, or a gated supersession. Steering notes (`user_preference`, `architectural_rule`) start as candidates and are not recalled until the user accepts them. Review happens in chat (agent tools) and on the CLI (`brain review`, interactive), on one `ReviewService`, and every decision records who made it and when.

The agent gets `memory_recall`, `memory_link`, `memory_remember` and the review tools. Writes to Hermes' built-in MEMORY.md (target `memory`) are mirrored into the graph. The CLI can list, show, edit (as a supersession) and retract notes, and `brain status` shows the pending count. Retraction redacts the content and vector and keeps the node, links and history.

Out of scope:
- `brain purge`, fault drills, volume tests, `last_used_at` batching, the heldout run, and the release (Phase 6)
- hosted embedders, and `plugins.isolation: host`
- copying Hermes USER.md (MEMORY.md target `user`) into the graph (PROJECT.md out of scope)
- Mem0-style UPDATE/DELETE, cross-encoders, and a `brain extract --replay` command

</domain>

<decisions>
## Implementation Decisions

### Extraction route & persisted state
- LLM route: host LLM. The provider builds `PluginLlm(plugin_id="typedb_brain")` itself, because a memory provider's `register(ctx)` gets a `_ProviderCollector` that forwards only `register_*` and does not expose `ctx.llm`. It registers its own auxiliary task `typedb_brain_extraction` through the collector's forwarded `register_auxiliary_task`, with default model `claude-sonnet-5-5`. The user can repoint the task in `auxiliary.typedb_brain_extraction` or the `hermes model` picker.
  - No new runtime dependency and no plugin-owned key. OAuth-only profiles work, and the data goes where the user's Hermes model calls already go.
  - **The first plan task is a spike** on `.hermes-ref` at 750c82d: build `PluginLlm`, register the task, and run one `complete_structured` call against the fixture LLM through the real loader. If the spike fails, fall back to the plugin-owned Anthropic key with the SDK (`anthropic>=0.125,<3`, research Pattern 9). That fallback needs a package-legitimacy checkpoint and a user decision before `uv add`.
  - The host route has no `stop_reason`, so a refusal, a truncation and invalid JSON cannot be told apart. All of them map to "keep pending, retry later". JSON mode is non-strict, so our own validation of every response is mandatory.

  **Reversibility:** costly. This sets the extraction adapter, the dependency set of Hermes' shared venv, and where conversation text is sent. A contract test pins the Hermes internals it relies on (`PluginLlm` constructor, collector forwarding).
- Extraction progress is persisted in the graph through migration 0003: an `extraction_batch` marker keyed by the job id (inserted in the same write transaction as the notes), episode extraction state (pending/done/failed, attempts, version), and per-session coverage keyed by message *content* digests. Index watermarks are not used, because Hermes rewrites `messages` at compression (research Pattern 3, Pitfall 1). The spool and ledger files are a cache; a wiped `plugin_data_dir` loses no recorded progress. `brain status` shows pending and failed counts.

  **Reversibility:** costly. It is persisted in every project database and bumps `schema_version`, and a later change means another migration.

### Steering-note safety
- Tool and web output goes to the extractor marked untrusted, so facts can still be captured from it. Code enforces that anything whose evidence is tool or web output, or assistant-only, becomes `project_fact` or `learned_workflow` at most. `user_preference` and `architectural_rule` require `evidence_role == "user"` and a quote that is a normalised substring of an eligible user turn (research Pattern 5, SAFE-04). Hermes summary and continuation rows and `<memory-context>` blocks are never extractor input.
- Agent-initiated approval counts only with intent.
  - `memory_remember` with a steering category is live only if a recent user turn supports the text (a cheap overlap or embedding check over the last 3 user turns). Otherwise it is stored as a candidate, and the tool result says so.
  - `memory_review_accept`/`reject` act only on ids returned by a `memory_review_list` call in this session, and only after at least one user turn has completed since that list.
  - This narrows the PLUG-06 wording ("explicit remember counts as approval"); update REQUIREMENTS PLUG-06 accordingly.
- Extraction is on by default for primary sessions. A config switch can turn it off, and the README states the data flow (Phase 6).

### Review UX & eval
- `brain review` is an interactive loop. It walks through pending candidates one by one with accept, reject, skip and quit, and it records `decided_by = cli:<os user>`. Listing outside the loop is `brain notes list --pending`.
- The reconcile mini-eval uses fixtures only. A Claude-authored judged set of synthetic note pairs and windows covers duplicate, related, refines, contradicts, supersedes and new, with German and English mixed. Embedding thresholds (`T_dup`, `T_rel`) are tuned offline, and the LLM stages are tested with recorded responses. No token spend and no real-model run. Real-model supersede precision is watched in the Phase 6 daily-driver period instead.

### Decided autonomously
- [Pipeline] Q: "Triggers" → Selected: "`on_pre_compress`, `on_session_end`, and periodic windows from `sync_turn(messages=...)` (about 30 turns or 40k chars) copy the messages synchronously, drop `api_content`, strip fences, secret-filter with the rolling tail, write the spool, enqueue, and return fast. Primary context only; never raise into the host (research Pattern 1)" — hook code
- [Pipeline] Q: "Spool" → Selected: "secret-filtered JSONL under `plugin_data_dir('typedb_brain')`, mode 0600, deleted after commit; spooling stops while extraction is disabled or unavailable" — file format
- [Pipeline] Q: "Failures" → Selected: "every failed extraction (exception, invalid JSON, schema mismatch) keeps the episode pending, retried on a later session with backoff; after N attempts it is marked failed (kept, shown in `brain status`); no repair call" — retry policy
- [Pipeline] Q: "Output validation" → Selected: "`complete_structured` with a JSON schema with no reasoning field, re-validated by our own small validator with no new dependency; the prompt and schema version string is stored on `derivation`" — module
- [Pipeline] Q: "Writes" → Selected: "the extraction worker builds a commit plan, and the single existing writer thread commits it (no second graph writer); deterministic note ids `n_` + sha256(project|category|norm(text))[:12]" — internal
- [Reconcile] Q: "Order" → Selected: "exact normalised hash (including retracted and rejected notes) → no-op; neighbour bands `T_dup`/`T_rel` with a token guard for numbers, dates and negations; one reconcile call per window for the middle band; the model returns neighbour indices, never ids (research Pattern 4)" — config and prompt
- [Reconcile] Q: "Supersede gates" → Selected: "code gates after the model says supersedes: a valid index, the same category, an evidence quote that is a verbatim substring of a user turn in the window, newer valid_from >= older, and a per-window cap of 3; any failed gate downgrades to a `contradicts` link, so both notes stay. For steering categories the supersession only takes effect once the newer note is accepted (Phase 3 policy)" — gating code
- [Reconcile] Q: "Concept names" → Selected: "`canon_concept()` (NFKC/lower/strip) before `SecretFilter.clean`, and `Repository` asserts the name is canonical; closes Phase 3 AR-04" — helper
- [Tools] Q: "Agent tools" → Selected: "`memory_recall(query)` (fenced like prefetch), `memory_link(a, b, kind)` with kind in supports/refines/contradicts/related only (never supersession), both ids live, no self-link; `memory_remember(text, category)`; `memory_review_list`/`memory_review_accept`/`memory_review_reject`; `handle_tool_call` returns JSON and accepts `**kwargs`; tools only in the primary context" — tool schemas
- [MEMORY.md] Q: "Mirror" → Selected: "only target `memory` (USER.md copy is out of scope). `add` → live `project_fact` with origin `memory_write` through dedup. `replace` → a new note superseding the note found by `content_hash(previous_content)`, or an add if none is found. `remove` → a retraction only of a note the mirror itself created; without `previous_content`, nothing happens" — mapping
- [CLI] Q: "Notes commands" → Selected: "`brain notes list [--pending] / show ID / edit ID / retract ID [--reason]` and `brain status` with pending and failed extraction counts; edit = a new note with origin `cli`, accepted when steering, plus a supersession; un-supersede = reject or retract the newer note" — CLI surface
- [CLI] Q: "Retraction" → Selected: "content set to a fixed placeholder, the embedding removed, a `retraction` relation (by, at, reason) added; `content_hash` kept so re-extraction cannot resurrect it; node, mentions, links and derivations stay; episodes keep the raw turn (erasure is `brain purge`, Phase 6)" — repository method
- [Recall] Q: "Pending nudge" → Selected: "when candidates are pending, the first prefetch block of a session carries one line with the pending count and how to review" — render line
- [Hygiene] Q: "Phase 4 follow-ups" → Selected: "make `initialize()` idempotent and gate `sync_turn` and the new hooks on `_ctx == 'primary'` (04-SECURITY follow-up 2); new hooks reuse the per-role Backends and never share one across roles (04-REVIEW CR-01); extraction LLM calls never run on the recall path" — internal

### Claude's Discretion
- Research Open Question 4 (`learned_workflow` that contains shell commands): keep it live at once (REVW-01), record `evidence_role`, and in recall mark an assistant-only workflow as unverified.
- Research Open Question 5 (MEMORY.md `remove` is often eviction under the 2,200-char cap): a mirror removal records a retraction for the mirror-created note only. Whether that retraction redacts the content or is a soft exclusion is the planner's choice, with a short rationale against "never delete knowledge".
- Also left to Claude: the prompt wording, the batch and window sizes, N attempts and backoff, threshold seeds before calibration, the tool description texts, the interactive loop's key bindings, and the module split.

### Overrides of 05-RESEARCH.md (2026-12-13, written before this discussion)
- Pattern 9 and the Standard Stack (`anthropic` SDK, plugin-owned key) are replaced by the host-LLM route above. The SDK is now only the spike fallback, and Pitfall 9's "not reachable via ctx" is handled by building `PluginLlm` directly.
- Pattern 2's outcome taxonomy collapses on the host route to Ok / Failed-retry / Disabled (no provider or a trust error). The refusal fallback model (Open Question 6) does not apply.
- Pattern 5's rule that tool rows are never in the prompt is replaced by "passed as untrusted, facts only" (user decision above). Summary and continuation rows stay excluded.
- Open Questions 2, 3 and 8 are answered by the decisions above. Open Question 1 (schema needs) is answered by migration 0003. Open Questions 7 and 9 are decided autonomously above.

</decisions>

<code_context>
## Existing Code Insights

### Reusable Assets
- Schema v1 (`adapters/typedb/schema/0001_initial.tql`) already has: `origin` values (extraction, memory_write, agent_tool, user, cli, import), `review` (decision, decided_at, decided_by), `retraction` (at, by, reason), `derivation` (extraction_version, model_id), `note_link` subtypes (supports, refines, contradicts, related, supersession), `mention`, `session_episode`. Migration 0002 adds `is_approved` / `is_recallable`.
- `Repository`: `add_note`, `add_concept`, `add_mention`, `add_link`, `supersede`, `add_session`, `add_episode`, `add_derivation`, `record_review`, `restore_retraction`, `run_write` (STC2 retry). A retract method still has to be added.
- `core/secrets.py` (`SecretFilter`, `clean_window`, `ensure_clean`), `core/render.py` (`strip_fences`, inert render), `core/recall.py` (`RecallEngine`, for `memory_recall` and neighbour lookups), `adapters/embedder/`.
- `hermes_plugin.py`: provider with per-role Backends, writer queue with outage-code retry, breaker, notices, warm-up. `backend.py` opens existing projects only.
- `cli/__init__.py`: `brain init/migrate/export/restore/recall`.
- Tests: contract tier with fakes (`tests/hermes_contract/fakes.py`), E2E tier with a fixture OpenAI-compatible LLM (`tests/hermes_e2e/fixture_llm.py`), which can also serve the extraction calls in the spike and E2E.

### Established Patterns
- Hermes is imported only in `hermes_plugin.py`; relative imports only; no module or class-level mutable state; never raise into the host; logs carry codes and counts only.
- TypeQL only in query modules, with values bound via `given_rows`; each new query shape gets a regression test (#8061/#8062/#8063).
- Only `test_` databases on 127.0.0.1:1760; outages via `tests/tcp_forwarder.py`; scratch HOME and HERMES_HOME.
- Plans run in parallel git worktrees; E2E and integration tiers run in the main checkout after the merge.

### Integration Points
- `register(ctx)`: also `ctx.register_auxiliary_task("typedb_brain_extraction", ...)` (forwarded by the collector); the provider gets the `PluginLlm` handle.
- New hooks on the provider: `on_pre_compress`, `on_session_end`, `on_memory_write`, `get_tool_schemas`, `handle_tool_call`, and `sync_turn(messages=...)` for periodic windows.
- Migration 0003 joins `migrate.py`'s ordered list; `brain status`, `brain review` and `brain notes` join the CLI.

</code_context>

<specifics>
## Specific Ideas

- Copy Graphiti's contradiction wording: it needs explicit evidence that the old fact stopped being true. Duplicates never differ in numbers, dates or key qualifiers.
- Show neighbours to the model as `[1]..[5]` indices, never as ids (Mem0 and Graphiti practice).
- No reasoning or explanation field in the output schema, because it invites a `reasoning_extraction` refusal.
- Keep the second-opinion supersede re-run as an optional gate; measure on the fixture mini-eval whether it earns its cost.

</specifics>

<deferred>
## Deferred Ideas

- `brain extract --replay` from stored episodes
- A cross-encoder or reflection pass for reconcile
- Real-model supersede-precision eval: watch it in the Phase 6 daily-driver period
- A plugin-owned Anthropic SDK adapter, kept only as the spike fallback
- Mirroring USER.md (MEMORY target `user`): out of scope per PROJECT.md

</deferred>
