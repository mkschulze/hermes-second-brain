# Phase 1: TypeDB Infrastructure & Driver Facts - Context

**Gathered:** 2026-12-13
**Status:** Ready for planning

<domain>
## Phase Boundary

The brain's own TypeDB 3.16 RC server runs in a pinned container on 127.0.0.1:1760 (gRPC) / 1761 (HTTP) with a named volume and a dedicated brain user, and an integration suite proves the driver facts later phases depend on: byte-exact bound parameters (`given_rows`), vector insert/search/read-back, concurrent readers plus one writer on a shared driver, threshold binding in `cosine_similarity_search`, the `not {}` exclusion shape at 200+ links, and a version-pin smoke check. Also bootstraps the Python project (package skeleton, tooling) that every later phase builds on. No schema v1, no recall logic, no Hermes integration in this phase.

</domain>

<decisions>
## Implementation Decisions

### Repo & tooling
- Code lives in an installable package `src/typedb_brain/` (subpackages for core, adapters, cli as they appear); the Hermes plugin is added in Phase 4 as a thin wrapper that imports it; only that wrapper may import Hermes — **Reversibility:** costly — every later phase's imports and the Phase 4 packaging spike build on this layout
- Toolchain is uv + Python 3.14 + pytest + ruff, with `typedb-driver==3.16.0rc0` pinned exactly (3.15 cannot decode vectors; no rc1 driver exists) — **Reversibility:** costly — new dependencies and lockfile that all phases use

### Test infrastructure
- Integration tests run against the real brain server on 127.0.0.1:1760, but only inside throwaway databases named `test_<uuid>` that are dropped after each test/session; tests never touch `hermes_memory_*` databases; no testcontainers dependency — **Reversibility:** costly — fixtures and CI assumptions depend on a running server
- The researchers' spike scripts (session scratchpad, not in repo) are rewritten as pytest tests under `tests/integration/`; the spikes themselves are not committed

### Decided autonomously
- [Container] Q: "Names" → Selected: "container `hermes-brain-typedb`, volume `hermes-brain-typedb-data`, `docker-compose.yml` at repo root" — names only, one file
- [Container] Q: "Restart policy and readiness" → Selected: "`restart: unless-stopped`; readiness = log line `Ready!`" — one line
- [Credentials] Q: "Where the brain user's password lives" → Selected: "gitignored `.env` plus committed `.env.example`; default admin password changed on first start by an init script" — local file, can move to Keychain later
- [Tests] Q: "Test markers" → Selected: "`@pytest.mark.integration` for tests needing TypeDB; unit tests run without Docker" — test markers only
- [Version pin] Q: "Pin mechanism" → Selected: "pins in one `versions.toml`; smoke test compares server-reported version and the installed driver version against it (see version-read decision below)" — one file and one test

- [Safety] Q: "NUL bytes (driver silently truncates at NUL)" → Selected: "strip NUL from free text at the boundary helper; reject NUL in @key values; tests pin the real truncation behaviour" — boundary helper only, one test
- [Credentials] Q: "Who creates .env" → Selected: "brain-up generates passwords with secrets.token_urlsafe(32) and writes .env with mode 0600 if missing; never overwrites" — local script behaviour
- [Tests] Q: "Integration tests when server unreachable" → Selected: "excluded from default pytest run (opt-in marker); when selected and server unreachable they error, not skip" — pytest config only
- [Version pin] Q: "How to read versions" → Selected: "importlib.metadata.version('typedb-driver') and driver.server_version().version (typedb_driver.__version__ does not exist)" — corrects earlier decision, one test

- [Repo & tooling] Q: "Import style inside src/typedb_brain" → Selected: "relative imports only inside the package (from .core import ...); a unit test fails on any absolute `typedb_brain` import inside src/typedb_brain — Phase 4 research verified Hermes loads src/typedb_brain/ as the plugin directory under a different module name" — convention plus one test, costly only if postponed

### Claude's Discretion
- Exact integration-test file split and fixture design
- How the init script creates the brain user and rotates the default admin password (depends on the RC's user/permission model, which phase research must verify)
- Outcome recording format for the two open questions (threshold binding, `not {}` shape) — must be committed (e.g. a `docs/driver-facts.md` or test docstrings) so Phases 2–3 can rely on it

</decisions>

<code_context>
## Existing Code Insights

### Reusable Assets
- None in repo (greenfield). Researcher spikes exist outside the repo in the session scratchpad (`spike1.py`…`spike6.py`, `spike/`) showing working `given_rows`, vector insert/search on `typedb/typedb:3.16.0-rc1`, and a 5k-note policy benchmark — use as reference only.

### Established Patterns
- `.planning/research/STACK.md`: driver 3.x call patterns (`TypeDB.driver(addr, Credentials, DriverOptions(DriverTlsConfig.disabled(), request_timeout_millis=...))`, `driver.transaction(db, TransactionType.*)`, `.query(...).resolve()`, `commit()`), server image digest, `Ready!` signal, data dir `/var/lib/typedb/data`.
- `.planning/research/PITFALLS.md` / `ARCHITECTURE.md`: open TypeDB issues #8061/#8063 (`not {}` past 64 instances), #8062/#8065 (`or` duplicates); threshold-driven search (k grows ×4 while above threshold).

### Integration Points
- Ports 1750/1751 (steuerrecht-typedb), 1734 and 1740 (taxon) are in use on this machine; bind only 127.0.0.1:1760/1761.

</code_context>

<specifics>
## Specific Ideas

- Bound-parameter round-trip test strings must include quotes, backslashes, NUL, unicode, `;`, backticks and TypeQL-looking payloads (`$x isa note`).
- `not {}` test: 200+ links, then a ≥1 s wait for statistics update, then assert correct rows; on failure record that exclusion moves to Python set logic.
- Threshold: try binding via `given`; if refused, use a validated float literal (`repr(float(x))`, reject NaN/inf), never text.

</specifics>

<deferred>
## Deferred Ideas

None — discussion stayed within phase scope

</deferred>
