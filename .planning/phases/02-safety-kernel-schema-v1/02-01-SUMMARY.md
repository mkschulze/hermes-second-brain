---
phase: 02-safety-kernel-schema-v1
plan: 01
subsystem: safety-kernel
tags: [secrets, redaction, allow-lists, tdd, stdlib]
requires:
  - phase: 01
    provides: core.boundary.bindable_text
provides:
  - "core.secrets: SecretFilter.clean/clean_window, CleanText, ensure_clean, redact, redact_window, env_secret_values, FilterRefused, REDACTED, EGRESS_UNAVAILABLE"
  - "core.identifiers: NoteKind, LinkKind, Origin, Decision, SourceKind, label, ID_PATTERN, parse_id, EXTERNAL_REF_PATTERN, parse_external_ref"
  - "tests/secret_corpus.py seeded fake-credential corpus"
affects: [02-04-repository, phase-3-embedder, phase-4-sync-turn, phase-5-extractor]
tech-stack:
  added: []
  patterns: ["one CleanText choke point", "fail closed with FilterRefused from None", "closed StrEnum + label() for identifier positions"]
key-files:
  created:
    - src/typedb_brain/core/secrets.py
    - src/typedb_brain/core/identifiers.py
    - tests/secret_corpus.py
    - tests/unit/test_secrets.py
    - tests/unit/test_identifiers.py
  modified: []
key-decisions:
  - "Squashed split-key pass cuts a continuation segment made only of letters and hyphens (a normal word) for the lowercase-bodied families, so a key followed by prose does not swallow the next words"
  - "Fixed-length AWS key id skips that cut (its halves can be letters only)"
  - "Non-ASCII separators and corpus characters are built with chr() because ruff format rewrites \\u escapes into literal invisible characters"
patterns-established:
  - "Corpus fakes: drawn from random.Random(20261214); drawd() puts a digit at every 10th position so each split piece carries a D-04 digit"
duration: n/a
completed: 2026-12-14
status: complete
commits: 6
plan_head_before: 784f9584b5c031ff1c169862f3e0eb9a4cb95818
plan_head_after: 23bfe90c34d54042c726a887e7d4dc9640f4c934
actuals:
  tokens: 45000
  tasks: 3
  commits: 6
---

# Phase 2 Plan 01: Secret filter and identifier allow-lists Summary

Stdlib-only secret filter (one CleanText choke point, local layer first, fail closed, split-key aware) with a seeded fake-credential corpus, plus closed enums and strict id shapes for everything that reaches query text.

## What was built

- `core/secrets.py`: 21 pattern families with the D-04 body rule (digit or symbol in the body, direct and squashed pass), squashed pass for split keys (whitespace, CR/LF, zero-width, soft hyphen, quotes, plus, C0 controls; clipped at the third separator run), `redact_window` for chunk splits, `SecretFilter.clean/clean_window` (NUL stripped first, exact env values, optional egress second, `[redaction-unavailable]` refused, every failure becomes `FilterRefused` raised `from None`).
- `core/identifiers.py`: `NoteKind`, `LinkKind` (no supersession), `Origin`, `Decision`, `SourceKind`, `label()` (type must be exactly the enum class), `parse_id`, `parse_external_ref` (fullmatch plus credential refusal).
- Tests: 203 unit tests pass without Docker; ruff check and format clean; relative-import test still passes.

## Corpus sizes

| List | Size |
|------|------|
| SINGLE | 31 |
| SPLIT | 32 |
| SPLIT_WINDOWS | 5 |
| BENIGN | 15 |
| ACCEPTED_FALSE_NEGATIVES | 5 |

## Accepted false negatives (pinned by test)

| Id | Reason |
|----|--------|
| voyage-letters-only | D-04: a pa- body of letters only is indistinguishable from hyphenated prose |
| openai-legacy-letters-only | D-04: a legacy sk- body of letters only is not told apart from a long word |
| opaque-40 | No prefix and no keyword: a bare random string looks like any identifier |
| short-key-value | KEY=value bodies under 8 characters stay (max_tokens=128000 style config) |
| homoglyph-split | A fullwidth hyphen in the prefix defeats the prefix match (documented non-goal) |

## Deviations from Plan

None to the plan's behaviour. Notes:

- **[Rule 3 - Tooling]** `ruff format` rewrites unicode escapes such as the zero-width-space one into literal invisible characters (and ruff PLE2515 then flags them); the separator set and two corpus characters are built with `chr()` instead.
- **[Rule 1 - Bug avoided]** First design of the squashed pass would have masked up to two words after any complete key (`key costs 20 dollars` lost `costs`); added the plain-word cut described above. `my key <ANT> costs 20 dollars today` now keeps everything after the key.
- Task 2 RED commit was made by temporarily restoring the Task 1 implementation (no `git stash`), so the corpus tests were committed failing first.

## Known over-masking (safe direction, not fixed)

The KEY=value family also masks code assignments whose name contains `token`/`secret`/etc. and whose right side is 8+ characters with a symbol, e.g. `tokens = self.tokenize(text)` becomes `[REDACTED])`. This costs some recall text quality in developer chat; it never leaks. Revisit if the Phase 3 recall eval shows it.

## Known Stubs

None.

## Threat Flags

None.

## Self-Check: PASSED

Files and commits verified present before this section was written (secrets.py, identifiers.py, secret_corpus.py, both test files; six commits ancestor of HEAD).
