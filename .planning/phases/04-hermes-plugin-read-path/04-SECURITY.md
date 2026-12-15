---
phase: "4"
slug: "hermes-plugin-read-path"
status: verified
# threats_open = count of OPEN threats at or above workflow.security_block_on severity (the blocking gate)
threats_open: 0
asvs_level: 1
created: "2026-12-15"
---

# Phase 4 — Security

> Per-phase security contract: threat register, accepted risks, and audit trail.

---

## Trust Boundaries

| Boundary | Description | Data Crossing |
|----------|-------------|---------------|
| Hermes host to provider hooks | every hook accepts `**kwargs`, never raises into the host, no module/class-level mutable state, new instance per `register()` | user turns, session ids (high) |
| profile `.env` / config to Settings | `get_secret` + `cfg_get(memory.project)`; loopback-only address; address never echoed; `is_available()` reads config and secrets only (no network) | credentials (high) |
| stored notes to model context | inert rendered block (header, NFKC, fence/role/system-note strip to fixpoint, unique prefix), parity with Hermes `sanitize_context` | stored note text (high) |
| turn text to TypeDB episode | fence strip, then `SecretFilter` (local layer + `redact_for_egress`) with a 256-char rolling tail; fail closed drops the turn; `messages`/`api_content` never read | secrets in turns (high) |
| provider to TypeDB | one Backend per role (read 650 ms, write 5 s), open existing project only, errors reduced to the leading code | availability, error text (medium) |
| provider to model registry | download only for an exact `primary` context, after a notice, on the warm-up thread; recall path never downloads | 1.2 GB download (medium) |
| tests and scripts to the user's machine | scratch HOME/HERMES_HOME, `test_` databases on 127.0.0.1:1760 only, outages via in-process TCP forwarder, never the real `~/.hermes` | real home, shared server (high) |
| package registry to venv | `ruamel.yaml==0.18.16` dev pin (user-approved), `.hermes-ref` venv at Hermes' own pins | supply chain (high) |

---

## Threat Register

Verified by gsd-security-auditor (L1, block on high) at HEAD b146b59, after the code-review fix loop, 2026-12-15. Per-threat file:line and test evidence is summarised in the audit trail below.

| Threat ID | Category | Component | Severity | Disposition | Status |
|-----------|----------|-----------|----------|-------------|--------|
| T-04-01 | Tampering | hermes-ref-up clone (40-hex pin, detached checkout) | medium | mitigate | closed |
| T-04-02 | Information disclosure | unavailable_reason() texts | high | mitigate | closed |
| T-04-03 | Spoofing | Settings from get_secret (loopback guard) | high | mitigate | closed |
| T-04-04 | Elevation of privilege | hermes-tier tests (scratch HOME) | high | mitigate | closed |
| T-04-05 | Denial of service | is_available() (no network) | medium | mitigate | closed |
| T-04-06 | Tampering | render_recall (stored-note injection) | high | mitigate | closed |
| T-04-07 | Tampering | look-alike fence tags (NFKC, corpus) | medium | mitigate | closed |
| T-04-08 | Information disclosure | backend.py error paths (leading code only) | high | mitigate | closed |
| T-04-09 | Elevation of privilege | Backend.open (never creates databases) | high | mitigate | closed |
| T-04-10 | Denial of service | hung TypeDB (request timeouts) | medium | mitigate | closed (deviation: read 650 ms, write 5 s) |
| T-04-11 | Denial of service | prefetch on hung TypeDB / slow embedder | high | mitigate | closed |
| T-04-12 | Information disclosure | query to embedder (SecretFilter, fail closed) | high | mitigate | closed |
| T-04-13 | Information disclosure | notices and logs (codes, classes, counts only) | medium | mitigate | closed |
| T-04-14 | Denial of service | model download (warm-up thread only) | medium | mitigate | closed (deviation: test bound <1.0 s) |
| T-04-15 | Information disclosure | cross-session / cross-project recall | high | mitigate | closed |
| T-04-16 | Tampering | host sanitizer altering our block | low | mitigate | closed |
| T-04-17 | Information disclosure | sync_turn to stored episode (split keys) | high | mitigate | closed |
| T-04-18 | Tampering | recall echo via api_content | high | mitigate | closed |
| T-04-19 | Elevation of privilege | cron/subagent/flush contexts never write | high | mitigate | closed |
| T-04-20 | Denial of service | writer and bounded queue | medium | mitigate | closed |
| T-04-21 | Information disclosure | cross-profile bleed (instance per register) | high | mitigate | closed |
| T-04-22 | Information disclosure | credential-shaped session id (digest) | medium | mitigate | closed |
| T-04-23 | Elevation of privilege | E2E harness (scratch env, test_ prefix) | high | mitigate | closed |
| T-04-24 | Information disclosure | e2e scratch .env with credentials (0600, tmp) | medium | mitigate | closed (residual: follow-up 3) |
| T-04-25 | Denial of service | outage simulation (forwarder, never docker) | medium | mitigate | closed |
| T-04-26 | Tampering | install ref (40-char SHA, committed tree) | high | mitigate | closed |
| T-04-27 | Elevation of privilege | rehearsal touching the real home | high | mitigate | closed |
| T-04-28 | Information disclosure | rehearsal scratch .env (placeholders) | medium | mitigate | closed |
| T-04-29 | Tampering | plugin tree contents (`plugins validate`) | medium | mitigate | closed (rehearsal re-run OK at b146b59) |
| T-04-30 | Elevation of privilege | non-primary 1.2 GB download | medium | mitigate | closed |
| T-04-31 | Information disclosure | download failure notice/log | low | mitigate | closed |
| T-04-32 | Denial of service | outage/hang simulation on the shared server | medium | mitigate | closed |
| T-04-33 | Elevation of privilege | E2E subprocess (resilience reuses the harness) | high | mitigate | closed |
| T-04-SC | Tampering | package installs (supply chain) | high (04-01) / medium (04-06) / low (others) | mitigate (04-01, 04-06) / accept (others) | closed (AR-01) |

