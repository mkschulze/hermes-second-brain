---
phase: 02-safety-kernel-schema-v1
reviewed: 2026-12-14T00:00:00Z
depth: standard
files_reviewed: 26
files_reviewed_list:
  - src/typedb_brain/adapters/typedb/connection.py
  - src/typedb_brain/adapters/typedb/errors.py
  - src/typedb_brain/adapters/typedb/export.py
  - src/typedb_brain/adapters/typedb/lifecycle.py
  - src/typedb_brain/adapters/typedb/migrate.py
  - src/typedb_brain/adapters/typedb/queries.py
  - src/typedb_brain/adapters/typedb/repository.py
  - src/typedb_brain/adapters/typedb/schema/0001_initial.tql
  - src/typedb_brain/adapters/typedb/values.py
  - src/typedb_brain/cli/__init__.py
  - src/typedb_brain/core/identifiers.py
  - src/typedb_brain/core/project.py
  - src/typedb_brain/core/secrets.py
  - src/typedb_brain/infra/settings.py
  - docs/runbooks/rc-bump.md
  - pyproject.toml
  - tests/conftest.py
  - tests/populate.py
  - tests/secret_corpus.py
  - tests/unit/test_secrets.py
  - tests/unit/test_structural.py
  - tests/unit/test_cli.py
  - tests/integration/test_safe_wire.py
  - tests/integration/test_export_restore.py
  - tests/integration/test_migrate.py
  - tests/rehearsal/test_fresh_server.py
findings:
  critical: 1
  warning: 6
  info: 6
  total: 13
  necessity: 1
status: issues_found
---

# Phase 2: Code Review Report

**Reviewed:** 2026-12-14
**Depth:** standard
**Files Reviewed:** 26
**Status:** issues_found

## Summary

The write path is in good shape. Every value is bound through `given_rows`. Labels pass through `label()` or a regex allow-list. Only `TOUCH_LAST_USED` and `SET_SCHEMA_VERSION` mutate. Driver messages never reach exceptions, logs or CLI output. Export directories are 0700 and files 0600, and nothing is overwritten. The migration runner re-checks the version under the schema lock. The unit suite (355 passed) and the integration suite (147 passed, 1 xfailed) are green. The rehearsal marker was not run, as instructed. I reproduced each finding below against the live code or the throwaway test server (probe scripts lived in the scratchpad; the one stray database my probe created was deleted).

The main concern is the secret filter. A standard `password=...` form leaks in full or in part when the value ends in punctuation (CR-01). Letters-and-hyphen passphrases after an explicit `password`/`secret` keyword are not masked, and that case is not on the accepted-false-negative list (WR-01). The filter has no performance trap: 1 MiB pathological inputs (repeated `://:`, `PASS` runs, `sk-ant-` runs, unterminated PEM, escaped quotes) all finished in 0.15 to 0.5 s.

The other warnings are about restore and init robustness. A schema/attribute mismatch is accepted at init time (WR-02). A malformed manifest crashes restore after the database exists (WR-03). Init cleanup is racy and can fail silently (WR-04). Export provenance depends on the current directory (WR-05).

## Critical Issues

### CR-01: `_END` look-behind leaves the tail of a password unmasked, or the whole of an 8-character one

**File:** `src/typedb_brain/core/secrets.py:85,103`
**Issue:** `_value()` builds the unquoted value as `\S{8,512}` followed by `_END = (?<![.,;:!?)])`, so a value may not end in punctuation. The regex engine backs off to a shorter match instead of consuming the punctuation. Reproduced with `redact()`:

- `password=Summer1!` returns unchanged. The value is 8 characters ending in `!`, and the 7-character remainder is below the minimum, so the whole credential is stored.
- `password=Passw0r!` and `password=Abcdef1)` also return unchanged.
- `password: Winter24!!` returns `[REDACTED]!!`.
- `DB_PASSWORD=Pa55word!` returns `[REDACTED]!`.
- `ssh_pass = Zx9!Zx9!Zx9!` returns `[REDACTED]!`.
- `password is Spring2024.` returns `[REDACTED].`.

