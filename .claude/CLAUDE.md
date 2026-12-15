<!-- GSD:project-start source:PROJECT.md -->

## Project

**Hermes Second Brain (`typedb_brain`)**

Long-term agent memory for Hermes Agent (Nous Research), stored as a linked knowledge graph in TypeDB and shipped as a Hermes MemoryProvider plugin (`typedb_brain`). It keeps small atomic notes, concepts, typed links between notes, provenance per session, and full history (bitemporal, never overwritten), and recalls relevant notes automatically before each model call using vector similarity plus graph expansion. Generic Hermes memory for the user's own projects, one isolated memory per project; TaxOn is the first consumer via a pinned release.

**Core Value:** Before every model call, Hermes gets the right prior knowledge for the current project — current, approved, and never leaked from another project or containing a secret.

### Constraints

- **Tech stack**: TypeDB 3.16 RC, pinned — vectors only exist there; risk of syntax/storage change before GA, re-check on each RC bump
- **Tech stack**: Python package; the package directory `src/typedb_brain/` is the Hermes plugin directory, installed to `$HERMES_HOME/plugins/typedb_brain/` (verified Phase 4)
- **Dependency**: Hermes v1.0.2 (commit `750c82d`), installed in a local venv here — same pin as TaxOn 11-27, not blocked on it
- **Infrastructure**: Own TypeDB container on 127.0.0.1:1760/1761 — 1750/1751 taken by steuerrecht-typedb; avoids taxon 1734/1740, Apex 1732
- **Performance**: `prefetch` runs before every model call; `sync_turn` must never block the agent loop
- **Security**: Secrets filtered before any storage or embedding; TypeQL strings escaped (no bound parameters in driver)
- **Privacy**: Default embedding model is local
- **Data**: Never delete knowledge; history kept bitemporally
- **Isolation**: One database per project; memory disabled when `memory.project` is missing
- **Process**: Heldout eval is a single-use gate — compare dev result to threshold, list weakest query categories, predict pass/fail, and wait for user confirmation before running

<!-- GSD:project-end -->

<!-- GSD:stack-start source:research/STACK.md -->

## Technology Stack

## Read this first: four findings that change the plan

## Recommended Stack

### Core Technologies

