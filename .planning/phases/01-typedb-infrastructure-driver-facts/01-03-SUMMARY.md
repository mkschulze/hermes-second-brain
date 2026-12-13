---
phase: 01-typedb-infrastructure-driver-facts
plan: 03
subsystem: testing
tags: [typedb, driver-facts, given_rows, vectors, boundary]

requires:
  - phase: 01-02
    provides: "scratch/driver/settings fixtures, Scratch helper, --load-brain-env"
provides:
  - "typedb_brain.core.boundary: bindable_text, bindable_key, threshold_literal"
  - "Regression tests for RESEARCH facts F1-F11 (bound text, NUL, surrogate, vector bind/search/read-back, threshold and limit not bindable, invalid vectors, function wrapping)"
affects: [01-04, phase-02, phase-03]

actuals:
  tokens: 9000
  tasks: 2
  commits: 3

tech-stack:
  added: []
  patterns:
    - "Only threshold_literal output (or a fixed test constant for server pins) enters query text; text and vectors go through given_rows"
    - "Upstream-behaviour pins (NUL truncation, REP257) fail loudly if a later RC changes them"

key-files:
  created:
    - src/typedb_brain/core/__init__.py
    - src/typedb_brain/core/boundary.py
    - tests/unit/test_boundary.py
    - tests/integration/test_bound_params.py
    - tests/integration/test_vectors.py
  modified: []

key-decisions:
  - "bindable_text strips NUL, bindable_key rejects it, both reject lone surrogates with ValueError (D-10)"
  - "threshold_literal restricts to finite floats in [-1, 1]; server accepts more (F6/F7) but we do not"
  - "Lone surrogate through the driver raises TypeError matching concept_new_string (observed, asserted exactly)"

requirements-completed: [INFR-02]

duration: ~15min
completed: 2026-12-13
status: complete
plan_head_before: 93e706b68c5641a9ecfaf6c732c2167af528236d
plan_head_after: 6a0d883101a3afc904664ce4b812e34e7fee33f9
---

# Phase 1 Plan 03: Boundary helper and value-path driver facts Summary

**`typedb_brain.core.boundary` (NUL strip/reject, surrogate check, validated similarity-threshold literal) plus 56 passing tests proving RESEARCH facts F1-F11 against the live rc1 server.**

## Accomplishments

- All 12 F1 payloads (quotes, backslashes, CRLF/tab, unicode+emoji, U+2028/2029, braces/semicolon/backtick, TypeQL-looking text, injection string, empty, single space) round-trip byte-exact through `given_rows`; the injection payload leaves exactly one note and no `pwn` note.
- NUL pinned: raw `null\x00byte` reads back `null` (driver truncates); `bindable_text` output reads back `nullbyte`; raw key `k\x00a` is stored as `k`; `bindable_key` raises.
- Lone surrogate: driver raises `TypeError` (`concept_new_string`), `bindable_text` raises `ValueError` first.
- Vectors: bind as `vector(4,"float32")`, search ordered by similarity above a floor (a, b at 0.5), 768-dim read-back equals float32-rounded input exactly.
- Threshold not bindable (REP257 for both `given $t: double` and `let $t = 0.5`); `limit $l` is TQL03; inf/nan/-inf literals rejected by the server; finite out-of-range literals accepted by the server (hence our [-1, 1] restriction).
- Invalid vectors: NaN insert DVL23, NaN and zero-norm query COR33, wrong dimension GVN7.
- Function wrapping: vector parameter + literal threshold works; `$t: double` parameter rejected with REP257.

## Final runs

- `uv run pytest`: 53 passed, 39 deselected (no server needed).
- `uv run pytest --load-brain-env -m integration`: 39 passed (4 from 01-02, 17 bound params, 18 vectors).
- `ruff check .` and `ruff format --check .` clean.

## Test node ids (for docs/driver-facts.md, Plan 01-04)

Unit (`tests/unit/test_boundary.py`, 33 tests): `test_bindable_text_leaves_f1_payloads_unchanged[*]` (12), `test_bindable_text_strips_nul`, `test_bindable_text_rejects_lone_surrogate`, `test_non_str_raises_type_error[*]` (2), `test_bindable_key_passes_normal_key`, `test_bindable_key_rejects_nul`, `test_bindable_key_rejects_lone_surrogate`, `test_threshold_literal_is_repr_of_float[*]` (8), `test_threshold_literal_rejects_non_finite_and_out_of_range[*]` (6).

`tests/integration/test_bound_params.py`:
- F1: `test_bound_text_roundtrip_byte_exact[plain|quote|backslash-combo|trailing-backslash|crlf-tab|injection|unicode-emoji|braces-semi-tick|typeql-text|u2028-u2029|empty|space]`, `test_injection_payload_inserts_nothing_else`
- F2: `test_nul_is_truncated_by_driver`, `test_bindable_text_output_round_trips`, `test_nul_in_raw_key_collapses_to_prefix`
- F3: `test_lone_surrogate_raises_in_driver`

`tests/integration/test_vectors.py`:
- F4: `test_vector_param_binds_and_search_orders_by_similarity`
- F5: `test_threshold_cannot_be_bound[given-double]`, `test_threshold_cannot_be_bound[let-variable]`
- F6: `test_threshold_literal_forms_accepted[0.5|1e-05|5e-324|0.0|-0.0|1.0|0.30000000000000004]`, `test_non_finite_threshold_literals_rejected_by_server[inf|nan|-inf]`
- F7: `test_threshold_is_a_floor_without_k`
- F8: `test_limit_cannot_be_bound`
- F9: `test_vector_read_back_is_exact_float32`
- F10: `test_invalid_vectors_rejected`
- F11: `test_search_wrapped_in_function_with_literal_threshold`

## Task Commits

1. Task 1 RED: `5270e0e` test(01-03): failing unit tests for the value-boundary helper
2. Task 1 GREEN: `10b7e9b` feat(01-03): boundary helper and bound-text round-trip facts F1-F3
3. Task 2: `6a0d883` test(01-03): vector and threshold facts F4-F11

## Deviations from Plan

**1. [Verification substitution] `uv run --env-file .env pytest` replaced by `uv run pytest --load-brain-env`** per the orchestrator note (secret-read hook blocks commands naming the env file). Same tests, same credentials path in Python. `scripts/brain-up` was not re-run because the server was already up and every integration run connected; it was not needed.

**2. [Process] Task 1 committed as RED then GREEN**, per TDD. The integration tests for Task 1 passed on the first run (they exercise server behaviour, not new code except the helper imports).

**3. [Style] ruff ISC004** forced the two unbindable-threshold query shapes into a module-level dict (`UNBINDABLE`) instead of inline `pytest.param` tuples. No behaviour change.

No test failed unexpectedly: the `TypeError` class for the surrogate case and every error code matched the RESEARCH evidence.

## Known Stubs

None.

## Threat Flags

None. T-01-10 (injection payload test), T-01-11 (NUL helper and pin), T-01-12 (threshold_literal, limit fixed) mitigations in place; no installs; scratch databases all `test_`-prefixed via the 01-02 fixture.

## Self-Check: PASSED

Files exist: src/typedb_brain/core/boundary.py, tests/unit/test_boundary.py, tests/integration/test_bound_params.py, tests/integration/test_vectors.py. Commits 5270e0e, 10b7e9b, 6a0d883 are ancestors of HEAD.
