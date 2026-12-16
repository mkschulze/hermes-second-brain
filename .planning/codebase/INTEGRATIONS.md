---
last_mapped_commit: 78cc0b68496b20383c02efcb9c7be8a368dfcc48
last_mapped_at: 2026-12-16
---
# External Integrations

**Analysis Date:** 2026-12-16

## APIs & External Services

**LLM (extraction only):**
- Host-routed LLM via Hermes `agent.plugin_llm.PluginLlm`, task name `typedb_brain_extraction`. Default model per `README.md`: Anthropic `claude-sonnet-5-5`, reached through Hermes' own route, not directly.
  - Code: `src/typedb_brain/hermes_plugin.py` (`_HostLlm`, `_default_make_llm`); port protocol `ExtractionLlm` in `src/typedb_brain/extraction/pipeline.py` (`llm.complete(...)`).
  - SDK/Client: none declared in this project. The `anthropic` package is not a dependency. The plugin holds no API key.
  - Auth: handled by Hermes (its provider configuration). Plugin does not read `ANTHROPIC_API_KEY`.
  - Override: `auxiliary.typedb_brain_extraction` in Hermes config. Disable with `memory.extraction` false.
- Secret pattern for Anthropic keys (`sk-ant-...`) is only used for redaction, in `src/typedb_brain/core/secrets.py` (`_FAMILIES`, family `anthropic`).

**Embeddings (local only):**
- fastembed runs ONNX models in-process. No network call on the recall path. Models are fetched only by `python -m eval.models fetch` (`eval/models.py`) or `fetch_model()` in `src/typedb_brain/adapters/embedder/fastembed_embedder.py`.
- Hosted embedding providers (Voyage, OpenAI): not implemented in `src/` (no HTTP client code found).

**Hermes host APIs (in-process, not network):**
- `agent.memory_provider` (MemoryProvider contract), `agent.secret_scope.get_secret`, `agent.redact.redact_for_egress`, `hermes_cli.config`, `hermes_constants`, `plugins.plugin_storage`, `agent.credits_tracker`. Lazy imports in `src/typedb_brain/hermes_plugin.py` and `src/typedb_brain/infra/settings.py`.
- Hermes install source: `file:///Users/cell/dev_local/hermes-second-brain#src/typedb_brain` (README). Hermes upstream repo `https://github.com/NousResearch/hermes-agent.git` (`versions.toml`, `[hermes].repo`), cloned by `scripts/hermes-ref-up` for tests.

## Data Storage

**Primary database: TypeDB 3.16 (driver-based, vector-capable):**
- Image: `typedb/typedb:3.16.0-rc1` with digest pinned in `docker-compose.yml` and `versions.toml`.
- Compose service `typedb` in `docker-compose.yml`: container `hermes-brain-typedb`, named volume `hermes-brain-typedb-data` mounted at `/var/lib/typedb/data`, ports bound to loopback only: `127.0.0.1:1760` (gRPC, container 1729) and `127.0.0.1:1761` (HTTP, container 8000). Healthcheck hits `GET /health` on port 8000.
- Telemetry disabled in the server command: `--diagnostics.reporting.metrics=false`, `--diagnostics.reporting.errors=false`.
- Connection: `src/typedb_brain/infra/settings.py` builds `Credentials(username, password)` and `DriverOptions(DriverTlsConfig.disabled(), request_timeout_millis=...)`. TLS is disabled (loopback only). Address default `127.0.0.1:1760` (`.env.example`).
- Client: `typedb-driver==3.16.0rc0`. Connection helper: `src/typedb_brain/adapters/typedb/connection.py`. Schema migrations: `src/typedb_brain/adapters/typedb/migrate.py` with `schema/0001_initial.tql`, `0002_recall_policy.tql`, `0003_extraction.tql`. Lifecycle (create/open): `src/typedb_brain/adapters/typedb/lifecycle.py`. Export: `src/typedb_brain/adapters/typedb/export.py`.
- Database naming: one database per project, prefix plus project slug, from `NamePolicy` in `src/typedb_brain/core/project.py` (production prefix in `PRODUCTION_NAMING`). Gate: `src/typedb_brain/adapters/typedb/lifecycle.py` never creates a database on open.
- Vector index: TypeQL `vector(768, "float32") @index(hnsw:cosine)`-style attribute with `cosine_similarity_search` (see schema files and `src/typedb_brain/adapters/typedb/recall_read.py`).
- Query binding: `given` / `given_rows` binding in driver calls (`src/typedb_brain/adapters/typedb/values.py`, `queries.py`).

**Local spool (filesystem, durable extraction queue):**
- `src/typedb_brain/extraction/spool.py`, CLI `src/typedb_brain/cli/spool.py`. Default location `$HERMES_HOME/plugin-data/typedb_brain` (`src/typedb_brain/hermes_plugin.py`, `src/typedb_brain/cli/spool.py`); Hermes plugin data dir via `plugins.plugin_storage.plugin_data_dir` when available.

