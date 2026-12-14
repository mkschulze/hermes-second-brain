---
phase: 02-safety-kernel-schema-v1
fixed_at: 2026-12-14
review_path: .planning/phases/02-safety-kernel-schema-v1/02-REVIEW.md
iteration: 1
findings_in_scope: 13
fixed: 13
skipped: 0
status: all_fixed
---

# Phase 2: Code Review Fix Report

Two fixers ran in parallel worktrees (secret filter / adapters + CLI), merged into main.

| ID | Severity | Fix | Commit(s) |
|----|----------|-----|-----------|
| CR-01 | critical | keyword values masked through to whitespace incl. trailing punctuation (`_END` removed) | 0a44b3a |
| WR-01 | warning | explicit `=`/`:` assignment masks any 8+ char value (D-04 amendment, user decision) | 0a44b3a |
| WR-02 | warning | embedding attribute restricted to schema-defined names (v1: `embedding`) | 7ffee77 |
| WR-03 | warning | manifest shape fully validated before anything is created | 26a712e |
| WR-04 | warning | init arbitrated by the schema lock; never drops a database it did not create; failed cleanup surfaced | db165b0 |
| WR-05 | warning | versions.toml located repo-relative and validated before writing | 43724c2 |
| WR-06 | warning | Basic auth, pwd/psw/Kennwort, passw0rd variants, zero-width keyword splits | 0a44b3a |
| IN-01 | info | dead `_LOOPBACK` removed | c76282e |
| IN-02 | info | explicit missing `--env-file` reports "env file not found" | f47668f |
| IN-03 | info | failed export removes its directory or names it | 43724c2 |
| IN-04 | info | `leaked()` flags 4-gram fragments and tails stuck to [REDACTED] | 0a44b3a |
| IN-05 | info | JSONL restore compares against manifest counts | ead5fe9 |
| IN-06 | info | add_concept/add_mention report replay correctly; `_MUTATION` catches `delete links` | 0415be6, 726d7fe |

## Follow-up security-review rounds on the secret filter (after the code review)

- 3c08d62: PWD skipped only for path values (ODBC `;PWD=` masked); quoted prose passwords keep trailing punctuation significance; capped matches extended to end of token (Basic, prefix keys, bearer, last JWT segment, keyword values).
- d77e5d0: resume scanning at the match end, not the extended mask end.
- dd88e4f: bearer tail masks percent/colon/pipe tokens; bearer body admits `%`, `|`, `:` (not `://`).
- 54eeb7e, ff9d653: bearer body stops before a nested bearer/token keyword after any delimiter.

## Merge-time fix

- f17fca9: wire-spy test checks 8-char fragments across all texts (strict 4-gram check stays per text in the unit corpus); the two parallel fixers' changes conflicted only in test methodology.

## Known limits (documented, not fixed)

- JWT first/middle segment > 4096 chars not matched (unbounded would make repeated `eyJ` quadratic).
- Split-key squash pass capped at 512 chars.
- `UID=sa PWD=/x/y` (space-separated) treated as a shell path.
- Prose `the password is <letters only>` is an accepted false negative (tighter matching, D-04).
- Over-masking (safe direction): `token: Optional[str]`, `password: required`, a sentence period after a masked value, `token a:b-...` identifiers.

## Triage policy (user decision 2026-12-14)

From here on, secret-filter findings are triaged: realistic credential leaks are fixed; contrived variants are logged here as known limits.

- Logged, not fixed (ff9d653 follow-up): the nested-keyword stop can leave a bearer body under the 24-char threshold when a token of < 24 chars is immediately followed by a delimiter plus `bearer`/`token` (e.g. `Bearer <20 chars>/Bearer <B>`, `Bearer <20 chars>-token end`). B is still masked; the short first part is below the bearer threshold, which a standalone token of that length would be too. Realistic tokens do not embed a second keyword.