| Technology | Version | Purpose | Why Recommended | Confidence |
|------------|---------|---------|-----------------|------------|
| Python | 3.14 (dev and test); declare `requires-python = ">=3.11,<3.15"` | Runtime inside Hermes' venv | Hermes' `.python-version` is 3.14 and its `requires-python` is `>=3.11,<3.15`; its lock only covers 3.14. Develop on 3.14 so wheels (driver, onnxruntime, numpy) are the same ones Hermes will install. All deps below have cp314 wheels. | HIGH |
| TypeDB server | `typedb/typedb:3.16.0-rc1` (multi-arch amd64+arm64, digest `sha256:48bfd0d2b1be8c516c566b5fc49033c8973495d1a6942b1bb4b93bb0fe4adae7`) | Graph store + HNSW cosine vector index | Only line with `vector(N,"float32") @index(hnsw:cosine)` and `cosine_similarity_search`. rc1 (2026-12-09) is the latest tag; pin the tag **and** record the digest. Never `latest`. Data dir `/var/lib/typedb/data`; gRPC 1729, HTTP 8000; readiness signal is a log line `Ready!`; TLS is off by default (driver must say so). | HIGH |
| `typedb-driver` (PyPI) | `==3.16.0rc0` (exact pin) | Python client | Newest driver published; there is **no `3.16.0rc1` on PyPI** and the GitHub driver release is also rc0. Verified: rc0 driver works against rc1 server (schema, given-insert, vector insert, similarity search, vector read-back). cp39-cp314 wheels incl. `macosx_11_0_arm64`. `uv`/pip accept it only because the pin names the pre-release explicitly. Requires `>=3.9`. | HIGH |
| Hermes Agent | `v1.0.2` = `750c82d8c6ea29fe0d431cd71d4baef86692eb64` (full SHA) | Host runtime | Matches the TaxOn pin. `hermes plugins install` accepts only a 40-char SHA for `--ref`, not a tag. v1.0.3 (commit `0d1146454c1f98757ec420f14ab480c29dc8367e`; `be3ead9c...` is the annotated tag object) was released 2026-12-12; `agent/memory_provider.py` is byte-identical between v1.0.2 and v1.0.3, so a later bump is likely cheap, but other files were not diffed. | HIGH |
| `anthropic` SDK | spec `>=0.125,<3`; develop against `2.20.0`, also test against `0.125.0` | Extraction calls to `claude-sonnet-5-5` | See finding 4. Verified on both versions (Python 3.14): `messages.create` accepts `output_config` and `extra_body`; `messages.parse` exists. Use `messages.create` + `output_config.format` and validate with pydantic yourself, so one code path serves both SDK generations. | HIGH (API surface), MEDIUM (PM resolution behaviour not run) |
| `fastembed` | `0.9.1` | Default local embeddings (ONNX, no torch) | Verified installs on Python 3.14 on macOS arm64. Total site-packages 148 MB (onnxruntime 1.32.0, numpy, tokenizers, pillow, huggingface-hub, ...). No daemon. Single-text latency measured on this Apple M5 Max (CPU provider): 3.4 ms (small models), 8.6 ms (embeddinggemma-300m). | HIGH (works), MEDIUM (default-model choice) |
| `pydantic` | `>=2.9` (Hermes pins 2.14.1; do not pin tighter) | Extraction output schema, config validation | Already in Hermes' venv and a dependency of `anthropic`. Version the extraction schema as a model class. | HIGH |
| `httpx` | do not declare; use Hermes' pinned `0.28.1` | Hosted embedding calls (Voyage/OpenAI REST) | Already a Hermes core pin. Avoids pulling `voyageai` (aiohttp, langchain-text-splitters, pillow) or `openai` (3.x uses `httpx2`) into the shared venv. | MEDIUM (Hermes pin read from its pyproject; availability to plugins assumed) |

### Embedding model (default and options)

| Model | Dim | Size (ONNX) | Measured latency, 1 short text | Use | Notes |
|-------|-----|-------------|--------------------------------|-----|-------|
| **`google/embeddinggemma-300m`** via fastembed | 768 | 1.24 GB | median 8.6 ms, p95 9.8 ms, load 12 s | **Default.** Multilingual, 2048-token input, retrieval-trained. The user's content is German tax work plus English dev talk, so an English-only default is wrong. | License is "gemma" (Gemma Terms of Use), fine for personal use, worth one line in the README. fastembed's model description says prefixes are the **caller's** job: `task: search result \| query: {text}` for queries, `title: none \| text: {text}` for notes. Apply them in the embedder wrapper and test it. |
| `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` via fastembed | 384 | 0.22 GB | median 3.4 ms | Low-footprint multilingual fallback | Paraphrase-tuned, short max length; weaker for query-to-note retrieval. Use when disk/RAM matters more than recall. |
| `BAAI/bge-small-en-v1.5` via fastembed | 384 | 0.07 GB | median 3.4 ms | English-only users | Missed the German toy query (2/3 hits on a 3-query smoke test; not a benchmark). |
| `Qwen/Qwen3-Embedding-0.6B-Q` via fastembed | 1024 | 1.12 GB | median 106 ms | Not recommended on the hot path | 12x slower than embeddinggemma on CPU ONNX; `prefetch` runs before every model call. |
| Voyage `voyage-4` (hosted, opt-in) | default 1024; 256/512/1024/2048 via `output_dimension` | n/a | network | Quality upgrade | `POST https://api.voyageai.com/v1/embeddings`, `Authorization: Bearer`, body `{input, model, input_type: "query"|"document", output_dimension}`. 32k context. Also `voyage-4-lite`, `voyage-4-large`. Pricing not confirmed from docs. |
| OpenAI `text-embedding-3-small` / `-3-large` (hosted, opt-in) | 1536 / 3072, `dimensions` param lets you shrink | n/a | network | Alternative hosted | ~$0.02 / ~$0.13 per 1M tokens (derived from docs, not stated directly). |

