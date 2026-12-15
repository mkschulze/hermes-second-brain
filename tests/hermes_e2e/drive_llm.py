"""Spike leg 2 (D-01): one structured call through Hermes' real loader and call_llm; no agent, no TypeDB.

Started ONLY as a subprocess of the .hermes-ref venv interpreter (python -I drive_llm.py CONFIG.json). It never
imports pytest or this repo's package: Hermes loads typedb_brain itself, from $HERMES_HOME/plugins. Prints one
JSON line starting with {"event"}: "result" (parsed, model) or "error" (exception class name only).
"""

import json
import sys

SCHEMA = {"type": "object", "properties": {"notes": {"type": "array"}}}


def emit(**event) -> None:
    print(json.dumps(event, default=str), flush=True)


def main(config_path: str) -> int:
    with open(config_path) as f:
        cfg = json.load(f)
    from plugins.memory import load_memory_provider

    provider = load_memory_provider(
        "typedb_brain"
    )  # runs register(), so the task is registered
    if provider is None:
        emit(event="error", type="ProviderNotLoaded")
        return 1
    try:
        got = provider._make_llm().complete(
            instructions="Return the notes found in the text.",
            text=cfg["text"],
            schema=SCHEMA,
            schema_name="spike",
            timeout=30.0,
        )
    except Exception as e:  # noqa: BLE001 - the test reads the class name
        emit(event="error", type=type(e).__name__)
        return 1
    if got is None:
        emit(event="error", type="NoParsedResult")
        return 1
    emit(event="result", parsed=got[0], model=got[1])
    return 0


if __name__ == "__main__":
    code = main(sys.argv[1])
    sys.stdout.flush()
    sys.exit(code)
