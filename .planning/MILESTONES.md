# Milestones

## v1.0 Second Brain v1 (Shipped: 2026-12-16)

**Phases completed:** 6 phases, 52 plans, 9 tasks

**Key accomplishments:**
- One command (scripts/brain-up) starts a digest-pinned, loopback-only TypeDB 3.16.0-rc1 container, rotates the default admin password and creates or syncs the dedicated `brain` user, with `.env` written once at mode 600 and never printed.
- Bound round trip as the brain user in dropped test_ databases, versions.toml pin smoke check wired into brain-up, and proof that users, databases and rows survive docker compose down + up.
- `typedb_brain.core.boundary` (NUL strip/reject, surrogate check, validated similarity-threshold literal) plus 56 passing tests proving RESEARCH facts F1-F11 against the live rc1 server.
- Shared-driver concurrency and conflict semantics (STC2 retryable, CNT9 not), five `not{}` exclusion shapes exact at 64-300 links before and after the statistics wait, the #8061 canary as strict xfail, and the committed `docs/driver-facts.md` that Phases 2-3 build on.
- Migration 0002 ships `is_approved` and `is_recallable` as TypeQL functions; they equal a Python mirror at 64, 100, 200 and 300 supersession links right after commit and after the 1.5 s statistics wait, with no duplicate rows.
- All three recall legs and the trace exclusion reasons now run against a real TypeDB project through `brain recall --trace`, with every read shape proven exact and duplicate-free before and after the 1.5 s statistics wait.
- Dev-only eval runner that seeds a throwaway test_ TypeDB database from fixtures plus a seeded background, recalls every dev query through the real engine at a fixed clock, and writes a result file under the pinned `typedb-brain-eval/1` schema.
- Every eval run now proves cross-project isolation (marker note in a second project, 114 probes on the eval project, control on A, 0 leaks or the run raises), and the runner can ablate the legs, sweep the floors and override one RecallConfig field per run.
- First dev baseline recorded on the real stack with embeddinggemma-300m (hit@5 0.8163 [0.7282, 0.8805] over 98 gold queries, stale-leak 0, canary 0 leaks with passing control); jina-v2-base-de tied at its own chosen floors (p = 0.6476) and the user kept gemma.
- Heldout target fixed at hit@5 0.7163 (untuned gemma baseline 0.8163 minus 0.10) in its own commit, gemma floors calibrated to 0.42/0.42 from the dev sweep (dev hit@5 0.8265), and four single-field trials all McNemar ties, so no recall default changed.
- Hermes' real loader loads TypeDBBrainProvider from a scratch HERMES_HOME symlinked to src/typedb_brain, with config-only availability checks and a pinned-clone contract tier.
- prefetch runs the Phase 3 recall through the Backend in a 1.5 s deadline thread behind an in-flight guard and breaker, returns the inert block through Hermes' real MemoryManager, and returns "" on every failure with at most one stall per cool-off window.
- sync_turn strips fences, filters secrets inline across a rolling tail, and hands each primary turn to one bounded-queue writer thread that stores it as an episode; a contract suite on the real Hermes ABC and MemoryManager closes the plugin's host contract.
- `scripts/hermes-install-rehearsal` installs the committed HEAD with the documented `file://...#src/typedb_brain --ref <sha> --enable --yes-deps` command into a scratch Hermes home, validates it and loads it on v1.0.2 and, without reinstalling, on v1.0.3; the contract suite also passes on v1.0.3 and current main.
- A primary session with no cached model posts one size notice, downloads on the warm-up thread and gets recall without a restart; no other context ever downloads, prefetch never waits, and a failure is reported once and left to the next session.
- Pure, gated dedup/supersede policy (deterministic ids, number/date/negation token guard, index-only reconcile prompt, six gates that turn an unsafe "supersedes" into "contradicts") measured on 96 synthetic DE+EN pairs, with T_dup/T_rel calibrated offline with the cached embeddinggemma model.
- Recalled notes get `last_used_at` written by the single writer thread at most once per note per 10-minute interval (and at shutdown) through one multi-row TypeDB transaction, and a write that keeps timing out on a healthy connection is dropped after 3 attempts instead of blocking the queue.
- Four contract-tier drills through Hermes' real MemoryManager prove a hung embedder, a raising extractor, a hung extraction embedding and a killed TypeDB leave the host's turn latency within 0.5 s of the no-fault p95, one oversized turn can no longer become an unbounded extraction request, and the e2e tier no longer keeps the brain password in a retained tmp_path.
- Control-first rehearsal proving, with 8-character windows at stride 1, that a purged API key is gone from the TypeDB database files, new export (jsonl and decompressed native), spool, this project's exports and the server log; plus the purge runbook and STOR-08 reworded to the A-4 scope

**Release:** tag `v0.1.0` (cc584a9), installable by 40-char SHA from the local `file://` repo; no milestone tag (release tags stay product-only). main carries review fixes WR-01..WR-06 for v0.1.1.
**Gates:** heldout hit@5 0.80 vs target 0.7163, 0 cross-project leaks (point-estimate pass; Wilson 95% 0.69-0.88); 50k-note prefetch p95 231 ms; daily-driver period confirmed by the user.
**Git range:** cb26cf6 (2026-12-13) to 116ea5f (2026-12-16), 448 commits; ~10k lines Python in src/typedb_brain (~34k incl. eval, tests, scripts).
**Closeout:** override_closeout. Phases 1-5 verification reports are fingerprint-stale after Phase 6 edits (all passed when written; integration check clean at HEAD). Audit: tech_debt (milestones/v1.0-MILESTONE-AUDIT.md).
Known verification overrides: 4 newly acknowledged, 0 carried forward from a prior close (see STATE.md Deferred Items)

---
