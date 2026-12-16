# Runbook: removing a secret or personal value from the brain

Use this when a secret (an API key, a password, a token) or personal data reached a project's memory: it can sit in a note, an episode transcript, a concept name, an export or the extraction spool. The brain never deletes knowledge in normal use. The purge command (step 2) is the single documented exception, and this runbook is the path to it.

Run every command from the repository root. `SLUG` is the project (its database is `hermes_memory_SLUG`).

## Steps

0. **Stop every Hermes session that uses the project.** The command drops the database and imports it again from a clean export, and a running session can write the value back in the meantime.

1. **Audit first.**

   ```bash
   uv run brain audit-secrets SLUG
   ```

   It lists the record id, the field and the kind of pattern for every secret-shaped text it finds, never the value. Exit code 1 means findings. It is a read-only check and it only finds what the secret filter knows; if you already know the value, go on to step 2.

2. **Purge.**

   ```bash
   uv run brain purge SLUG
   ```

   The value is asked for with no echo (it is never an argument and never printed). By default it scans the export directory `~/.local/share/typedb-brain/exports` and the spool `$HERMES_HOME/plugin-data/typedb_brain`. `--export-root DIR` and `--spool-root DIR` (both repeatable) **replace** those defaults, they do not add to them: pass every directory you wrote exports into with `brain export --out` (the first one receives the clean export), and every extraction spool, including the default one and that of every other Hermes profile. If a default directory exists and is not among the scanned roots, the command prints a warning on stderr before the preview; read it before you confirm. The command prints which roots it scanned, then a masked preview (the value is shown as `[value]`, long texts are cut to head and tail) of every note, transcript, concept name, spool file and export directory that holds it. You confirm by typing the project slug. A field purge cannot rewrite stops it before anything changes.

3. **Read the result.** The last lines give the counts (notes, transcripts, concepts, fields), the clean export it wrote, how many spool jobs were rewritten or deleted and how many old exports were removed.

   - `N older notes may become current again`: a purged note was the only thing superseding them. Look at them with `uv run brain notes show SLUG NOTE_ID` and remove any that should stay gone with `uv run brain notes retract SLUG NOTE_ID`.
   - `export of another project also holds the value`: purge never touches another project's export. Run `brain purge` for that project, or delete the directory by hand.
   - `still holding the value after the purge`: the listed paths could not be cleaned; delete them by hand and run the command again.

4. **If it stops.** The clean export is the way back; nothing is dropped before it is verified.

   - `the value is still in the export; nothing was dropped`: the export was removed and the database is untouched. Look at the message and run step 2 again.
   - `restore failed`, or the process died after `clean export: DIR`: restore from that directory.

     ```bash
     uv run brain restore SLUG --from DIR
     ```

   - Stopped before the rebuild (the database was cleaned in place but not dropped and imported again): run `uv run brain purge SLUG --rebuild`. The in-place delete alone leaves the plaintext in the database's write-ahead log; the rebuild is what removes it from disk.

5. **What purge covers, and what you clear by hand.**

   Covered: the project database (rebuilt, so its files hold no copy), the `brain export` directories under the export roots (old exports of this project that hold the value are deleted after the clean export is verified), and the extraction spool (readable pending jobs are rewritten with a placeholder, failed jobs and orphan temp files that hold the value are deleted).

   Not covered, so clear these yourself:

   - Hermes' own session store: `$HERMES_HOME/state.db`, `$HERMES_HOME/sessions/` and Hermes' backups. Use Hermes' own tools; the brain does not read or write them.
   - Time Machine snapshots and any other host backup of the machine.
   - Docker volume snapshots and copies of the brain's data volume.
   - Any copy you made yourself: pasted text, exports kept elsewhere, notes in another tool.

6. **Then rotate the secret itself.** Purging removes the copy in the brain; it does not make a leaked key safe. Issue a new key at the provider and revoke the old one, and replace it where you use it.

## Limits

- The value must be at least 8 characters, because a shorter text would match too much. Shorter personal data is removed with `uv run brain notes retract SLUG NOTE_ID`, which redacts a note's content and vector and keeps its history.
- Matching ignores case, so a purge can select more than the exact spelling you typed. The preview shows what it will remove before you confirm.
- A note that was retracted earlier keeps a sha256 of its original text. That hash is not removed. For a long random secret it cannot be reversed; for a short guessable value it could be.
- `brain purge` is the only command that deletes knowledge. `brain spool SLUG` only lists the extraction spool and `brain spool SLUG --retry` re-queues failed jobs; it never deletes. A failed job that holds the value is therefore removed by `brain purge` or by hand (`rm` on the file under `failed/`).
- Exports are plaintext copies of the whole memory. Keep them out of the repository.

## Rehearsal

`tests/integration/test_purge_rehearsal.py` runs this procedure on a `test_` database: it seeds a key past the filter, shows with a control that the database files, an export and the spool hold it, purges, and then checks every 8-character window of the key against the database files, the new export, the spool, this project's exports and the server log. Run it with `uv run pytest --load-brain-env -m "integration and not slow" tests/integration/test_purge_rehearsal.py`.
