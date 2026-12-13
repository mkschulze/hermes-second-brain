# Phase 1: TypeDB Infrastructure & Driver Facts - Research

**Researched:** 2026-12-13
**Domain:** Dockerised TypeDB 3.16.0-rc1 CE server + Python driver 3.16.0rc0 (vectors, bound parameters, user model, query-shape bugs) + uv/pytest bootstrap
**Confidence:** HIGH (nearly every driver and server fact below was run live this session against `typedb/typedb:3.16.0-rc1` with `typedb-driver==3.16.0rc0` on Python 3.14.8)

Tag convention in this file: `[VERIFIED: live spike]` means I ran it this session against a throwaway rc1 container (spike scripts live in the session scratchpad, not in the repo). Spike output is quoted verbatim where a value matters.

<user_constraints>
## User Constraints (from CONTEXT.md)

### Locked Decisions

**Repo & tooling**
- Code lives in an installable package `src/typedb_brain/` (subpackages for core, adapters, cli as they appear); the Hermes plugin is added in Phase 4 as a thin wrapper that imports it; only that wrapper may import Hermes — **Reversibility:** costly — every later phase's imports and the Phase 4 packaging spike build on this layout
- Toolchain is uv + Python 3.14 + pytest + ruff, with `typedb-driver==3.16.0rc0` pinned exactly (3.15 cannot decode vectors; no rc1 driver exists) — **Reversibility:** costly — new dependencies and lockfile that all phases use

**Test infrastructure**
- Integration tests run against the real brain server on 127.0.0.1:1760, but only inside throwaway databases named `test_<uuid>` that are dropped after each test/session; tests never touch `hermes_memory_*` databases; no testcontainers dependency — **Reversibility:** costly — fixtures and CI assumptions depend on a running server
- The researchers' spike scripts (session scratchpad, not in repo) are rewritten as pytest tests under `tests/integration/`; the spikes themselves are not committed

**Decided autonomously**
- [Container] Q: "Names" → Selected: "container `hermes-brain-typedb`, volume `hermes-brain-typedb-data`, `docker-compose.yml` at repo root" — names only, one file
- [Container] Q: "Restart policy and readiness" → Selected: "`restart: unless-stopped`; readiness = log line `Ready!`" — one line
- [Credentials] Q: "Where the brain user's password lives" → Selected: "gitignored `.env` plus committed `.env.example`; default admin password changed on first start by an init script" — local file, can move to Keychain later
- [Tests] Q: "Test markers" → Selected: "`@pytest.mark.integration` for tests needing TypeDB; unit tests run without Docker" — test markers only
- [Version pin] Q: "Pin mechanism" → Selected: "pins in one `versions.toml`; smoke test compares server-reported version and `typedb_driver.__version__` against it" — one file and one test