Passwords ending in `!`, `.`, `?` or `)` are common. The 8-character case is a full bypass of the "never contains a secret" core value through the most ordinary syntax. Longer values leak their trailing punctuation, which is a smaller disclosure. None of these cases is on `ACCEPTED_FALSE_NEGATIVES`, and the "short-key-value" entry covers bodies under 8 characters, not this.
**Fix:** Do not let sentence-punctuation handling shorten a match below the minimum or leave secret characters behind. The simplest fail-closed choice is to drop `_END` for the keyword families and accept that a trailing `.` or `,` is masked along with the value. A narrower alternative:
```python
# unquoted: consume the whole token; the trailing-punctuation trim is only cosmetic
alt(r"\S", post="")   # drop _END
```
Add `password=Summer1!`, `password=Passw0r!` and `ssh_pass=Zx9!Zx9!Zx9!` to `SINGLE` in `tests/secret_corpus.py`, and assert that no character of the secret survives. `leaked()` only checks 16-character windows, so it cannot see a 1-character tail leak.

## Warnings

### WR-01: Letters-only values after an explicit password keyword are not masked, and the case is not documented

**File:** `src/typedb_brain/core/secrets.py:253-258` (body rule applied to keyword families `:109-113`)
**Issue:** D-04 ("a suspected key body must contain a digit or a symbol") is applied to `key-value-secret` and `key-value-token` bodies as well as to prefix families. It is the right rule for `pa-...`, but here the keyword already says "credential". Reproduced as unchanged:

- `password: correcthorsebatterystaple`
- `the password is correcthorsebattery`
- `password=correct-horse-battery-staple`
- `SECRET_KEY=django-insecure-abcdefghijklmnop`
- `token=abcdefghijkl`
- `PASSWORD=aaaaaaaa`

Diceware and passphrase-style passwords are exactly letters plus hyphens. The accepted-false-negative list only justifies prefix-less and prefix-only cases (D-04 prose: "oddly shaped real keys"). The CONTEXT text for D-04 talks about "a suspected key body", not about values explicitly named password or secret.
**Fix:** Set `body_rule=False` for the two `_keyword_family` families, or limit it to the `letter=True` token family. If the false-positive cost on prose such as "the password is required" matters (8+ characters, no digit), keep the rule only where the value is not quoted and not followed by whitespace-then-more-words. Whichever way this goes, record the decision in `ACCEPTED_FALSE_NEGATIVES` so the next review does not rediscover it.

### WR-02: `EmbeddingConfig.attribute` can differ from the attribute schema v1 defines, and init accepts it

**File:** `src/typedb_brain/core/project.py:10,51`, `src/typedb_brain/adapters/typedb/schema/0001_initial.tql:29`, `src/typedb_brain/adapters/typedb/lifecycle.py:44-52`
**Issue:** Schema v1 hard-codes `attribute embedding, value vector(__EMBEDDING_DIM__, ...)`. `EmbeddingConfig` allows `embedding(_[a-z0-9]+)?`, and `create_project_db` stores `embedding.attribute` in `brain_meta` without checking it against the schema. Reproduced with `attribute="embedding_v2"`: init succeeds, then the first `add_note(..., embedding=...)` fails with `WriteFailed (INF2)`. Export counts (`count_owned("embedding_v2")`) would hit the same error. The database passes the gate and fails on first use, and only the code seems to prove it is unusable.
**Fix:** Until a migration actually introduces a second attribute, reject it where the schema is filled in:
```python
def initial_schema(embedding):
    if embedding.attribute != "embedding":
        raise ValueError("schema v1 defines only the attribute 'embedding'")
```
This is raised before any driver call because `queries.initial_schema(embedding)` is evaluated inside the `try`; move the check ahead of `databases.create`, or call `initial_schema` once before creating the database.

### WR-03: `read_manifest` validates too little; a malformed manifest crashes restore after the database exists

