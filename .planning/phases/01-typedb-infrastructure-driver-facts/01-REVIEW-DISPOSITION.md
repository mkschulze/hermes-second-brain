---
phase: 01-typedb-infrastructure-driver-facts
review: 01-REVIEW.md
updated: 2026-12-14
---

# Phase 1: Review Disposition

| ID | Severity | Finding | Disposition | Evidence |
|----|----------|---------|-------------|----------|
| WR-01 (pass 1) | warning | Non-loopback TYPEDB_BRAIN_ADDRESS sends passwords in plaintext (TLS off) | fixed | 917dcd9 |
| WR-02 (pass 1) | warning | brain-up raw traceback on driver/OS errors; admin driver not closed | fixed | 67cdf44 |
| WR-03 (pass 1) | warning | read_env_file diverges from uv --env-file on quotes / no-`=` lines | fixed | cc06863 |
| WR-01 (pass 2) | warning | Duplicate .env keys: uv keeps first, read_env_file kept last | fixed | ee09399 |
| IN-01 | info | UnicodeDecodeError / TOMLDecodeError still escape main() with a traceback | open (deferred) | operator-facing only |
| IN-02 | info | Loopback guard only in Settings.from_env, not Settings()/connect()/provision() | open (deferred) | revisit in Phase 4 plugin wiring |
| IN-03 | info | Shell-exported vars override .env under uv --env-file; brain-up ignores them | open (deferred) | document |
| IN-04 | info | Nits: wrong test comment; `.env created` not printed on later failure; "Invalid credential" text match (use CXN16); cwd-relative paths; non-atomic ensure_env_file | open (deferred) | re-check text match on each RC bump |
