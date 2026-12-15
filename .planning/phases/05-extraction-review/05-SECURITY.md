---
phase: "5"
slug: "extraction-review"
status: verified
# threats_open = count of OPEN threats at or above workflow.security_block_on severity (the blocking gate)
threats_open: 0
asvs_level: 1
created: "2026-12-15"
---

# Phase 5 — Security

> Per-phase security contract: threat register, accepted risks, and audit trail.

---

## Trust Boundaries

| Boundary | Description | Data Crossing |
|----------|-------------|---------------|
| session text to extractor LLM | host LLM route (`PluginLlm`, task `typedb_brain_extraction`), filtered window (`clean_window` over window + lead), tool rows untrusted and capped after filtering, summary/continuation rows dropped, `api_content` never read | conversation text (high) |
| LLM output to graph | own schema validator with caps, index-only neighbours, SAFE-04 steering gate (word-bounded user quote, coverage, polarity), code-gated supersession (cap 3), deterministic ids, one-transaction commit with batch marker | model output (high) |
| agent tools to graph | primary only; `memory_remember` steering live only when backed by recent user words; chat accept/reject needs a post-list user reply naming `#short` with a decision word, each (reply, id) once | agent actions (high) |
| MEMORY.md to graph | target `memory` only, mirror-created notes only, remove = soft retraction | built-in memory (medium) |
| spool at rest | 0700 dirs, 0600 O_EXCL files, filtered text only, deleted after commit, failed jobs quarantined | filtered conversation (medium) |
| CLI to graph | open existing project only, filtered edit text, `cli:<user>` actor, terminal-control stripping | user commands (medium) |
| package registry to venv | no new package in Phase 5 (SDK fallback not taken) | supply chain (high) |

---

## Threat Register

Verified by gsd-security-auditor (L1, block on high) at HEAD b688924, after the 3-iteration code-review fix loop and several automated security-review hardening rounds, 2026-12-15. Per-threat file:line and test evidence is in the auditor report summarised in the audit trail.

| Threat ID | Category | Component | Severity | Disposition | Status |
|-----------|----------|-----------|----------|-------------|--------|
| T-05-01 | Info disclosure | _HostLlm egress (host LLM route) | high | mitigate | closed |
| T-05-02 | Spoofing | auxiliary task ownership | medium | mitigate | closed |
| T-05-03 | EoP | spike E2E subprocess | high | mitigate | closed |
| T-05-04 | EoP | initialize re-entry (IN-06) | medium | mitigate | closed |
| T-05-05 | Tampering | new write queries | high | mitigate | closed |
| T-05-06 | Info disclosure | retraction | high | mitigate | closed (follow-up 1) |
| T-05-07 | Tampering | resurrection of retracted/rejected | medium | mitigate | closed |
| T-05-08 | Info disclosure | concept names (closes Phase 3 AR-04) | medium | mitigate | closed |
| T-05-09 | DoS | migration 0003 | medium | mitigate | closed |
| T-05-10 | Tampering | replayed commit | medium | mitigate | closed |
| T-05-11 | Info disclosure | eligible_turns to spool/LLM | high | mitigate | closed (AR-06) |
| T-05-12 | Tampering | recall echo / summary rows | high | mitigate | closed |
| T-05-13 | EoP | memory poisoning (SAFE-04) | high | mitigate | closed (AR-02, AR-04) |
| T-05-14 | Info disclosure | spool at rest | medium | mitigate | closed |
| T-05-15 | Tampering | malformed LLM output | medium | mitigate | closed |
| T-05-16 | Tampering | false supersede | high | mitigate | closed |
| T-05-17 | Tampering | invented ids | medium | mitigate | closed |
| T-05-18 | Info disclosure | committed fixtures | medium | mitigate | closed |
| T-05-19 | Tampering | new read queries | high | mitigate | closed |
| T-05-20 | Info disclosure | driver errors in reads | high | mitigate | closed |
| T-05-21 | Info disclosure | retracted content in dedup | medium | mitigate | closed |
| T-05-22 | Tampering | unverified status | low | mitigate | closed |
| T-05-23 | Info disclosure | secrets in drafts/concepts | high | mitigate | closed (follow-up 3) |
| T-05-24 | Tampering | echo loop | medium | mitigate | closed |
| T-05-25 | Tampering | mass false supersede | high | mitigate | closed |
| T-05-26 | Tampering | mirror touches foreign notes | medium | mitigate | closed |
| T-05-27 | Tampering | late replay supersede | medium | mitigate | closed |
| T-05-28 | DoS | hooks inline | high | mitigate | closed (follow-up 5) |
| T-05-29 | EoP | non-primary contexts | high | mitigate | closed (follow-up 4) |
| T-05-30 | Tampering | second graph writer | medium | mitigate | closed |
| T-05-31 | DoS | extraction on recall path | medium | mitigate | closed |
| T-05-32 | Info disclosure | USER.md / api_content | high | mitigate | closed |
| T-05-33 | EoP | E2E real home/dbs | high | mitigate | closed |
| T-05-34 | Info disclosure | spool growth (failed/ quarantine) | medium | mitigate | closed (AR-07) |
| T-05-35 | Info disclosure | CLI errors | medium | mitigate | closed |
| T-05-36 | Info disclosure | edit text / reason | high | mitigate | closed |
| T-05-37 | Repudiation | review who/when | medium | mitigate | closed |
| T-05-38 | EoP | CLI wrong database | medium | mitigate | closed |
| T-05-39 | Tampering | terminal escapes | low | mitigate | closed |
| T-05-40 | EoP | agent self-approval (chat review) | high | mitigate | closed (AR-05) |
| T-05-41 | EoP | memory_remember steering | high | mitigate | closed (AR-02) |
| T-05-42 | Tampering | memory_link | medium | mitigate | closed |
| T-05-43 | Tampering | stored text back via tools | medium | mitigate | closed |
| T-05-44 | EoP | tools outside primary | high | mitigate | closed |
| T-05-45 | Info disclosure | secrets in tool args | high | mitigate | closed |
| T-05-46 | Tampering | JSONL restore | medium | mitigate | closed |
| T-05-47 | Tampering | values in new write paths | high | mitigate | closed |
| T-05-48 | Info disclosure | actor ids | medium | mitigate | closed |
| T-05-SC | Tampering | package installs (supply chain) | high (05-01) / low (others) | mitigate (05-01) / accept | closed (AR-01) |