**File:** `src/typedb_brain/adapters/typedb/export.py:193-214`, `src/typedb_brain/adapters/typedb/lifecycle.py:111-129,154-161`
**Issue:** Only `files` is type-checked. `counts`, `embedding` and `schema_version` are accessed but not typed. Reproduced with `"counts": [1, 2]` and the file hashes left valid: `restore_project_db` imports the native snapshot, then `_check_counts` raises `AttributeError: 'list' object has no attribute 'keys'`. That is not a `BrainError`, so the CLI prints only `brain: failed (AttributeError)`, and a restored database named by the user is left behind. A retry then fails with `ProjectExists`. The sha256 check guards the data files but not the manifest, so any hand-edited or truncated-and-rewritten manifest reaches this.
**Fix:** In `read_manifest`, check `isinstance(manifest["counts"], dict)`, `isinstance(manifest["embedding"], dict)`, `type(manifest["schema_version"]) is int`, and that every `counts` value is an int. Raise `RestoreFailed` before any database is created. Also catch `AttributeError` alongside `TypeError` in the `try` around the attribute check in `restore_project_db`.

### WR-04: `create_project_db` cleanup can delete a concurrent initialiser's database and can fail silently

**File:** `src/typedb_brain/adapters/typedb/lifecycle.py:39-41,61-78`
**Issue:** `databases.create` returns silently when the name exists (F21), so two concurrent `brain init <slug>` runs both pass `contains()` and both continue. If runner B's schema transaction fails, for example on a lock-acquire timeout while runner A still holds the schema lock, `_drop_if_uninitialised` runs. It sees no `brain_meta` because A has not committed, treats the database as its own, and deletes it under A. A's commit then fails. The comment says "a concurrent winner keeps its own", which is only true after the winner has committed. No knowledge is lost (the database holds nothing yet), but init fails spuriously and unpredictably. Separately, the cleanup is inside `suppress(Exception)`, so if the delete itself fails the user gets `InitFailed` with no hint that an uninitialised database is left. A rerun then says "already exists" (`ProjectExists`) and `brain migrate` says "not initialised", with no documented way out.
**Fix:** Track ownership only if the driver can tell (it cannot, per F21), so at minimum do two things. First, when the cleanup is skipped or fails, say so in the message: `InitFailed(f"... failed ({code}); database {name} may remain, inspect it before retrying")`. Second, add a test that two concurrent inits end with exactly one initialised database and no raw exception. Consider an advisory approach for the single-creator rule, such as creating a name-derived lock file next to the export root, if concurrent init is a supported scenario.

### WR-05: Export provenance depends on the current directory, and a bad `versions.toml` fails after the export is done

**File:** `src/typedb_brain/adapters/typedb/export.py:101-102,110-111`
**Issue:** `pin_file = Path("versions.toml")` is relative to the cwd. Run from any other directory, `image` and `digest` in the manifest are silently `null` (reproduced: `MANIFEST image None None`). The runbook says to run from the repository root, but the console script `brain` is installed globally, and the manifest exists specifically to record what built the snapshot before an RC bump. If a `versions.toml` is found but has no `[server]` table, `pins.load(...)["server"]` raises `KeyError` after the native export and JSONL are already on disk, leaving a directory with no `manifest.json` (unrestorable) and no error that says so. An unrelated `versions.toml` in an arbitrary cwd would also be recorded as the pin.
**Fix:** Resolve the file relative to the package or repo root (`Path(__file__).resolve().parents[N] / "versions.toml"`), and let a missing file mean `null` only if that is explicitly intended. Wrap the lookup with `.get("server", {})`. Better, take the image and digest from the live server (`driver.server_version()` already gives distribution and version) and drop the file dependency.

### WR-06: Filter vocabulary gaps for common credential forms

**File:** `src/typedb_brain/core/secrets.py:89-91,214-219`
**Issue:** Reproduced as unchanged:

- `Authorization: Basic dXNlcjpwYXNzd29yZDEyMw==`. The `bearer` family only knows `bearer` and `token`, so base64 `user:password` pairs are stored.
- `pwd=SuperSecret123!` and `psw: Abcdefgh1234`. `pwd`, `psw`, `Kennwort` (German) and `mot de passe` are not keywords; the project's corpus is German tax work, and `Passwort` is covered but `Kennwort` is not.
- `passw0rd=Abcdefgh1234`. A digit substitution in the keyword defeats it.
- `pass<ZWSP>word: Sup3rSecret!xx`. Zero-width separators are only handled for the prefix families through the squash pass, not for the keyword families.

