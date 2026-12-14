# Runbook: TypeDB RC bump

A TypeDB release candidate can change its storage format before GA, and an in-place upgrade of an RC data volume is not supported. The export in step 1 is what makes a bump recoverable. Do not touch any pin before it is done.

Run every command from the repository root. Never remove a volume (no `-v` flag on compose down).

## Steps

0. **Quiesce.** Stop Hermes sessions that use the brain. The native snapshot and the JSONL copy are taken at different moments, so nothing may write during the export.

1. **Export every project first.**

   ```bash
   uv run brain export --all
   ```

   Each printed line is `exported hermes_memory_SLUG to DIR`. For every DIR check that `manifest.json` exists, that its counts are what you expect, and that the directory mode is `drwx------`. Do not touch any pin before this step is done.

2. **Change the pins together.** Edit `versions.toml` (image, digest, version), the image line in `docker-compose.yml`, and the `typedb-driver` pin in `pyproject.toml` if a new driver is needed. Then:

   ```bash
   uv sync
   uv run pytest
   ```

   `tests/unit/test_infra.py` catches drift between the three files.

3. **Rehearse on the new image.**

   ```bash
   uv run pytest -m rehearsal
   ```

   This starts two throwaway containers on free loopback ports (never `hermes-brain-typedb`), runs init, export, restore in both formats and migrate through the real `brain` command, and removes the containers. Stop here if it fails.

4. **Switch.** `docker compose down` (never with `-v`). Give the volume in `docker-compose.yml` a new name for this version, so the old volume stays untouched as the rollback. Then:

   ```bash
   scripts/brain-up
   ```

   It provisions the brain user on the new volume from the same env file.

5. **Restore each project.**

   ```bash
   uv run brain restore SLUG --from DIR
   ```

   If the native import fails across versions, use `--format jsonl`. Then run `uv run brain migrate SLUG` when the code's schema is newer than the restored one.

6. **Verify.**

   ```bash
   uv run pytest --load-brain-env -m integration
   ```

   This re-checks the driver facts on the new RC. Expect every test passed and the #8061 canary as `1 xfailed`. Update `docs/driver-facts.md` where a fact changed.

   Two files in that run are must-pass for recall:

   - `tests/integration/test_recall_policy.py` (the recall policy mirror: `is_approved` / `is_recallable` against the Python oracle)
   - `tests/integration/test_recall_shapes.py` (S1 parity against a numpy brute force, and every recall query shape after the 1.5 s statistics wait)

   A failure in either means recall is not trustworthy on that RC: roll back (see below).

## Rollback

Revert the step 2 and step 4 edits (old image, old volume name), `docker compose down`, `scripts/brain-up`. The old volume was never modified.

## Notes

- Exports are plaintext copies of the whole memory. Keep them out of the repository (the default root is `~/.local/share/typedb-brain/exports`, mode 0700). They are in scope of `brain purge` (Phase 6).
- No `brain-up` digest guard exists yet (deferred, D-16); the step 2 test and the step 3 rehearsal are the check.
