# Phase 6: Hardening & Release Gates - Pattern Map

**Mapped:** 2026-12-16
**Files analyzed:** 22
**Analogs found:** 21 / 22
All analog paths are git-tracked (checked via `git ls-files`). Paths are relative to the repo root, source under `src/typedb_brain/`.

## File Classification

| New/Modified File | Role | Data Flow | Closest Analog | Match |
|---|---|---|---|---|
| `cli/__init__.py` (add `purge`, `audit-secrets`) | controller (CLI) | request-response | itself: `_export`, `_restore`, `_curate`, `main` | exact |
| `cli/purge.py` (new, orchestration) | service/CLI | batch, file-I/O | `cli/notes.py` + `adapters/typedb/export.py` | role-match |
| `cli/audit.py` (new) | CLI | read batch | `cli/notes.py` (`status`, `notes_list`) | role-match |
| `adapters/typedb/queries.py` (find/delete/redact consts) | query module | CRUD | `TOUCH_LAST_USED`, `RETRACT_CONTENT`, `DROP_EMBEDDING` (lines ~150-170) | exact |
| `adapters/typedb/repository.py` (`touch_last_used_many`, purge deletes) | repository | CRUD, batch | `touch_last_used` (~l.412), `run_write` (l.44) | exact |
| `adapters/typedb/lifecycle.py` (`drop_project_db`) | lifecycle | CRUD | `restore_project_db` (same file) | exact |
| `backend.py` (`touch_last_used_many` passthrough) | service | CRUD | existing Backend write passthroughs | role-match |
| `core/secrets.py` (`detect()` returning family names) | utility | transform | `redact` (l.434), `_scan` (l.293), `_FAMILIES` | exact |
| `hermes_plugin.py` (`_used` map, flush in `_write_loop`, IN-09) | provider | event-driven, writer queue | `_write_loop` (l.~850-898), `_pause` | exact |
| `extraction/spool.py` (scrub helpers) or purge-local | utility | file-I/O | `Spool._project_of`, `_atomic_write` | role-match |
| `eval/heldout_gate.py` (new) | eval tool | request-response | `eval/heldout.py` `main`, `load_heldout` | exact |
| `eval/results/volume-*.json`, `eval/results/heldout-*.json` | output | file-I/O | `eval/results/dev-calibrated.json` | exact |
| `tests/integration/test_purge.py`, `test_audit_secrets.py` | test | integration | `tests/integration/test_export_restore.py` | exact |
| `tests/integration/test_volume.py` | test | slow integration | `tests/integration/test_eval_runner.py` | role-match |
| `tests/hermes_contract/test_last_used.py`, `test_drills.py` | test | contract | `tests/hermes_contract/test_prefetch.py`, `test_extraction_hooks.py:446` | exact |
| `tests/hermes_contract/test_sync_turn.py` (IN-09 timeout test) | test | contract | same file | exact |
| `tests/hermes_e2e/test_resilience.py` (reuse), `conftest.py` (IN-05) | test | e2e | itself (`MARGIN_S`, `DEADLINE_S`) | exact |
| `tests/unit/test_cli_purge.py`, `test_eval_heldout_gate.py`, `test_readme.py` | test | unit | `tests/unit/test_cli.py`, `tests/unit/test_eval_heldout.py` | exact |
| `tests/unit/test_structural.py` (update) | test | static | itself (`_ALLOWED_MUTATIONS`, l.~67) | exact |
| `pyproject.toml` (`slow` marker, addopts) | config | n/a | existing `markers` block (l.22-28) | exact |
| `scripts/hermes-install-rehearsal` (extend) | script | request-response | itself (cleanup l.31-35) | exact |
| `README.md`, `docs/runbooks/purge.md` | docs | n/a | `docs/runbooks/rc-bump.md` | role-match |

No analog: a residue-grep helper (window patterns plus `grep -rlaF`). Use the RESEARCH.md code example.

## Pattern Assignments

### `cli/__init__.py` (controller, request-response)

**Analog:** itself.