---

## Accepted Risks Log

| Risk ID | Threat Ref | Rationale | Accepted By | Date |
|---------|------------|-----------|-------------|------|
| AR-01 | T-04-SC | Plans 04-02..04-05, 04-07 and 04-08 install no package; only 3c191cb (04-01, user-approved `ruamel.yaml==0.18.16`) touched pyproject.toml / uv.lock, and `git log 3c191cb..HEAD -- pyproject.toml uv.lock` is empty. E2E runs use the `.hermes-ref` venv approved in 04-01. The 04-07 download uses Phase 3 `fetch_model` (Phase 3 AR-01, T-03-30 hash record). Note: the model id comes from the project's `brain_meta`, written by `brain init` with `DEFAULT_EMBEDDING`; it is not allow-listed in code, and fastembed resolves only models in its own catalog | plan threat models | 2026-12-15 |
| AR-02 | F-A (T-04-11) | The first turn after TypeDB stops may stall once for at most the 1.5 s recall deadline; later turns in the cool-off window add none. Inherent to the driver on a dead open connection (request timeout + ~2 s) | user (Accept + amend) | 2026-12-15 |

---

## Follow-ups for later phases

1. IN-09 (T-04-20): outage codes (`CXN*`, `STC2`) never count toward the poison drop, so a turn whose write always times out (`CXN39`) blocks the queue head; later turns overflow the 256-slot queue with a notice. Option: cap consecutive `CXN39` per turn (Phase 6 hardening).
2. IN-06 (T-04-19): `sync_turn` gates on `self._writer is None`, not `_ctx`; a second `initialize()` on the same instance with a non-primary context keeps the first writer. Hermes builds one instance per load, so the tested flow never does this. One-line fix (`initialize` idempotent or check `_ctx` in `sync_turn`) — Phase 5 touches these hooks.
3. IN-05 (T-04-24): pytest keeps the last 3 basetemps, so the e2e scratch `.env` with the real brain password stays on disk (0600, user-only tmp root) until it rotates. Fix: delete on teardown and assert `127.0.0.1:1760` in `settings`.
4. T-04-29: re-run `scripts/hermes-install-rehearsal` at the release HEAD before tagging (Phase 6).
5. Phase 5 prerequisite (unchanged): extraction from `messages` must drop every `api_content` key and run `strip_fences` first; fold concept names before `SecretFilter.clean` (Phase 3 AR-04).
6. Phase 3 follow-ups closed here: prefetch absorbs EmbedderNotReady, ValueError, ReadFailed (and ProjectMissing, SchemaMismatch, EmbeddingMismatch, RuntimeError) — `test_every_recall_failure_is_absorbed`; no recall-level cache exists, injected-id sets are per instance bound to one slug.

---

## Security Audit Trail

| Audit Date | Threats Total | Closed | Open | Run By |
|------------|---------------|--------|------|--------|
| 2026-12-15 | 34 | 34 | 0 | gsd-security-auditor (L1), after the 3-iteration code-review fix loop, at HEAD b146b59 (unit 706, hermes 151 run by the auditor; integration/E2E 220 + rehearsal OK run by the orchestrator) |

---

## Sign-Off

- [x] All threats have a disposition (mitigate / accept / transfer)
- [x] Accepted risks documented in Accepted Risks Log
- [x] `threats_open: 0` confirmed
- [x] `status: verified` set in frontmatter

**Approval:** verified 2026-12-15
