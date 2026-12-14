---
phase: "2"
slug: "safety-kernel-schema-v1"
status: verified
# threats_open = count of OPEN threats at or above workflow.security_block_on severity (the blocking gate)
threats_open: 0
asvs_level: 1
created: "2026-12-14"
---

# Phase 2 — Security

> Per-phase security contract: threat register, accepted risks, and audit trail.

---

## Trust Boundaries

| Boundary | Description | Data Crossing |
|----------|-------------|---------------|
| conversation text to storage / embedder / LLM | every free-text value passes the secret filter (`CleanText` choke point) | untrusted text (high) |
| conversation text to TypeQL | values only as `given_rows`; labels from enums; ids and refs regex-validated | untrusted text (high) |
| CLI input to database names and schema text | slug fullmatch, NamePolicy, validated dim and allow-listed attribute | user input (medium) |
| export directory to restore | sha256 + full manifest shape checked before anything is created | backup files (medium) |
| driver errors to logs / CLI | only the leading `[CODE]` leaves the adapter | error text (high) |
| rehearsal to local Docker | throwaway containers on OS-assigned loopback ports, never the shared server | availability (high) |

---

## Threat Register

Verified by gsd-security-auditor (L1, block on high), 2026-12-14. Evidence per threat is in the audit trail source (auditor report); summary below.

| Threat ID | Category | Component | Severity | Disposition | Status |
|-----------|----------|-----------|----------|-------------|--------|
| T-02-01 | Information disclosure | SecretFilter.clean / redact | high | mitigate | closed |
| T-02-02 | Information disclosure | keys split across chunks or separators | high | mitigate | closed |
| T-02-03 | Information disclosure | filter error or Hermes placeholder | high | mitigate | closed |
| T-02-04 | Spoofing | CleanText forgery by calling code | medium | mitigate | closed |
| T-02-05 | Tampering | label / link kind injection into query text | high | mitigate | closed |
| T-02-06 | Information disclosure | credential placed in an id or external_ref | medium | mitigate | closed |
| T-02-07 | Information disclosure | unknown key formats and letters-only bodies (D-04) | medium | accept | closed (accepted) |
| T-02-08 | Elevation of privilege | database naming / creation | high | mitigate | closed |
| T-02-09 | Tampering | dim and embedding attribute in schema/query text | medium | mitigate | closed |
| T-02-10 | Tampering | half-initialised database after a failed init | medium | mitigate | closed |
| T-02-11 | Tampering | writes into a mismatched database | high | mitigate | closed |
| T-02-12 | Denial of service | migration holds the schema lock | low | mitigate | closed |
| T-02-13 | Tampering | concurrent migrate runs a migration twice | medium | mitigate | closed |
| T-02-14 | Information disclosure | driver error text printed by the CLI | medium | mitigate | closed |
| T-02-15 | Tampering | concurrent init of one slug deleting the winner's database | low | mitigate | closed (fixed after audit: pre-delete re-check) |
| T-02-16 | Tampering | TypeQL injection through values | high | mitigate | closed |
| T-02-17 | Information disclosure | secret reaches query text, bound values or storage | high | mitigate | closed |
| T-02-18 | Information disclosure | driver error text in logs or tracebacks | high | mitigate | closed |
| T-02-19 | Tampering / Repudiation | history overwritten | high | mitigate | closed |
| T-02-20 | Tampering | timestamps shifted by the process time zone | medium | mitigate | closed |
| T-02-21 | Tampering | label or id injection into query text | high | mitigate | closed |
| T-02-22 | Information disclosure | automatic dereference of external_ref (SSRF-style) | low | mitigate | closed |
| T-02-23 | Information disclosure | export directory and files | high | mitigate | closed |
| T-02-24 | Tampering | restore from a modified export | medium | mitigate | closed |
| T-02-25 | Tampering | restore over an existing project | high | mitigate | closed |
| T-02-26 | Denial of service / data loss | RC bump without a usable export | high | mitigate | closed |
| T-02-27 | Tampering | rehearsal touching other servers | high | mitigate | closed |
| T-02-28 | Information disclosure | secrets that slipped the filter now sit in exports | medium | transfer | closed (transferred) |
| T-02-29 | Tampering | user input reaching database names or schema text | medium | mitigate | closed |
| T-02-30 | Information disclosure | default admin/password on throwaway servers | low | accept | closed (accepted) |
| T-02-SC | Tampering | npm/pip/cargo installs | high | mitigate | closed |

*Status: open · closed · open — below high threshold (non-blocking)*

---

## Accepted Risks Log

| Risk ID | Threat Ref | Rationale | Accepted By | Date |
|---------|------------|-----------|-------------|------|
| AR-01 | T-02-07 | Tighter matching (D-04): letters-only prefix-key bodies, prose `the password is <letters>`, and other pinned ACCEPTED_FALSE_NEGATIVES are not masked; Phase 6 audit-secrets (EVAL-08) re-scans stored data | user (02-CONTEXT D-04) | 2026-12-14 |
| AR-02 | T-02-07 | Filter limits under the triage policy: JWT segments > 4096 chars, split-key pass capped at 512, space-separated `UID=sa PWD=/x/y`, short bearer body before a nested keyword (see 02-REVIEW-FIX.md) | user (triage policy) | 2026-12-14 |
| AR-03 | T-02-30 | Default admin/password only on throwaway rehearsal containers: loopback-only bind, ephemeral port, removed in finally, seeded data only | plan 02-06 threat model | 2026-12-14 |
| AR-04 | T-02-15 | Sub-millisecond window between the brain_meta re-check and the cleanup delete; worst case a just-initialised empty database (schema + brain_meta only) is removed and the concurrent init reports success; no knowledge at risk | orchestrator | 2026-12-14 |

Transferred: T-02-28 (secrets that slipped the filter now sit in plaintext exports) → `brain purge` covering exports and backups, STOR-08, Phase 6.

---

## Follow-ups for later phases

- Phase 4: prefetch reads will bind conversation values; wrap read-path driver errors the same way as `run_write` (code only).
- Phase 4: `sync_turn` must pass a rolling tail to `clean_window`; Phases 3/5 must `ensure_clean` embedder and extractor input.
- Forbidden-module list in test_structural.py could add urllib3, asyncio, ftplib, smtplib, grpc (none imported today).

---

## Security Audit Trail

| Audit Date | Threats Total | Closed | Open | Run By |
|------------|---------------|--------|------|--------|
| 2026-12-14 | 31 | 30 | 1 (T-02-15, low, non-blocking) | gsd-security-auditor (L1) |
| 2026-12-14 | 31 | 31 | 0 | orchestrator (T-02-15 re-check and address-echo fix in commit after audit) |

---

## Sign-Off

- [x] All threats have a disposition (mitigate / accept / transfer)
- [x] Accepted risks documented in Accepted Risks Log
- [x] `threats_open: 0` confirmed
- [x] `status: verified` set in frontmatter

**Approval:** verified 2026-12-14