**Subparser pattern** (`_parser`, lines ~75-110): positional `slug` uses `type=parse_slug`.
```python
export = sub.add_parser("export", help="...")
restore = sub.add_parser("restore", help="create a project database from an export")
restore.add_argument("slug", type=parse_slug)
restore.add_argument("--from", dest="source", type=Path, required=True)
```
Add `purge` (slug, repeatable `--spool-root`, `--export-root`) and `audit-secrets` (slug).

**Version-gate pattern** (`_curate`): every command on an existing project starts with this.
```python
meta = inspect_project(driver, naming, args.slug)
backend = Backend(driver, open_project(driver, naming, args.slug, embedding=meta.embedding))
```

**Dispatch and error pattern** (`main`): `input_fn=input` is injected, so add a `secret_fn=getpass.getpass` kwarg the same way. Unexpected errors print the code only.
```python
except (BrainError, SettingsError, ProvisionError) as e:
    print(f"brain: {e}", file=sys.stderr); return 1
except Exception as e:  # noqa: BLE001 - driver messages echo keys, values and queries (D-13)
    print(f"brain: failed ({error_code(e)})", file=sys.stderr); return 1
```
`purge` and `audit-secrets` return int, as `_curate` does (exit 1 on findings). Do not let an exception text carry the secret.

---

### `cli/purge.py` (service, batch + file-I/O)

**Analogs:** `adapters/typedb/export.py` (`export_project`, `read_manifest`, `count_instances`), `adapters/typedb/lifecycle.py` (`restore_project_db`, `_check_counts`).

**Rebuild sequence** (reuse; do not write a new dump format):
```python
out = export_project(driver, naming, slug, root=root)   # clean export, after the in-place delete
export.read_manifest(out)                                # checks every sha256
drop_project_db(driver, naming, slug)                    # new, in lifecycle.py
try:
    restore_project_db(driver, naming, slug, out)        # native; runs _check_counts itself
except RestoreFailed:
    print(f"restore with: brain restore {slug} --from {out}"); return 1
```
Old export dirs are deleted only after this succeeds (CONTEXT, fixed order). The `RestoreFailed` and `ExportFailed` classes are in `adapters/typedb/errors.py`.

**Secret input:** `secret_fn("secret: ")` is `getpass.getpass`. Confirmation is `input_fn` returning the slug, as `notes.review` takes `input_fn`.

---

### `adapters/typedb/queries.py` (query module, CRUD)

**Analog:** `TOUCH_LAST_USED` / `RETRACT_CONTENT` (the only mutating constants besides `SET_*`).
```python
TOUCH_LAST_USED = (
    "given $i: string, $t: datetime; "
    "match $n isa note, has note_id == $i; "
    "update $n has last_used_at == $t;"
)
```
Copy this shape, with `given`, `match` and the verb in one string, for the 06-RESEARCH "Delete/update query shapes" 1-4 (FIND_*, DELETE_NOTE_RELATIONS, DELETE_NOTE, REDACT_TRANSCRIPT, REDACT_CONCEPT_NAME). Run relations first and the note second, in one `run_write`. Never run a batch with zero rows (QEX23).

**Structural pin:** every new mutating constant must be added to `_ALLOWED_MUTATIONS` in `tests/unit/test_structural.py`. The `_MUTATION` regex is `\b(update|delete)\b\s+(\$|has\b|links\b)`, and the test asserts `seen == len(_ALLOWED_MUTATIONS)`. The `FIND_*` reads are not mutations.

---

### `adapters/typedb/repository.py` (repository, batch CRUD)

**Analog:** `touch_last_used` and `run_write`.
```python
def touch_last_used(self, note_id: str, at: dtm.datetime) -> bool:
    row = [{"i": parse_id(note_id), "t": _utc(at)}]
    return self._write(lambda q: q(queries.TOUCH_LAST_USED, row)) > 0
```
`touch_last_used_many(items)`: build the rows the same way, chunk by about 200, return early on an empty list, and call `q(queries.TOUCH_LAST_USED, chunk)` per chunk inside one `_write`. `run_write` retries only STC2 and raises `WriteFailed` with the code only.

