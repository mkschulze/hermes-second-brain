# TypeDB driver facts

Valid for `typedb/typedb:3.16.0-rc1` (digest `sha256:48bfd0d2b1be8c516c566b5fc49033c8973495d1a6942b1bb4b93bb0fe4adae7`, pinned in `versions.toml`) with `typedb-driver==3.16.0rc0`. Recorded 2026-12-14.

Re-run the whole suite (unit and integration) on every RC bump; see "Commands and RC-bump procedure". A fact whose proving test starts failing after a bump means the behaviour changed upstream: re-read the row, decide, and update this file together with the code.

## Facts

Each row is backed by a pytest node id (parameter suffixes omitted) or says why it is research-only. Evidence strings are quoted from the research runs and the tests.

| id | fact | evidence | consequence for Phases 2-3 | proved by |
|----|------|----------|----------------------------|-----------|
| F1 | Text binds byte-exact through `given_rows` for quotes, backslashes, CRLF and tab, unicode and emoji, U+2028/2029, braces, semicolons, backticks, TypeQL-looking text, an injection string, the empty string and a single space | query `given $i: string, $c: string; insert $n isa note, has note_id == $i, has content == $c;`; the injection payload leaves exactly one note and no `pwn` note | `given_rows` is the only path for text; escaping is a backstop at most | tests/integration/test_bound_params.py::test_bound_text_roundtrip_byte_exact; tests/integration/test_bound_params.py::test_injection_payload_inserts_nothing_else |
| F2 | NUL is silently truncated by the driver | `'null\x00byte'` reads back as `'null'`; a key `k\x00a` is stored as `k` | `bindable_text` strips NUL from free text, `bindable_key` rejects it (D-10); see "NUL handling" | tests/integration/test_bound_params.py::test_nul_is_truncated_by_driver; tests/integration/test_bound_params.py::test_bindable_text_output_round_trips; tests/integration/test_bound_params.py::test_nul_in_raw_key_collapses_to_prefix |
| F3 | A lone surrogate raises in the driver | `TypeError` mentioning `concept_new_string`; `bindable_text` raises `ValueError` first | validate at the boundary before binding | tests/integration/test_bound_params.py::test_lone_surrogate_raises_in_driver |
| F4 | A vector query parameter binds as `vector(N,"float32")` from a Python `list[float]`; search is ordered most similar first | identical vectors score `0.9999999999019027`, not `1.0` | assert scores with a tolerance; a threshold of `1.0` returns nothing | tests/integration/test_vectors.py::test_vector_param_binds_and_search_orders_by_similarity |
| F5 | The similarity threshold cannot be bound (`given $t: double`, or `let $t = 0.5`) | `[REP257] Invalid cosine_similarity_search usage (third argument must be a numeric literal threshold).` | threshold is query text, built only by `typedb_brain.core.boundary.threshold_literal` | tests/integration/test_vectors.py::test_threshold_cannot_be_bound |
| F6 | Finite float literals are accepted as the threshold; `inf`, `nan`, `-inf` are rejected by the server | `inf` and `nan`: REP257; `-inf`: TQL03 (expected a numeric literal); `0.5`, `1e-05`, `5e-324`, `0.0`, `-0.0`, `1.0`, `0.30000000000000004` accepted; the server also accepts values outside [-1, 1] | `threshold_literal` emits `repr(float(x))`, finite and within [-1, 1] only | tests/integration/test_vectors.py::test_threshold_literal_forms_accepted; tests/integration/test_vectors.py::test_non_finite_threshold_literals_rejected_by_server |
| F7 | The threshold is a floor; the search has no k | threshold 0.5 returns a, b; 0.0 returns a, b, c; -1.0 returns all | always pair with a fixed `limit` literal | tests/integration/test_vectors.py::test_threshold_is_a_floor_without_k |
| F8 | `limit $l` cannot be bound | `[TQL03]` expected an integer literal | `limit` is a fixed or validated int literal | tests/integration/test_vectors.py::test_limit_cannot_be_bound |
| F9 | Vector read-back is exact float32 | 768-dim round trip equals the float32-rounded input exactly | compare read-back against `struct.unpack('f', struct.pack('f', x))`, not the original double | tests/integration/test_vectors.py::test_vector_read_back_is_exact_float32 |
| F10 | Invalid vectors are rejected server-side | NaN insert `[DVL23]`; NaN query vector and zero-norm query vector `[COR33]`; wrong dimension `[GVN7]` | an all-zero embedding is an error to catch, not "no result" | tests/integration/test_vectors.py::test_invalid_vectors_rejected |
| F11 | A schema function may wrap the search when the vector is a function parameter and the threshold is a literal in the body; a `$t: double` parameter is rejected | `fun sim($v: vector(4,"float32")) -> { note, double }` works; REP257 for a bound threshold | a function fixes one threshold; a per-model threshold lives in the query text | tests/integration/test_vectors.py::test_search_wrapped_in_function_with_literal_threshold |
| F12 | The plain exclusion `not { supersession (older: $n); }` is exact at 64, 100, 200 and 300 links, right after commit and after a 1.5 s wait, with no duplicate rows | expected id set computed in Python, compared per shape | exclusion may stay in TypeQL for this shape | tests/integration/test_negation_shapes.py::test_exclusion_shapes_after_stats_wait |
| F13 | The RECL-03 nested exclusion (`not { supersession (older: $n, newer: $m); { $m isa project_fact; } or { review (note: $m) has decision "accepted"; }; }`) and the positive `or` recall are exact at the same sizes and waits | as F12 | exclusion may stay in TypeQL for this shape | tests/integration/test_negation_shapes.py::test_exclusion_shapes_after_stats_wait |
| F14 | Nested schema functions work, including a function call inside `not {}` (`is_recallable`, called with `let $r in is_recallable($n)` after a `sim` search, and joined with `$r is $n`) | both function shapes return exactly the expected ids at the same sizes and waits | policy can live in schema functions | tests/integration/test_negation_shapes.py::test_exclusion_shapes_after_stats_wait |
| F15 | typedb/typedb#8061 reproduces on rc1: negation over 65 or more instances returns an empty result after the statistics update, with no error | research: 63 and 64 instances `[['t2-gap'], ['t2-gap']]`; 65 and more `[['t2-gap'], []]` (second entry after the wait) | never trust a negation shape that has no regression test; see "Known upstream bugs" | tests/integration/test_negation_shapes.py::test_8061_canary_negation_over_65_instances |
| F16 | typedb/typedb#8063 crashes the server process on rc1 | at 100 emissions, 1 s after commit: `The connection has been closed unexpectedly`, container `Exited (1)`, panic at `executor/read/immediate_executor.rs:318:51` | never run it against hermes-brain-typedb or in the suite | research-only: never executed here (it kills the server for every project) |
| F17 | 8 reader threads and 1 writer thread on one shared `Driver` work, one transaction per operation | 240 searches each returning 10 rows, 30 writes, 530 notes, no errors | one `Driver` per provider instance; undocumented upstream, so keep the test | tests/integration/test_transactions.py::test_readers_and_one_writer_share_one_driver |
| F18 | Of two concurrent commits of the same `put`, the loser fails at commit with `[STC2]` (isolation conflict); a retried `put` keeps exactly one concept | `[STC2] Commit in database '...' failed with isolation conflict: Transaction uses a lock held by a concurrent commit.` | writer wrapper catches STC2 and retries with backoff; `put` stays idempotent | tests/integration/test_transactions.py::test_concurrent_put_same_concept_conflicts_with_retryable_stc2 |
| F19 | A duplicate `@key` insert: in a race on a fresh key the loser gets STC2; once the key is committed a retry raises `[CNT9]` | CNT9 `Constraint '@unique' has been violated` | STC2 is retryable, CNT9 is not | tests/integration/test_transactions.py::test_duplicate_key_race_then_retry_is_key_violation |
| F20 | Disjoint inserts from two transactions both commit; concurrent updates of one attribute on one note conflict with STC2 | `last_used_at` updated to two different values on the same note | `last_used_at` touches must go through one writer, coalesced | tests/integration/test_transactions.py::test_disjoint_inserts_commit_but_same_attribute_update_conflicts |
| F21 | `databases.create` on an existing name returns `None` without error; getting a missing database and deleting it raises `[SRV3] Database '<name>' not found.` | asserted in the test | "created only by `brain init`" cannot rely on create failing; check `contains` first | tests/integration/test_transactions.py::test_database_create_existing_returns_none_and_get_missing_raises |
| F22 | Database names with hyphens are legal; create plus schema takes about 70 ms, delete about 8 ms | research timing | per-test throwaway databases are cheap; fixtures use `test_` plus `uuid4().hex` | research-only: informational timing, not asserted |
| F23 | Hung server: a driver with `request_timeout_millis=2000` fails a new connection after 2.0 s and an existing call after about 4 s (one retry); a refused port fails immediately | research run with `docker pause` | Phase 4 circuit-breaker budgets: a hung call costs about twice the request timeout | research-only: needs pausing the server, so it is not run against hermes-brain-typedb; Phase 4 re-measures on a throwaway container |
| F24 | `driver.server_version()` reports `TypeDB CE` and `3.16.0-rc1` | `ServerVersion('TypeDB CE 3.16.0-rc1')` | smoke test compares both fields against `versions.toml` | tests/integration/test_server.py::test_server_and_driver_match_pins |

