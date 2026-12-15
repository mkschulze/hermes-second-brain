"""Runs a real Hermes AIAgent; started ONLY as a subprocess of the .hermes-ref venv interpreter (python -I).

Usage: python -I drive_agent.py CONFIG.json. It never imports pytest or this repo's package: Hermes
loads typedb_brain itself, from $HERMES_HOME/plugins. Protocol: one JSON event per stdout line
(Hermes' own prints may interleave; readers keep only lines starting with {"event"), commands on stdin:
  {"say": text}   -> {"event": "turn", ...}
  {"quit": true}  -> {"event": "done"}
Config "session_end": true ends the session with agent.shutdown_memory_provider(history), which runs
on_session_end and then shutdown; without it the quit path only flushes and shuts the manager down.
"""

import functools
import json
import sys
import time


def emit(**event) -> None:
    print(json.dumps(event, default=str), flush=True)


def main(config_path: str) -> int:
    with open(config_path) as f:
        cfg = json.load(f)
    import plugins.memory as pm

    seen: dict = {"provider": None, "prefetch": 0, "recall": 0, "sync": []}
    real_load = pm.load_memory_provider

    def load(name, *args, **kwargs):
        provider = real_load(name, *args, **kwargs)
        if provider is None:
            return provider
        # test-only knobs, set before initialize(): the test_ database prefix and a short cool-off and writer retry cap
        provider._naming = type(provider._naming)(cfg["db_prefix"])
        provider._breaker.cooloff_s = cfg["cooloff_s"]
        # the writer's retry cap is its own knob (production 30 s): without it the e2e run waits it out
        provider._retry_max_s = cfg["cooloff_s"]
        real_sync, real_prefetch = provider.sync_turn, provider.prefetch

        @functools.wraps(real_sync)
        def sync_turn(user_content, *a, **kw):
            seen["sync"].append(user_content)
            return real_sync(user_content, *a, **kw)

        @functools.wraps(real_prefetch)
        def prefetch(*a, **kw):
            seen["prefetch"] += 1
            try:
                return real_prefetch(*a, **kw)
            finally:
                status = provider.recall_status()
                seen["recall"] = max(seen["recall"], status.count if status else 0)

        provider.sync_turn, provider.prefetch = sync_turn, prefetch
        seen["provider"] = provider
        return provider

    pm.load_memory_provider = load

    from run_agent import AIAgent

    agent = AIAgent(
        model="fixture",
        provider="custom",
        base_url=cfg["base_url"],
        api_key="fixture",
        quiet_mode=True,
        skip_context_files=True,
        enabled_toolsets=[],
        platform=cfg["platform"],
    )
    manager = agent._memory_manager
    provider = seen["provider"] if manager is not None else None
    if provider is not None and provider._ctx in ("primary", "cron"):
        deadline = time.monotonic() + cfg["ready_timeout_s"]
        while time.monotonic() < deadline:
            embedder = provider._embedder
            if embedder is not None and embedder.ready:
                break
            time.sleep(0.1)
    emit(
        event="ready",
        manager=manager is not None,
        ctx=provider._ctx if provider is not None else None,
        session_id=agent.session_id,
    )

    history: list = []
    for line in sys.stdin:
        cmd = json.loads(line)
        if cmd.get("quit"):
            break
        seen["prefetch"], seen["recall"], seen["sync"] = 0, 0, []
        started = time.monotonic()
        result = agent.run_conversation(cmd["say"], conversation_history=history)
        seconds = time.monotonic() - started
        history = result["messages"]
        if manager is not None:  # sync_turn runs on the host's background worker
            manager.flush_pending(5)
        emit(
            event="turn",
            seconds=seconds,
            recall_count=seen["recall"],
            prefetch_calls=seen["prefetch"],
            final=result["final_response"],
            sync_user=list(seen["sync"]),
        )
    if manager is not None:
        manager.flush_pending(5)
        if cfg.get("session_end"):
            agent.shutdown_memory_provider(history)
        else:
            manager.shutdown_all()
    emit(event="done")
    return 0


if __name__ == "__main__":
    code = main(sys.argv[1])
    sys.stdout.flush()
    sys.exit(code)