Purge delete helper (RESEARCH, "Code Examples"):
```python
run_write(driver, db_name, lambda q: (q(DELETE_NOTE_RELATIONS, rows), q(DELETE_NOTE, rows)))
```

---

### `adapters/typedb/lifecycle.py` (`drop_project_db`)

**Analog:** `restore_project_db` (same file). Take `naming.db_name(slug)` first, so a ValueError comes before any driver call. Then:
```python
name = naming.db_name(slug)
if driver.databases.contains(name):
    driver.databases.get(name).delete()
```
The structural test should confine database `.delete()` to `lifecycle.py`; add that test beside the existing rules.

---

### `core/secrets.py` (`detect`)

**Analog:** `redact` (l.434) and `_scan` (l.293). `_Family(name, regex, ...)` is in `_FAMILIES`; `_scan` returns only spans.
Add one pure function next to `redact`. It runs `_spans(text, exact)`, maps spans back to family names, and returns names only, never text. A shortcut such as `redact(text) != text` can set the finding flag, but kind reporting needs the family. Already-masked text such as `[REDACTED]` must not be a finding (add a regression test).

---

### `hermes_plugin.py` (writer flush, `_used` map, IN-09)

**Analog:** `_write_loop` (l.~850-898) and `_pause` (l.~837).

**Flush hook:** the loop wakes every `get(timeout=0.5)`. Add a due-check at the top of each iteration and in the `except queue.Empty` branch, before `continue`:
```python
try:
    item = self._queue.get(timeout=0.5)
except queue.Empty:
    if self._stop.is_set():
        return
    continue   # <- run self._flush_used_if_due() here too
```
Flush through the writer's own backend, `self._get_backend("write")`. On failure, put the entries back. Run a final flush within the `_final_by` budget at shutdown.

**Recall-path hook:** in `prefetch`, after `notes = box["result"].notes`, call `self._note_used(ids)`. It stores the time under a lock, only when `self._ctx == "primary"`, and makes no backend call. Cap the map at about 10,000.

**IN-09 shape:** the existing branch is
```python
code = error_code(e)
if is_outage_code(code):
    poison = 0
elif isinstance(e, WriteFailed) or not isinstance(e, BrainError):
    poison += 1
    if poison >= _MAX_POISON_ATTEMPTS: ... self._count("dropped", "write_failed"); break
```
Add a `slow` counter: if `_get_backend("write")` returned and the code is `CXN39`, drop after 3 attempts with `self._count("dropped", "write_timeout")`. If opening failed, keep the unbounded retry.

---

### `eval/heldout_gate.py` (eval tool, request-response)

**Analog:** `eval/heldout.py` (`main`, `load_heldout`, `heldout_path()`, `MANIFEST_PATH`).
```python
def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m eval.heldout")
    ...
if __name__ == "__main__":
    raise SystemExit(main())
```
Imports: `from eval import fixtures, heldout`. Run `heldout.load_heldout(path, manifest, confirm=True)` only behind `--confirm-heldout`. Without the flag, read only `eval/results/dev-calibrated.json`, `eval/target.toml` and `eval/heldout/MANIFEST.json`, then print the report and return 0. Do not open the plaintext. Append `started` to `runs.jsonl` (mode 0600) before loading, and the outcome after. Errors return 1 with `print(..., file=sys.stderr)`, and `HeldoutRefused` is the refusal type. Use `eval.runner.run_eval(...)` for the run (the runner never imports `eval.heldout`, so the gate is the only caller).

---

### `tests/integration/test_purge.py`, `test_audit_secrets.py` (integration)

**Analog:** `tests/integration/test_export_restore.py`.
```python
pytestmark = pytest.mark.integration
from conftest import TEST_EMBEDDING, TEST_NAMING, Scratch
from populate import populate
from secret_corpus import ANT, leaked

@pytest.fixture
def target_slug(driver):
    slug = "t" + uuid.uuid4().hex
    name = TEST_NAMING.db_name(slug)
    assert name.startswith("test_")
    yield slug
    if driver.databases.contains(name):
        driver.databases.get(name).delete()
```
Call `cli.main([...], naming=TEST_NAMING, settings=..., input_fn=..., secret_fn=...)`. Seed secrets past the filter with raw TypeQL through `Scratch` (Repository refuses non-`CleanText`). Exports go to `tmp_path`. Assert the control grep finds the secret BEFORE the purge (RESEARCH pitfall 1), and include long-note, head-position and end-position secrets.