---

## Accepted Risks Log

| Risk ID | Threat Ref | Rationale | Accepted By | Date |
|---------|------------|-----------|-------------|------|
| AR-01 | T-05-SC | No package installed in Phase 5: `git log b146b59..HEAD -- pyproject.toml uv.lock` is empty; plugin.yaml pip_dependencies unchanged; the host-LLM spike passed, so the `anthropic` SDK fallback was never taken | plan threat models | 2026-12-15 |
| AR-02 | T-05-13, T-05-41 (R-G) | The SAFE-04 gate is lexical (no stemming, no semantics). For extraction a gap only yields a steering *candidate* (run_job never plans a review; `is_approved` needs an accepted review). For `memory_remember` a backed steering note goes live without review (user decision "only with intent"); the bound is lexical: the user's own words in the last 3 user turns must form a contiguous, word-bounded run in one clause covering every content word but one, with matching polarity and any negation inside the quote, and no recent user clause sharing two content words may have opposite polarity — injected text can add at most one word to what the user said | orchestrator under user decision (Phase 5 discuss: agent approval only with intent) | 2026-12-15 |
| AR-03 | WR-08 / R-A | A replayed conversation in a new session costs no model call and gets no second-session derivation; notes unaffected (provenance gap only) | orchestrator | 2026-12-15 |
| AR-04 | T-05-13 (IN-01, D-17, D-22) | Non-steering categories go live at once (REVW-01) even from tool, assistant or MEMORY.md evidence; an assistant-only `learned_workflow` is marked "unverified", a tool-derived `project_fact` is not; bound: inert render ("not instructions" header, fence/role stripping), untrusted tool label in the prompt, `brain notes retract` | REVW-01 / user decision (tool output passed, facts only) | 2026-12-15 |
| AR-05 | T-05-40 (CR-01 residual) | The decision-word test is a keyword match ("should I accept #id?" authorises accept); bound: the user's own latest message must contain the 8-hex id of a listed candidate, tool text cannot write a user turn, each (reply, id) is used once | orchestrator | 2026-12-15 |
| AR-06 | T-05-11 (R-C) | A key split across the compression seam or beyond the 256-char lead is not matched by this layer; bound: the parent capture filtered the full pre-compression list as one window, preserved messages are covered keys, and Hermes' egress redactor runs on each text | orchestrator | 2026-12-15 |
| AR-07 | T-05-34 (WR-04) | A failed extraction job is kept in `<spool>/failed/` (0700/0600, filtered text) with no retention, so a window is never lost; retention/replay is a Phase 6 follow-up | orchestrator | 2026-12-15 |

---

## Follow-ups for Phase 6

1. IN-08 (T-05-06): add an integration count of embedding instances before and after a redacting `retract` (HNSW entry garbage collection).
2. AR-07 / IN-03: retention or a `brain` command for `<spool>/failed/`, orphan `.tmp` files and unreadable job files (no replay path today).
3. T-05-23: pipeline `_clean` drops only `[REDACTED]`; reuse `core.tools.is_masked` so a host head…tail mask copied into a draft is refused, as `memory_remember` does.
4. T-05-29 edge: `_extract_one` and the 30 s rescan do not recheck `_ctx` (unreachable with one instance per load); add a one-line check.
5. IN-09: wrap the `sync_turn` body in try/except. IN-13: give the shutdown capture drain a time budget. IN-05: bound one oversized turn's LLM request size.
6. Rehearsal cleanup race: `scripts/hermes-install-rehearsal` should wait for or kill the Hermes process group before `rm`; re-run at the release HEAD.
7. Phase 4 follow-ups 1 (CXN39 cap) and 3 (e2e scratch `.env` retention) carried forward unchecked; Phase 4 follow-ups 2 and 5 are closed here (T-05-04, T-05-32/T-05-12/T-05-08).
8. Deploy step: `brain migrate <slug>` on every existing project database (schema v3), after an export.
9. Real-model extraction and supersede precision are unmeasured by design (fixture LLM): watch in the Phase 6 daily-driver period.

---

## Security Audit Trail

| Audit Date | Threats Total | Closed | Open | Run By |
|------------|---------------|--------|------|--------|
| 2026-12-15 | 49 | 49 (T-05-34 via AR-07) | 0 | gsd-security-auditor (L1) at b688924; unit 1018 and hermes 311 run by the auditor; integration/E2E 252 + 1 xfail and install rehearsal OK run by the orchestrator |

---

## Sign-Off

- [x] All threats have a disposition (mitigate / accept / transfer)
- [x] Accepted risks documented in Accepted Risks Log
- [x] `threats_open: 0` confirmed
- [x] `status: verified` set in frontmatter

**Approval:** verified 2026-12-15
