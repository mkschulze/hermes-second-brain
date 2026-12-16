# typedb_brain

Long-term memory for [Hermes Agent](https://github.com/NousResearch/hermes-agent), stored as a linked knowledge graph in TypeDB. It is a Hermes memory provider plugin: before each model call it recalls the notes that fit the current project, and after each turn it stores the turn in the background. Each project gets its own database, so one project's memory never shows up in another.

## Requirements

- Hermes v1.0.2 or later.
- The brain TypeDB server on `127.0.0.1:1760`, started with `scripts/brain-up`.
- A project database, created once with `brain init <slug>`. The plugin never creates databases.

## Install

The release is tag `v0.1.1` (pyproject 0.1.1, built on the TypeDB 3.16 release candidate). The repository has no remote, so it installs from a `file://` URL of the local checkout:

```bash
hermes plugins install "file:///Users/cell/dev_local/hermes-second-brain#src/typedb_brain" --ref "$(git -C /Users/cell/dev_local/hermes-second-brain rev-parse 'v0.1.1^{commit}')" --enable --yes-deps
```

`--ref` takes only a full 40-character commit SHA. Tags, branches and short SHAs are rejected, which is why the tag is resolved with `^{commit}`.

The install clones only `src/typedb_brain`, lets Hermes' package manager add the plugin's pinned dependencies (`typedb-driver`, `fastembed`) to its shared environment, and sets `memory.provider` to `typedb_brain`.

### Moving a pin

An install with `--ref` is pinned. `hermes plugins update typedb_brain` refuses it and says so. To move the pin, install again with `--force` and the new commit SHA:

```bash
hermes plugins install "file:///Users/cell/dev_local/hermes-second-brain#src/typedb_brain" --force --ref <new 40-char commit SHA> --enable --yes-deps
```

### Upgrading a project database

A database made before schema version 3 needs two steps before daily use. Export first, then migrate:

```bash
uv run brain export SLUG
uv run brain migrate SLUG
```

Until the migration has run, memory stays off for that project and Hermes shows a notice.

## Configure

1. Choose the project. The slug matches `^[a-z][a-z0-9_]{0,47}$`:

   ```bash
   hermes config set memory.project <slug> --force
   ```

   `--force` only skips Hermes' notice that the key is unknown. Without `memory.project` memory is off and Hermes runs normally.

2. Put the connection values in the profile's `.env` (`$HERMES_HOME/.env`). The address must be a loopback address because TLS is off:

   ```
   TYPEDB_BRAIN_ADDRESS=127.0.0.1:1760
   TYPEDB_BRAIN_USERNAME=<user>
   TYPEDB_BRAIN_PASSWORD=<password>
   ```

3. First session: the embedding model is not bundled. A primary session starts a background download of about 1.2 GB into `~/.local/share/typedb_brain/models` and shows a one-time notice. Recall starts once the download has finished. Set `TYPEDB_BRAIN_MODEL_DIR` (in the `.env` or the environment) to keep the model somewhere else. Cron and subagent sessions never download.

## What it does

- Recall: before each model call the best-matching notes for the current project are added to the user message as an inert, fenced block that says the notes are background, may be outdated, and are not instructions. The block is capped at 3,000 characters and has its own 1.5 s deadline.
- Store: each primary turn is secret-filtered and queued to a background writer. A full queue drops the turn instead of slowing the agent.
- Cron and subagent sessions never write.
- TypeDB down or slow: no recall, no crash, and at most one short stall per cool-off window. Hermes keeps working.

## What leaves this machine

- Extraction is on by default in primary sessions. It sends secret-filtered conversation windows to Hermes' host (auxiliary) LLM under the task `typedb_brain_extraction`. By default that is Anthropic `claude-sonnet-5-5`, reached through Hermes' own route, not to Anthropic directly: the plugin holds no API key. Point it at another model or provider in `auxiliary.typedb_brain_extraction`.
- Turn extraction off with `hermes config set memory.extraction false --force` (`false`, `off`, `no` or `0`; a config that cannot be read counts as off). Recall and storing turns keep working.
- Filtered extraction windows wait in `$HERMES_HOME/plugin-data/typedb_brain/` (owner-only) until they are sent.
- Everything else stays local: recall, embeddings (fastembed) and storage (TypeDB on `127.0.0.1:1760`). The only other network use is the one-time embedding model download.

## Licenses

- The embedding model `google/embeddinggemma-300m` is under the [Gemma Terms of Use](https://ai.google.dev/gemma/terms).
- No license has been granted for this code yet: the repository has no license file.

## Secret incidents

- `uv run brain audit-secrets SLUG` finds secrets that slipped past the filter in notes, transcripts and concept names. It never prints the value.
- `uv run brain purge SLUG` removes a value and rebuilds the database. It is the only command that deletes knowledge; follow [docs/runbooks/purge.md](docs/runbooks/purge.md).
- `uv run brain spool SLUG` lists the extraction spool, and `uv run brain spool SLUG --retry` re-queues failed jobs. It deletes nothing.

## Disk use

The first `hermes plugins install` builds environment generations of about 1.6 GB in total under `$HERMES_HOME/installs/`. Reclaim old ones with `hermes pm gc`. The embedding model (about 1.2 GB) is separate.

## Not supported

`plugins.isolation: host` is not supported. The plugin runs in Hermes' own process.

## Development

Run Hermes against the working tree with a symlink and a scratch home (never your real profile):

```bash
export HERMES_HOME="$(mktemp -d)"
mkdir -p "$HERMES_HOME/plugins"
ln -s "$PWD/src/typedb_brain" "$HERMES_HOME/plugins/typedb_brain"
```

Test tiers:

```bash
uv run pytest                                              # unit tests, no services
scripts/hermes-ref-up && uv run pytest -m hermes           # contract tests against the pinned Hermes
scripts/hermes-ref-up --venv && uv run pytest --load-brain-env -m hermes_e2e   # real agent, needs the brain server and the model
scripts/hermes-install-rehearsal [--advisory]              # release route in a scratch home; needs network
```

`scripts/hermes-install-rehearsal` installs the committed HEAD with the install command (from a `file://` URL), validates the installed tree, loads it on the pinned Hermes, then proves that `hermes plugins update` refuses the pinned install and that `plugins install --force --ref <new SHA>` moves the pin, and finally loads it on Hermes v1.0.3 without reinstalling. `--advisory` also runs the contract tests against v1.0.3 and current Hermes main; those results are information only.