Several of these are accidental, not adversarial, and the module docstring says it guards mistakes, not malice. The Basic header and `pwd` are plain accidents.
**Fix:** Add `basic` to the bearer family (`(?:bearer|token|basic)`), and add `PWD|PSW|KENNWORT|PASSW0RD` to `_KW_SECRET`. If the zero-width gap is accepted, add it to `ACCEPTED_FALSE_NEGATIVES` with a reason.

## Info

### IN-01: Unused constant `_LOOPBACK`

**File:** `src/typedb_brain/infra/settings.py:13`
**Category:** necessity
**Issue:** After the strict full-match change, `_LOOPBACK = {"127.0.0.1", "localhost", "::1"}` has no reader (`grep -rn _LOOPBACK src tests` finds only the definition). It also suggests a second loopback rule that no longer exists.
**Fix:** Delete it. `_host()` is still used for the error message and stays.

### IN-02: An explicit `--env-file` that does not exist is reported as "missing settings"

**File:** `src/typedb_brain/cli/__init__.py:72-74`
**Issue:** `brain --env-file typo.env init x` calls `Settings.from_env({})` and prints `missing settings: TYPEDB_BRAIN_ADDRESS, ...`. The user never learns the file was not found. A nonexistent default `./.env` is fine to treat that way; an explicit path is not.
**Fix:** `if env_file is not None and not env_file.exists(): raise SettingsError(f"{env_file} does not exist")`.

### IN-03: A failed export leaves a plaintext directory behind with no marker

**File:** `src/typedb_brain/adapters/typedb/export.py:81-121`
**Issue:** If the native export, the JSONL read or the hash step fails, the 0700 directory with whatever files were written stays. `brain export --all` then continues or aborts depending on the error, and the printed output does not name the stranded directory. It is plaintext data in the purge scope. The no-delete rule argues against removing it automatically.
**Fix:** Catch the failure, print the directory path in the error (`export of X failed (code); partial output in DIR`), and mention it in the runbook's check step.

### IN-04: `leaked()` cannot see a short surviving fragment

**File:** `tests/secret_corpus.py:36-40`
**Issue:** The helper tests the whole secret and 16-character windows at every fourth offset. A mask that leaves 1 to 15 trailing characters (the CR-01 shape) passes every corpus assertion, which is why CR-01 was not caught.
**Fix:** For the keyword and prefix families, additionally assert that the final 4 characters of the secret are absent after cleaning, or compare against `redact()` output for exactly one `[REDACTED]` and no residue.

### IN-05: JSONL restore ignores `manifest["counts"]`

**File:** `src/typedb_brain/adapters/typedb/lifecycle.py:132-151`
**Issue:** The restored database is compared against the JSONL footer only. The independent manifest counts, taken in the same transaction, are never consulted for `--format jsonl`, although the CLI output claims "counts match the manifest". A data.jsonl that was edited together with its own footer and its manifest hash passes.
**Fix:** In `_restore_jsonl`, also run `_check_counts(name, counts, manifest["counts"])` (pass the manifest in), or reword the CLI message.

### IN-06: `add_concept` and `add_mention` report `True` on a replay

**File:** `src/typedb_brain/adapters/typedb/repository.py:154-170`
**Issue:** `put` returns one row whether it inserted or found the existing instance. `add_concept` therefore always returns `True`, and `add_mention` returns `True` for any existing note, so the docstring contract of the other methods ("True when written") does not hold. Callers cannot use the return value to count new records. The structural guard `test_only_touch_and_schema_version_mutate` also treats only `update|delete` followed by `$` or `has` as a mutation, so a `delete links (...)` form would pass it.
**Fix:** Document that these two return "present" and not "written", or split the count with a prior match. Extend `_MUTATION` to `\b(update|delete)\b\s+(\$|has\b|links\b|let\b)`.

---

_Reviewed: 2026-12-14_
_Reviewer: Claude (gsd-code-reviewer)_
_Depth: standard_
