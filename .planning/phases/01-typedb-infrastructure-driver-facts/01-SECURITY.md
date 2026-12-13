---
phase: "1"
slug: "typedb-infrastructure-driver-facts"
status: verified
# threats_open = count of OPEN threats at or above workflow.security_block_on severity (the blocking gate)
threats_open: 0
asvs_level: 1
created: "2026-12-14"
---

# Phase 1 — Security

> Per-phase security contract: threat register, accepted risks, and audit trail.

---

## Trust Boundaries

| Boundary | Description | Data Crossing |
|----------|-------------|---------------|
| host network to container | gRPC 1729 and HTTP 8000 published on the host; TLS is off | credentials (high) |
| repo working tree to git history | .env holds both passwords next to committed files | credentials (high) |
| PyPI to local venv | three direct dependencies plus transitives | code (high) |
| test code to shared brain server | the brain user can create and delete any database, including future hermes_memory_* | test data / future memory (medium) |
| test suite to shared brain server | one bad read query can crash the single server every project uses | availability (medium) |
| verify commands to the brain container | the persistence check stops and recreates the one container every later project uses | availability (medium) |
| conversation text to TypeQL | later phases pass untrusted text into queries; this phase proves the binding path and the NUL guard | untrusted text (high) |
| configuration value to query text | the similarity threshold is the only number formatted into query text | numeric literal (medium) |
| query planner to recall correctness | wrong empty results would silently drop or leak notes in later phases | correctness (medium) |

---

## Threat Register

| Threat ID | Category | Component | Severity | Disposition | Mitigation | Status |
|-----------|----------|-----------|----------|-------------|------------|--------|
| T-01-01 | Information disclosure | .env, .gitignore | high | mitigate | `.env` gitignored and untracked; `ensure_env_file` uses O_EXCL + 0o600 and refuses group/other-readable files | closed |
| T-01-02 | Information disclosure | provision.py, brain-up output | medium | mitigate | `Settings.password` repr=False (test_settings_repr_hides_password); status lines carry names only; errors name lines, never values | closed |
| T-01-03 | Spoofing | TypeDB admin account | high | mitigate | provision rotates admin/password, refuses the default and passwords < 16 chars; test_default_admin_credentials_rejected | closed |
| T-01-04 | Information disclosure | docker-compose.yml ports | high | mitigate | only 127.0.0.1:1760:1729 and 127.0.0.1:1761:8000; Settings.from_env rejects non-loopback addresses (917dcd9) | closed |
| T-01-05 | Tampering | tests/conftest.py scratch fixture | high | mitigate | names test_ + uuid4().hex; startswith(TEST_DB_PREFIX) before create/delete; no databases.all() sweep, no pytest.skip | closed |
| T-01-06 | Elevation of privilege | integration suite identity | medium | mitigate | suite connects as the brain user; provision refuses "admin"; test_suite_user_is_not_admin | closed |
| T-01-07 | Tampering | server image | medium | mitigate | image pinned by tag + sha256 digest in compose and versions.toml; pins.check in brain-up and the suite | closed |
| T-01-08 | Information disclosure | server telemetry | low | accept | diagnostics reporting flags false; outbound effect unmeasured; loopback server holds no user data yet | closed (accepted) |
| T-01-09 | Denial of service | other local TypeDB containers | medium | mitigate | compose project hermes-brain + container_name hermes-brain-typedb scope every command; no `down -v` anywhere | closed |
| T-01-10 | Tampering | TypeQL value path | high | mitigate | all values via given_rows; test_injection_payload_inserts_nothing_else | closed |
| T-01-11 | Tampering | NUL in text or keys | medium | mitigate | bindable_key rejects NUL, bindable_text strips it; test_nul_is_truncated_by_driver pins upstream behaviour | closed |
| T-01-12 | Tampering | threshold in query text | medium | mitigate | threshold_literal: finite floats in [-1, 1] only; limit is a fixed int literal | closed |
| T-01-13 | Denial of service | invalid vectors | low | accept | server rejects NaN/inf/zero-norm/wrong-dimension vectors with coded errors (test_invalid_vectors_rejected); Phase 3 must catch them | closed (accepted) |
| T-01-14 | Denial of service | hermes-brain-typedb via the #8063 shape | high | mitigate | shape kept as text in docs/driver-facts.md only; grep over src/ and tests/ clean | closed |
| T-01-15 | Tampering | not{} exclusion correctness (#8061 family) | medium | mitigate | every shape asserted against Python-computed sets at 64-300 links; strict xfail canary for #8061 | closed |
| T-01-16 | Tampering | concurrent writes | low | mitigate | STC2 (retryable) vs CNT9 (not) pinned in test_transactions.py | closed |
| T-01-17 | Information disclosure | docs/driver-facts.md | low | accept | record holds versions, error codes and test ids only | closed (accepted) |
| T-01-18 | Denial of service | docker compose down/up in the persistence check | medium | mitigate | plain down (never -v); project-scoped; marker database test_-prefixed | closed |
| T-01-SC | Tampering | pip installs | high | mitigate | blocking-human package-legitimacy gate approved by the user; exact pins; uv.lock committed | closed |

*Status: open · closed · open — below high threshold (non-blocking)*
*Severity: critical > high > medium > low — only open threats at or above workflow.security_block_on count toward threats_open*
*Disposition: mitigate (implementation required) · accept (documented risk) · transfer (third-party)*

---

## Accepted Risks Log

| Risk ID | Threat Ref | Rationale | Accepted By | Date |
|---------|------------|-----------|-------------|------|
| AR-01 | T-01-08 | Telemetry flags off; effect unmeasured; loopback server holds no user data in Phase 1 | plan 01-01 threat model | 2026-12-14 |
| AR-02 | T-01-13 | Invalid vectors fail with coded server errors; no stored data at risk; Phase 3 handles them | plan 01-03 threat model | 2026-12-14 |
| AR-03 | T-01-17 | driver-facts.md holds no credentials or user data | plan 01-04 threat model | 2026-12-14 |

*Accepted risks do not resurface in future audit runs.*

Deferred review findings with a security angle (not threats_open): IN-02 loopback guard only in `Settings.from_env` (revisit in Phase 4); IN-01/IN-04 see 01-REVIEW-DISPOSITION.md.

---

## Security Audit Trail

| Audit Date | Threats Total | Closed | Open | Run By |
|------------|---------------|--------|------|--------|
| 2026-12-14 | 19 | 19 | 0 | orchestrator (L1 grep verification; register authored at plan time) |

---

## Sign-Off

- [x] All threats have a disposition (mitigate / accept / transfer)
- [x] Accepted risks documented in Accepted Risks Log
- [x] `threats_open: 0` confirmed
- [x] `status: verified` set in frontmatter

**Approval:** verified 2026-12-14
