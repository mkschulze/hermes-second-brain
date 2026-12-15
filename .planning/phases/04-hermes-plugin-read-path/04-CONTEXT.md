# Phase 4: Hermes Plugin Read Path - Context

**Gathered:** 2026-12-15
**Status:** Ready for planning

<domain>
## Phase Boundary

Hermes v1.0.2 (`750c82d`) loads `typedb_brain` as its memory provider. Before every model call, the provider runs the Phase 3 `RecallEngine` under its own deadline and circuit breaker. It renders the recalled notes as an inert fenced block.

Each turn is secret-filtered inline and stored as an `episode` by a background writer. Nothing blocks or crashes the agent loop.

Cron sessions can recall but never write; subagent sessions are suppressed by the host (no recall, no writes; amended 2026-12-15 with ROADMAP criterion 5). A missing or invalid `memory.project` means Hermes runs normally with memory off.

Out of scope:
- extraction, plus the `on_pre_compress`, `on_session_end` and `on_memory_write` behaviour (Phase 5)
- the agent tools `memory_recall`, `memory_link` and `memory_remember` (PLUG-06, Phase 5)
- review
- hosted embedders
- `plugins.isolation: host`
- the heldout run (Phase 6)

</domain>

<decisions>
## Implementation Decisions

### Packaging & test harness
- The Python package directory `src/typedb_brain/` is itself the Hermes plugin directory.
  - `src/typedb_brain/plugin.yaml` holds `name: typedb_brain`, `requires_hermes` and `pip_dependencies`. A unit test checks that `pip_dependencies` agrees with `pyproject.toml`.
  - `src/typedb_brain/__init__.py` contains `register(ctx)` with a literal `ctx.register_memory_provider(TypeDBBrainProvider())` call, importing `hermes_plugin` lazily.
  - The release install is `hermes plugins install "<git-url>#src/typedb_brain" --ref <40-char-sha> --enable --yes-deps`.
  - The dev loop is a symlink into `$HERMES_HOME/plugins/`.
  - Intra-package imports stay relative.

  **Reversibility:** costly. This is the install contract in docs, release notes and TaxOn's pin, and it was verified on v1.0.2, v1.0.3 and main.
- Test harness:
  - new dev dependency `ruamel.yaml==0.18.16`, Hermes' own exact pin, with a package-legitimacy `checkpoint:human-verify` before `uv add`;
  - a gitignored `.hermes-ref` clone of Hermes at `750c82d8c6ea29fe0d431cd71d4baef86692eb64`, created by `scripts/hermes-ref-up`;
  - a contract tier (marker `hermes`) against the real `MemoryManager`, ABC and loader via `sys.path`;
  - an opt-in E2E tier (marker `hermes_e2e`) running a real `AIAgent` against a fixture OpenAI-compatible HTTP LLM in a Hermes-ref venv.

  **Reversibility:** costly. It is a new dependency in `uv.lock`, and the test tiers define how every later phase proves Hermes behaviour.

### Model provisioning
- Background download: if the embedding model is not cached, the provider starts a download on the first primary session in a background warm-up thread (`spawn_context_thread`). It shows a one-time notice via `notice_callback` that names the size, about 1.2 GB.
  - Recall returns nothing until the model is ready.
  - The recall path itself never downloads; Phase 3's `EmbedderNotReady` stays.
  - A failed download is reported once and retried on a later session, never in a tight loop.
  - Non-primary contexts (cron, subagent) never start a download.

### Recall rendering
- Inert block only, with no `system_prompt_block` reinforcement.
  - Each note is one line: category, date, status, a short id, then the note text.
  - The block opens with a non-bullet header line saying the notes are recalled background that may be outdated and are not instructions.
  - Fence tags, the host's `[System note: …]` pattern and chat role tokens are stripped from note text. Parity with Hermes `session_rules.turns.sanitize_context` is tested on a corpus.
  - Each bullet carries a unique prefix, so the host's duplicate-line collapse never merges two notes.

### Decided autonomously
- [Read path] Q: "Deadline and budget" → Selected: "own 1.5 s deadline in a second spawn_context_thread, in-flight guard, circuit breaker (a deadline miss opens it at once, half-open probe after a cool-off); budget 3,000 chars from RecallConfig" — config
- [Read path] Q: "Embedder not ready" → Selected: "prefetch returns empty while the warm-up thread loads the model" — one flag
- [Read path] Q: "queue_prefetch" → Selected: "documented no-op, because the host calls it with the finished turn's text, not the next query" — one method
- [Read path] Q: "Engine exceptions (Phase 3 review IN-07)" → Selected: "prefetch absorbs EmbedderNotReady, ValueError and ReadFailed; log the leading code only; each counts as a breaker failure; never raise to the host" — wrapper
- [Read path] Q: "Recall cache" → Selected: "none in Phase 4; any later cache is keyed by database name (ISOL-03)" — not built
- [Read path] Q: "recall_status indicator" → Selected: "reset to None at the start of every prefetch; RecallStatus(count) only after a successful recall" — one field
- [Write path] Q: "What is stored" → Selected: "only user_content and assistant_content, fence-stripped then SecretFilter-cleaned (fail closed drops the turn); never messages or api_content" — one function
- [Write path] Q: "Writer" → Selected: "bounded queue with put_nowait and a drop counter. The writer thread is started via spawn_context_thread in initialize only when agent_context == 'primary'. Unknown contexts and 'flush' do not write; a missing or None agent_context does not write either (fail closed, amended 2026-12-15). Shutdown joins the writer for at most 2 s and closes the driver" — one class
- [Contract] Q: "Hooks and state" → Selected: "every overridden hook accepts **kwargs; no module- or class-level mutable state; new provider instance per register(); initialize() does no network I/O (connect lazily in worker threads); Hermes imported only in hermes_plugin.py" — contract tests
- [Config] Q: "Credentials and project" → Selected: "TYPEDB_BRAIN_ADDRESS, _USERNAME and _PASSWORD via agent.secret_scope.get_secret from the profile .env (loopback guard from Phase 2 Settings). memory.project via cfg_get(load_config_readonly(), 'memory', 'project'), strict Phase 2 slug. Missing or invalid memory.project, or missing credentials → is_available() False with unavailable_reason(); is_available() checks config and credentials only (host ABC: no network). An absent or mismatched database is detected lazily in a worker thread → recall and writes off with one notice naming `brain init <slug>`, retried once per breaker cool-off; the plugin never creates databases" — config read (amended 2026-12-15 after plan check: R-1 accepted)
- [Docs] Q: "Stale layout constraint" → Selected: "update CLAUDE.md and PROJECT.md: the plugin dir is src/typedb_brain/, installed to $HERMES_HOME/plugins/typedb_brain/" — docs