### Database

| Technology | Version | Purpose | Why |
|------------|---------|---------|-----|
| TypeDB 3.16.0-rc1 (Docker) | see above | One database per project, `hermes_memory_<project>` | Vector attribute type lives in the database schema; `@index(hnsw:cosine)` is mandatory on vector attributes in 3.16, max length 65,535. Similarity search returned in about 3 ms on a 2-note database (not representative of scale, re-measure with the real corpus). |
| Backup/migration path across RC bumps | driver 3.16.0rc0 `database export` with zstd (`FileCompression`) | Export before every RC bump | The 3.16.0-rc1 server added a per-database properties file that tracks WAL/storage version for compatibility, which signals storage format can still change before GA. Export before each RC bump and import after. Do not rely on in-place upgrade of an RC data volume. |

### Infrastructure

| Technology | Version | Purpose | Why |
|------------|---------|---------|-----|
| Docker / Docker Compose | Docker 29.8.2 (already installed) | Dev TypeDB instance (`compose.yaml`), named volume on `/var/lib/typedb/data` | Compose for the long-lived dev/daily-driver instance; testcontainers for tests (below). Bind `127.0.0.1` only. |
| Own TypeDB user | `driver.users.create(...)` at database init | Isolation from `admin` | Default is `admin`/`password`; change it and create a dedicated user. Not researched beyond the API existing (`Driver.users`), so verify the permission model on the RC in phase 1. |
| Hermes install | `hermes plugins install "<git-url>#src/typedb_brain" --ref <40-char-sha> --enable --yes-deps` | Tagged, pinnable release | Verified Phase 4 (`scripts/hermes-install-rehearsal`): the `#src/typedb_brain` subdirectory install clones only that folder, and a `file://` URL works. A `hermes-pack.yaml` can pin it for TaxOn. Dev loop: symlink `src/typedb_brain` to `$HERMES_HOME/plugins/typedb_brain`. |

### Supporting Libraries

