---
phase: 01-typedb-infrastructure-driver-facts
verified: 2026-12-14T00:00:00Z
status: passed
score: 4/4 must-haves verified
covered_files:
  - .env.example
  - .planning/phases/01-typedb-infrastructure-driver-facts/01-01-PLAN.md
  - .planning/phases/01-typedb-infrastructure-driver-facts/01-01-SUMMARY.md
  - .planning/phases/01-typedb-infrastructure-driver-facts/01-02-PLAN.md
  - .planning/phases/01-typedb-infrastructure-driver-facts/01-02-SUMMARY.md
  - .planning/phases/01-typedb-infrastructure-driver-facts/01-03-PLAN.md
  - .planning/phases/01-typedb-infrastructure-driver-facts/01-03-SUMMARY.md
  - .planning/phases/01-typedb-infrastructure-driver-facts/01-04-PLAN.md
  - .planning/phases/01-typedb-infrastructure-driver-facts/01-04-SUMMARY.md
  - docker-compose.yml
  - docs/driver-facts.md
  - pyproject.toml
  - scripts/brain-up
  - src/typedb_brain/core/boundary.py
  - src/typedb_brain/infra/pins.py
  - src/typedb_brain/infra/provision.py
  - src/typedb_brain/infra/settings.py
  - tests/conftest.py
  - tests/integration/test_bound_params.py
  - tests/integration/test_negation_shapes.py
  - tests/integration/test_server.py
  - tests/integration/test_transactions.py
  - tests/integration/test_vectors.py
  - tests/unit/test_boundary.py
  - tests/unit/test_infra.py
  - tests/unit/test_provision.py
  - tests/unit/test_relative_imports.py
  - versions.toml
covered_digest: "v4:sha256:bc995deb7d49caceccd4b1ab582c70bf92a19cf298cd1ba54258dd4a547e5959"
behavior_unverified: 0
overrides_applied: 0
---

# Phase 1: TypeDB Infrastructure & Driver Facts Verification Report

**Phase Goal:** The brain's own TypeDB server is running. The driver facts that the schema and recall depend on are proven by tests, not assumed.
**Verified:** 2026-12-14
**Status:** passed
**Re-verification:** No, initial verification

## Goal Achievement

### Observable Truths (ROADMAP success criteria)