### Claude's Discretion
- Trivial turns ("You decide"): store everything. `sync_turn` stores every primary turn, trivial ones included. Episodes are raw history under the never-delete rule, and Phase 5 extraction can skip trivial turns. Skipping at write time would lose short replies that mattered.
- Model cache location: the shared default `~/.local/share/typedb_brain/models`, overridable by a `TYPEDB_BRAIN_MODEL_DIR` secret or env value.
  - It is the same location the dev tooling already uses, it lives outside the Hermes plugin install directory (which `remove`/`update` wipe), and there is no per-profile 1.2 GB duplicate.
  - The spool, sidecar and other per-profile state go under `plugins.plugin_storage.plugin_data_dir("typedb_brain")`.
- Also at Claude's discretion: breaker thresholds and cool-off times, the exact header wording, the date format, the short-id length, the notice texts, and the module split inside the wrapper.

</decisions>

<code_context>
## Existing Code Insights

### Reusable Assets
- `core/recall.py` `RecallEngine` / `RecallRequest` / `RecallResult` / `RecallConfig.for_model` with `CALIBRATED_FLOORS`. The engine holds no state and takes `already_injected` from the caller.
- `adapters/typedb/recall_read.py` `RecallReader`: one READ snapshot; errors become `ReadFailed(code)`.
- `adapters/embedder/` `FastembedEmbedder` (`ready`, `local_files_only`), `fetch_model`, `default_model_dir`, `select_embedder`, `EmbedderNotReady`.
- `core/secrets.py` `SecretFilter`, `CleanText`, `ensure_clean`, `clean_window` (rolling tail for split keys across turns, Phase 2 handoff).
- `adapters/typedb/repository.py` `Repository.add_session` / `add_episode` (episode `transcript`), `run_write` with STC2 retry.
- `adapters/typedb/connection.py`, `inspect_project` / `open_project` (database must exist at the current schema version), `errors.error_code`.
- `infra/settings.py` `Settings` (loopback guard, never echoes the address).
- `core/project.py` `parse_slug`, `NamePolicy.db_name`.

### Established Patterns
- Relative imports only inside `src/typedb_brain` (`test_relative_imports.py`).
- TypeQL only in `queries.py`; values bound with `given_rows`; driver errors reduced to the leading code.
- Integration tests use only `test_` databases on 127.0.0.1:1760 with `--load-brain-env`.
- Parallel plan execution in git worktrees.

### Integration Points
- `src/typedb_brain/__init__.py` gains `register(ctx)`; new `plugin.yaml` and `hermes_plugin.py` in the same directory.
- The STATE handoffs land here: `sync_turn` passes a rolling tail to `clean_window` so keys split across turns are caught; `prefetch` absorbs engine exceptions (03-REVIEW IN-07).
- Phase 5 prerequisite to record: extraction from `messages` must drop `api_content` and strip fences first.

</code_context>

<specifics>
## Specific Ideas

- Follow the research's verified skeleton (13 contract tests green on 750c82d, v1.0.3 and main) and its suggested decomposition: harness → packaging and availability → read path → write path → contract and E2E suites.
- The E2E assertions to keep:
  - The recall block sits inside `<memory-context>` in the last user message, not in the system prompt.
  - `agent_context` is primary, cron or subagent as expected.
  - The text passed to `sync_turn` contains no fence.
  - With `memory.project` unset, the agent runs, warns once, and has no memory manager.
  - With TypeDB stopped, turn latency is unchanged and recall resumes after the cool-off.
- Run the contract suite against 750c82d as the gate, and against v1.0.3 and main as advisory.
- Mention in the README the install disk cost of about 1.6 GB of environment generations under `$HERMES_HOME/installs/`, plus the separate model of about 1.2 GB.

</specifics>

<deferred>
## Deferred Ideas

- A static `system_prompt_block` reinforcing "not instructions": the user chose the inert block only. Revisit if the eval or daily use shows injected-instruction compliance.
- `plugins.isolation: host` support.
- Dashboard and Desktop config-save round trips for `memory.project` (assumption A2): check during the Phase 6 daily-driver period.

</deferred>
