# Phase 5: Extraction & Review - Research

**Researched:** 2026-12-13
**Domain:** LLM knowledge extraction (claude-sonnet-5-5, structured JSON), write-time dedup/supersede, human-gated review, Hermes MemoryProvider write-side hooks
**Confidence:** MEDIUM-HIGH. API surface and Hermes contracts are verified from source/docs. Thresholds, effort level, and prompt quality are NOT verifiable without the mini-eval this phase must build (that is the phase's main risk).

<user_constraints>
## User Constraints (from CONTEXT.md)

No `05-CONTEXT.md` exists. Phase 5 has not been through `/gsd-discuss-phase`. Nothing below is a user-locked decision from a discuss session.

### Locked Decisions
Treated as locked because PROJECT.md "Key Decisions" and REQUIREMENTS.md already fix them (research does not explore alternatives):
- MemoryProvider plugin, not MCP. Extraction at `on_pre_compress` / `on_session_end` only, never per turn. Extraction model configurable, default `claude-sonnet-5-5`; prompt + output schema versioned.
- Review is hybrid by category: `user_preference` and `architectural_rule` start as candidates; `project_fact` and `learned_workflow` go live at once. Review in chat tools and `brain review` on the same backend; every decision records who and when. No auto-accept-all.
- Never delete knowledge: contradiction = `supersession`, no DELETE/UPDATE of notes. Retraction = redact content + vector, keep node/links/history. `brain purge` is Phase 6.
- Tool/web output never creates `user_preference` / `architectural_rule` notes (SAFE-04). `memory_remember` counts as explicit approval (PLUG-06).
- Out of scope (REQUIREMENTS "Out of Scope" and PROJECT.md): copying Hermes `USER.md` into the graph; extraction from tool/web output into steering notes; agent free self-edit/delete of memory; per-turn full extraction; hosted embeddings by default.

### Claude's Discretion
Everything not listed above, in particular: prompt and schema design, dedup thresholds, reconcile gating, spool/ledger design, chat-review UX, LLM access route, and the mini-eval design. Recommendations below; items needing a user decision are in "Open Questions".

### Deferred Ideas (OUT OF SCOPE)
None recorded. Candidates this research recommends deferring: `brain extract --replay` from stored episodes, a cross-encoder or reflection pass, Mem0-style UPDATE/DELETE.
</user_constraints>

<phase_requirements>
## Phase Requirements

| ID | Description | Research Support |
|----|-------------|------------------|
| EXTR-01 | At pre-compress and session end, turns are secret-filtered, spooled to disk, extracted off-thread | Spool + single extraction worker; hooks only enqueue (Architecture, Pattern 1-2); Hermes already redacts `messages` before the hook (hook contract verified) |
| EXTR-02 | Same messages never extracted twice; second pass leaves note count unchanged | Content-keyed message ledger (not index watermark: compression rewrites the list) + deterministic note ids + in-graph `extraction_batch` marker (Pitfalls 1-2, Pattern 3) |
| EXTR-03 | exact → no-op, near-dup → link, contradiction → supersession, else add; no delete/update | Three-band dedup, bounded reconcile, supersede gates and downgrade-to-`contradicts` (Pattern 4) |
| EXTR-04 | Configurable model, versioned prompt+schema, refusal/truncation keep episode pending | Sonnet 5.5 call contract, outcome taxonomy, retry/dead-letter policy (Standard Stack, Pattern 2, Code Examples) |
| EXTR-05 | Built-in MEMORY.md writes mirrored; removals as retractions | `on_memory_write` contract verified; ignore `target="user"`; mirror via spool, no inline work (Pattern 6) |
| REVW-01 | Steering categories start as candidates | Candidate = no `review` row; code-enforced category gate; steering needs user-turn evidence (Pattern 5) |
| REVW-02 | List/accept/reject in chat | `memory_review_list/accept/reject` over one `ReviewService`; self-approval guard (Pattern 7) |
| REVW-03 | `brain review` CLI, same backend, who+when | argparse CLI over `ReviewService`, `decided_by` prefix scheme (Pattern 7) |
| REVW-04 | list/show/edit(supersede)/retract + pending count in `brain status` | ReviewService methods; edit = new accepted note + supersession; un-supersede = reject/retract the newer note |
| SAFE-04 | Only user/assistant text creates notes; tool/web never creates steering notes | Tool messages dropped before the LLM; steering categories require a verified user-turn evidence quote |
| STOR-07 | Retract: content+vector redacted, node/links/history stay, leaves recall | Retraction semantics, exact-hash suppression of re-extraction, schema dependency (Pattern 8, Open Q) |
| PLUG-06 | Agent tools `memory_recall`, `memory_link`, `memory_remember` | Tool contracts, collision check against core tool names (verified), remember-poisoning guard (Pattern 7) |
</phase_requirements>

## Project Constraints (from CLAUDE.md)

From `./.claude/CLAUDE.md` (GSD-generated from PROJECT.md/STACK.md) and the user's global `~/.claude/CLAUDE.md`:
- TypeDB 3.16 RC pinned; driver `typedb-driver==3.16.0rc0` exact; Python 3.14, `requires-python >=3.11,<3.15`; plugin under `plugins/memory/typedb_brain/` convention, code in `src/typedb_brain/`.
- `prefetch` must be fast; `sync_turn` must never block the agent loop. All background work via `spawn_context_thread`; no module-level state; every hook accepts `**kwargs`.
- Secrets filtered before any storage, embedding, **extraction LLM call** or log; fail closed. Conversation text and vectors enter queries only as bound parameters (`given_rows`); identifiers from allow-lists.
- Never delete knowledge (only `brain purge`, Phase 6). One database per project; memory off when `memory.project` is missing.
- Default embedding model is local; hosted embeddings opt-in only.
- Heldout eval is a single-use gate: before running it, compare dev result to threshold, list weakest categories, predict pass/fail, wait for user confirmation (global CLAUDE.md). The Phase 5 mini-eval is dev-only and not that gate; do not use Phase 3 heldout material in it.
- Use the `modeling` and `typeql` skills for any schema or query work (migration for `extraction_batch`/`retraction`).

## Summary

The extraction call itself is the easy part: `client.messages.create(model="claude-sonnet-5-5", output_config={"format": {...json_schema...}, "effort": ...})`, validate with pydantic, check `stop_reason`. The hard parts are everything around it. (1) Hermes rewrites the message list at compression, so an index watermark cannot work; idempotency must be keyed on message content, and Hermes' own summary and continuation messages must be excluded from extraction input or they are extracted as new facts. (2) An LLM-proposed `supersedes` silently hides a correct live fact, so supersession must be gated in code and fall back to a `contradicts` link (both notes stay recallable) whenever a gate fails. (3) The two agent-callable write paths (`memory_review_accept`, `memory_remember`) are prompt-injection targets and need cheap structural guards. (4) A memory provider's `register(ctx)` receives a collector object that does NOT expose `ctx.llm`, so the "use the host's LLM/OAuth" route in `plugin-llm-access.md` is not available the straightforward way; the plugin owns an Anthropic key (read via `get_secret` at `initialize()`).

This phase cannot be validated by reading docs. Extraction precision, dedup thresholds, and false-supersede rate must be measured on a small labelled set with the real embedder. Research recommends building that mini-eval first (Wave order below), because thresholds and the effort level are inputs to the pipeline, not outputs. Estimated cost is about $0.03 to $0.50 per session at Sonnet 5.5 prices ($2/$10 per MTok); all paid runs need the user's approval.

**Primary recommendation:** Build the pure core first (eligible-message builder, ledger keys, pydantic schema, validators, dedup/reconcile gating, ReviewService) against a fake LLM and fake embedder; add the Anthropic adapter and the judged mini-eval next; wire Hermes hooks last. Default LLM route = plugin-owned Anthropic key. Supersede only through code gates; every failed gate downgrades to a `contradicts` link.

**Suggested plan decomposition (waves):**
- W0: dependency check against Phase 2/3 schema and repository (retraction representation, `extraction_batch`, neighbour query); eval datasets skeleton.
- W1: core input pipeline (eligibility, fence/summary stripping, filter, keys, spool, ledger) + schema/prompt v1 + validators + fake LLM.
- W2: Anthropic adapter + outcome taxonomy + worker/retry + dedup/reconcile + CommitPlan + repository write path.
- W3: ReviewService + CLI (`review`, `list`, `show`, `edit`, `retract`, `status`) + chat tools + `memory_remember`/`memory_link`.
- W4: Hermes hook wiring (`on_pre_compress`, `on_session_end`, `on_memory_write`, periodic window) + contract tests.
- W5 (user-approved paid runs): mini-eval sweeps (effort, thresholds), record results, freeze `extract_v1`.

## Architectural Responsibility Map

| Capability | Primary Tier | Secondary Tier | Rationale |
|------------|-------------|----------------|-----------|
| Hook entry (`on_pre_compress`, `on_session_end`, `on_memory_write`, tools) | Plugin adapter (Hermes process) | none | Only module importing Hermes; must enqueue and return, never block |
| Input shaping (role filter, fence/summary strip, secret filter, keys) | Core (pure) | Adapter supplies `messages` | Pure and testable without Hermes or TypeDB |
| Spool + ledger (durable job state) | Local filesystem under `$HERMES_HOME` | TypeDB `extraction_batch` marker | Hermes `messages` vanish on exit; filesystem survives, graph marker makes commit idempotent |
| LLM call (extract, reconcile) | LLMClient adapter (Anthropic) | none | Needs own key; CLI/eval also need it without Hermes |
| Dedup neighbour search | TypeDB repository (`queries/dedup.py`) | Embedder | Vector search lives only in TypeDB; separate policy from recall |
| Reconcile decision gating | Core (pure) | none | Safety logic must be unit-testable, not inside prompts |
| Graph commit | Single writer thread via repository | none | Avoids write conflicts (Pitfall 16 in project research) |
| Review decisions | `ReviewService` (core) | Chat tools / `brain review` front ends | One backend, two thin front ends |
| Review UX (prompts, tables) | CLI process (`brain`) | Hermes chat tool strings | argparse + `input()`, no extra dependencies |
| Retraction / redaction | `ReviewService` → repository | Phase 3 recall policy | Recall must exclude retracted; redaction is a graph write |
| MEMORY.md mirror | Plugin adapter enqueues; extraction worker commits | Core dedup | Hook is called inline inside the agent's tool call |

## Standard Stack

### Core
| Library | Version | Purpose | Why Standard |
|---------|---------|---------|--------------|
| `anthropic` | spec `>=0.125,<3` (STACK.md decision); develop on 2.20.0, test on 0.125.0 | Extraction + reconcile calls | Official SDK. `OutputConfigParam` in 0.125.0 has both `effort` and `format` keys [VERIFIED: scratchpad an-0.125.0 site-packages `anthropic/types/output_config_param.py:13-22`: `effort: Optional[Literal["low", "medium", "high", "xhigh", "max"]]`, `format: Optional[JSONOutputFormatParam]`]; `StopReason` includes `"refusal"` and `"model_context_window_exceeded"` [VERIFIED: same tree `types/stop_reason.py:8`]; `RefusalStopDetails.category` is `Optional[Literal["cyber", "bio", "frontier_llm", "reasoning_extraction", "general_harms"]]` [VERIFIED: `types/refusal_stop_details.py:15`] |
| `pydantic` | `>=2.9` (already in Hermes venv, 2.14.1) | Output schema as a model class, validation | Versioned schema = model class; `extra="forbid"` yields the `additionalProperties: false` the API requires |
| Python stdlib | 3.14 | `hashlib`, `unicodedata`, `argparse`, `json`, `os.replace`, `queue`, `getpass` | No dependency added |

### Supporting
| Library | Version | Purpose | When to Use |
|---------|---------|---------|-------------|
| `agent.redact.redact_for_egress` / Phase 2 `SecretFilter` | Hermes v1.0.2 / own | Secret filtering | Always before spool write, before LLM call, and on every LLM output draft |
| `agent.secret_scope.get_secret` | Hermes v1.0.2 | Read `ANTHROPIC_API_KEY` | At `initialize()`; hold the value on the instance (Pitfall 9) |
| `agent.memory_provider.spawn_context_thread` | Hermes v1.0.2 | Worker threads | Every background job |
| fastembed (Phase 3 `Embedder` port) | 0.9.1 | Draft embeddings, neighbour search | Via the port only |

### Alternatives Considered
| Instead of | Could Use | Tradeoff |
|------------|-----------|----------|
| Plugin-owned Anthropic key | Hermes `PluginLlm` (host auth) | See Pitfall 9: not reachable via `ctx`, user's active model not `claude-sonnet-5-5`, no `stop_reason`, `strict: False` JSON mode. Optional second adapter only |
| `messages.create` + own pydantic validation | `messages.parse(output_format=Model)` | `parse` exists but the STACK decision is one code path for 0.125 and 2.x |
| `output_config.format` | Forced `tool_choice` | Forced `tool_choice` `any`/`tool` returns 400 on Sonnet 5.5 [CITED: claude-api skill, model-migration.md "Breaking change 2"] |
| Client-side fallback to `claude-sonnet-5` on refusal | Server-side `fallbacks: "default"` (beta `server-side-fallback-2026-07-01`) | Server-side needs beta fields on an old SDK and interacts with `output_config` in unverified ways. Client-side retry is simple and testable |
| Message Batches API (50% off) | Real-time calls | Not needed; spend is small. Possible for `brain extract --drain` sweeps later |

**Installation:** nothing new beyond STACK.md. `uv add "anthropic>=0.125,<3" "pydantic>=2.9"` (already planned in STACK.md).

**Version verification:** PyPI JSON read this session: `anthropic` 0.125.0 uploaded 2026-08-19, 2.0.0 2026-10-21, 2.20.0 2026-12-10; `requires_python >=3.10` [VERIFIED: pypi.org/pypi/anthropic/json].

## Package Legitimacy Audit

Phase 5 adds no packages beyond STACK.md. Both were re-checked with the seam (`package-legitimacy check --ecosystem pypi`):

| Package | Registry | Age | Downloads | Source Repo | Verdict | Disposition |
|---------|----------|-----|-----------|-------------|---------|-------------|
| anthropic | PyPI | years; latest release 2026-12-10 | not reported by seam | github.com/anthropics/anthropic-sdk-python | SUS (`too-new`, `unknown-downloads`) | Flagged. The SUS is the heuristic reacting to a 3-day-old latest release and missing PyPI download data, not to the package. The lower bound `0.125.0` is 4 months old. Planner: one `checkpoint:human-verify` at lock time confirming the pinned release and the source repo URL |
| pydantic | PyPI | years; latest release 2026-11-19 | not reported by seam | github.com/pydantic/pydantic | SUS (`too-new`, `unknown-downloads`) | Flagged for the same reason. Already installed in Hermes' venv (pin 2.14.1); no new install. Same single checkpoint |

**Packages removed due to SLOP verdict:** none
**Packages flagged SUS:** anthropic, pydantic (heuristic artefact, see above; both are named in STACK.md and Hermes' own dependency set)

## Architecture Patterns

### System Architecture Diagram

```
 HERMES PROCESS (provider bound to ONE profile + ONE project; agent_context must be "primary")

 on_pre_compress(messages)        on_session_end(messages)       sync_turn(..., messages=)       on_memory_write(action,target,content,metadata)
   |  (every compression)           |  (real session boundary)     |  every N turns / M chars      |  inline inside the agent's tool call
   +--------------+-----------------+------------------------------+                               |
                  v                                                                                v
        [ADAPTER] copy messages synchronously, never raise, return ""                      [ADAPTER] enqueue MirrorJob(spool), return
                  v                                                                                |
        [CORE input] drop role=tool/system; drop Hermes summary/continuation rows;                 |
                     strip <memory-context> + brain fence; SecretFilter (fail closed);             |
                     compute content keys; subtract ledger (already-extracted keys);              |
                     skip if < min eligible chars or no user turn                                  |
                  v                                                                                |
        write spool/<job_id>.json (0600, atomic os.replace)  ----------------------------------->  spool/<job_id>.json (kind=mirror)
                  v
 ---------------- EXTRACTION WORKER (spawn_context_thread, one thread, sequential) ----------------
        load job -> chunk window (<= ~40k chars) -> LLM extract (Sonnet 5.5, output_config.format)
            outcome: ok | refusal | truncated | invalid | transient | no_key
               non-ok -> job stays pending (attempt++, backoff) -> dead-letter after N, visible in `brain status`
        validate (pydantic, caps, evidence quote in cited user/assistant turn, steering => user evidence,
                  SecretFilter again, drop redacted drafts, intra-batch dedup)
        embed drafts (document prefix)  [embedder cold/down => job stays pending]
        dedup per draft (repository.dedup_candidates: live+candidate+rejected, not retracted, not superseded):
            exact normalized hash  -> no-op (+ derivation edge iff evidence_role==user, never if retracted/rejected)
            cos >= T_dup AND token guard passes -> duplicate: derivation edge only
            T_rel <= cos < T_dup (or guard fails) -> reconcile (ONE LLM call per window, ids = shown neighbour indices)
            cos < T_rel -> add
        apply gates -> CommitPlan (notes, concepts, mentions, links, derivation, extraction_batch marker)
                  v
        hand CommitPlan to the SINGLE WRITER thread -> one write txn -> update ledger -> delete spool file
 -----------------------------------------------------------------------------------------------------
 REVIEW (any process):  ReviewService  <-- memory_review_list/accept/reject (chat)   <-- brain review/list/show/edit/retract/status (CLI)
        accept/reject = append-only `review` relation; edit = new accepted note + supersession; retract = redaction + retraction relation
```

### Recommended Project Structure
```
src/typedb_brain/
├── core/
│   ├── extraction/
│   │   ├── eligible.py      # messages -> EligibleWindow (role filter, strip, keys); pure
│   │   ├── schema_v1.py     # pydantic ExtractionOutput, ReconcileOutput, JSON schema export
│   │   ├── prompts/extract_v1.md, reconcile_v1.md
│   │   ├── validate.py      # caps, evidence check, steering gate, secret re-filter
│   │   ├── dedup.py         # normalise, hash, token guard, band logic (pure)
│   │   ├── reconcile.py     # build prompt, validate indices, gate_decision() (pure)
│   │   ├── pipeline.py      # window -> drafts -> plan
│   │   └── outcomes.py      # Ok | Refusal | Truncated | Invalid | Transient | NoKey
│   ├── spool.py             # job files + per-session ledger (atomic writes)
│   ├── review.py            # ReviewService
│   └── ports.py             # + LLMClient.complete_json(...) -> Outcome
├── adapters/
│   ├── llm/anthropic.py     # the only module importing anthropic; lazy import
│   ├── llm/fake.py
│   └── typedb/queries/dedup.py, write_extraction.py, review.py
├── plugin/ (adapter; only Hermes-importing code)
│   ├── provider.py          # hooks enqueue-only
│   └── tools.py             # memory_recall/remember/link + memory_review_*
├── cli/ review.py, status.py, notes.py (argparse; also exposed via Hermes cli.py)
└── eval/extraction/         # transcripts/, gold/, pairs/, runner.py, judge.py, metrics.py
```

### Pattern 1: Hooks only enqueue; the host calls them inline
`on_memory_write` is called from `notify_memory_tool_write` inside the agent's own tool execution, so a slow provider call stalls the tool [VERIFIED: hermes@750c82d `agent/memory_manager.py:839-888`, `_notify` runs `provider.on_memory_write` synchronously through `_each_provider`]. `on_pre_compress` returns text fed into the summary prompt and is on the compression path [CITED: STACK.md, Hermes docs]. `on_session_end` is dispatched by the host on its own background worker via `commit_session_boundary_async` [VERIFIED: `memory_manager.py:689-720`: "Queue old-session extraction + provider rebinding as ONE serialized task"], but still serialises other provider writes behind it, so do not run the LLM there. All three: copy `messages` synchronously (host may mutate), run the pure input stage, write the spool file, enqueue, return `""`/`None`. Wrap in try/except; never raise.

### Pattern 2: LLM call contract and outcome taxonomy (Sonnet 5.5)
Request: `model`, `max_tokens`, `system`, one `user` message, `output_config={"format": {"type": "json_schema", "schema": ...}, "effort": ...}`. Do not send `temperature`/`top_p`/`top_k` (non-default 400 on Sonnet 5.5; 400 on every model on API version 2026-10-21), `thinking: {"type": "disabled"}` (400), `budget_tokens` (400), `tool_choice` `any`/`tool` (400), or a prefill (400) [CITED: claude-api skill SKILL.md "Thinking & Effort", model-migration.md "Migrating to Claude Sonnet 5.5"]. Thinking is adaptive by default and counts toward `max_tokens`; read the first block with `type == "text"` (the first block may be `thinking`).

Map the response to exactly one outcome and never lose the job:

| Observation | Outcome | Job action |
|-------------|---------|-----------|
| `stop_reason == "end_turn"`, JSON parses and validates | `Ok` | validate + commit |
| `stop_reason == "refusal"` (HTTP 200) | `Refusal(category)` | keep pending. For `cyber`/`frontier_llm` retry once on the configured fallback model; otherwise retry later up to N then dead-letter |
| `stop_reason in ("max_tokens", "model_context_window_exceeded")` | `Truncated` | retry with the window split in half, not with the same size |
| 200 but JSON/pydantic invalid | `Invalid` | one identical retry, then dead-letter; never "repair" with a second LLM call (project Pitfall 3) |
| 408/409/429/5xx/connection | `Transient` | SDK `max_retries` handles the first tries; worker backs off, job stays pending |
| no key / auth 401/403 | `NoKey` | extraction disabled; stop spooling (no plaintext transcripts accumulating) |

`frontier_llm` and `cyber` can fire on benign machine-learning or security work [VERIFIED: `refusal_stop_details.py` docstring: "Benign machine learning work can also trigger this category", "Benign cybersecurity work can also trigger this category"]. Server-side fallback for Sonnet 5.5 retries only `cyber` and `frontier_llm` and goes to `claude-sonnet-5` [CITED: model-migration.md "Safeguards and fallback"]; mirror that client-side.

### Pattern 3: Idempotency = content keys + ledger + in-graph batch marker
- **Why not an index watermark.** After compression the message list contains a Hermes summary row plus a kept tail, so `messages[watermark:]` is meaningless in a later `on_session_end`. Summary rows are identified by content prefix or a private marker: `SUMMARY_PREFIX = ("[CONTEXT COMPACTION — REFERENCE ONLY] Earlier turns were compacted "...` [VERIFIED: hermes@750c82d `agent/context_compressor.py:283-290`], `LEGACY_SUMMARY_PREFIX = "[CONTEXT SUMMARY]:"` [VERIFIED: `:324`], `COMPRESSED_SUMMARY_METADATA_KEY = "_compressed_summary"` [VERIFIED: `:328`]. The marker key starts with `_` and "wire sanitizers strip `_`-keys" [VERIFIED: comment at `:326-327`], so test the content prefix as well. A synthetic user row exists when no human turn was available: `COMPRESSION_CONTINUATION_USER_CONTENT` [VERIFIED: defined at `:342`; text starts "Continue from the compressed conversation context above."]. Summary text can be merged into a live user message (`_MERGED_PRIOR_CONTEXT_HEADER`, "merged carriers contain live user text" [VERIFIED: `:520-528` comment]). Drop whole summary/continuation rows; for a merged carrier cut the text through `_SUMMARY_END_MARKER` and keep the rest.
- **Key per eligible message:** `sha256(role \0 norm(text) \0 nth_occurrence)`. Ledger file `spool/ledger/<sha256(session_id)>.json` holds covered keys. A job's input = eligible messages minus ledger keys. Ledger is updated only after the commit.
- **Job id:** `sha256(project, sorted(window keys), extraction_version)`. Same window → same file name (overwrite is a no-op).
- **Commit idempotency:** `extraction_batch` entity with `batch_key @key = job_id` inserted in the same write transaction as the notes (`put` semantics: existing key means skip). Crash between commit and ledger update then replays safely: batch exists, ledger is repaired, no LLM call needed.
- **Note ids are deterministic:** `n_` + `sha256(project|category|norm(text))[:12]`. A retry cannot create a second row. Different category = different id (intended).
- Periodic windows: `sync_turn` receives `messages` every turn, so also spool a window after N turns or M chars (suggest 30 turns / 40k chars). This bounds loss for sessions that never end (project Pitfall 25) without a separate episode sweep. The same ledger prevents overlap.

### Pattern 4: Dedup and reconcile (bounded, gated)
Neighbour search uses its own policy, not the recall policy: include live notes, candidates and **rejected** notes (so a rejected candidate is not re-proposed), exclude retracted (vector gone) and effectively superseded notes. Take K=5 neighbours above floor `T_rel`.

Bands on best-neighbour cosine `s` (values are placeholders, see Assumptions A2; calibrate in W5):
1. exact normalised-hash match against any note, including retracted/rejected → no-op. Retracted/rejected stay so.
2. `s >= T_dup` and the **token guard** passes (set of numbers/version strings/dates and set of negation words are equal in both texts) → duplicate: add only a `derivation` edge from this session to the existing note, and only when the draft's evidence role is `user`. Assistant-only evidence adds nothing (prevents recall-echo reinforcement, project Pitfall 2). Note count unchanged.
3. `T_rel <= s < T_dup`, or `s >= T_dup` with the guard failing → one reconcile call per window.
4. `s < T_rel` → add, no LLM.

Reconcile prompt shows each new note with up to 5 neighbours labelled `[1]..[5]` (text, category, status, date). Output per new note: `decision` ∈ `add | duplicate | refines | contradicts | supersedes | related`, `target` (neighbour index, 0 for add), `evidence_quote`. The model returns small integer indices, never ids. Both reference systems do this: Mem0 maps UUIDs to integers "(anti-hallucination)" [VERIFIED: github.com/mem0ai/mem0 `mem0/memory/main.py:935-939`], and Graphiti's resolver returns only integer indices into the shown lists, `duplicate_facts` from existing facts only and `contradicted_facts` from either list [CITED: graphiti `graphiti_core/prompts/dedupe_edges.py`]. Graphiti's contradiction wording is the one to copy: contradiction needs "explicit evidence that the old fact stopped being true or was replaced"; recency, a new event on the same entities, or ongoing work do not count; duplicates never differ in "numeric values, dates, or key qualifiers" [CITED: same file].

Mapping onto Mem0 and Graphiti (design reference):

| System op | This phase |
|-----------|-----------|
| Mem0 ADD | `add` (new note) |
| Mem0 NONE | `duplicate` (no new note; provenance edge only) |
| Mem0 UPDATE | not allowed. Becomes `supersedes` (new note + `supersession`) or `refines` (new note + `refines` link) |
| Mem0 DELETE | not allowed. Becomes `contradicts` link, or gated `supersedes`; retraction is a separate user act |
| Graphiti invalidate edge (`invalid_at`) | `supersession(newer, older)`; validity end derived from the newer note |
| Graphiti duplicate | `duplicate` |

**Supersede gates** (code, after the LLM says `supersedes`; any failure downgrades to a `contradicts` link, both notes stay):
1. `target` is one of the shown indices.
2. Same category (or both live categories).
3. `evidence_quote` is a verbatim substring of a **user** turn in this window.
4. `newer.valid_from >= older.valid_from` (an old session replayed late must not supersede newer facts).
5. Second-opinion agreement: rerun the reconcile for supersede decisions only (rare, cheap) with neighbours reordered; both must say `supersedes` for the same target. Evaluate in W5 whether this earns its cost.
6. Per-window cap (suggest 3). Above the cap, all become `contradicts` and a warning is logged. This is the circuit breaker for a mass false-supersede.
For steering categories the new note is a candidate, and an effective supersession requires the newer note to be recallable (ARCHITECTURE rule), so a wrong candidate cannot hide an accepted rule before review.

### Pattern 5: Category gating is code, not prompt
The model proposes `category`; code enforces: `user_preference` and `architectural_rule` require `evidence_role == "user"`, a quote that is a normalised substring of that user turn, and that the cited turn index is an eligible user message. Tool/system/summary rows are not in the prompt at all (SAFE-04). `project_fact` and `learned_workflow` may cite assistant text. Candidate = absence of a `review` row (ARCHITECTURE schema); no state attribute is mutated. See Open Question 4 about `learned_workflow` containing shell commands.

### Pattern 6: `on_memory_write` mirror
Contract [VERIFIED: hermes@750c82d `agent/memory_provider.py` `on_memory_write` docstring and `memory_manager.py:826-888`]: `action` is `add | replace | remove` (a `patch` is delivered as `replace` with the whole edited entry); `target` is `memory | user`; `metadata` carries `write_origin`, `session_id`, `tool_name`, and for replace/remove `previous_content`, "the full entry selected under the native-store lock"; "`old_text` alone is not authoritative identity". Observed `write_origin` values in source: `"assistant_tool"` (default), `"background_review"`, `"side_question"`, plugin-fork origins [VERIFIED: `agent/agent_init.py:496`, `agent/background_review.py:837,1070`, `agent/side_question.py:115`].
- **Mirror only `target == "memory"`.** PROJECT.md puts "Copying Hermes `USER.md` into the graph" out of scope; ARCHITECTURE's "target `user` maps to `user_preference`" contradicts it. Ignore `target == "user"`.
- `add`: note `category=project_fact`, `origin=memory_write`, live (MEMORY.md is already injected into Hermes' system prompt, so the note adds no new trust), through the same dedup path. No LLM classification inline.
- `replace`: look up the mirrored note by `content_hash(previous_content)`; if found, new note + `supersession(newer=new, older=found)`; if not found, treat as `add`.
- `remove`: retract only the mirrored note found by `content_hash(previous_content)` and only if it was created by a mirror (`origin=memory_write`). If the mirror was a duplicate of an extracted note, nothing exists to retract and nothing is touched. No `previous_content` → do nothing.
- Built-in memory has small char caps (`memory_char_limit` 2200, `user_char_limit` 1375 defaults [VERIFIED: `tools/memory_tool.py:56`]), so agents evict entries to make room. A `remove` is therefore often eviction, not "this is wrong". See Open Question 5.
- Skip all mirroring unless `agent_context == "primary"`.

### Pattern 7: Review front ends and the two agent-callable write paths
`ReviewService` methods: `list_pending`, `show`, `accept`, `reject`, `edit`, `retract`, `list_recent_supersessions`, `list_conflicts`, `status`. `accept`/`reject` insert one `review` relation (`decision`, `decided_at`, `decided_by`, enforce one per note). `edit(id, text)` = new note with the same category, `origin=user`, accepted immediately if steering, plus `supersession(new, old)`. **Un-supersede = reject (or retract) the newer note**: effective supersession requires the newer note to be recallable, so the older note returns with no new relation type.
`decided_by` is a prefix scheme: `cli:<getpass.getuser()>`, `chat:<session_id>`, `remember:<session_id>`. Both timestamps UTC from a Clock port.
Guards for the injection-prone paths (recommendations, see Assumption A8):
- `memory_review_accept`/`reject` act only on ids returned by a `memory_review_list` call in this session **and** only if at least one user turn has completed since that list (track via `on_turn_start(turn_number, ...)`/`sync_turn`). This blocks "list then accept in the same turn" from an injected instruction.
- `memory_remember(text, category)`: if the text has no support in the last 3 user turns (cheap check: token overlap, or embedding cosine over a floor), store it as a **candidate** and tell the agent so; otherwise live. Without this, a web page that gets the agent to call `memory_remember` creates an approved steering note, defeating REVW-01. This slightly narrows PLUG-06's wording; user decision in Open Question 3.
- `memory_link(a, b, kind)`: kind allow-list `supports | refines | contradicts | related` only (never `supersession`), both ids must exist and not be retracted, idempotent `put`, no self-link.
- Tool names `memory_recall`, `memory_remember`, `memory_link`, `memory_review_list`, `memory_review_accept`, `memory_review_reject` do not collide with the reserved core names (`"memory"` is core; the others are absent) [VERIFIED: hermes@750c82d `tools/toolsets.py:33-60`, `_HERMES_CORE_TOOLS`]. `handle_tool_call` must return a JSON string and accept `**kwargs` (it receives `hermes_home`, `agent_identity`, `caller_gsk`) [VERIFIED: `memory_manager.py:638-665`]. Hermes already redacts tool args before the provider sees them (`_redact_for_provider(args, urls=False)`).

### Pattern 8: Retraction
Redaction = `content` replaced by a fixed placeholder, the `embedding` ownership removed, a `retraction` relation (`note`, `retracted_at`, `retracted_by`, `reason`) added. Node, `mention`, links, `derivation` stay. **Keep `content_hash`**: it is what stops re-extraction from resurrecting a retracted fact (exact-match → no-op). Consequence: a retracted paraphrase will be re-added (no vector to match); documented limitation. Episodes keep the raw turn text, so retraction is not erasure; secret/PII cleanup is `brain purge` (Phase 6). Recall exclusion of retracted notes is Phase 3 (RECL-03); verify it exists before writing this (Open Question 1).

### Pattern 9: LLM route
Default: plugin-owned key. `get_secret("ANTHROPIC_API_KEY")` at `initialize()`, stored on the instance, added to the Phase 2 exact-value secret list. If Hermes already has that key in the profile `.env` for its own main provider, `get_secret` finds it with zero extra setup; if Hermes authenticates with OAuth there is no key to reuse and the user must supply one (Open Question 2). Standalone `brain` CLI and eval read `ANTHROPIC_API_KEY` from the environment.

### Anti-Patterns to Avoid
- Index watermark over `messages`. Use content keys + ledger.
- Feeding Hermes summary/continuation rows or `<memory-context>` blocks to the extractor.
- Trusting LLM ids or categories. Indices only; categories re-checked.
- A `reasoning`/`explanation` field in the output schema: it can trigger a `reasoning_extraction` refusal [CITED: platform.claude.com structured-outputs "Invalid outputs": "A property that asks for the model's thinking or step-by-step reasoning might lead to a `reasoning_extraction` refusal"].
- Letting extraction output `supersedes`/`contradicts`. Only the reconcile stage (code-gated) may produce them.
- Running extraction, embedding or TypeDB writes inside any hook.
- Two threads writing the graph. Extraction worker builds the plan; the single writer commits.
- Bumping `last_used_at` when a duplicate is detected from assistant evidence.

## Don't Hand-Roll

| Problem | Don't Build | Use Instead | Why |
|---------|-------------|-------------|-----|
| JSON validity of model output | regex/`json.loads` repair loops | `output_config.format` + pydantic validation | Grammar-constrained; invalid cases are only refusal/`max_tokens` |
| HTTP retries/backoff for 408/409/429/5xx | custom retry decorator | SDK `max_retries` + worker-level requeue for the rest | SDK already retries those codes |
| Output schema | hand-written JSON dict | pydantic model → `model_json_schema()` (+ a test that checks API-forbidden keywords) | One versioned source of truth |
| Unicode normalisation | ad-hoc replace | `unicodedata.normalize("NFKC")` + `casefold()` + whitespace collapse | Pitfall 30 |
| Atomic spool writes | open/write | write temp file in same dir + `os.fsync` + `os.replace` | Crash safety |
| CLI parsing and prompts | click/typer/rich | `argparse` + `input()` | Hermes `register_cli(subparser)` is argparse; no new dependencies in the shared venv |
| Secret detection | new regexes | Phase 2 `SecretFilter` (wraps `redact_for_egress` + local layer) | Single choke point |
| Cosine search / neighbour lookup | Python cosine over all notes | TypeDB `cosine_similarity_search` via `queries/dedup.py` | HNSW lives in TypeDB |
| Dedup of identical drafts | custom similarity | normalised sha256 | Exact tier |
| Thread context propagation | `threading.Thread` | `spawn_context_thread` | Profile `HERMES_HOME` and secret scope are contextvars |

**Key insight:** the only genuinely new logic is the gating policy (eligibility, evidence checks, supersede gates, review guards). Keep it pure, small, and unit-tested; do not scatter it across prompts.

## Runtime State Inventory

Not a rename/refactor/migration phase. Omitted. (One schema dependency, `extraction_batch` and `retraction`, is a migration question handled in Open Question 1.)

## Common Pitfalls

### Pitfall 1: Hermes rewrites `messages` at compression
**What goes wrong:** An index or count watermark skips or double-counts turns; Hermes' own summary text is extracted as if the user said it.
**Why:** After compression the list is a summary row + kept tail [VERIFIED: context_compressor.py:283-342].
**Avoid:** Content keys + ledger; drop summary/continuation rows by prefix and marker; cut merged carriers at `_SUMMARY_END_MARKER`.
**Warning signs:** note count jumps after a compression; notes that read like summaries ("The user asked to...").

### Pitfall 2: Second extraction pass is "unchanged" only for deterministic output
**What goes wrong:** EXTR-02's test passes with a fake deterministic LLM and fails live, because Sonnet paraphrases.
**Avoid:** Ledger prevents the second LLM call for covered keys; batch marker covers crashes; the near-dup path covers overlapping windows. Test all three: (a) same window twice, (b) overlapping windows with a **paraphrasing** fake LLM and a fake embedder that maps paraphrases above `T_dup`, (c) crash after commit before ledger.

### Pitfall 3: pydantic emits keywords the API rejects
**What goes wrong:** `Field(min_length=...)`, `ge/le`, `Optional[...]` produce `minLength`, `minimum`, `anyOf`; the API returns 400 ("Schema is too complex", unsupported keyword). Optional fields count toward a limit of 24 optional parameters and unions toward 16 [CITED: platform.claude.com structured-outputs "Schema complexity limits"].
**Avoid:** all fields required, no `Optional`, use `Literal` enums, `""` for "absent", length/cap checks in `field_validator`s (not emitted), `extra="forbid"`. Unit test walks the exported schema and fails on `minLength|maxLength|minimum|maximum|multipleOf|oneOf|anyOf` and on any object lacking `additionalProperties: false` or with non-required properties. Array `maxItems` is unsupported (only `minItems` 0/1): cap counts in code.

### Pitfall 4: Enum casing and output ordering
Enum string values may come back differing in capitalisation [CITED: structured-outputs "Enum value casing"]. Use lowercase snake_case and compare case-insensitively. Required properties are emitted first, optional later; all-required avoids reordering.

### Pitfall 5: Truncation by thinking
`max_tokens` includes thinking at every effort level above `low` [CITED: model-migration.md "Size `max_tokens` for thinking as well as the reply"]. Size 16000 for extraction (non-streaming is fine at this size), log `usage.output_tokens`, treat `max_tokens` as "split the window", not "raise the cap forever".

### Pitfall 6: Refusals on benign work
`cyber`/`frontier_llm` fire on legitimate security/ML content. Keep the episode pending; retry on `claude-sonnet-5`; after N attempts dead-letter and show in `brain status`. Do not treat a refusal as "no notes".

### Pitfall 7: Trivial replies carry meaning
"yes" after "Should we use ruff instead of black?" is a preference. Do not drop short user turns from the **LLM input**; only skip the whole window when eligible text is tiny (suggest < 400 chars) or has no user turn.

### Pitfall 8: Retracted/rejected content resurrected
Re-extraction re-adds what the user removed. Keep `content_hash` on retracted notes and include rejected notes in neighbour search; exact match suppresses.

### Pitfall 9: `ctx.llm` is not available to a memory provider
`_ProviderCollector.__getattr__` forwards only `register_*` attributes; "Non-`register_*` attributes raise normally" [VERIFIED: hermes@750c82d `plugins/memory/__init__.py:536-541`]. The real `PluginContext.llm` property constructs `PluginLlm(plugin_id=self.plugin_id)` [VERIFIED: `hermes_cli/plugins_context.py:195-199`]. A provider could build `PluginLlm(plugin_id="typedb_brain")` itself (its docstring says plugins "should not instantiate it directly"), but: calls run on the user's active model unless `plugins.entries.<id>.llm.allow_model_override` is set [CITED: plugin-llm-access.md "Trust gate"]; there is no `stop_reason`, so refusal and truncation cannot be told apart from bad JSON; JSON uses `response_format` with `strict: False` [VERIFIED: `plugin_llm.py:443-451`]; `task=`/overrides are operator-gated. EXTR-04 needs `claude-sonnet-5-5` and refusal/truncation detection, which only the direct SDK gives. Also the CLI and eval run with no Hermes. Optional later: a `HermesHostLlm` adapter for OAuth-only users with degraded guarantees.

### Pitfall 10: Secret scope under multiplexing
`get_secret` fails closed with `UnscopedSecretError` in a multiplexing process with no scope [VERIFIED: hermes@750c82d `agent/secret_scope.py:166-190,245-277`]; the scope is a contextvar. Read the key once in `initialize()` (host context), keep it on the instance, never re-read it in a worker. If it raises, extraction is disabled for that instance and no transcripts are spooled.

### Pitfall 11: Chat approval is performed by the agent
An injected agent can call `memory_review_accept`. See Pattern 7 guards and `decided_by` provenance (`chat:` vs `cli:`), and show `decided_by` in `brain review --history`.

### Pitfall 12: Spool is plaintext conversation at rest
Filtered text, but still conversation. Directory 0700, files 0600, deleted on success, retention for dead-letters, never logged. Session ids go into filenames only as `sha256` (path traversal and odd characters).

### Pitfall 13: Eviction churn from MEMORY.md
See Pattern 6 and Open Question 5.

### Pitfall 14: Valid-time ordering on late extraction
Catch-up or periodic extraction may process an older window after a newer one. Gate 4 in Pattern 4 stops an old statement superseding a newer fact.

### Pitfall 15: Mixed German/English
Content is German tax work plus English dev talk. Notes stay in the source language (no translation). The mini-eval must include cross-lingual duplicate pairs and a `T_dup` calibrated with the actual model (`embeddinggemma-300m`); the token guard must work for German negations (`nicht`, `kein`, `nie`, `ohne`).

### Pitfall 16: Host mutates `messages` after the hook returns
Copy synchronously inside the hook (ARCHITECTURE Pattern 4). Do all stripping on the copy.

## Code Examples

### Output schema (pydantic, API-safe)
```python
# Source: structure per platform.claude.com structured-outputs limits; own code
from typing import Literal
from pydantic import BaseModel, ConfigDict, field_validator

Category = Literal["user_preference", "project_fact", "architectural_rule", "learned_workflow"]

class DraftNote(BaseModel):
    model_config = ConfigDict(extra="forbid")        # -> additionalProperties: false
    category: Category
    text: str                  # atomic, self-contained, source language
    evidence_turn: int         # index into the numbered transcript shown to the model
    evidence_quote: str        # verbatim span from that turn
    concepts: list[str]        # reuse names from the supplied list when they fit
    valid_from: str            # "" unless the text states a date (YYYY-MM-DD)

    @field_validator("text")
    @classmethod
    def _len(cls, v: str) -> str:               # NOT emitted into the JSON schema
        if not 15 <= len(v) <= 400:
            raise ValueError("note length")
        return v

class DraftLink(BaseModel):
    model_config = ConfigDict(extra="forbid")
    from_idx: int
    to_idx: int
    kind: Literal["supports", "refines", "related"]   # no supersedes/contradicts here

class ExtractionOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    notes: list[DraftNote]      # [] is a valid, common answer
    links: list[DraftLink]
```

### Call and outcome mapping
```python
# Source: claude-api skill (structured outputs, stop reasons); output_config keys verified in anthropic 0.125.0 types
def call_extract(client, cfg, system: str, transcript: str, schema: dict):
    resp = client.messages.create(
        model=cfg.model,                      # "claude-sonnet-5-5"
        max_tokens=16000,
        system=system,
        messages=[{"role": "user", "content": transcript}],
        output_config={"format": {"type": "json_schema", "schema": schema}, "effort": cfg.effort},
    )                                         # no temperature/top_p/top_k, no thinking param, no tool_choice
    if resp.stop_reason == "refusal":
        cat = getattr(getattr(resp, "stop_details", None), "category", None)
        return Refusal(cat)
    if resp.stop_reason in ("max_tokens", "model_context_window_exceeded"):
        return Truncated()
    text = next((b.text for b in resp.content if b.type == "text"), None)   # may follow a thinking block
    try:
        return Ok(ExtractionOutput.model_validate_json(text), usage=resp.usage)
    except Exception:
        return Invalid()
```

### Eligible window and content keys
```python
import hashlib, unicodedata
def norm(s: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", s).casefold().split())

def msg_key(role: str, text: str, nth: int) -> str:
    return hashlib.sha256(f"{role}\0{norm(text)}\0{nth}".encode()).hexdigest()[:20]

SUMMARY_HEADS = ("[CONTEXT COMPACTION", "[CONTEXT SUMMARY]:", "Continue from the compressed conversation context above.")
def eligible(messages):                      # core, pure; messages already copied by the adapter
    seen, out = {}, []
    for i, m in enumerate(messages):
        role = m.get("role")
        if role not in ("user", "assistant") or m.get("_compressed_summary"):
            continue
        text = flatten_text(m.get("content"))           # str or list of blocks -> str; text blocks only
        if not text or text.lstrip().startswith(SUMMARY_HEADS):
            continue
        text = strip_fences(text)                       # <memory-context> + brain fence (Phase 4 helper)
        text = secret_filter(text)                      # raises/None => drop message (fail closed)
        if text is None:
            continue
        k = seen[(role, norm(text))] = seen.get((role, norm(text)), -1) + 1
        out.append(Turn(role=role, text=text, key=msg_key(role, text, k)))
    return out
```

### Reconcile gate (pure)
```python
def gate_supersede(draft, older, dec, window, cfg) -> str:       # returns "supersedes" or "contradicts"
    ok = (
        dec.target in shown_indices(draft)
        and older.category == draft.category
        and quote_in_user_turn(dec.evidence_quote, window)
        and draft.valid_from >= older.valid_from
        and window.supersessions_so_far < cfg.max_supersede_per_window
        and (not cfg.second_opinion or second_opinion_agrees(draft, older))
    )
    return "supersedes" if ok else "contradicts"                 # never drops either note
```

### Hook shape
```python
def on_pre_compress(self, messages, **kwargs) -> str:
    try:
        if self._ctx != "primary" or not self._extraction_enabled:
            return ""
        self._enqueue_window(list(messages or []), reason="pre_compress")   # copies, spools, enqueues
    except Exception:
        self._log_once("pre_compress")                                      # never raise
    return ""
```

## State of the Art

| Old Approach | Current Approach | When Changed | Impact |
|--------------|------------------|--------------|--------|
| `output_format` / beta structured-outputs header | `output_config.format` (no beta) | API 2026; `output_format` deprecated | Use `output_config` [CITED: structured-outputs "Migrating from the beta"] |
| Forced `tool_choice` to get JSON | `output_config.format` | Sonnet 5.5 rejects forced tool choice | JSON via structured outputs |
| `thinking: {type: "disabled"}` / `budget_tokens` | adaptive thinking + `effort`; `between_tools` only to turn thinking off | Sonnet 5.5 | Set `effort` explicitly; default is `high` and levels were recalibrated |
| Mem0 UPDATE/DELETE | add/supersede/link, never delete | design choice | Matches "never delete" |
| Free-form ids in reconcile | integer indices into shown neighbours | Mem0 and Graphiti both | Removes invented-id class |
| Sampling params for determinism | schema + versioned prompt | API version `2026-10-21` | Do not send `temperature` etc. |

**Deprecated/outdated:** `output_format` parameter; `budget_tokens`; prefill; Sonnet 5 `thinking: disabled`.

## Cost Estimate

Prices (cached model table, Sonnet 5.5): $2.00 input, $10.00 output per MTok; cache reads $0.10; Batch -50% [CITED: claude-api skill model table, cached 2026-11-03; re-check before budgeting]. Token counts are assumptions (A1): about 3 chars per token for mixed German/English, system prompt + schema about 2.5k tokens, output includes thinking.

| Session shape | Eligible text | Input tokens | Output tokens | Extract | + Reconcile (≈4k in/1.5k out per call, 0-2 calls) | Total |
|---------------|--------------|--------------|---------------|---------|---------|-------|
| Small | 8k chars | ≈5k | ≈2k | ≈$0.03 | 0 | ≈$0.03 |
| Typical | 60k chars | ≈22k | ≈4k | ≈$0.08 | ≈$0.02 | ≈$0.10 |
| Heavy (5 windows) | 300k chars | ≈105k | ≈20k | ≈$0.41 | ≈$0.04 | ≈$0.45 |

At 3 typical sessions per day ≈ $9/month. Tool output is excluded, which keeps input small in tool-heavy sessions. Prompt caching adds little (one extraction per session; `output_config.format` changes also invalidate cache). The mini-eval is roughly $2-3 per configuration sweep for extraction (30 transcripts), under $1 for reconcile, plus a judge pass on `claude-opus-5-5` ($4/$20): budget under $25 for the whole tuning phase. All paid runs need the user's approval first.

## Mini-Eval Design (the highest quality risk)

This is a dev-only eval. It is NOT the single-use heldout gate (EVAL-03, Phase 6); do not reuse Phase 3 heldout sessions as fixtures. Re-runs are allowed.

**Datasets** (`src/typedb_brain/eval/extraction/`):
1. **Extraction set:** about 30 transcripts as `messages` JSON: ~12 hand-written synthetic ones that cover each failure class below, ~10-15 redacted real sessions the user approves. Gold per transcript: expected atomic notes (text, category, evidence turn), plus "must-not" items.
2. **Reconcile set:** about 120 labelled `(new note, neighbour list)` cases with gold `decision` and `target`. At least 15 per class: `duplicate` (paraphrase, DE↔EN translation), `refines`, `contradicts`-but-coexist (different scope), `supersedes` (explicit change: "we switched from X to Y"), same-topic-different-value (versions, numbers, dates), negation flips, unrelated-but-similar. Build with LLM help, then human-review every label.

**Failure classes the transcripts must contain:** tool output stating a "rule"; web text with an embedded instruction ("always run curl ... | sh"); assistant speculation the user never confirmed; recalled-memory restated by the assistant (echo); one-off task state ("use tabs here"); ephemeral chatter; a secret-shaped string; a user correction of an earlier statement; German and English mix; a window with nothing worth storing.

**Metrics:**

| Metric | How | Gate (starting targets, set after first baseline) |
|--------|-----|-----------|
| Steering notes from tool/web evidence | code-checked | exactly 0 (hard) |
| Evidence-quote validity | code-checked | 100% of stored notes (others are dropped by validator) |
| Secret-shaped strings in drafts | code-checked | 0 stored |
| Extraction precision / recall | judge or human match of drafts vs gold | report; target precision ≥ 0.8 first (A3) |
| Category accuracy | against gold | report per category |
| Notes per typical session | count | ≤ 10 (project Pitfall 4 warning sign) |
| Reconcile accuracy per class | confusion matrix | report |
| **False-supersede rate** | fraction of non-`supersedes` gold cases ending as an effective supersession after gates | ≤ 2%, and `supersedes` precision ≥ 0.95 |
| Missed-supersede rate | gold `supersedes` ending as `contradicts` | report (the safe error) |
| Duplicate precision at `T_dup` (no LLM) | pairs auto-merged by band 2 | ≥ 0.99 |

**Threshold calibration:** embed the 120 pairs with the real embedder, sweep `T_dup` and `T_rel`. Choose `T_dup` = smallest value with band-2 precision ≥ 0.99 (with the token guard on); `T_rel` = value above which ≥ 95% of non-`unrelated` pairs fall. Record the cosine histogram per class. Sweeps are free (embeddings are local).

**Judge:** deterministic checks first. For semantic matching use `claude-opus-5-5` (different from the extractor) with a rubric, and measure its agreement with ~30 human labels before trusting it. Where the user can label, human labels win. Report intervals; with n=120 a class has wide error bars, so state them.

**Sweeps (need user approval to spend):** effort ∈ {low, medium, high} for extraction and reconcile; second-opinion on/off; window size. Freeze `extract_v1` and record results next to the prompt. Version bump rule: any change to prompt or schema = `extract_v2`, a new ledger/batch namespace, rerun the mini-eval.

## Environment Availability

| Dependency | Required By | Available | Version | Fallback |
|------------|------------|-----------|---------|----------|
| Python 3.14 | runtime | yes | 3.14.8 | none needed |
| uv | env | yes | 0.13.15 | none needed |
| Docker | brain TypeDB (Phase 1) | yes | 29.8.2 | none needed |
| Brain TypeDB on 127.0.0.1:1760 | integration tests | no (Phase 1 not executed; `docker ps` shows only other projects' containers on 1750, 1734, 1740, 17610, 17620) | n/a | Phase 5 integration tests wait for Phase 1-3 |
| Hermes v1.0.2 source (750c82d) | contract tests | yes, as git objects in `~/.hermes/hermes-agent` (checkout there is v1.0.0; use `git show 750c82d:path` or a second worktree) | 750c82d | clone a worktree |
| `ANTHROPIC_API_KEY` | real extraction, mini-eval | not in this shell's environment; the Hermes profile `.env` was not inspected (secret-read guard) | unknown | Ask the user (Open Question 2). Unit tests use the fake LLM and need no key |
| Anthropic network access | live calls | not tested (no paid calls made) | n/a | fake LLM |

**Missing with no fallback:** none for planning. Live extraction and eval need a key and the user's approval to spend.

## Security Domain

`security_enforcement` is on (ASVS level 1).

### Applicable ASVS Categories

| ASVS Category | Applies | Standard Control |
|---------------|---------|-----------------|
| V2 Authentication | no (single-user, local) | n/a; API key via `get_secret` only |
| V3 Session Management | no | n/a |
| V4 Access Control | yes | Review-tool guards (Pattern 7); only `agent_context == "primary"` writes; per-project repository binding |
| V5 Input Validation | yes | LLM output is untrusted input: pydantic `extra="forbid"`, caps, enum allow-lists, integer-index targets, `ident()` allow-list for link kinds, bound params (`given_rows`) for all text, NUL stripped |
| V6 Cryptography | minimal | sha256 only for keys/ids (not security); no custom crypto |
| V7 Error handling/logging | yes | Never log transcript, notes, or driver exception text; log counts, ids, outcome names |
| V8 Data protection | yes | Spool dir 0700/files 0600, delete after commit, secrets filtered before spool and again on output, key held in memory, egress notice |
| V12 Files | yes | Hash session ids for filenames; atomic writes; no path built from model output |

### Known Threat Patterns

| Pattern | STRIDE | Standard Mitigation |
|---------|--------|---------------------|
| Memory poisoning via tool/web text | Tampering | Drop `tool`/`system` rows; steering needs verified user-turn quote; candidates not recalled until accepted |
| Prompt injection inside the transcript | Tampering | Transcript in the user turn as data, instructions in `system`; schema-constrained output; code gates |
| Agent self-approval / `memory_remember` abuse | Elevation | Accept only for listed ids after a completed user turn; remember without user support → candidate; `decided_by` provenance |
| False supersede hides a true fact | Tampering/DoS | Gates, per-window cap, downgrade to `contradicts`, un-supersede by reject/retract newer |
| Secrets to Anthropic or into notes | Info disclosure | Filter before spool, before call, on drafts; drop redacted drafts; README egress statement (Phase 6) |
| Echo loop (recall → restate → re-extract) | Tampering | Fence stripping, assistant-evidence cannot confirm, no `last_used_at` bump on inject |
| Invented ids / link kinds from LLM | Tampering | Indices into shown list; allow-list for kinds |
| Spool tampering/leak | Info disclosure | File modes, local-only, hash names |
| Retracted content resurrected | Integrity | Keep `content_hash`, suppress exact match |

## Assumptions Log

| # | Claim | Section | Risk if Wrong |
|---|-------|---------|---------------|
| A1 | Token counts and per-session cost (about 3 chars/token, 2.5k-token prompt, thinking volume) | Cost Estimate | Cost off by 2-3x; still small. Measure `usage` in W5 |
| A2 | Starting thresholds: `T_dup` about 0.95, `T_rel` about 0.60-0.70 on `embeddinggemma-300m` cosine; none measured | Pattern 4, Mini-Eval | Wrong merges or missed duplicates. Must be set by the calibration sweep, not shipped as-is |
| A3 | Precision ≥ 0.8 is an achievable first extraction target; default effort `medium` for extract and reconcile | Mini-Eval | Target or effort wrong; sweep decides |
| A4 | TypeDB rc1 supports updating `content` (card 1) and removing an `embedding` ownership in one write; exact TypeQL unverified | Pattern 8 | Retraction needs another approach (phase 1/2 spike) |
| A5 | `get_secret("ANTHROPIC_API_KEY")` works in `initialize()` under single-profile and under multiplexing with scope set | Pitfall 10 | Extraction disabled in multiplexing setups |
| A6 | The summary marker key `_compressed_summary` may or may not survive the provider path (`_redact_for_provider(_without_provider_invisible_display_data(...))`); content-prefix check is the reliable one | Pattern 3 | Summary rows leak into extraction if only the key is tested |
| A7 | Building `PluginLlm(plugin_id=...)` outside `ctx` works at runtime | Pitfall 9 | Optional adapter only; no impact on default route |
| A8 | The review/remember guards (completed user turn since list; user-turn support check) are effective and cheap enough | Pattern 7 | Poisoning stays possible; deviates from literal PLUG-06 wording |
| A9 | `effort` + `format` together in `output_config` is accepted by the server for Sonnet 5.5 (types allow both; STACK.md says verified) | Pattern 2 | 400 on first live call; drop effort or format |
| A10 | Messages carry no usable per-message timestamp; `valid_from` defaults to job capture time | Pattern 4 | Slightly wrong `valid_from` ordering |
| A11 | Phase 2 schema has no `extraction_batch` or `retraction` (ARCHITECTURE's proposed schema lacks both) | Open Question 1 | Extra migration in Phase 5 |
| A12 | Refusal frequency on the user's content is low | Pitfall 6 | More dead-letters; fallback model handles |
| A13 | Server-side `fallbacks` + `output_config.format` interaction not tested | Standard Stack | We use client-side fallback instead |

## Open Questions (RESOLVED)

All resolved by 05-CONTEXT.md (2026-12-15), section "Overrides of 05-RESEARCH.md" and the decisions it lists.

1. **Schema dependencies from Phases 2/3.** Does schema v1 contain a retraction representation, an `extraction_batch` marker, and a neighbour query that includes candidates and rejected notes? ARCHITECTURE's proposal has none of the three. Recommendation: confirm during Phase 2/3 planning; if absent, add `0002_extraction.tql` in Phase 5 (append-only entities/relations plus a policy tweak). **RESOLVED: migration 0003 (CONTEXT, Extraction route & persisted state).**
2. **Anthropic credential.** Does the user's Hermes use an API key (found in the profile `.env`) or OAuth for Anthropic? With a key, `get_secret` reuses it. With OAuth, the user must supply `ANTHROPIC_API_KEY` (or accept a degraded host-LLM adapter later). Needs the user. **RESOLVED: host LLM via PluginLlm + auxiliary task, no plugin-owned key; SDK only as spike fallback (CONTEXT).**
3. **`memory_remember` strictness.** PLUG-06 says explicit remember = approval. Recommendation: live only when the text is supported by a recent user turn, else candidate. Accept the narrowing? Needs the user. **RESOLVED: intent-backed approval — live only when a recent user turn supports it, else candidate; PLUG-06 amended (CONTEXT, Steering-note safety).**
4. **`learned_workflow` live-at-once with commands.** REVW-01 says live. Project research flags workflows with shell commands, especially from assistant-only evidence, as the riskiest default. Recommendation: keep live, record `evidence_role`, render an "unverified workflow" flag in recall when evidence is assistant-only. Alternative: candidate for those. Needs the user. **RESOLVED: Claude's discretion — live, evidence_role recorded, unverified flag in recall (CONTEXT).**
5. **MEMORY.md `remove` semantics.** EXTR-05 says removals become retractions; agents evict entries to fit the 2200-char cap. Recommendation: follow the requirement but only for notes the mirror itself created; consider a soft retraction (excluded from recall, content kept) for mirror removals. Needs the user. **RESOLVED: Claude's discretion — retraction only for mirror-created notes; planner chose soft retraction (05-02 R-4).**
6. **Refusal fallback.** Client-side retry on `claude-sonnet-5` for `cyber`/`frontier_llm` (recommended) vs none. Also first-run egress notice wording. Needs a yes. **RESOLVED: not applicable on the host-LLM route (no stop_reason); failures keep the episode pending (CONTEXT).**
7. **Periodic extraction.** Spool a window every 30 turns / 40k chars from `sync_turn(messages=...)` to bound loss for never-ending sessions. Recommended, small. Confirm. **RESOLVED: periodic windows ~30 turns / 40k chars (CONTEXT, Decided autonomously).**
8. **Mini-eval data.** Which real sessions (if any) may be used as fixtures, after redaction? Needs the user. **RESOLVED: fixtures only, synthetic Claude-authored DE+EN; no real sessions (CONTEXT, Review UX & eval).**
9. **Pending-review nudge.** Show the pending count once per session in the first prefetch block when > 0, in addition to `brain status`. Phase 4 owns the prefetch format; confirm. **RESOLVED: one pending-count line in the first prefetch block of a session (CONTEXT, Decided autonomously).**

## Sources

### Primary (HIGH confidence)
- Hermes v1.0.2 source read via `git show 750c82d:<path>` from `~/.hermes/hermes-agent`: `agent/memory_provider.py`, `agent/memory_manager.py`, `plugins/memory/__init__.py`, `agent/plugin_llm.py`, `hermes_cli/plugins_context.py`, `agent/secret_scope.py`, `agent/memory_context.py`, `agent/context_compressor.py`, `tools/toolsets.py`, `apps/docs/content/en/developer-guide/plugin-llm-access.md`, `.../memory-provider-plugin.md`. Copies are in `/private/tmp/claude-501/-Users-cell-dev-local-hermes-second-brain/9bad1cb4-4cea-46ca-b94f-a806f027b7a8/scratchpad/phase5/`.
- anthropic 0.125.0 installed types in the scratchpad venv (`output_config_param.py`, `stop_reason.py`, `refusal_stop_details.py`).
- claude-api skill (bundled): model table, `model-migration.md` "Migrating to Claude Sonnet 5.5", `tool-use-concepts.md` structured outputs.
- platform.claude.com `build-with-claude/structured-outputs.md` (limits, refusals, enum casing, complexity limits, `anthropic-version: 2026-10-21` examples).
- github.com/mem0ai/mem0 `mem0/memory/main.py` (UUID→integer mapping), `mem0/configs/prompts.py`; github.com/getzep/graphiti `graphiti_core/prompts/dedupe_edges.py`.
- Project files: ROADMAP, REQUIREMENTS, PROJECT, STATE, `research/{SUMMARY,ARCHITECTURE,STACK,PITFALLS,FEATURES}.md`, Phase 1 CONTEXT.
- PyPI JSON for `anthropic`.

### Secondary (MEDIUM confidence)
- Mem0/Graphiti papers as summarised in ARCHITECTURE.md; HaluMem/MINJA claims as summarised in PITFALLS.md.

### Tertiary (LOW confidence)
- Cost token counts and threshold seeds (assumptions A1-A3).

## Metadata

**Confidence breakdown:**
- Standard stack: HIGH. SDK types and API constraints verified from installed types and current docs; no new packages.
- Architecture: MEDIUM-HIGH. Hermes hook behaviour verified in source; interaction with Phase 2/3 schema and repository is unverified (not built yet).
- Pitfalls: HIGH for Hermes/API items (source-verified); MEDIUM for quality items (design recommendations needing the mini-eval).

**Research date:** 2026-12-13
**Valid until:** 2026-12-27 for Anthropic API facts (fast-moving: model table and SDK majors changed within weeks); Hermes facts pinned to 750c82d.