---

### `tests/hermes_contract/test_last_used.py`, `test_drills.py` (contract)

**Analog:** `tests/hermes_contract/test_prefetch.py`.
```python
pytestmark = pytest.mark.hermes
from .fakes import EMBEDDING, N1, N2, SLUG, UNSET, join_warmup, make_note
def test_...(make):
    h = make()
    out = h.manager.prefetch_all("deploy the brain", session_id="s1")
```
Use `h.fake.hang` and the `ReadFailed` cases from that file for the hung or stopped recall, and `test_extraction_hooks.py:446` (hanging LLM, prefetch under 1.5 s, shutdown under 4 s) for the extractor fault. `tests/fake_llm.py` `RecordedLlm` accepts Exception items, and `tests/fake_embedder.py` is the base for the hanging subclass. Share one latency helper. Constants come from `tests/hermes_e2e/test_resilience.py`: `MARGIN_S = 0.5`, `DEADLINE_S = 1.5`.

---

### `tests/hermes_e2e/test_resilience.py` and `conftest.py` (IN-05)

The TypeDB stop and hang drills already exist (`tcp_forwarder.Forwarder.stop/hang/start`). Reuse them. IN-05: add `tmp_path_retention_policy = "none"` for the e2e tier, or rmtree in the fixture teardown (shape ASSUMED in RESEARCH).

---

### `tests/unit/test_cli_purge.py`, `test_eval_heldout_gate.py`

**Analog:** `tests/unit/test_eval_heldout.py`. A `sealed` fixture on `tmp_path`, `chmod(0o700/0o600)`, `heldout.seal(f, manifest, authored=date(...))`, and `subprocess`/`sys` for the CLI. Never touch the real `~/.local/share/typedb_brain/heldout/`.

---

### `pyproject.toml`

Add a `slow` entry to `markers` (lines 22-28, same one-line description style). Extend `addopts` with `and not slow`.

---

### `scripts/hermes-install-rehearsal`

Cleanup race fix is in `cleanup()` (l.31-35): kill or wait for the Hermes child process group before `rm -rf "$SCRATCH"`. The pinned-update refusal and force-reinstall checks follow the existing `plugins install "file://$REPO_ROOT#src/typedb_brain" --ref "$SHA" --enable --yes-deps` step.

## Shared Patterns

### Bound values only
**Source:** `adapters/typedb/queries.py` plus `repository.run_write`. TypeQL lives only in `queries.py`; values go in `given_rows`. Purge and audit never format text into a query. `test_structural.py` enforces this.

### Errors carry codes, not text
**Source:** `cli/__init__.py main`, `adapters/typedb/errors.py` `error_code`, `WriteFailed`. Never put the secret in an exception, log or preview beyond a head/tail mask.

### Test databases
**Source:** `tests/conftest.py` `TEST_NAMING`, `Scratch`, `driver`. Only `test_`-prefixed databases on 127.0.0.1:1760. Scratch HOME and HERMES_HOME.

### Hermes imports
Only in `hermes_plugin.py`. The CLI takes `--spool-root` and does not import Hermes.

### File modes
Exports, spool and `runs.jsonl` are 0700 for directories and 0600 for files (see `export.py`, `extraction/spool.py` `_atomic_write`).

## No Analog Found

| File | Role | Data Flow | Reason |
|---|---|---|---|
| residue-grep helper (purge post-check and test) | utility | file-I/O | Nothing similar exists. Use the RESEARCH.md window-pattern sketch (8-char stride-1 windows, `grep -rlaF -f`), and in-container grep via `docker exec`. |

## Metadata

**Analog search scope:** `src/typedb_brain`, `eval`, `tests`, `scripts`, `pyproject.toml`
**Files scanned:** about 12 read, plus the git-tracked file list
**Pattern extraction date:** 2026-12-16
