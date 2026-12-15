"""S-1 end to end: a real Hermes AIAgent, the plugin loaded from a scratch home, a fixture LLM (04-05)."""

import pytest

from hermes_e2e.conftest import episodes
from typedb_brain.core.render import HEADER, short_id

pytestmark = pytest.mark.hermes_e2e

QUESTION = "How do we deploy the brain database?"
REPLY = "FIXTURE REPLY"


def _text(content) -> str:
    if isinstance(content, list):
        return "\n".join(p.get("text", "") for p in content if isinstance(p, dict))
    return content or ""


def _last_request(llm) -> tuple[str, str]:
    """(last user message, all system messages) of the newest request the fixture LLM saw."""
    messages = llm.requests[-1]["messages"]
    user = next(_text(m["content"]) for m in reversed(messages) if m["role"] == "user")
    system = "\n".join(_text(m["content"]) for m in messages if m["role"] == "system")
    return user, system


def test_primary_turn_recalls_into_the_user_message_and_stores_a_fence_free_episode(
    agent_run, e2e_project, llm, forwarder
):
    run = agent_run(e2e_project.slug, forwarder)
    ready = run.ready()
    assert ready["manager"] is True and ready["ctx"] == "primary"
    turn = run.say(QUESTION)
    run.quit()

    assert turn["final"] == REPLY
    user, system = _last_request(llm)
    tag = "#" + short_id(e2e_project.deploy_id)
    assert "<memory-context>" in user and HEADER in user and tag in user
    assert HEADER not in system and tag not in system and "memory-context" not in system
    assert turn["recall_count"] >= 1
    assert turn["sync_user"] and not any(
        "memory-context" in s for s in turn["sync_user"]
    )

    stored = episodes(e2e_project.db)
    assert len(stored) == 1
    transcript = stored[0]["t"]
    assert QUESTION in transcript and REPLY in transcript
    assert "memory-context" not in transcript and "[System note:" not in transcript


def test_cron_recalls_but_writes_no_episode(agent_run, e2e_project, llm, forwarder):
    run = agent_run(e2e_project.slug, forwarder, platform="cron")
    assert run.ready()["ctx"] == "cron"
    turn = run.say(QUESTION)
    run.quit()

    assert turn["recall_count"] >= 1
    user, _ = _last_request(llm)
    assert "#" + short_id(e2e_project.deploy_id) in user
    assert (
        episodes(e2e_project.db) == []
    )  # the database is this test's own: no session wrote anything


def test_subagent_is_suppressed_by_the_host(agent_run, e2e_project, llm, forwarder):
    run = agent_run(e2e_project.slug, forwarder, platform="subagent")
    ready = run.ready()
    assert ready["manager"] is True and ready["ctx"] == "subagent"
    turn = run.say(QUESTION)
    run.quit()

    assert turn["final"] == REPLY
    assert turn["prefetch_calls"] == 0
    assert turn["recall_count"] == 0
    assert turn["sync_user"] == []
    user, _ = _last_request(llm)
    assert "<memory-context>" not in user
    assert episodes(e2e_project.db) == []


def test_memory_off_without_a_project_runs_and_warns_once(agent_run, llm, forwarder):
    run = agent_run(None, forwarder)
    assert run.ready()["manager"] is False
    assert run.say(QUESTION)["final"] == REPLY
    assert run.say("And what port does it use?")["final"] == REPLY
    run.quit()

    # the warning text names the key twice (reason and fix hint); the reason itself appears once
    assert run.text.count("memory.project is not set") == 1, run.text