## Open questions

Both were open at the start of Phase 1 and are settled by tests.

1. **Threshold binding.** Not bindable (REP257 for both `given` and `let`, F5). Use `typedb_brain.core.boundary.threshold_literal` (a finite float within [-1, 1], emitted as `repr(float(x))`). `limit` is a fixed int literal (F8). The query vector binds (F4). Pinned by tests/integration/test_vectors.py::test_threshold_cannot_be_bound, so a later RC that allows binding fails loudly and prompts a redesign.
2. **`not {}` at 200+ links.** Correct for the plain exclusion, the RECL-03 nested exclusion, the positive `or` recall and both function-based shapes at 64, 100, 200 and 300 supersession links, right after commit and after a 1.5 s statistics wait (F12-F14, tests/integration/test_negation_shapes.py::test_exclusion_shapes_after_stats_wait). Exclusion may stay in TypeQL for exactly these shapes; any new shape needs its own regression test first. If a shape test fails after an RC bump, the exclusion moves to Python set logic (the research confirmed the Python set computation gives the same sets). The slowest single query in the shape test was 64 ms at 300 links.

## Known upstream bugs

- **typedb/typedb#8061: wrong empty result.** A negation over 65 or more instances returns an empty result about a second after commit, with no error (F15). It is carried as a strict xfail canary (`pytest.mark.xfail(strict=True, raises=AssertionError)`). If upstream fixes it, the test XPASSes, strict mode turns that into a suite failure, and that is the signal to re-evaluate the `not {}` policy above. A `RuntimeError` in the canary means its setup is broken (the right answer was not returned right after commit) and is deliberately not hidden by the xfail.
- **typedb/typedb#8063: server process exits with code 1 on a read query.** At about 100 instances, 1 s after commit, a read query panics the Rust process (F16). The shape is the #8061 shape with an actor that uses the techniques, joined before the negation. The research recorded the added fragment as `$a isa actor; usage (user: $a, used: $t);` placed before the negation; it did not preserve the full query text, so the schema for `actor` and `usage` below is a reconstruction from that fragment, not a verbatim copy:

  ```
  match $t isa technique, has name $n;
        $a isa actor; usage (user: $a, used: $t);
        not { coverage (technique: $t, source: $s); emission (source: $s); };
  select $n;
  ```

  It must never run against `hermes-brain-typedb`, in the suite, or in the package. A negative grep over `tests/` and `src/` guards this (`isa actor`, `usage (`). Re-check it only by hand, on a throwaway container on a free port.
