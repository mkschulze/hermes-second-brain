---
phase: "3"
slug: "recall-engine-dev-baseline"
status: verified
# threats_open = count of OPEN threats at or above workflow.security_block_on severity (the blocking gate)
threats_open: 0
asvs_level: 1
created: "2026-12-15"
---

# Phase 3 — Security

> Per-phase security contract: threat register, accepted risks, and audit trail.

---

## Trust Boundaries

| Boundary | Description | Data Crossing |
|----------|-------------|---------------|
| query / note text to embedder | only `CleanText` reaches `embed_query` / `embed_documents`; local model, loaded offline (`local_files_only`) | untrusted text (high) |
| query text to TypeQL (recall) | values bound via `given_rows`; threshold, limit, dim and attribute validated literals; READ transaction only | untrusted text (high) |
| recall results to caller | policy (`is_recallable`) in TypeDB stage 2; seed gate on cosine; diagnostics only under `trace` | stored notes (high) |
| project A to project B | one repository per database, no project argument, canary with control in every eval run | cross-project data (high) |
| heldout set to tuning | plaintext out of tree (0700/0600), manifest hash in repo, loader refuses without `confirm=True`, runner accepts only `--set dev` | single-use gate integrity (high) |
| eval runs to shared server | only `test_` databases, prefix checked on create and delete | availability (high) |
| package registry to venv | `fastembed==0.9.1` exact pin, lock resolves from pypi.org with hashes, user approval 2026-12-15 | supply chain (high) |

---

## Threat Register

Verified by gsd-security-auditor (L1, block on high), 2026-12-15. Per-threat evidence (file:line and passing tests) is in the auditor report summarised in the audit trail.

