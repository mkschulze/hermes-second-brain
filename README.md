# typedb_brain

Long-term memory for [Hermes Agent](https://github.com/NousResearch/hermes-agent), stored as a linked knowledge graph in TypeDB. It is a Hermes memory provider plugin: before each model call it recalls the notes that fit the current project, and after each turn it stores the turn in the background. Each project gets its own database, so one project's memory never shows up in another.

## Requirements

- Hermes v1.0.2 or later.
- The brain TypeDB server on `127.0.0.1:1760`, started with `scripts/brain-up`.
- A project database, created once with `brain init <slug>`. The plugin never creates databases.

## Install

```bash
hermes plugins install "https://github.com/<owner>/<repo>#src/typedb_brain" --ref <40-char commit SHA> --enable --yes-deps
```

`--ref` takes only a full 40-character commit SHA. Tags, branches and short SHAs are rejected. `<owner>/<repo>` is a placeholder until the repository has a remote.

The install clones only `src/typedb_brain`, lets Hermes' package manager add the plugin's pinned dependencies (`typedb-driver`, `fastembed`) to its shared environment, and sets `memory.provider` to `typedb_brain`.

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

`scripts/hermes-install-rehearsal` installs the committed HEAD with the command above (from a `file://` URL), validates the installed tree, loads it on the pinned Hermes and then on Hermes v1.0.3 without reinstalling. `--advisory` also runs the contract tests against v1.0.3 and current Hermes main; those results are information only.