- **typedb/typedb#8062 and #8065: duplicate-row family.** The shape test asserts that no shape returns duplicate ids.

## NUL handling (ROADMAP Phase 1 criterion 2)

Bound text is byte-exact for quotes, backslashes and unicode (F1). NUL does not round-trip: the driver passes a C string, so it truncates at the first NUL (F2). Per D-10, `bindable_text` strips NUL from free text and `bindable_key` rejects it, so two distinct keys can never collapse into one. Both helpers reject lone surrogates (F3). tests/integration/test_bound_params.py::test_nul_is_truncated_by_driver pins the truncation, so an upstream fix is noticed. The helpers themselves are covered without a server by tests/unit/test_boundary.py::test_bindable_text_strips_nul and tests/unit/test_boundary.py::test_bindable_key_rejects_nul.

Note for Phase 2: its criterion 3 still lists NUL among byte-exact values and must be read through this section.

## User and permission model (CE rc1)

- Only admin and non-admin exist. There are no per-database permissions.
- The `brain` user can create, alter and delete any database, including ones it did not create. Isolation between projects is therefore enforced in code: the `test_` prefix guard in the test fixtures now, a database-name allow-list in Phase 2.
- A non-admin user cannot list, create or read other users, but can read itself and rotate its own password.
- Rotating a password invalidates open sessions (`[CXN16] Invalid credential supplied` on the next call); open a fresh driver afterwards.
- The lockout recovery path via the server admin socket (`typedb admin ... user reset-password`) is unverified (research assumption A2). If the env file is lost while the volume persists, that is the non-destructive route to try; otherwise the volume must be wiped.

## Commands and RC-bump procedure

- Start the server and provision: `scripts/brain-up`.
- Unit tests (no server): `uv run pytest`.
- Integration tests (server up): `uv run --env-file .env pytest -m integration`, or equivalently `uv run pytest --load-brain-env -m integration`. The expected result is every test passed, with the #8061 canary reported as `1 xfailed`.
- Before any version change follow `docs/runbooks/rc-bump.md`: it starts with `uv run brain export --all`, before any pin or image change. `uv run pytest -m rehearsal` is the fresh-server check (throwaway containers, restore in both formats) and runs against the new image. Then run both test commands above. The unit test `tests/unit/test_infra.py` catches compose and pin drift.
