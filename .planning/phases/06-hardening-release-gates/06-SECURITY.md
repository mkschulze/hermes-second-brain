---
phase: "6"
slug: "hardening-release-gates"
status: verified
# threats_open = count of OPEN threats at or above workflow.security_block_on severity (the blocking gate)
threats_open: 0
asvs_level: 1
created: "2026-12-16"
---

# Phase 6 — Security

> Per-phase security contract: threat register, accepted risks, and audit trail.

---

## Trust Boundaries

| Boundary | Description | Data Crossing |
|----------|-------------|---------------|
| Operator → `brain purge` / `brain audit-secrets` | CLI input and terminal output during a secret/PII incident | the secret value (no-echo prompt in, masked previews and refs out) |
| CLI → TypeDB (127.0.0.1:1760) | purge deletes/redacts, drops and restores the project database | note text, transcripts, concept names, review/retraction actors |
| CLI → filesystem | exports (plaintext data.jsonl), extraction spool (jobs/, failed/), runbook | memory contents incl. the purged value until cleaned |
| Hermes agent loop → plugin writer/recall | `last_used_at` batching, CXN39 cap, drills | note ids, timings |
| Eval gate → sealed heldout set | single-use heldout run, run log | heldout queries, verdict |
| Release → TaxOn pin | local tag `v0.1.0`, `file://` install, rehearsal in scratch HERMES_HOME | plugin code at a pinned SHA |

---

## Threat Register

| Threat ID | Category | Component | Severity | Disposition | Mitigation | Status |
|-----------|----------|-----------|----------|-------------|------------|--------|
| T-06-01 | Denial of service | prefetch recall path | medium | mitigate | `_note_used` lock-only; `_flush_used` only on writer (hermes_plugin.py:694-753); test_last_used | closed |
| T-06-02 | Denial of service | `_used` map during outage | low | mitigate | `_MAX_USED=10_000`, oldest dropped, failed flush merges back; test_last_used | closed |
| T-06-03 | Denial of service | writer queue head (CXN39) | medium | mitigate | `_MAX_TIMEOUTS=3` only on opened backend (hermes_plugin.py:947-979); test_sync_turn | closed |
| T-06-04 | Information disclosure | new log lines | medium | mitigate | codes/types/counts only; test_structural driver-error rule | closed |
| T-06-05 | Information disclosure | audit-secrets output | high | mitigate | field, safe ref, family, counts only (cli/__init__.py:319-338, incident.py:36-43); test_audit_secrets `leaked()` | closed |
| T-06-06 | Tampering | audit-secrets on live project | medium | mitigate | single READ transaction (incident.py:93-108); counts unchanged; structural mutation allow-list | closed |
| T-06-07 | Information disclosure | masked text stored as note | medium | mitigate | `_clean` drops `is_masked` (pipeline.py:83-91); test_pipeline | closed |
| T-06-08 | Information disclosure | vector of retracted note | medium | mitigate | embedding instance count drops by 1 (test_extraction_store.py) | closed |
| T-06-09 | Information disclosure | purge input path (argv/history/ps) | high | mitigate | no value argument, `getpass` (cli/__init__.py:94-117, :348); test_cli_purge | closed |
| T-06-10 | Information disclosure | previews, ids, messages, exceptions | high | mitigate | `mask_preview` with pre- and post-cut check (fix 871587a); `_try` code-only; `leaked()` in every purge test | closed (residual R-1) |
| T-06-11 | Information disclosure | value left in WAL/SST | high | mitigate | export → verify → drop → native restore (cli/purge.py:150-200); test_purge_rehearsal | closed |
| T-06-12 | Denial of service / data loss | drop before usable copy | high | mitigate | drop only after verified clean export; restore command printed on failure; test_purge failure cases | closed |
| T-06-13 | Tampering | purge against wrong project | medium | mitigate | `parse_slug`, version gate, typed-slug confirmation; test_a_wrong_slug_cancels | closed |
| T-06-14 | Tampering | TypeQL injection | high | mitigate | value matched in Python; given rows only; structural TypeQL-location tests | closed |
| T-06-15 | Information disclosure | residue in exports and spool | high | mitigate | `_clean_files` + re-scan exit 1 (cli/purge.py:203-230, :330-336); test_purge, rehearsal | closed |
| T-06-16 | Denial of service / data loss | deleting the only export | high | mitigate | old exports removed after DB part succeeds; fresh export excluded; other projects only reported | closed |
| T-06-17 | Tampering | spool rewrite corrupting a job | medium | mitigate | atomic O_EXCL 0600 write + `os.replace`; `scrub_job` keeps header/job_id | closed |
| T-06-18 | Information disclosure | brain spool / purge output | medium | mitigate | counts, job ids, paths only; test_cli_spool | closed |
| T-06-19 | Denial of service / data loss | brain spool deleting work | medium | mitigate | no delete path (ast test, A-1); `requeue` never overwrites | closed |
| T-06-20 | Denial of service | turn latency under faults | high | mitigate | four drills vs no-fault p95, MARGIN_S 0.5 (test_drills, test_resilience); serial run of record green | closed |
| T-06-21 | Denial of service | oversized turn to LLM | medium | mitigate | `TURN_CHARS=20_000` head/tail (schema.py:271-285) | closed |
| T-06-22 | Information disclosure | e2e scratch .env | medium | mitigate | autouse teardown + loopback assertion (tests/hermes_e2e/conftest.py) | closed |
| T-06-23 | Information disclosure / Tampering | heldout read without confirmation | high | mitigate | report-only without flag; `load_heldout` refuses without confirm | closed |
| T-06-24 | Repudiation | unlogged or repeated heldout runs | medium | mitigate | 0600 append-only fsync log, `started` before load; finished run blocks repeat without `--again` | closed (residual R-2) |
| T-06-25 | Tampering | gate compares different config | medium | mitigate | config mismatch refuses before any append | closed |
| T-06-26 | Denial of service | volume test | low | mitigate | test_ names only, DB removed in `finally`, `slow` marker excluded by default | closed |
| T-06-27 | Tampering | unpinned or silently updated plugin | medium | mitigate | 40-hex SHA, pinned update refused, `--force --ref` moves pin (rehearsal OK at cc584a9) | closed |
| T-06-28 | Information disclosure (transparency) | README data flow | medium | mitigate | README "What leaves this machine"; test_readme | closed |
| T-06-29 | Tampering | rehearsal touching real home | low | mitigate | mktemp scratch HOME/HERMES_HOME; kill scoped to `HERMES_HOME=$SCRATCH/hermes-home` | closed |
| T-06-30 | Tampering | heldout run without consent | high | mitigate | blocking-human checkpoint; confirmation record at 09:57:44Z precedes `started` 09:57:52Z | closed |
| T-06-31 | Tampering | tuning recall on heldout results | high | mitigate | recall config diff 8a8c8c2..HEAD empty | closed |
| T-06-32 | Repudiation | unrecorded or repeated runs | medium | mitigate | runs.jsonl: exactly one started + one finished; result committed in 05ca1f3 | closed (residual R-2) |
| T-06-33 | Tampering | tag on untested commit | high | mitigate | annotated `v0.1.0` → cc584a9, rehearsed before the user's "tag" | closed |
| T-06-34 | Information disclosure | accidental publication | medium | mitigate | no git remote | closed |
| T-06-35 | Denial of service | real DBs on older schema | medium | mitigate | `SchemaMismatch` breaker + "brain migrate" notice; README export-then-migrate | closed |
| T-06-36 | Information disclosure | string attribute audit misses | high | mitigate | `STRING_ATTRIBUTES` parsed from migrations; coverage test | closed |
| T-06-37 | Information disclosure | attribute purge misses | high | mitigate | purge searches the same records; re-read finds nothing | closed |
| T-06-38 | Information disclosure | copy purge cannot rewrite | high | mitigate | blocked hits refuse before any write and before the prompt | closed |
| T-06-39 | Denial of service / data loss | over-deletion | medium | mitigate | actors/reasons rewritten in place; review/retraction survive | closed |
| T-06-40 | Information disclosure | value in exception or log | high | mitigate | fixed error text, codes only | closed |
| T-06-41 | Tampering | `--retry` on FAILED/done batch | low | mitigate | batch reset before move; done batch stays in failed/ | closed |
| T-06-42 | Information disclosure | residue the grep cannot see | high | mitigate | 8-char windows stride 1, control grep before, rc checks | closed |
| T-06-43 | Information disclosure | copies outside the brain | medium | transfer | docs/runbooks/purge.md lists them (A-4); purge prints the runbook path | closed |
| T-06-44 | Denial of service | rehearsal touching real DB/container | medium | mitigate | test_ prefix asserted before docker; only `docker exec grep` and `docker logs` | closed |
| T-06-SC | Tampering | package installs | low | accept | no dependency changed during the phase (pyproject/uv.lock unchanged) | closed |