| Threat ID | Category | Component | Severity | Disposition | Status |
|-----------|----------|-----------|----------|-------------|--------|
| T-03-01 | Tampering | is_approved / is_recallable | high | mitigate | closed |
| T-03-02 | Denial of service | shared TypeDB server (#8063 shape, `or`/`like`/`not` in recall) | medium | mitigate | closed |
| T-03-03 | Tampering | brain migrate v1 to v2 | medium | mitigate | closed |
| T-03-04 | Information disclosure | embed_query / embed_documents input | high | mitigate | closed |
| T-03-05 | Information disclosure | FastembedEmbedder.load (no download on recall path) | medium | mitigate | closed |
| T-03-06 | Tampering | select_embedder (hosted provider opt-in) | medium | mitigate | closed |
| T-03-07 | Tampering | downloaded ONNX model | low | accept | closed (AR-01) |
| T-03-08 | Tampering | seed gate / expansion-only results | high | mitigate | closed |
| T-03-09 | Information disclosure | engine state shared across projects | medium | mitigate | closed |
| T-03-10 | Information disclosure | RecallTrace contents | low | accept | closed (AR-02) |
| T-03-11 | Tampering | heldout gate (load_heldout) | high | mitigate | closed |
| T-03-12 | Information disclosure | fixture texts | medium | mitigate | closed |
| T-03-13 | Repudiation | silently edited dev set | low | mitigate | closed |
| T-03-14 | Tampering | recall queries (injection) | high | mitigate | closed |
| T-03-15 | Information disclosure | read-path driver errors | high | mitigate | closed |
| T-03-16 | Tampering | recall transaction writes | medium | mitigate | closed |
| T-03-17 | Tampering | vector-leg plan choice (exact vs ANN) | medium | mitigate | closed |
| T-03-18 | Denial of service | concept leg on shared server | low | mitigate | closed |
| T-03-19 | Information disclosure | dev fixtures part A | medium | mitigate | closed |
| T-03-20 | Tampering | eval validity part A (query/gold overlap) | low | mitigate | closed |
| T-03-21 | Information disclosure | dev fixtures part B | medium | mitigate | closed |
| T-03-22 | Tampering | eval validity part B | low | mitigate | closed |
| T-03-23 | Tampering | heldout gate integrity (plaintext out of repo) | high | mitigate | closed |
| T-03-24 | Tampering | dev/heldout overlap | medium | mitigate | closed |
| T-03-25 | Information disclosure | SUMMARY and logs (heldout text) | medium | mitigate | closed |
| T-03-26 | Information disclosure | cross-project recall | high | mitigate | closed |
| T-03-27 | Denial of service | shared server databases (eval) | high | mitigate | closed |
| T-03-28 | Information disclosure | env file credentials (runner) | low | mitigate | closed |
| T-03-29 | Tampering | heldout gate (runner set choice) | high | mitigate | closed |
| T-03-30 | Tampering | downloaded ONNX models (hash recorded) | low | mitigate | closed |
| T-03-31 | Tampering | heldout gate (baseline plan) | high | mitigate | closed |
| T-03-32 | Tampering | invariants recorded as scores | medium | mitigate | closed |
| T-03-33 | Tampering | target derivation order | medium | mitigate | closed |
| T-03-34 | Tampering | dev overfitting | low | mitigate | closed |
| T-03-35 | Tampering | concept / neighbour / diagnostic queries | high | mitigate | closed |
| T-03-36 | Information disclosure | exclusion reasons outside the trace | low | mitigate | closed |
| T-03-37 | Denial of service | canary database A | medium | mitigate | closed |
| T-03-SC | Tampering | package installs (supply chain) | high | mitigate (03-02) / accept (other plans) | closed (AR-03) |

---

## Accepted Risks Log

| Risk ID | Threat Ref | Rationale | Accepted By | Date |
|---------|------------|-----------|-------------|------|
| AR-01 | T-03-07 | ONNX model files are fetched over HTTPS from Hugging Face by fastembed without a publisher signature check; every eval result records the files' sha256 (T-03-30), so a silent change is visible between runs | plan 03-02 threat model | 2026-12-15 |
| AR-02 | T-03-10 | RecallTrace holds only the caller's own query plus ids and scores from the caller's own database, produced on request for the developer CLI; never note content | plan 03-03 threat model | 2026-12-15 |
| AR-03 | T-03-SC | Plans 03-01 and 03-03..03-13 install no package; only 2d3d4bd (03-02, user-approved) touched pyproject.toml / uv.lock | plan threat models | 2026-12-15 |
| AR-04 | review IN-08 | Concept names are folded (NFKC/lower/strip) after the secret filter, so a fullwidth/compatibility-character credential passes unmasked and is stored folded. Same class as Phase 2 AR-01 / T-02-07 (homoglyph obfuscation is a documented non-goal); concept names reach no embedder, injection or prompt in Phase 3; deliberate obfuscation is outside the CleanText "mistakes, not malice" contract | orchestrator (auditor: low, non-blocking) | 2026-12-15 |

---

## Follow-ups for later phases

- Phase 4: the `prefetch` wrapper must absorb `EmbedderNotReady`, `ValueError` and `ReadFailed` from `RecallEngine.recall` (review IN-07; T-03-15 "never crash" contract). Any recall-level cache must be keyed by database name (ISOL-03 flagged assumption).
- Before Phase 5 (first LLM writer of concept names): fold before cleaning — a `canon_concept()` helper applied before `SecretFilter.clean`, with `Repository` asserting the name is already canonical (closes AR-04).
- Phase 6: the heldout plaintext exists at one out-of-tree path with no backup; the gate refuses on loss or edit (sha256), so a lost file means a re-authored heldout v2.

---

## Security Audit Trail

| Audit Date | Threats Total | Closed | Open | Run By |
|------------|---------------|--------|------|--------|
| 2026-12-15 | 38 | 38 | 0 | gsd-security-auditor (L1), after the code-review fix loop and WR-01 re-baseline |

---

## Sign-Off

- [x] All threats have a disposition (mitigate / accept / transfer)
- [x] Accepted risks documented in Accepted Risks Log
- [x] `threats_open: 0` confirmed
- [x] `status: verified` set in frontmatter

**Approval:** verified 2026-12-15