**Embedding model cache (filesystem):**
- `~/.local/share/typedb_brain/models` by default; `TYPEDB_BRAIN_MODEL_DIR` overrides (`src/typedb_brain/adapters/embedder/fastembed_embedder.py`, `src/typedb_brain/hermes_plugin.py`).

**File Storage:**
- Local filesystem only. Eval cache at `.eval-cache/` (gitignored).

**Caching:**
- None external. In-process embedding and breaker state only (`src/typedb_brain/core/breaker.py`).

## Authentication & Identity

**TypeDB auth:**
- Username/password per the driver `Credentials`. Two roles: runtime user `TYPEDB_BRAIN_USERNAME` (default `brain`, must not be `admin`, enforced in `src/typedb_brain/infra/provision.py`) and admin `TYPEDB_BRAIN_ADMIN_PASSWORD` used only for provisioning (`src/typedb_brain/infra/provision.py`, `src/typedb_brain/infra/settings.py`).
- Credentials are generated by `scripts/brain-up` (`secrets.token_urlsafe(32)`) into `.env` (mode 600, gitignored) when missing.
- Passwords are never written to plan or planning documents; redaction is applied via `src/typedb_brain/core/secrets.py`.

**Plugin config lookup:**
- `TYPEDB_BRAIN_*` read through Hermes `agent.secret_scope.get_secret` in a Hermes profile; the process environment is used only outside Hermes (`src/typedb_brain/infra/settings.py`, `Settings.from_env`). Per the code comment, the two sources are never mixed.

**Application auth:** Not applicable (no HTTP server exposed by this project).

## Monitoring & Observability

**Error Tracking:**
- None. No Sentry or similar detected. TypeDB server diagnostics reporting explicitly off (`docker-compose.yml`).

**Logs:**
- Python `logging` (`_log = logging.getLogger(__name__)` across modules; e.g. `src/typedb_brain/hermes_plugin.py`, `src/typedb_brain/adapters/embedder/fastembed_embedder.py`).
- Extraction and trace records: `src/typedb_brain/core/trace.py`, `src/typedb_brain/cli/notes.py`.
- Hermes user notices via `agent.credits_tracker.AgentNotice` (`src/typedb_brain/hermes_plugin.py`).

## CI/CD & Deployment

**Hosting:**
- No hosted deployment. Runs on the user's workstation inside Hermes. Plugin distributed as a git subtree-style install from this repository (`README.md`).

**CI Pipeline:**
- None detected (no `.github/workflows/` in the tracked files).
- Release pins: `versions.toml`, `.planning/quick/261216-x2h-cut-release-v0-1-1/` (v0.1.1 release record).

**Helper scripts (local):**
- `scripts/brain-up`: `docker compose up -d --wait`, then `python -m typedb_brain.infra.provision`.
- `scripts/hermes-ref-up`: clones the pinned Hermes checkout (`.hermes-ref*/`), optional `--venv`.
- `scripts/hermes-install-rehearsal`: rehearses `hermes plugins install` in a scratch `HOME`/`HERMES_HOME`, starts throwaway TypeDB containers, and checks that the plugin validates.

## Environment Configuration

**Required env vars (names only):**
- `TYPEDB_BRAIN_ADDRESS` - TypeDB gRPC address (default `127.0.0.1:1760`).
- `TYPEDB_BRAIN_USERNAME` - runtime TypeDB user (default `brain`).
- `TYPEDB_BRAIN_PASSWORD` - runtime TypeDB password (secret).
- `TYPEDB_BRAIN_ADMIN_PASSWORD` - provisioning admin password (secret, provisioning only).

**Optional env vars:**
- `TYPEDB_BRAIN_MODEL_DIR` - embedding model cache directory.
- `HERMES_HOME` - Hermes profile home (default `~/.hermes`).

**Hermes config keys:**
- `memory.project` (required slug; without it memory is off), `memory.extraction` (on/off), `auxiliary.typedb_brain_extraction` (LLM route).

**Secrets location:**
- `.env` at repo root (gitignored) for the dev container; Hermes profile `.env` for the installed plugin (`README.md`, `src/typedb_brain/infra/settings.py`). Existence noted only; contents not read.

## Webhooks & Callbacks

**Incoming:**
- None. The plugin exposes no HTTP endpoints. Hermes calls its `MemoryProvider` hooks in-process: `prefetch`, `sync_turn`, `on_pre_compress`, `on_session_end`, `on_memory_write`, `on_turn_start` (`src/typedb_brain/plugin.yaml`).

**Outgoing:**
- None from the plugin's own code. Outbound network happens only through Hermes' LLM route for extraction, and optionally when `fetch_model` downloads the embedding model (explicit dev step).

---

*Integration audit: 2026-12-16*