| Library | Version | Purpose | When to Use |
|---------|---------|---------|-------------|
| `agent.redact.redact_for_egress` (from Hermes, not PyPI) | in Hermes v1.0.2 | Secret filter in `sync_turn` and before any embedding call | Always, as the primary filter. Its docstring names "archival sinks (memory providers, telemetry)" as the use case; call `redact_for_egress(text, urls=True)`. It runs `redact_sensitive_text(force=True)` (ignores the user's `security.redact_secrets: false`), also scrubs vault/secret-source values, and **fails closed**: if the redactor raises it returns a placeholder, never raw text. ~2,000 lines of patterns (`sk-`, `sk-ant-`, `ghp_`, `xox*`, `AKIA...`, connection strings, bearer tokens, private keys, etc.). Output masks keep head/tail (first 6/last 4 on long tokens), so assert in tests that the full secret is absent. |
| Local defence-in-depth module (~40 lines, own code) | n/a | Second layer: exact-value redaction of every secret this process knows (`ANTHROPIC_API_KEY`, `TYPEDB_*`, `VOYAGE_API_KEY`, ...) plus a handful of regexes (PEM header, `KEY=value` with secret-looking names) | Always. Also the only filter in standalone contexts where `agent.redact` is not importable (unit tests, the `brain review` CLI). If neither Hermes' redactor nor the fallback is available, **drop the turn rather than store it**. |
| `pytest` | 9.2.0 | Test runner | Always. |
| `testcontainers` | 4.15.0 | Throwaway TypeDB per test session | Use the generic `DockerContainer("typedb/typedb:3.16.0-rc1").with_exposed_ports(1729)`; there is no TypeDB module. Wait on the log line `Ready!` (`wait_for_logs`). Random host port, so it never collides with 1740/1750/etc. Not run in this research, MEDIUM. |
| `ruff` | 0.17.7 | Lint + format | Always. Add a rule or grep test that forbids f-string/concatenated TypeQL. |
| `uv` | 0.13.15 (installed) | Env, lock, run | Always. Dev venv on Python 3.14. |
| `mypy` or Hermes' `ty` | optional | Type checking | Optional; the TypeDB driver's own typing is only partially complete (it ships a mypy fix commit in 3.16). |

### Development Tools

| Tool | Purpose | Notes |
|------|---------|-------|
| `typeql` and `modeling` skills | Schema and query authoring | Already requested by PROJECT.md. |
| Hermes checkout at the SHA | Contract tests against the real `MemoryProvider` ABC, `MemoryManager`, loader | `~/.hermes/hermes-agent` on this machine is **v1.0.0 (2e0157dd93)**, not v1.0.2. Clone a second copy at `750c82d8...` for tests (`git clone` + `git checkout`), or upgrade the local one. Hermes' own examples: `tests/agent/test_memory_provider.py`, `tests/agent/test_memory_provider_init.py`. Installing Hermes as a normal dependency was not tried (its `pyproject` has exact pins and root-module build tricks); put it on `PYTHONPATH` from the checkout instead. |

## Hermes integration facts (verified in source at `750c82d`)

- `prefetch(query, *, session_id="") -> str` (keyword-only `session_id`). Docstring: "Must be fast, recall in the background and return cached results". The core already skips trivial prompts (`is_trivial_prompt`, e.g. "ok", "thanks", slash commands), so do not re-implement that gate. `queue_prefetch` runs after each turn if you want warm caching; `recall_status()` returns a `RecallStatus(provider_label, count)` for the user-visible indicator (must reflect only the last prefetch).
- `sync_turn(user_content, assistant_content, *, session_id="", messages=None, turn_author=None)`: the manager passes `messages`/`turn_author` only if the signature accepts them. `messages` includes tool calls and tool results (file paths, command output), so run the redactor over everything you keep and decide explicitly whether tool output is stored at all.
- `on_pre_compress(messages) -> str` returns text that is fed into the summary prompt; it is on the compression path, so do **not** run the LLM extraction inline. Persist the raw messages (idempotent upsert keyed by a transcript digest, as the docs require for checkpoints) and queue extraction on a background thread. `pre_compress_checkpoint_api_version = 2` is opt-in fail-closed archiving and is not needed for v1.
- `on_session_end(messages)`, `on_session_switch(new_session_id, parent_session_id=, reset=, rewound=)`, `on_memory_write(action, target, content, metadata)` (`action` add/replace/remove; for replace/remove use `metadata["previous_content"]`, skip destructive mirroring if absent; never delete in the graph anyway), `on_delegation`, `system_prompt_block()`, `backup_paths()`, `unavailable_reason()` (user-facing text when `is_available()` is false, good place for "set memory.project").
- `initialize(session_id, **kwargs)` always gets `hermes_home` and `platform`; may get `agent_context` in {primary, subagent, cron, flush}. Skip all writes unless `agent_context == "primary"`. For `subagent` the host itself disables prefetch/sync/session-end hooks.
- **Multiplexing contract:** a new provider instance per load, all state bound from `initialize()`, nothing profile-specific at module or class level. One TypeDB `Driver` per provider instance, never a module global.
- Secrets/.env: `from agent.secret_scope import get_secret`; `get_secret("ANTHROPIC_API_KEY")`. It honours the active profile's `.env` and secret sources and refuses the process environment under multiplexing. Declare keys in `get_config_schema()` with `secret: True` and `env_var: "..."` so `hermes memory setup` writes them to `.env`.
- Non-secret config: `save_config(values, hermes_home)` writes a sidecar such as `$HERMES_HOME/typedb_brain.json` (docs: read with `utils.read_json_or_empty`, write with `utils.atomic_json_write`). For the `memory.project` key from PROJECT.md: `from hermes_cli.config import load_config_readonly, cfg_get; cfg_get(load_config_readonly(), "memory", "project")`. `is_available()` takes no arguments, so locate the home with `hermes_constants.get_hermes_home()`. Whether Hermes' config loader preserves an unknown `memory.project` key through its own `save_config` rewrites was not verified, so make that the first spike in phase 1; the fallback is `memory.typedb_brain.project` or the sidecar JSON.
- The user said TaxOn wants connection values in the profile `.env`: read `TYPEDB_BRAIN_ADDRESS` / `_USERNAME` / `_PASSWORD` through `get_secret` (it works for non-secrets too).

## Calling Claude Sonnet 5.5 for extraction

| Do | Don't | Why |
|----|-------|-----|
| `client.messages.create(model="claude-sonnet-5-5", max_tokens=..., output_config={"format": {"type": "json_schema", "schema": {...}}, "effort": "low"}, messages=[...])`, then `json.loads` the first `text` block and validate with pydantic | Use forced `tool_choice` (`any`/`tool`) | Forced tool choice returns **400** on Sonnet 5.5. `output_config.format` guarantees schema-valid JSON, which is the clean replacement. |
| Set `effort` explicitly (start `low`, measure on the extraction eval; default is `high`, levels were recalibrated) | Send `temperature`, `top_p`, `top_k` | Non-default sampling values return 400 on this model, and since 2026-10-21 on every model. Determinism comes from the schema and the versioned prompt. |
| Leave `thinking` unset (adaptive) | Send `thinking: {"type": "disabled"}` or `budget_tokens` | Both return 400 on Sonnet 5.5. (`{"type": "between_tools"}` turns it off but is only meaningful with tools.) |
| Check `stop_reason`: `"refusal"` (safety classifiers; `stop_details.category`) and `"max_tokens"`; mark the episode `extraction_pending` and retry later | Treat any 200 as success | A refusal is HTTP 200 with no usable content. Never lose the episode. |
| Keep the schema and prompt in a versioned module, store `extraction_version` on each derived note | Inline prompts in call sites | Required by PROJECT.md; also lets you re-run extraction idempotently. |

## TypeDB 3.x driver patterns (Python, verified)

# TLS disabled is required for the default container (server logs "TLS NOT ENABLED").

# request_timeout_millis makes a dead server fail fast -> "TypeDB down -> no recall, no crash".

- `query(...)` returns a `Promise`; **always `.resolve()`**, errors surface there.
- Transaction types: `READ`, `WRITE`, `SCHEMA`; `with` closes the tx; `commit()` closes it either way; `rollback()` exists.
- Vectors in answers: `Value.get_vector() -> list[float]`, `Concept.VECTOR = List[float]`. In `given_rows`, a Python `list[float]` is converted when the `given` type is `vector(N,"float32")`. `TypeDB.Concept.try_convert_to_value` does **not** list vectors (bool/int/float/Decimal/str/date/Datetime/Duration only), so rely on the declared `given` type. Inline literals `vector([..], "float32")` also work but then you format floats into query text; avoid, and if ever needed use `repr(float(x))` and reject NaN/inf.
- `cosine_similarity_search(attr, vec, threshold)` yields `($e, $sim)`; join `$e` to the owner with `has embedding $e`. `sim` is cosine similarity, ordered most-similar first, so use the threshold as a cheap prefilter and `limit` for the candidate set before graph expansion and re-ranking.
- Thread-safety of one `Driver` across threads is not documented in the places I read. Plan: one driver per provider instance, every write through a single writer thread/queue, short-lived read transactions per `prefetch`. Confirm with a concurrent-use test in phase 1.
- `driver.databases.create/contains/get(...).delete()`, `driver.server_version()`, `driver.users` exist; `DriverOptions(primary_failover_retries=...)` only matters for clusters.

## Secret detection: why not `detect-secrets`

## Alternatives Considered

| Recommended | Alternative | When to Use Alternative |
|-------------|-------------|-------------------------|
| fastembed (ONNX) in-process | Ollama (`embeddinggemma`, `qwen3-embedding`, `bge-m3`, `nomic-embed-text`) | If the user already runs Ollama and wants GPU/Metal offload. It is not installed on this machine, adds a daemon and a failure mode, and was not benchmarked. Keep it as a second `Embedder` implementation using plain `httpx` against `POST /api/embed` (no `ollama` package needed). |
| fastembed | `sentence-transformers` 6.3.0 | Only if the plugin runs in its own sidecar venv (the docs allow wrapper-style providers that keep a runtime outside Hermes-managed Python). Inside Hermes' shared venv it drags in `torch` 2.15, `transformers>=5`, scipy, scikit-learn: far larger, and a bigger conflict surface for PM's single dependency union. |
| fastembed | `model2vec` / `potion-*` (static embeddings, in fastembed too: `potion-multilingual-128M`, 256-d, 0.5 GB) | If sub-millisecond embedding matters more than recall. Likely noticeably weaker retrieval; test on the dev eval before choosing. |
| `given_rows` binding | Hand-rolled `escape()` | Only for places `given` cannot reach (identifiers); there, validate instead. |
| Hermes directory plugin + `hermes plugins install --ref` | Pip entry point `hermes_agent.memory_providers` | Owner-managed builds (Nix) that declare the distribution themselves. Docs say not to pip-inject on PM-managed installs. |
| `redact_for_egress` + local layer | `detect-secrets`, TruffleHog, Gitleaks | Standalone use outside Hermes where `agent.redact` is absent and you want something broader than the local layer; then wrap TruffleHog/Gitleaks as an out-of-process batch scanner for the eval corpus only. |
| Raw `httpx` for Voyage/OpenAI | `voyageai` 0.6.1, `openai` 3.68.0 SDKs | If you need their retry/batching helpers and accept pulling aiohttp/pillow/langchain-text-splitters (voyageai) or `httpx2` (openai 3.x) into Hermes' venv. |
| `testcontainers` generic container | Compose-only tests | Compose for the long-lived dev DB; for CI-style isolation use testcontainers. A compose-up in a pytest fixture also works if you prefer one mechanism. |

## What NOT to Use

| Avoid | Why | Use Instead |
|-------|-----|-------------|
| `typedb/typedb:latest` or 3.15.0 / 3.14.x images | No vector type (3.15.0 is the last stable release; vectors need 3.16.0-rc0+). `latest` moves under you. | `typedb/typedb:3.16.0-rc1` pinned by tag and digest |
| `typedb-driver==3.15.0` against the 3.16 server | Stable driver predates the vector value type and similarity-search answer handling | `typedb-driver==3.16.0rc0` |
| Building TypeQL by string formatting with conversation text | Injection; the driver *does* give you a safe alternative now | `given` + `given_rows` |
| Python 3.12/3.13 as the dev interpreter | Hermes runs 3.14; different wheels (numpy, onnxruntime) can hide resolver or binary problems | `uv python install 3.14` |
| `sentence-transformers` / `torch` inside Hermes' venv | Multi-hundred-MB install into a shared, exact-pinned environment | fastembed |
| English-only embedding default (`bge-small-en`, `all-MiniLM-L6-v2`) | The user's corpus is German tax content as well as English | `google/embeddinggemma-300m` (or the multilingual MiniLM fallback) |
| `detect-secrets` as the primary filter | Stale since 2024, misses current LLM-provider key shapes, entropy false positives on prose, no spans | `agent.redact.redact_for_egress` + local layer |
| Forced `tool_choice`, `temperature`, `thinking: disabled` on `claude-sonnet-5-5` | All return 400 | `output_config.format`, `effort`, leave thinking unset |
| `anthropic>=2` as a hard requirement | Conflicts with Hermes' `anthropic==0.125.0` extra pin | `anthropic>=0.125,<3`, common API subset |
| `memory.provider: typedb_brain` before `hermes plugins enable` / dependency consent | Plugin stays unimported if PM cannot resolve its dependencies | Install via `hermes plugins install ... --enable` and check `hermes memory status` |
| TypeBridge ORM (Context7 lists it) | Third-party ORM written for the stable TypeDB API; nothing indicates vector/`given` support, and it adds a version-lag layer on an RC database | Direct driver calls behind a small repository module |
| Port 1750 | Occupied by `steuerrecht-typedb` (and 1751) on this machine | Choose a free port (e.g. 1760) and record it |

## Stack Patterns by Variant

- Keep `anthropic>=0.125,<3`; PM will resolve to 0.125.0.
- Restrict to `messages.create(..., output_config=..., extra_body=...)`; test the extraction module against both 0.125.0 and 2.20.0.
- Run the redactor **before** the embedding call as well as before the write; log the provider in `hermes memory status`; require explicit opt-in config.
- Store `embedding_model`/`dim` on the database; a different dimension needs a new attribute and re-embed.
- Fall back to the wrapper pattern (a sidecar venv outside Hermes-managed Python, the plugin directory has no `pyproject.toml`). More moving parts; only if the shared-venv install proves problematic.

## Installation

# Dev environment (matches Hermes' interpreter)

# Plugin runtime dependencies (go in the plugin's pyproject.toml [project] dependencies)

# Dev dependencies

# Dev TypeDB (pin tag; also record the digest)

# Install into Hermes (release): full 40-char SHA only

## Version Compatibility

| Package A | Compatible With | Notes |
|-----------|-----------------|-------|
| `typedb-driver==3.16.0rc0` | `typedb/typedb:3.16.0-rc1` | Verified end-to-end. A server rc2 or GA may need driver rc1/GA, re-run the spike on every RC bump. |
| `typedb-driver==3.16.0rc0` | Python 3.9-3.14, macOS arm64/x86_64, Linux x86_64/aarch64 | cp314 `macosx_11_0_arm64` wheel exists. |
| `fastembed==0.9.1` | Python 3.14 (needs `numpy>=2.3`, `onnxruntime>=1.24.2` on 3.14) | Installed and benchmarked on 3.14. Hermes' own extras pin `numpy==2.5.4`, which satisfies it. |
| `anthropic 0.125.0` / `2.20.0` | Hermes core pins (`httpx==0.28.1`, `pydantic==2.14.1`) | 0.125.0 uses `httpx`; 2.20.0 uses `httpx2` (a separate distribution, no clash with `httpx`). Both accept `output_config` and `extra_body`. |
| Hermes `exclude-newer = "3 days"` | New releases | Hermes' own lock refuses packages younger than 3 days; docs say plugin workspaces inherit `[tool.uv]` but PM drops the cutoff when installing from the vetted lock. Behaviour for plugin-declared deps not confirmed; keep ranges loose enough that an older release satisfies them. |
| `MemoryProvider` ABC | Hermes v1.0.2 and v1.0.3 | `agent/memory_provider.py` identical in both. |

## Gaps and things not verified

- `hermes plugins install` from a **local** path/`file://` repo (needed before the repo has a remote); symlink into `$HERMES_HOME/plugins/` works for dev by the documented layout but was not run.
- PM resolution of the plugin's dependency set against Hermes' lock (anthropic 0.125 vs 2.x; fastembed's pillow/huggingface-hub/requests vs Hermes' overrides). Not executed; the first integration phase should run `hermes plugins install` on a scratch `HERMES_HOME` and read the PM receipt.
- Whether `memory.project` survives Hermes' config rewrites; thread-safety of a shared `Driver`; the TypeDB user/permission model on the RC; `plugin-llm-access.md` as an alternative to a plugin-owned Anthropic key.
- Embedding quality: only a 3-query smoke test. Latency numbers are single-text, CPU provider, one machine (Apple M5 Max, macOS 27), no batching. ANN behaviour and search latency at realistic scale (10^4-10^5 notes) not measured.
- Voyage and OpenAI pricing is from page text (OpenAI derived), not an authoritative price table.
- Hosted-embedding and Ollama paths were researched from docs only, not run.

## Sources

- Live runs (this session): TypeDB `3.16.0-rc1` container + `typedb-driver==3.16.0rc0` on Python 3.12: schema with `vector(4,"float32") @index(hnsw:cosine)`, `given` inserts incl. adversarial strings and vectors, similarity search, vector read-back (HIGH). fastembed 0.9.1 install and benchmark on Python 3.14 / Apple M5 Max (HIGH). detect-secrets 1.5.0 behaviour test (HIGH). `anthropic` 0.125.0 vs 2.20.0 signature check on Python 3.14 (HIGH).
- GitHub `typedb/typedb` releases 3.16.0-rc0 and 3.16.0-rc1 (release notes, Docker tags `3.16.0-rc1`, `-x86_64`, `-arm64`); Docker Hub tag listing (HIGH).
- GitHub `typedb/typedb-driver` release 3.16.0-rc0 notes ("Support vector value type"); source files `python/typedb/api/connection/transaction.py`, `.../concept/given_rows.py`, `.../concept/value/value.py`, `.../concept/concept.py`, `driver_options.py`, `query_options.py`; docs `TypeDB.Concept.adoc`; PR #875 "Implement given rows as inputs to queries" (merged 2026-06-19) (HIGH).
- Context7 `/typedb/typedb-docs` (given stage, "Introduced in version 3.12") and `/typedb/typedb-driver` (Python connection/transaction patterns) (HIGH).
- PyPI JSON API: `typedb-driver`, `anthropic`, `fastembed`, `onnxruntime`, `sentence-transformers`, `torch`, `model2vec`, `voyageai`, `openai`, `detect-secrets`, `pytest`, `testcontainers`, `ruff`, `httpx2` (HIGH for versions and dates).
- GitHub `NousResearch/hermes-agent` at `750c82d8c6ea29fe0d431cd71d4baef86692eb64` (= tag v1.0.2): `agent/memory_provider.py`, `plugins/memory/__init__.py`, `agent/secret_scope.py`, `agent/redact.py`, `hermes_cli/config.py`, `hermes_constants.py`, `pyproject.toml`, `.python-version`, `apps/docs/content/en/developer-guide/memory-provider-plugin.md`, `apps/docs/content/en/user-guide/features/plugins.md`, `.../plugins/catalog-submission.md` (HIGH). v1.0.3 diff for `memory_provider.py` only.
- Anthropic API guidance bundled with the `claude-api` skill (model table cached 2026-11-03, Sonnet 5.5 breaking changes, structured outputs) (MEDIUM-HIGH; table is a cache, re-check pricing before budgeting).
- Voyage docs `docs.voyageai.com/docs/embeddings` and `/reference/embeddings-api`; OpenAI embeddings guide at `developers.openai.com/api/docs/guides/embeddings`; Ollama library search page (MEDIUM).
- GitHub releases: `trufflesecurity/trufflehog` v3.100.1, `gitleaks/gitleaks` v8.30.1; `Yelp/detect-secrets` repo metadata (HIGH for versions).

<!-- GSD:stack-end -->

<!-- GSD:conventions-start source:CONVENTIONS.md -->

## Conventions

Conventions not yet established. Will populate as patterns emerge during development.
<!-- GSD:conventions-end -->

<!-- GSD:architecture-start source:ARCHITECTURE.md -->

## Architecture

Architecture not yet mapped. Follow existing patterns found in the codebase.
<!-- GSD:architecture-end -->

<!-- GSD:skills-start source:skills/ -->

## Project Skills

No project skills found. Add skills to any of: `.claude/skills/`, `.agents/skills/`, `.cursor/skills/`, `.github/skills/`, or `.codex/skills/` with a `SKILL.md` index file.
<!-- GSD:skills-end -->

<!-- GSD:workflow-start source:GSD defaults -->

## GSD Workflow Enforcement

Before using Edit, Write, or other file-changing tools, start work through a GSD command so planning artifacts and execution context stay in sync.

Use these entry points:
- `/gsd-fast` for a trivial task inline, with no subagents and no PLAN.md
- `/gsd-quick` for small fixes, doc updates, and ad-hoc tasks
- `/gsd-debug` for investigation and bug fixing
- `/gsd-execute-phase` for planned phase work

Do not make direct repo edits outside a GSD workflow unless the user explicitly asks to bypass it.
<!-- GSD:workflow-end -->

<!-- GSD:profile-start -->

## Developer Profile

> Profile not yet configured. Run `/gsd-profile-user` to generate your developer profile.
> This section is managed by `generate-claude-profile` -- do not edit manually.
<!-- GSD:profile-end -->