### Claude's Discretion
- Exact integration-test file split and fixture design
- How the init script creates the brain user and rotates the default admin password (depends on the RC's user/permission model, which phase research must verify)
- Outcome recording format for the two open questions (threshold binding, `not {}` shape) — must be committed (e.g. a `docs/driver-facts.md` or test docstrings) so Phases 2–3 can rely on it

### Deferred Ideas (OUT OF SCOPE)
None — discussion stayed within phase scope

**Correction the planner must apply to a locked decision (not a change of intent):** the version-pin decision says the smoke test compares `typedb_driver.__version__`. That attribute does not exist. The importable module is `typedb.driver`, it has no version attribute, and the distribution name is `typedb-driver`. Read the driver version with `importlib.metadata.version("typedb-driver")`, which returns `'3.16.0rc0'` [VERIFIED: live spike: `print(repr(version('typedb-driver')))` -> `'3.16.0rc0'`; `[n for n in dir(typedb.driver) if 'ersion' in n]` -> `[]`]. The intent (compare driver version against `versions.toml`) is unchanged.
</user_constraints>

<phase_requirements>
## Phase Requirements

| ID | Description | Research Support |
|----|-------------|------------------|
| INFR-01 | User can start the brain's own TypeDB 3.16 RC container (pinned by digest) on 127.0.0.1:1760/1761 with a named volume and a dedicated TypeDB user | Compose file draft (tested with `up -d --wait`, down/up persistence, loopback bind), healthcheck without curl, idempotent provisioning flow, user/permission model facts, telemetry flags |
| INFR-02 | Driver/server pairing (`typedb-driver==3.16.0rc0` exact) is checked by an integration test suite covering bound-parameter round trip, vector insert/search, threshold handling, and the `not {}` query shape at 200+ links | All driver facts below: NUL truncation, threshold not bindable (REP257), `repr(float)` literal works, float32 read-back exact, concurrency and conflict semantics, `not {}` shapes at 300 links, #8061 reproduces, #8063 crashes the server, version-pin smoke check |
</phase_requirements>

## Project Constraints (from CLAUDE.md)

Source: `/Users/cell/dev_local/hermes-second-brain/.claude/CLAUDE.md` (read this session).

- Tech stack: TypeDB 3.16 RC pinned (vectors only exist there); re-check on each RC bump.
- Infrastructure: own TypeDB container on 127.0.0.1:1760/1761 (1750/1751 taken by steuerrecht-typedb; avoid taxon 1734/1740, Apex 1732).
- Security: secrets filtered before any storage or embedding. The line "TypeQL strings escaped (no bound parameters in driver)" in CLAUDE.md is **outdated**: `given`/`given_rows` binding works on this driver (verified below). Treat `given_rows` as the primary control for values; allow-list validation for identifiers. CLAUDE.md should be corrected when convenient.
- Data: never delete knowledge. Isolation: one database per project. Privacy: default embedding model local.
- Process: heldout eval is a single-use gate (not relevant to Phase 1; do not touch).
- GSD workflow enforcement: repo edits go through a GSD command (`/gsd-execute-phase` for this phase's work).
- Layout note: CLAUDE.md still says "plugin under `plugins/memory/typedb_brain/`"; CONTEXT.md (locked, newer) says `src/typedb_brain/` with a thin Phase 4 wrapper. CONTEXT.md wins.
- Project skills directory: none found (`No project skills found`). The global `typeql` and `modeling` skills apply to Phases 2-3, not Phase 1 (no schema v1 here).

## Summary

The server side is straightforward: the rc1 image is multi-arch, pinned by manifest-list digest `sha256:48bfd0d2b1be8c516c566b5fc49033c8973495d1a6942b1bb4b93bb0fe4adae7` [VERIFIED: `docker buildx imagetools inspect typedb/typedb:3.16.0-rc1` -> `Digest: sha256:48bfd0d2…adae7`], persists everything (users, databases) in `/var/lib/typedb/data`, and runs as root with no `curl`/`wget` in the image (bash exists, so the healthcheck uses `/dev/tcp`). A draft compose file with `docker compose up -d --wait`, `down`/`up` cycles and a first-start provisioning script behaved correctly: default `admin`/`password` is rotated once, user `brain` is created, both survive `down`/`up`. The user model is far thinner than the CONTEXT discussion assumed: **there are no per-database permissions in CE rc1**. The only distinction is admin vs everyone else, and a non-admin user can still create, schema-edit and delete any database (including ones it did not create). The dedicated `brain` user therefore buys credential separation (cannot list/create users, cannot touch admin) but not database isolation. Isolation of `hermes_memory_*` from `test_*` must come from code (strict prefix guard in fixtures), not from the server.

On the driver side, two questions are settled by running them. (1) Threshold binding: **not possible**. `cosine_similarity_search(embedding, $q, $t)` with `$t` from `given` or from `let $t = 0.5` fails with `[REP257] ... third argument must be a numeric literal threshold`. A validated float literal works for every finite value I tried, including `1e-05`, `5e-324` and `1e+300` (so `repr(float(x))` is safe); `nan`/`inf` are rejected by the server grammar, and I recommend rejecting them in Python before building the string. The query vector, in contrast, binds (as a `given` vector, or as a function parameter), and `limit` cannot be bound. (2) `not {}` at 200+ links: the shapes this project needs (plain `not { supersession (older: $n); }`, the RECL-03 nested "excluded only if the newer note is recallable" shape, and the same logic through nested schema functions) return **correct rows at 300 links, at t=0, 1.5 s and 6 s after commit**. However the open upstream bugs are real on rc1: #8061 reproduces exactly as filed (wrong empty result from 65 instances after about 1 s), and #8063 **kills the server process** (exit code 1) on a read query at 100 instances. The exclusion therefore may stay in TypeDB for the observed shapes, but the suite must carry the shapes as regression tests, a strict-xfail canary for #8061, and must never run the #8063 shape against the brain server.

A fact the success criteria did not anticipate: a NUL byte inside a bound string is **silently truncated** (`'null\x00byte'` reads back as `'null'`), and a lone surrogate raises a SWIG type error. "Byte-exact including NUL" cannot be achieved through this driver, so the suite must pin the actual behaviour and the boundary layer must reject or strip NUL (and reject unencodable strings) before binding. This also means a NUL in a `@key` value could collide two distinct keys.

**Primary recommendation:** Build Phase 1 as (a) one compose file + one idempotent Python provisioning script (rotate admin, create `brain`), (b) `versions.toml` read by a small `typedb_brain.infra.pins` module and a smoke test that fails (never skips) on mismatch, (c) integration tests that create `test_<uuid4().hex>` databases and assert the facts in this document, and (d) a committed `docs/driver-facts.md` copied from the "Verified Driver Facts" table below with the test names that prove each row.

## Architectural Responsibility Map

| Capability | Primary Tier | Secondary Tier | Rationale |
|------------|-------------|----------------|-----------|
| Server lifecycle (container, volume, restart, healthcheck) | Infrastructure (docker-compose) | `scripts/` wrapper | Pure ops; no Python runtime involved until provisioning |
| User/credential provisioning | Python provisioning module (admin driver, run once) | `.env` file | Needs the driver's `users` API; must be idempotent across restarts |
| Version pin truth | `versions.toml` (data) | `typedb_brain.infra.pins` (checker) + pytest | One file, read by compose-consistency unit test and by the live smoke test |
| Bound-parameter and vector boundary | `typedb_brain` core boundary helper (text/vector/threshold validation) | integration tests | Phase 2 `typeql_literals`/repository will import it; Phase 1 only proves the facts |
| Query-shape correctness | TypeDB server (planner) | Python set logic (fallback) | Server bugs decide whether exclusion lives in TypeQL or Python |
| Test isolation | pytest fixtures (`test_<uuid>` DBs, prefix guard) | server (no help: no per-DB permissions) | Server cannot enforce database isolation |

## Standard Stack

### Core
| Library | Version | Purpose | Why Standard |
|---------|---------|---------|--------------|
| TypeDB server image | `typedb/typedb:3.16.0-rc1@sha256:48bfd0d2b1be8c516c566b5fc49033c8973495d1a6942b1bb4b93bb0fe4adae7` | Graph + HNSW cosine vectors | Only line with vector type; digest is the manifest-list digest, arm64 `7f85aa54…` / amd64 `ab8eafe9…` [VERIFIED: `docker buildx imagetools inspect`] |
| `typedb-driver` (PyPI) | `==3.16.0rc0` | Python client | Newest published driver; `pip index versions typedb-driver --pre` -> `typedb-driver (3.16.0rc0)` [VERIFIED: live]. Works against the rc1 server for everything tested. `uv add "typedb-driver==3.16.0rc0"` accepts the pre-release pin directly [VERIFIED: live in scratch uv project] |
| Python | 3.14 (dev), `requires-python = ">=3.11,<3.15"` | Runtime | `uv init` defaults to `>=3.14`; change to the Hermes-compatible range per STACK.md. `uv lock` resolved with that range [VERIFIED: live: "Resolved 10 packages"] |
| `uv` | 0.13.15 (installed) | Env, lock, run | `uv init --package --build-backend uv` produces `src/typedb_brain/__init__.py` layout and `uv_build` backend [VERIFIED: live] |

### Supporting
| Library | Version | Purpose | When to Use |
|---------|---------|---------|-------------|
| `pytest` | `==9.2.0` | Test runner | All tests. `pip index versions pytest --pre` -> 9.2.0 [VERIFIED: live] |
| `ruff` | `==0.17.7` | Lint/format | All code. `pip index versions ruff` -> 0.17.7 [VERIFIED: live] |
| stdlib `tomllib`, `importlib.metadata`, `uuid`, `threading`, `struct` | Python 3.11+ | Read `versions.toml`, driver version, test DB names, concurrency tests, float32 comparison | No extra dependencies needed |

### Alternatives Considered
| Instead of | Could Use | Tradeoff |
|------------|-----------|----------|
| tiny stdlib `.env` reader in `conftest.py` | `python-dotenv` / `pytest-dotenv` | Extra dependency for ten lines. `uv run --env-file <file> pytest` also works [VERIFIED: live with a scratch env file]; use that as the documented command and keep a stdlib fallback in conftest for IDE runs |
| `docker-compose.yml` healthcheck via bash `/dev/tcp` | `curl`/`wget` healthcheck | Neither binary exists in the image [VERIFIED: `which curl wget nc bash` printed only `/usr/bin/bash`] |
| testcontainers | Compose server | Locked out by CONTEXT.md |

**Installation (inside the repo, run by the executor, not by me):**
```bash
uv init --package --python 3.14 --name typedb-brain --build-backend uv .   # then set requires-python = ">=3.11,<3.15"
uv add "typedb-driver==3.16.0rc0"
uv add --dev "pytest==9.2.0" "ruff==0.17.7"
```
Note: `uv init` copies author name/email from git config into `pyproject.toml`; review before committing.

**Version verification:** `typedb-driver` 3.16.0rc0 (GitHub release `TypeDB Driver 3.16.0-rc0`, published 2026-11-27; PyPI import timestamp 2026-11-16 in the legitimacy seam is the first-release date of the project line, not this version), pytest 9.2.0, ruff 0.17.7 (published 2026-12-10) [VERIFIED: `gh release list`, `pip index versions`, legitimacy seam].

## Package Legitimacy Audit

Run via `gsd_run query package-legitimacy check --ecosystem pypi typedb-driver pytest ruff`.

| Package | Registry | Age | Downloads | Source Repo | Verdict | Disposition |
|---------|----------|-----|-----------|-------------|---------|-------------|
| typedb-driver | PyPI | project since 2020s, latest release 2026-11 | unknown (seam could not read) | github.com/typedb/typedb-driver | SUS (reasons: `too-new`, `unknown-downloads`) | Flagged: planner must add `checkpoint:human-verify` before install |
| pytest | PyPI | 15+ yrs | unknown (seam could not read) | github.com/pytest-dev/pytest | SUS (reason: `unknown-downloads`) | Flagged: same checkpoint |
| ruff | PyPI | 3+ yrs, latest release 2026-12-10 | unknown (seam could not read) | docs.astral.sh/ruff | SUS (reasons: `too-new`, `unknown-downloads`) | Flagged: same checkpoint |

**Packages removed due to SLOP verdict:** none.
**Packages flagged as suspicious (SUS):** `typedb-driver`, `pytest`, `ruff`. `typedb-driver` [WARNING: flagged as suspicious — verify before using.], `pytest` [WARNING: flagged as suspicious — verify before using.], `ruff` [WARNING: flagged as suspicious — verify before using.]

Honest reading of the verdicts: the seam returned SUS only because its download-count source returned `null` and because the latest release of two packages is a few days old. None of these are slopsquat signals: all three have a real source repository, `typedb-driver` is named in TypeDB's own driver release notes and docs (Context7 `/typedb/typedb-driver`, cited in STACK.md), and I already installed `typedb-driver==3.16.0rc0` and `pytest==9.2.0` from PyPI in the scratch venvs this session. The planner still has to honour the protocol: one `checkpoint:human-verify` task ("confirm `uv.lock` resolves exactly `typedb-driver==3.16.0rc0`, `pytest==9.2.0`, `ruff==0.17.7` from PyPI") before the first `uv add` is run in the repo. The only transitive dependency of the driver is `parse==1.18.0` [VERIFIED: live `uv add` output].

## Architecture Patterns

### System Architecture Diagram

```
 developer
    |
    |  scripts/brain-up  (one command)
    v
 docker compose up -d --wait  --------------------------->  container hermes-brain-typedb
    |                                                          image typedb/typedb:3.16.0-rc1@sha256:48bf...
    |  (healthcheck: bash /dev/tcp -> GET /health == 204)      127.0.0.1:1760 -> 1729 (gRPC)
    |                                                          127.0.0.1:1761 -> 8000 (HTTP)
    |                                                          volume hermes-brain-typedb-data -> /var/lib/typedb/data
    v
 typedb_brain.infra.provision  (idempotent)
    |-- try admin/"password"  --ok--> update_password(ADMIN_PW from .env)
    |-- login admin/ADMIN_PW --> users.create("brain", PW) or update_password (sync)
    '-- login brain/PW --> server_version() == versions.toml ?  (pins.check)

 pytest (-m integration)           .env (gitignored): TYPEDB_BRAIN_ADDRESS/_USERNAME/_PASSWORD/_ADMIN_PASSWORD
    |                                        |
    v                                        v
 conftest: session driver (brain user) --> 127.0.0.1:1760
    |-- fixture scratch_db: create "test_<uuid4().hex>" (guard: name must start "test_")
    |       define schema -> run test -> delete db
    '-- session start: delete stale "test_*" DBs only (never "hermes_memory_*")

 tests/integration/*  -> assert driver facts  -> docs/driver-facts.md (committed outcome record)
 tests/unit/*         -> versions.toml vs docker-compose.yml consistency, pin-mismatch logic (no Docker)
```

### Recommended Project Structure
```
docker-compose.yml            # one service, one named volume, image pinned by tag+digest
versions.toml                 # single source of pins
.env.example                  # committed names only
.gitignore                    # .env, .venv, __pycache__, .pytest_cache
pyproject.toml, uv.lock
scripts/brain-up              # compose up --wait + provision (thin shell wrapper)
docs/driver-facts.md          # committed outcome record (Phases 2-3 rely on it)
src/typedb_brain/
  __init__.py
  infra/
    __init__.py
    pins.py                   # load versions.toml, check(driver_version, server_version) -> raises PinMismatch
    provision.py              # idempotent admin rotation + brain user
    settings.py               # reads TYPEDB_BRAIN_* from env (and .env fallback)
  core/                       # empty package marker only; Phase 2 fills it
tests/
  conftest.py                 # env loading, session driver, scratch_db fixture, stale test_* sweep
  unit/test_pins.py           # no Docker: compose image == versions.toml; PinMismatch raised on mismatch
  integration/
    test_server_pin_smoke.py  # live server+driver version vs versions.toml (fails, never skips)
    test_users_and_ports.py   # default admin/password rejected; brain accepted; brain not admin
    test_bound_params.py      # round trip incl. NUL/surrogate behaviour
    test_vectors.py           # insert, search, read-back, threshold literal, dimension/norm errors
    test_concurrency.py       # readers + writer, conflict semantics
    test_negation_shapes.py   # not{} shapes at 300 links; #8061 canary (strict xfail)
```

### Pattern 1: Compose file (tested draft)
**What:** One service, loopback-only ports, named volume, healthcheck usable by `--wait`.
**When to use:** The committed `docker-compose.yml` at repo root.
**Example:**
```yaml
# Draft validated this session with ports 17771/17772 and a "-draft" suffix; the committed file uses the real names.
name: hermes-brain
services:
  typedb:
    image: typedb/typedb:3.16.0-rc1@sha256:48bfd0d2b1be8c516c566b5fc49033c8973495d1a6942b1bb4b93bb0fe4adae7
    container_name: hermes-brain-typedb
    restart: unless-stopped
    ports:
      - "127.0.0.1:1760:1729"
      - "127.0.0.1:1761:8000"
    volumes:
      - hermes-brain-typedb-data:/var/lib/typedb/data
    command:   # appended to the image ENTRYPOINT; accepted by rc1 (container reached "Ready!")
      - --diagnostics.reporting.metrics=false
      - --diagnostics.reporting.errors=false
    healthcheck:
      test: ["CMD", "bash", "-c", "exec 3<>/dev/tcp/127.0.0.1/8000 && printf 'GET /health HTTP/1.0\\r\\n\\r\\n' >&3 && head -n1 <&3 | grep -q 204"]
      interval: 5s
      timeout: 3s
      retries: 12
      start_period: 5s
volumes:
  hermes-brain-typedb-data:
    name: hermes-brain-typedb-data
```
Facts behind it: image ENTRYPOINT is `/opt/typedb-server-linux-arm64/typedb server --storage.data-directory=/var/lib/typedb/data`, exposed ports `1729/tcp` and `8000/tcp`, `Volumes: /var/lib/typedb/data/` [VERIFIED: `docker image inspect`]; `GET /health` returns `204`, unknown paths return `404`, `GET /v1/version` returns `{"distribution":"TypeDB CE","version":"3.16.0-rc1"}` unauthenticated [VERIFIED: live curl]; `docker compose up -d --wait` reached `Healthy` in about 5 s and the log line `Ready!` appeared [VERIFIED: live]; `docker compose down` followed by `up` preserved the `brain` user and a database with data [VERIFIED: live: `['survives']` after down/up]; the diagnostics flags exist in `typedb server --help` and the container still reached `Ready!` with them [VERIFIED: live]. Whether those flags actually stop outbound telemetry was not measured [ASSUMED]. `docker kill` does **not** trigger `unless-stopped` restart (Docker treats it as a manual stop), and `kill -9 1` inside the container is ignored by PID 1, so the restart-after-crash behaviour was not exercised [VERIFIED: live: `restarts=0` and `Exited (137)` after `docker kill`].

The CONTEXT decision says readiness = log line `Ready!`. Keep that as the human-visible signal, but gate `--wait` on the healthcheck above (a log line is not something compose can wait on). In the provisioning script additionally retry the driver connect for up to ~30 s.

### Pattern 2: Idempotent provisioning (tested draft)
**What:** First start rotates `admin`, creates `brain`; later runs resync passwords and never fail on an existing user.
```python
# Source: live spike against rc1; API names from typedb.driver (d.users.create/get/all, User.update_password)
from typedb.driver import TypeDB, Credentials, DriverOptions, DriverTlsConfig

def connect(addr, user, pw):
    opts = DriverOptions(DriverTlsConfig.disabled(), request_timeout_millis=5000)
    try:
        return TypeDB.driver(addr, Credentials(user, pw), opts)
    except Exception:
        return None

def provision(addr, admin_pw, brain_pw):
    d = connect(addr, "admin", "password")
    if d is not None:                              # fresh volume: default credentials still valid
        d.users.get("admin").update_password(admin_pw)
        d.close()                                  # the old driver is unusable after rotation
    d = connect(addr, "admin", admin_pw)
    if d is None:
        raise SystemExit("admin login failed: wrong ADMIN password for this volume")
    if "brain" in [u.name for u in d.users.all()]:
        d.users.get("brain").update_password(brain_pw)
    else:
        d.users.create("brain", brain_pw)
    d.close()
```
Verified outcomes: first run printed `default admin pw accepted -> rotating`, `created brain`, `brain login ok; server: TypeDB CE 3.16.0-rc1`; second run printed `brain exists -> pw synced`; after `down`/`up` again `brain exists -> pw synced` [VERIFIED: live]. Rejected afterwards: `admin`/`password` -> `[CXN16] Connection Error: Invalid credential supplied.` [VERIFIED: live].

### Pattern 3: Threshold as a validated literal; everything else bound
```python
import math

def threshold_literal(x: float) -> str:
    x = float(x)
    if not math.isfinite(x) or not -1.0 <= x <= 1.0:
        raise ValueError(f"cosine threshold must be finite and within [-1, 1], got {x!r}")
    return repr(x)          # repr gives '1e-05', '0.5', '-0.0': all accepted by the TypeQL parser (see facts table)

SEARCH = (
    'given $q: vector({dim}, "float32"); '
    "match let $e, $s in cosine_similarity_search(embedding, $q, {thr}); "
    "$n isa note, has embedding $e, has note_id $i; select $i, $s; sort $s desc; limit {limit};"
)
# dim, thr and limit are validated integers/floats formatted by Python; the query vector and all text are given_rows.
```
The range clamp to [-1, 1] is a recommendation, not a server rule: the server accepted `1.5`, `-2.0` and `1e+300` and just returned nothing or everything [VERIFIED: live]. `limit $l` with a bound variable is a syntax error (`expected integer_literal`) [VERIFIED: live], so `limit` is a Python-validated `int` literal.

### Pattern 4: Query-shape regression tests (what decides Phase 2/3 query shape)
Seed `L` notes superseded by `L` newer notes (`L` = 300), commit, `time.sleep(1.5)` (the statistics update interval cited in #8061 is 50 ms, so 1.5 s is a safe margin), then compare the returned id set against the set computed in Python. Run three shapes: plain exclusion, RECL-03 nested exclusion, and the same through schema functions (`is_approved($n)`, `is_recallable($n)`). Details and results in the facts table.

### Anti-Patterns to Avoid
- **Running the #8063 shape on the brain server.** One read query exits the server process with code 1 and drops every connection (see Pitfall 2). Document the shape in `docs/driver-facts.md`; do not execute it in the suite.
- **`pytest.skip` when the server is unreachable.** The success criterion is "fails loudly". Integration tests must error out with a clear message, not skip.
- **Using the admin user in tests.** Tests connect as `brain` only, so the suite also proves the dedicated user is sufficient.
- **`filterwarnings = error` in pytest config.** The driver emits a `SyntaxWarning` at first compile on Python 3.14 (`typedb/common/promise.py:32: SyntaxWarning: "\ " is an invalid escape sequence`) [VERIFIED: live]; it is harmless but would break an error-on-warning config.

## Don't Hand-Roll

| Problem | Don't Build | Use Instead | Why |
|---------|-------------|-------------|-----|
| Escaping conversation text for TypeQL | `escape()` helper | `given $c: string; ... == $c` + `given_rows` | Round-trips quotes, backslashes, `;`, backticks, `$x isa note`, newlines, U+2028/2029, emoji byte-exact (13 payloads verified). Hand escaping is only a backstop |
| Binding the similarity threshold | Attempt to bind it | validated float literal (`repr(float(x))`) | Server grammar requires a numeric literal (REP257). Validate with `math.isfinite` and a range check |
| Binding `limit` | f-string of untrusted value | validated `int` literal | `limit $l` does not parse |
| Waiting for readiness | custom sleep loops | compose `--wait` + healthcheck, then bounded connect retry | Healthcheck gives a deterministic gate |
| Reading the driver version | parsing `pip` output | `importlib.metadata.version("typedb-driver")` | `typedb.driver` has no version attribute |
| Server version | docker exec / log scraping | `driver.server_version()` (`.distribution`, `.version`) or `GET /v1/version` | Both verified live |
| Password rotation across drivers | reusing a pre-rotation driver | open a fresh driver after `update_password` | The pre-rotation admin driver failed with `Invalid credential supplied` immediately after rotation |
| Per-database access control | trying to emulate it with TypeDB users | code-level prefix guards in fixtures | CE rc1 has none (see User/permission model) |

**Key insight:** every dangerous value path in this phase has a server-enforced shape (bound parameter, numeric literal, int literal). The only unenforced one is *text content with a NUL*, which the driver truncates silently. That is the one place a hand-written guard is required.

## Verified Driver Facts (settled by live runs; copy into `docs/driver-facts.md`, each row backed by a named test)

| # | Fact | Evidence (verbatim) | Consequence for Phases 2-3 |
|---|------|---------------------|----------------------------|
| F1 | Strings bind byte-exact through `given_rows` for: plain, `quote " inside`, `back\slash and \" combo`, trailing backslash, `line1\nline2\r\n\ttab`, `injection"; insert $x isa note, has note_id "pwn"; #`, `unicode äöü 日本語 😀`, `$var {braces} ; semi \`tick\``, `$x isa note`, U+2028/2029, empty string, single space | 12 of 14 payloads printed `OK`; query used `given $i: string, $c: string; insert $n isa note, has note_id == $i, has content == $c;` | `given_rows` is the only path for text |
| F2 | **NUL is silently truncated** | payload `'null\x00byte'` -> `9 -> MISMATCH 'null'` | Reject or strip `\x00` before binding. A NUL inside a `@key` value could make two distinct keys equal. Needs a decision, see Open Questions |
| F3 | A lone surrogate raises in the driver | payload `'lone \ud800 surrogate?'` -> `ERR in method 'concept_new_string', argument 1 of type 'char const *'` | Validate with `s.encode("utf-8")` at the boundary |
| F4 | Vector query parameter binds; `float` list for `vector(N,"float32")` | `given $q: vector(4,"float32"); match let $e,$s in cosine_similarity_search(embedding,$q,0.5); ...` returned `[{'i': 'a', 's': 0.9999999999019027}, {'i': 'b', 's': 0.9938837487485939}]` | Identical vector scores `0.9999999999019027`, not `1.0`; a threshold of `1.0` returns nothing; assert with tolerance |
| F5 | **Threshold cannot be bound** (`given $t: double`; undeclared `$t`; `let $t = 0.5`; `nan`; `inf`) | `[REP257] Invalid cosine_similarity_search usage (third argument must be a numeric literal threshold). Expected: let $attribute, $similarity in cosine_similarity_search(<attribute type>, <vector literal>, <threshold>).` | Use a validated float literal; **settles Open Question 1** |
| F6 | Any finite Python float repr is accepted as the literal | thresholds `0.5`, `1e-05`, `5e-324`, `0.0`, `-0.0`, `1.0`, `1.5`, `-2.0`, `1e+300`, `0.30000000000000004`, `0.3333333333333333` all ran; `inf` -> REP257; `-inf` -> `[TQL03] ... expected integer_literal, decimal_literal, or double_literal`; `nan` -> REP257. Integer literal `0` also works; `1e-1` works | `repr(float(x))` + `math.isfinite`; optionally clamp to [-1, 1] |
| F7 | Threshold is a floor, search returns all rows at or above it (no k) | `thr 0.5 -> a, b`; `thr 0.0 -> a, b, c`; `thr -2.0 -> a, b, c, d` | Always pair with a Python-validated `limit` |
| F8 | `limit $l` (bound) is a syntax error | `[TQL03] ... expected integer_literal` | `limit` is a validated int literal |
| F9 | Vector read-back is exact float32 | 768-dim round trip: `exact float32 round trip: True max abs diff 3.7068644404003592e-09`; `back` is `list` of `float`; `Attribute.get_value()` and `get_vector()` both exist | Compare read-back with `struct.unpack('f', struct.pack('f', x))`, not with the original double |
| F10 | Invalid vectors are rejected server-side | NaN/inf insert: `[DVL23] Attribute type 'embedding' received a vector containing a non-finite element (NaN or infinity)`; NaN query: `[COR33] Vector search query vector is invalid: it contains a non-finite element`; zero query vector: `[COR33] ... it has zero norm`; wrong dimension: `[GVN7] The provided value 'vector([1, 0], "float32")' has type 'vector(2, "float32")' and could not be decoded as the value type 'vector(4, "float32")'` | Recall must treat an all-zero embedding as an error to catch, not a "no result" |
| F11 | A function may wrap the search if the **vector** is a function parameter and the threshold is a literal inside the body | `define fun sim_notes($v: vector(4, "float32")) -> { note, double }: match let $e, $s in cosine_similarity_search(embedding, $v, 0.5); ...` -> `ok`; call returned 7 rows. A `$t: double` parameter was already rejected (REP257) | Corrects ARCHITECTURE finding 3 ("cannot be wrapped in a function"): only the threshold must be literal. A function fixes one threshold, so a calibrated per-model threshold can live in schema, or the query is composed in Python |
| F12 | `not {}` plain shape, 30 to 300 supersession links, t = 0 / 1.5 / 6 s after commit | `L=300 N=640 t=6.0 {'inline-not': 'OK', 'fn-param': 'OK'}` (and every smaller L, every wait) | The simple exclusion is safe on rc1 at 300 links |
| F13 | RECL-03 shape (exclude `$n` only if its newer note is recallable, via `not { supersession (older: $n, newer: $m); { $m isa project_fact; } or { review (note: $m) has decision "accepted"; }; }`) at 30..300 links, t = 0 and 1.5 s | `L=300 t=1.5: {'A not-superseded': 'OK', 'C not{super+or}': 'OK', 'E positive-or recall': 'OK', 'py-set': 'OK', 'pairs': 300}` | Correct and no duplicate rows at 300. The Python set-logic fallback also gave the right set |
| F14 | Nested schema functions work, including a function call inside `not {}` | `define fun is_recallable($n: note) -> { note }: match let $a in is_approved($n); not { supersession (older: $n, newer: $m); let $b in is_approved($m); }; not { review (note: $n) has decision "rejected"; }; return { $n };` -> `ok`; result `[pf_new, pf_plain, up_acc]` as hand-derived. At L = 30, 100, 200, 300 (t = 0 and 1.5 s) `search+is_recallable` and the inline join both returned the exact expected set | **Settles Open Question "nested policy function body"**: shape works. Re-run as a regression test on every RC bump |
| F15 | #8061 reproduces on rc1 with the issue's own shape | 63: `[['t2-gap'], ['t2-gap']]`; 64 same; 65, 100, 127, 128, 200: `[['t2-gap'], []]` (second entry after 1 s wait) | Wrong empty result, no error. Keep as strict xfail canary |
| F16 | #8063 **crashes the server** on rc1 | At 100 emissions, 1 s after commit: `The connection has been closed unexpectedly` and `docker ps` -> `Exited (1)`; log: `panic.location="executor/read/immediate_executor.rs:318:51"`, `index out of bounds: the len is 0 but the index is 0` | Never run on the brain server. A single bad recall query can take memory down for every project until `restart: unless-stopped` brings it back |
| F17 | Concurrency: 8 reader threads + 1 writer thread on **one shared Driver** | `8 readers+1 writer shared driver: 0.1s counts={'r': 240, 'w': 30} errs=[]`; `notes 530` | One shared driver per provider instance is safe for this workload (one transaction per operation, context-managed). Undocumented upstream, so keep it as a regression test |
| F18 | Concurrent writers: same-key `put` | `{1: 'committed', 0: "ERR [STC2] Commit in database 'conc' failed with isolation conflict: Transaction uses a lock held by a concurrent commit. ..."}`; resulting concept count `1`. Four writers with retry-on-`STC2`: `{2: 'ok after 1', 1: 'ok after 2', 0: 'ok after 2', 3: 'ok after 2'}`, count `1` | Loser fails **at commit** with `[STC2]` (retryable); `put` stays idempotent. Writer wrapper: catch `STC2`, retry with backoff |
| F19 | Concurrent writers: duplicate `@key` insert | When key already committed: both `[CNT9] Constraint '@unique' has been violated ... key constraint violation`. In a race on a fresh key: one commits, other gets `STC2` | Key violations are not retryable; `STC2` is |
| F20 | Concurrent writers: disjoint inserts both commit; concurrent `update` of the same attribute on one note conflicts | `{1: 'committed', 0: 'committed'}`; `update ... last_used_at`: `{1: 'committed', 0: "ERR [STC2] ..."}` | `last_used_at` touches from two writers on the same note will conflict: coalesce through one writer |
| F21 | `databases.create()` on an existing name returns `None` (no error); `delete()` on a missing name raises `[SRV3] Database '<name>' not found.` | `create duplicate -> None`; `delete missing ERR [SRV3] ...` | "Created only by `brain init`" cannot rely on create failing; check `contains` first. Fixtures use unique names so it does not matter there |
| F22 | `test_<uuid>` names with hyphens are legal; create + schema about 70 ms, delete about 8 ms | `create hyphen uuid db test_491e9841-ac92-4724-95ab-fa2d81afb7b7 -> None`; `create+schema 77 ms, delete 9 ms` | Per-test throwaway databases are cheap; prefer `test_` + `uuid4().hex` anyway |
| F23 | Hung server: driver with `request_timeout_millis=2000` | new driver: failed after `2.0 s`; existing driver call: `4.01 s` (one retry); after `docker unpause` the same driver worked again. Refused port: fails in `0.0 s` | Phase 4 circuit-breaker budgets: a hung call costs about 2x the request timeout |
| F24 | `driver.server_version()` -> `ServerVersion('TypeDB CE 3.16.0-rc1')` with `.distribution == 'TypeDB CE'`, `.version == '3.16.0-rc1'` | live | Smoke test compares both fields |

## User/Permission Model on rc1 CE (answers the flagged research topic)

[VERIFIED: live spike against rc1; cross-checked in rc1 source checkout `user/permission_manager.rs`]

- Default: user `admin`, password `password`. `Driver.users` has `all, contains, create, get, get_current`; a `User` has `name, update_password, delete`.
- Source of truth (`user/permission_manager.rs`, read this session): `exec_user_get_permitted` -> `accessor == DEFAULT_USER_NAME || accessor == subject`; `exec_user_all_permitted` and `exec_user_create_permitted` -> `accessor == DEFAULT_USER_NAME`; `exec_user_update_permitted` and `exec_user_delete_allowed` -> `accessor == DEFAULT_USER_NAME || accessor == subject`.
- Live results for non-admin `brain`: create database `None` (works), schema transaction `ok`, list databases works, `users.all()` -> `[SRV2] The user is not permitted to execute the operation.`, `users.create` -> same error, `users.get("admin")` -> same error, `users.get("brain").name` works (self), update own password works, **deletes `admin_db` created by admin: `None` (works)**.
- Consequences: (1) no per-database permissions exist, so "dedicated user" = credential separation from admin only; (2) the plugin user can drop any database, which is why test fixtures need a hard `test_` prefix guard and why ISOL-01's "plugin never creates databases" must be enforced in code; (3) rotating a user's own password is allowed, so no admin is needed to rotate `brain` later.
- Password rotation invalidates the old session: a driver opened before `update_password("admin", ...)` raised `[CXN16] Invalid credential supplied` on its next call. Always open a fresh driver after rotation.
- Lockout recovery path: the server has an optional local admin endpoint (`--server.admin.enabled`, `--server.admin.socket-path`; default `admin: enabled: false` in `server/config.yml`) and the image ships `typedb admin` with `user reset-password <username> [<new-password>]` [CITED: rc1 source checkout `admin/client/commands/users.rs`, `server/config.yml`; `typedb admin --help` printed live]. I did not run it. If `.env` is lost while the volume persists, this is the non-destructive route; otherwise the volume must be wiped [ASSUMED for the end-to-end procedure].
- Username limit: rc1 added a 255-byte username limit (from ARCHITECTURE.md summary of release notes) [ASSUMED, not re-checked].

## Common Pitfalls

### Pitfall 1: NUL truncation looks like success
**What goes wrong:** content `'null\x00byte'` is stored as `'null'`; a key with a NUL could collide with a shorter key.
**Why it happens:** the SWIG binding passes a C `char const *`.
**How to avoid:** one boundary helper (`assert_bindable(text)`) that raises on `"\x00"` and on strings that fail `.encode("utf-8")`; a unit test (no Docker) plus the integration round-trip asserting the documented behaviour.
**Warning signs:** a round-trip test that "passes" because the expected string was already NUL-free.

### Pitfall 2: #8063 kills the server from a read query
**What goes wrong:** a negated pattern spanning 64 to 127 instances after the statistics update panics the Rust process (exit 1); every driver connection drops.
**Why it happens:** upstream executor bug (`executor/read/immediate_executor.rs:318`). Open issue, no fix in rc1.
**How to avoid:** keep exclusion shapes to those in F12-F14; test only those; document the crashing shape textually. `restart: unless-stopped` brings the server back, but only after the process exits.
**Warning signs:** `The connection has been closed unexpectedly`; container `Exited (1)`.

### Pitfall 3: #8061 returns wrong empty results with no error
**What goes wrong:** a query that passes immediately after loading data returns nothing about 1 s later at 65+ instances.
**How to avoid:** every shape test sleeps >= 1.5 s after the commit, then re-queries; the canary keeps the upstream status visible. When the canary starts passing (XPASS), a strict xfail fails the suite, which is the signal to re-evaluate.
**Warning signs:** a smoke test that runs only straight after insert.

### Pitfall 4: Over-trusting the "dedicated user" as isolation
**What goes wrong:** assuming the `brain` user cannot touch other databases. It can create, alter and delete any database.
**How to avoid:** prefix guard in the fixture (`assert name.startswith("test_")` before create and before delete); stale sweep deletes only names matching `^test_`; never pass a user-supplied name to `delete`.

### Pitfall 5: Pre-rotation driver reuse
**What goes wrong:** provisioning keeps using the first admin driver after rotating the password and fails with `Invalid credential supplied`.
**How to avoid:** close and reopen (Pattern 2).

### Pitfall 6: Silent `databases.create` on existing names
**What goes wrong:** a typo or a repeated init silently "succeeds" on an existing database.
**How to avoid:** `contains` before `create`; ISOL-01 logic in Phase 2 must not rely on the exception.

### Pitfall 7: `typedb_driver.__version__` and the module name
**What goes wrong:** the smoke test raises `AttributeError` or `ImportError` (`typedb_driver` is not importable; the module is `typedb.driver`).
**How to avoid:** `importlib.metadata.version("typedb-driver")`.

### Pitfall 8: Healthcheck with tools the image does not have
**What goes wrong:** `curl`/`wget` healthcheck leaves the container `unhealthy` forever and `--wait` times out.
**How to avoid:** use the bash `/dev/tcp` check from Pattern 1.

### Pitfall 9: Telemetry on by default
**What goes wrong:** `server/config.yml` defaults `diagnostics.reporting.metrics: true` and `errors: true` (sentry is a dependency in the source tree). A memory server should not report by default.
**How to avoid:** the two `--diagnostics.reporting.*=false` flags in the compose `command`. That the flags suppress outbound traffic is unmeasured [ASSUMED].

### Pitfall 10: Cold-plan latency on function-based recall shape (observation)
`search+is_recallable` took `1899ms` at L=100, t=0 (first call after load) and `22 ms` afterwards, `5 ms` to `92 ms` at other sizes; the inline join stayed at `3 ms` to `17 ms` [VERIFIED: live, single run]. Not a Phase 1 blocker, but Phase 3's latency budget (1.5 s deadline) should measure the first query after a schema/data change.

### Pitfall 11: Python 3.14 SyntaxWarning from the driver
See Anti-Patterns. Do not use `-W error` or `filterwarnings = error`.

### Pitfall 12: `.env` handling
The default password path is `.env` in the repo root. It must be gitignored before the first commit that could contain it, created with mode `0600`, and `.env.example` must hold names only. The provisioning script should generate passwords with `secrets.token_urlsafe(32)` if absent, never print them, and never log driver exception text that could echo credentials.

## Code Examples

### `versions.toml` and the pin module
```toml
# versions.toml: the one place pins live
[server]
image = "typedb/typedb:3.16.0-rc1"
digest = "sha256:48bfd0d2b1be8c516c566b5fc49033c8973495d1a6942b1bb4b93bb0fe4adae7"
distribution = "TypeDB CE"
version = "3.16.0-rc1"

[driver]
distribution = "typedb-driver"
version = "3.16.0rc0"
```
```python
# src/typedb_brain/infra/pins.py
import tomllib
from importlib.metadata import version as dist_version
from pathlib import Path

class PinMismatch(RuntimeError): ...

def load(path: Path) -> dict:
    return tomllib.loads(path.read_text())

def check(pins: dict, *, driver_version: str, server_distribution: str, server_version: str) -> None:
    problems = []
    if driver_version != pins["driver"]["version"]:
        problems.append(f"driver {driver_version!r} != pinned {pins['driver']['version']!r}")
    if server_distribution != pins["server"]["distribution"]:
        problems.append(f"server distribution {server_distribution!r} != {pins['server']['distribution']!r}")
    if server_version != pins["server"]["version"]:
        problems.append(f"server {server_version!r} != pinned {pins['server']['version']!r}")
    if problems:
        raise PinMismatch("; ".join(problems))      # fails loudly; never a skip

# live use:  sv = driver.server_version();  check(pins, driver_version=dist_version("typedb-driver"),
#                                                  server_distribution=sv.distribution, server_version=sv.version)
```
A Docker-free unit test must (a) call `check` with a wrong server version and with a wrong driver version and assert `PinMismatch`, and (b) assert that the `image:` line of `docker-compose.yml` equals `f"{server.image}@{server.digest}"` so the pin file and compose file cannot drift. Optionally also assert `uv.lock` contains `typedb-driver` `version = "3.16.0rc0"`.

### Test DB fixture with prefix guard
```python
# tests/conftest.py (sketch)
import uuid, pytest
from typedb.driver import TypeDB, Credentials, DriverOptions, DriverTlsConfig, TransactionType

PREFIX = "test_"

@pytest.fixture(scope="session")
def driver(settings):                      # settings from TYPEDB_BRAIN_* env
    d = TypeDB.driver(settings.address, Credentials(settings.user, settings.password),
                      DriverOptions(DriverTlsConfig.disabled(), request_timeout_millis=20_000))
    for db in d.databases.all():           # sweep residue of crashed runs, prefix only
        if db.name.startswith(PREFIX):
            db.delete()
    yield d
    d.close()

@pytest.fixture
def scratch_db(driver):
    name = PREFIX + uuid.uuid4().hex
    assert name.startswith(PREFIX) and not name.startswith("hermes_memory_")
    driver.databases.create(name)
    try:
        yield name
    finally:
        if driver.databases.contains(name):
            driver.databases.get(name).delete()

def define(driver, db, schema):
    with driver.transaction(db, TransactionType.SCHEMA) as tx:
        tx.query(schema).resolve()
        tx.commit()
```
The connect failure message for an unreachable server should say "start it with `scripts/brain-up`" and the test errors (not skips).

### Round-trip test (bound text)
```python
PAYLOADS = ["plain", 'quote " inside', "back\\slash and \\\" combo", "trailing backslash \\",
            "line1\nline2\r\n\ttab", 'injection"; insert $x isa note, has note_id "pwn"; #',
            "unicode äöü 日本語 😀", "$var {braces} ; semi `tick`", "$x isa note",
            "sep\u2028line\u2029para", "", " "]

def test_bound_text_roundtrip(driver, scratch_db, note_schema):
    ...  # insert with given $i: string, $c: string; read back with given $i: string; assert got == payload
    # plus: no row with note_id "pwn" exists for the injection payload

def test_nul_is_truncated_by_driver_so_boundary_must_reject(...):
    # documents F2: stored value == "null" for "null\x00byte"; boundary helper raises ValueError
def test_lone_surrogate_rejected(...):   # F3
```

### Threshold test
```python
def test_threshold_cannot_be_bound(driver, scratch_db, vec_schema):
    q = 'given $q: vector(4,"float32"), $t: double; match let $e,$s in cosine_similarity_search(embedding,$q,$t); ...'
    with pytest.raises(Exception, match="REP257"):          # fails loudly if a later RC allows binding
        run_read(driver, scratch_db, q, [{"q": [1.0, 0, 0, 0], "t": 0.5}])

@pytest.mark.parametrize("x", [0.5, 1e-05, 5e-324, -0.0, 1.0, -2.0])
def test_threshold_literal_forms_parse(...): ...            # repr(float(x)) accepted
@pytest.mark.parametrize("x", [float("nan"), float("inf"), float("-inf")])
def test_threshold_literal_rejects_non_finite(...): ...     # threshold_literal raises ValueError
```

### Negation shape test skeleton
```python
@pytest.mark.parametrize("links", [64, 100, 200, 300])
def test_not_exclusion_shapes_after_stats_wait(driver, scratch_db, links):
    seed(links)                    # `links` olds superseded by `links` newers (half project_fact, quarter accepted prefs)
    time.sleep(1.5)                # >= 1 s per CONTEXT; stats update interval is 50 ms per #8061
    assert ids(query_plain_not) == expected_plain
    assert ids(query_recl03_not) == expected_recl03
    assert ids(query_via_functions) == expected_recl03
    assert len(got) == len(set(got))   # no duplicates (#8062/#8065 family)

@pytest.mark.xfail(strict=True, reason="typedb/typedb#8061 open on rc1")
def test_8061_canary_two_relation_negation_65_instances(driver, scratch_db): ...
```
The #8061 canary query used in the spike: `match $t isa technique, has name $n; not { coverage (technique: $t, source: $s); emission (source: $s); }; select $n;` with 65 `emission` instances on one source. It returned `[]` instead of `['t2-gap']` after 1 s, and did not crash at 65, 100, 127, 128 or 200 [VERIFIED: live]. The #8063 variant that adds `$a isa actor; usage (user: $a, used: $t);` before the negation is the crashing one; do not include it.

### Concurrency test skeleton
```python
def test_readers_and_one_writer_share_driver(driver, scratch_db, vec_schema_with_500_notes):
    # 8 reader threads x 30 searches (assert 10 rows each), 1 writer thread x 30 inserts, all on `driver`
    # assert errors == [] and final note count == 500 + 30
def test_conflicting_commit_is_retryable_stc2(...):  # two txs `put` same concept; one commits, other error contains "STC2"; after retry count == 1
```
Plain `threading.Thread` is fine in tests; Phase 4's Hermes code must use `spawn_context_thread` (STACK.md).

## State of the Art

| Old Approach | Current Approach | When Changed | Impact |
|--------------|------------------|--------------|--------|
| Escape text into TypeQL strings | `given` stage + `given_rows` | TypeQL `given` introduced in server 3.12; driver `given_rows` PR #875 | Escaping is a backstop only; CLAUDE.md line is outdated |
| Stable driver 3.15.0 | `typedb-driver==3.16.0rc0` | 3.16.0-rc0 driver, "Support vector value type" | 3.15 cannot decode vectors |
| `typedb/typedb:3.15.0` | `3.16.0-rc1` (2026-12-09) | rc1 | Vector type and `cosine_similarity_search` exist only in this line (unmerged PR #8014, still OPEN as of 2026-12-08) |
| Admin-only mental model of "users" | admin vs non-admin, no per-DB permissions | rc1 source | See User/permission model |

**Deprecated/outdated:** the ARCHITECTURE.md statement "`cosine_similarity_search` cannot be wrapped in a function" (only the threshold must be literal; F11); the ARCHITECTURE.md statement "Driver has no bound parameters" (false; STACK.md's correction stands).

## Assumptions Log

| # | Claim | Section | Risk if Wrong |
|---|-------|---------|---------------|
| A1 | The two `--diagnostics.reporting.*=false` flags actually stop outbound telemetry | Pattern 1, Pitfall 9 | Low: server still works; privacy claim in README would be too strong. Not measured |
| A2 | `typedb admin ... user reset-password` via the admin socket works end to end for lockout recovery | User/permission model | Low-medium: if it does not, a lost `.env` forces a volume wipe. Not run |
| A3 | rc1 enforces a 255-byte username limit | User/permission model | Negligible: `brain` is 5 bytes |
| A4 | `restart: unless-stopped` restarts the container after the #8063 panic (exit code 1) | Pitfall 2 | Medium: if it does not, a crash leaves memory down until manual start. `docker kill` and `kill -9 1` could not exercise it |
| A5 | Recommended clamp of the threshold to [-1, 1] is desirable | Pattern 3 | Low: server accepts any finite number; this is a design choice |
| A6 | NUL should be **stripped** (vs rejected) at the boundary | F2, Open Question 2 | Medium: silent content change vs a hard error on rare input; needs the user's decision |
| A7 | All three SUS-flagged packages are legitimate | Package Legitimacy Audit | Low: seam reasons are `too-new`/`unknown-downloads`; human-verify checkpoint is still required by protocol |

## Open Questions (RESOLVED)

1. **Does the plan accept the weakened shape of "byte-exact including NUL"?**
   - What we know: NUL is truncated silently by the driver (F2); everything else is byte-exact.
   - What's unclear: success criterion 2 literally lists NUL among byte-exact round trips.
   - Recommendation: record in `docs/driver-facts.md` that NUL is not bindable; the boundary helper strips NUL from free text (`content`) and rejects it in identifiers/keys; the suite asserts truncation (so an upstream fix shows up) and asserts the helper's behaviour. Needs the user's confirmation (strip vs reject).
   - **RESOLVED:** 01-CONTEXT.md, Decided autonomously [Safety] NUL — strip from free text, reject in @key values, tests pin truncation. ROADMAP criterion 2 amended.

2. **Where does `brain-up` live and does it write `.env`?**
   - What we know: CONTEXT fixes `.env` + `.env.example` and "init script rotates the default admin password on first start".
   - What's unclear: whether the script may generate passwords and create `.env` itself.
   - Recommendation: yes, generate with `secrets.token_urlsafe(32)`, write `.env` with mode `0600` only if missing, never echo values.
   - **RESOLVED:** 01-CONTEXT.md, Decided autonomously [Credentials] Who creates .env — as recommended.

3. **Should the suite include the #8063 crash shape anywhere?**
   - Recommendation: no. Document it; if an RC bump needs a re-check, do it by hand against a throwaway container on a free port, as done in this research.
   - **RESOLVED:** as recommended; #8063 shape never in tests/ or src/ (01-04 grep check); #8061 only as strict-xfail canary.

4. **Default `uv run pytest` behaviour.**
   - Recommendation: `addopts = "-m 'not integration'"` so unit tests run without Docker, and document `uv run --env-file .env pytest -m integration` as the integration command. Integration tests fail, not skip, when the server is unreachable.
   - **RESOLVED:** 01-CONTEXT.md, Decided autonomously [Tests] Integration tests when server unreachable — as recommended.

## Environment Availability

| Dependency | Required By | Available | Version | Fallback |
|------------|------------|-----------|---------|----------|
| Docker | server container | yes | engine running, Compose v5.5.0 | none needed |
| `typedb/typedb:3.16.0-rc1` image | INFR-01 | yes, already pulled | digest matches pin | `docker pull` by digest |
| uv | toolchain | yes | 0.13.15 | none needed |
| Python 3.14 | toolchain | yes | 3.14.8 | `uv python install 3.14` |
| Ports 1760, 1761 | INFR-01 | free (`lsof` listing showed no listener) | n/a | pick next free pair and update CLAUDE.md/PROJECT.md |
| Ports 1750/1751, 1734, 1740 | not used | occupied by other containers | n/a | do not touch |
| `gh` CLI | issue status checks (research only) | yes | n/a | n/a |
| curl/wget inside image | healthcheck | no | n/a | bash `/dev/tcp` (Pattern 1) |

**Missing dependencies with no fallback:** none.
**Missing dependencies with fallback:** curl in container (bash `/dev/tcp`).

## Validation Architecture

Skipped: `workflow.nyquist_validation` is explicitly `false` in `/Users/cell/dev_local/hermes-second-brain/.planning/config.json`. (Test commands for the planner: unit `uv run pytest`; integration `uv run --env-file .env pytest -m integration`; lint `uv run ruff check . && uv run ruff format --check .`.)

## Security Domain

`security_enforcement` is enabled (absent/true), ASVS level 1, block on high.

### Applicable ASVS Categories

| ASVS Category | Applies | Standard Control |
|---------------|---------|-----------------|
| V2 Authentication | yes | Rotate default `admin`/`password` on first start; dedicated non-admin `brain` user; strong generated passwords in gitignored `.env` (0600); default credentials asserted rejected by a test |
| V3 Session Management | limited | Driver tokens are per-driver; rotation invalidates old sessions (reopen driver) |
| V4 Access Control | yes, but server cannot help | No per-DB permissions in CE rc1; non-admin cannot manage users but can drop any DB; enforce `test_`/`hermes_memory_` separation in code |
| V5 Input Validation | yes | `given_rows` for values; validated float/int literals for threshold/limit; allow-list identifiers; reject NUL and unencodable strings; reject non-finite vectors before send (server also rejects, F10) |
| V6 Cryptography | no (TLS) | TLS is disabled by the server default and the driver (`DriverTlsConfig.disabled()`); acceptable only because the bind is loopback. Do not expose the ports beyond `127.0.0.1` |
| V14 Configuration | yes | Digest-pinned image; loopback-only port mapping; telemetry flags off; `.env` gitignored, `.env.example` names only |

### Known Threat Patterns for this stack

| Pattern | STRIDE | Standard Mitigation |
|---------|--------|---------------------|
| TypeQL injection via conversation text | Tampering | `given_rows`; payload round-trip test incl. `injection"; insert ...` and `$x isa note` (F1) |
| NUL truncation causing key collision or silent data loss | Tampering | Boundary helper rejects/strips NUL (F2) |
| Default credentials / network exposure of the DB | Spoofing, Information disclosure | Rotation + `brain` user; `127.0.0.1:` prefixed port mappings (`docker port` showed `127.0.0.1:17761` for the equivalent throwaway run) |
| Plugin credential can delete other databases | Tampering, Denial of service | Code-level prefix guards; Phase 2 allow-list for DB names; backups/export (INFR-03, Phase 2) |
| Single query crashes the shared server (#8063) | Denial of service | Restrict recall to verified shapes; regression tests; restart policy |
| Secrets in `.env` leaking into the repo or logs | Information disclosure | `.gitignore` before first commit; never log exception text from driver connects; `0600` |
| Telemetry of server errors to a third party | Information disclosure | `--diagnostics.reporting.*=false` (effect unmeasured, A1) |

## Sources

### Primary (HIGH confidence)
- Live spikes this session against `typedb/typedb:3.16.0-rc1` with `typedb-driver==3.16.0rc0` on Python 3.14.8 (bound text, vectors, threshold forms, user model, rotation, concurrency, conflicts, shapes, server crash, pause/timeout, compose draft, uv scratch project)
- `docker image inspect`, `docker buildx imagetools inspect typedb/typedb:3.16.0-rc1` (digest and per-arch manifests)
- rc1 source checkout (`/private/tmp/claude-501/.../scratchpad/typedb-src/repo`, HEAD `0aa4db0ef291a9fea4468c2adfa7d4a79e45cb4b` "Prepare release 3.16.0-rc1"): `user/permission_manager.rs`, `server/config.yml`, `admin/client/commands/users.rs`
- GitHub issues `typedb/typedb` #8061, #8062, #8063, #8065 (all OPEN, bodies read via `gh issue view`), PR #8014 (OPEN); `gh release list` for server and driver
- Project files read: CONTEXT.md, REQUIREMENTS.md, STATE.md, `research/SUMMARY.md`, `research/STACK.md`, `.claude/CLAUDE.md`; skim of ARCHITECTURE.md and PITFALLS.md for the cited claims

### Secondary (MEDIUM confidence)
- `.planning/research/ARCHITECTURE.md` and `PITFALLS.md` statements about rc1 release notes (username limit), not independently re-checked

### Tertiary (LOW confidence)
- None relied on

## Metadata

**Confidence breakdown:**
- Standard stack: HIGH, all versions confirmed live; legitimacy seam gave SUS for non-slop reasons (documented)
- Architecture: HIGH for server/test layout; compose and provisioning drafts were run
- Driver facts and pitfalls: HIGH, run live; the query-shape conclusions are valid for rc1 and the shapes tested, not for arbitrary shapes
- Unmeasured: telemetry flags, restart-after-panic, admin-socket recovery (see Assumptions Log)

**Research date:** 2026-12-13
**Valid until:** re-run the facts suite on every RC bump; otherwise about 7 days (RC line moves; rc2 or a driver rc1 may appear)