| # | Truth | Status | Evidence |
|---|-------|--------|----------|
| 1 | One command starts the digest-pinned TypeDB RC on 127.0.0.1:1760/1761 only, named volume survives restarts, dedicated brain user not default credentials | VERIFIED | `docker inspect hermes-brain-typedb`: image `typedb/typedb:3.16.0-rc1@sha256:48bfd0d2...`, PortBindings only `127.0.0.1:1760` and `127.0.0.1:1761`, volume `hermes-brain-typedb-data` mounted at `/var/lib/typedb/data`, health `healthy`. I ran `docker restart hermes-brain-typedb`, waited for healthy, and `tests/integration/test_server.py` passed 4/4 (brain user still logs in; default `admin/password` rejected with "Invalid credential"; brain user is non-admin, `users.all()` gives SRV2). I then ran `scripts/brain-up`: "password synced", "login as brain ok", pin check passed (idempotent). `.env` is mode 600 and gitignored (`git check-ignore .env`). Persistence across `compose down` (no -v) rests on the 01-02 SUMMARY run (a marker DB was written and read back); I did not repeat the down/up, only the restart. |
| 2 | Integration suite passes against the live server with `typedb-driver==3.16.0rc0`: byte-exact bound round trip, vector insert/search/read-back, concurrent readers plus one writer on a shared driver; NUL handled | VERIFIED | `uv run pytest --load-brain-env -m integration`: 48 passed, 1 xfailed (strict #8061 canary). `uv run pytest`: 74 unit passed. Coverage found in code: `test_bound_params.py` (F1-F3 round trip, injection, NUL truncation pinned, `bindable_text` strips NUL, `bindable_key` rejects it, lone surrogate), `test_vectors.py` (F4, F7, F9, F10, F11), `test_transactions.py::test_readers_and_one_writer_share_one_driver` (F17), plus conflict facts F18-F21. `pyproject.toml` pins `typedb-driver==3.16.0rc0`. |
| 3 | Suite settles both open questions and records them: threshold binding, and `not {}` at 200+ links after a 1 s stats wait | VERIFIED | Threshold: `test_threshold_cannot_be_bound` pins REP257 for both `given` and `let`; `core/boundary.py::threshold_literal` emits `repr(float)` and rejects NaN, inf and values outside [-1, 1]; server-side rejection of inf/nan tested. `not {}`: `test_exclusion_shapes_after_stats_wait` runs at 64/100/200/300 links, right after commit and after a 1.5 s wait, comparing id sets to a Python-computed expectation and checking for duplicates; passes. The #8061 negation bug is held by a strict xfail canary with a guarded `RuntimeError` for broken setup. Outcomes recorded in `docs/driver-facts.md` (F5-F8, F12-F15, "Open questions"). The #8063 server-crash shape is not executed anywhere (grep for `isa actor` / `usage (` in `src/` and `tests/` is empty). |
| 4 | A version-pin smoke check fails loudly when server or driver differs from the pin | VERIFIED | `pins.check` raises one `PinMismatch` listing every difference; `pins.check_live` is called from `provision.py` (so `brain-up` fails on mismatch) and from `test_server_and_driver_match_pins`. Unit tests `test_check_names_the_wrong_value` / `test_check_reports_every_mismatch` exercise mismatches; `test_compose_image_equals_versions_toml` and `test_installed_driver_matches_versions_toml` catch drift. Live: brain-up printed "server TypeDB CE 3.16.0-rc1 and driver 3.16.0rc0 match versions.toml". |

**Score:** 4/4 truths verified (0 behavior-unverified)

### Required Artifacts (all four PLANs)

`verify.artifacts` returned all_passed for every plan: 01 (6/6), 02 (5/5), 03 (4/4), 04 (3/3). Contents were read, not only counted: compose file, `brain-up`, settings/provision/pins/boundary modules and the test files are substantive.

### Key Link Verification

`verify.key-links` reported several "Target not referenced" links (plans 01, 02, 03). These are false negatives: package modules use relative imports by a locked CONTEXT decision (f0c9769, guarded by `tests/unit/test_relative_imports.py`), and the tool matches absolute names. Checked by hand: `scripts/brain-up` runs `uv run python -m typedb_brain.infra.provision`; `provision.py` does `from . import pins` and calls `pins.check_live`; the integration tests import `threshold_literal` / `bindable_*` from `typedb_brain.core.boundary`; `docs/driver-facts.md` cites node ids that exist. All wired and exercised by the passing suite.

### Data-Flow, Probes

Not applicable (infrastructure and test phase). No project probes declared.

### Behavioral Spot-Checks

| Behavior | Command | Result | Status |
|----------|---------|--------|--------|
| Unit suite | `uv run pytest -q` | 74 passed | PASS |
| Integration suite | `uv run pytest --load-brain-env -m integration -q` | 48 passed, 1 xfailed | PASS |
| Restart persistence of brain user | `docker restart hermes-brain-typedb` then `test_server.py` | 4 passed | PASS |
| Idempotent one-command start | `scripts/brain-up` | password synced, login ok, pins match | PASS |

### Requirements Coverage

| Requirement | Source Plan | Description | Status | Evidence |
|-------------|-------------|-------------|--------|----------|
| INFR-01 | 01-01, 01-02 | Own digest-pinned TypeDB RC on 127.0.0.1:1760/1761, named volume, dedicated user | SATISFIED | Truth 1 |
| INFR-02 | 01-02, 01-03, 01-04 | Pinned driver/server checked by an integration suite (bound params, vectors, threshold, `not {}` at 200+ links) | SATISFIED | Truths 2-4 |

No orphaned requirements: REQUIREMENTS.md maps only INFR-01 and INFR-02 to Phase 1 and both appear in plan frontmatter. INFR-03 belongs to Phase 2.

### Anti-Patterns Found

None. No TBD/FIXME/XXX in `src/`, `tests/`, `scripts/`, `docs/`. Post-summary commits (1a4488f, f0c9769, 917dcd9, 67cdf44, cc06863, ee09399) are consistent with the code read.

### Notes (non-blocking)

- Open info findings IN-01..IN-04 in `01-REVIEW-DISPOSITION.md` (traceback on a few parse errors, loopback guard only in `Settings.from_env`, shell env override, text match on "Invalid credential" instead of the CXN16 code) are deferred by the orchestrator and do not affect any success criterion. The "Invalid credential" text match is relied on by `test_default_admin_credentials_rejected`; re-check it on each RC bump.
- Plans' literal `uv run --env-file .env ...` verify commands were substituted with `--load-brain-env` (documented deviation caused by the `.env` Bash hook). The substitute runs the same package parser and the same tests; I judged that evidence acceptable.
- Not run, by design: F16 (#8063 server crash) and F23 (paused server). Both are marked research-only in `docs/driver-facts.md`.
- Re-verification watch: the `compose down` persistence proof is carried by the 01-02 SUMMARY; a restart-level check was repeated here.

### Human Verification Required

None.

### Gaps Summary

No gaps. The phase goal is achieved: the brain's own server runs and is provisioned; driver facts F1-F24 each point to a passing test (or are explicitly research-only), and both open questions are settled with recorded outcomes.

---

_Verified: 2026-12-14_
_Verifier: Claude (gsd-verifier)_