*Status: open · closed · open — below high threshold (non-blocking)*
*Severity: critical > high > medium > low — only open threats at or above workflow.security_block_on count toward threats_open*
*Disposition: mitigate (implementation required) · accept (documented risk) · transfer (third-party)*

### Residual risks (non-blocking at ASVS L1)

- **R-1 (T-06-10):** `mask_preview` collapses whitespace before its containment check. A value with internal whitespace that matches only by casefold (e.g. `Straße\tgeheim-77` vs `STRASSE\tGEHEIM-77`) prints with the whitespace collapsed. Narrow (single-line getpass input, operator's own terminal). Follow-up for v0.1.1: also check against `" ".join(value.split())` and add a test.
- **R-2 (T-06-24, T-06-32):** only a `finished` record blocks a repeat heldout run; after a `failed` run or a hard kill post-load (only `started` logged) a second confirmed run proceeds without `--again`. By design (pinned by a test); every run stays logged.

---

## Accepted Risks Log

| Risk ID | Threat Ref | Rationale | Accepted By | Date |
|---------|------------|-----------|-------------|------|
| AR-06-01 | T-06-SC | No package installed in this phase; rehearsal/real installs pull only existing pinned plugin dependencies; `compression.zstd` is stdlib (tests only). | plan threat model (all 11 plans) | 2026-12-16 |

*Accepted risks do not resurface in future audit runs.*

---

## Security Audit Trail

| Audit Date | Threats Total | Closed | Open | Run By |
|------------|---------------|--------|------|--------|
| 2026-12-16 | 45 | 45 | 0 | gsd-security-auditor (opus), ASVS L1 |

---

## Sign-Off

- [x] All threats have a disposition (mitigate / accept / transfer)
- [x] Accepted risks documented in Accepted Risks Log
- [x] `threats_open: 0` confirmed
- [x] `status: verified` set in frontmatter

**Approval:** verified 2026-12-16
