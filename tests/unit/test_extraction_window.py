"""Hostile Hermes messages in, a filtered keyed window out (EXTR-01, D-03, D-08), plus core/canon."""

import ast
import re
import stat
from datetime import UTC, datetime
from pathlib import Path

import pytest
from secret_corpus import ANT, GHP, SPLIT_WINDOWS, leaked

from typedb_brain.core.canon import actor_id, canon_concept
from typedb_brain.core.identifiers import parse_id
from typedb_brain.core.secrets import FilterRefused, SecretFilter
from typedb_brain.extraction.spool import Job, Spool
from typedb_brain.extraction.window import (
    COMPACTION_PREFIX,
    CONTINUATION_TEXTS,
    MERGED_PRIOR_CONTEXT_HEADER,
    SUMMARY_END_MARKER,
    SUMMARY_MARKER_KEY,
    Turn,
    eligible_turns,
    is_summary_row,
    job_id_for,
    split_windows,
    worth_extracting,
)

FILTER = SecretFilter(exact_values=lambda: ())
_PKG = Path(__file__).resolve().parents[2] / "src" / "typedb_brain"


def _corpus():
    return [
        {"role": "system", "content": "You are Hermes."},
        {"role": "user", "content": f"{COMPACTION_PREFIX} body of an old summary"},
        {"role": "assistant", "content": "plain", SUMMARY_MARKER_KEY: True},
        {"role": "user", "content": CONTINUATION_TEXTS[0]},
        {"role": "user", "content": CONTINUATION_TEXTS[1]},
        {
            "role": "user",
            "content": f"{MERGED_PRIOR_CONTEXT_HEADER}\nold tail\n\n{COMPACTION_PREFIX} sum\n\n"
            f"{SUMMARY_END_MARKER}\nreal question",
        },
        {
            "role": "user",
            "content": "my own words",
            "api_content": f"my own words<memory-context>SECRET-FENCE {GHP}</memory-context>",
        },
        {
            "role": "assistant",
            "content": "answer <memory-context>SECRET-FENCE recalled</memory-context> done",
            "tool_calls": [{"function": {"arguments": f"token {GHP}"}}],
        },
        {"role": "tool", "content": "x" * 5000},
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "first"},
                {"type": "image", "text": "NOT-TEXT"},
                {"type": "text", "text": "second"},
            ],
        },
        {"role": "user", "content": "ok"},
        {"role": "user", "content": "ok"},
    ]


def test_eligible_turns_keeps_only_real_conversation():
    turns = eligible_turns(_corpus(), FILTER)
    assert [(t.role, t.text[:14]) for t in turns[:3]] == [
        ("user", "real question"),
        ("user", "my own words"),
        ("assistant", "answer  done"),
    ]
    tool = turns[3]
    assert (tool.role, len(tool.text), tool.untrusted) == ("tool", 2000, True)
    assert tool.text.endswith(" …")
    assert turns[4].text == "first\nsecond"
    assert [t.text for t in turns[5:]] == ["ok", "ok"]
    assert turns[5].key != turns[6].key
    assert [t.index for t in turns] == list(range(len(turns)))
    assert all(t.untrusted == (t.role == "tool") for t in turns)


def test_nothing_from_api_content_fences_or_tool_calls_reaches_a_turn():
    blob = "\n".join(t.text for t in eligible_turns(_corpus(), FILTER))
    for bad in ("SECRET-FENCE", GHP, "<memory-context", "[System note:", "NOT-TEXT"):
        assert bad not in blob


def test_a_key_crossing_the_tool_cap_leaves_no_fragment():
    # filter first, cap second: a cut through the key would leave an unmatched fragment
    text = "x" * 1980 + " " + ANT + " tail " * 50
    out = eligible_turns([{"role": "tool", "content": text}], FILTER)[0].text
    assert len(out) <= 2000
    assert not any(ANT[i : i + 12] in out for i in range(len(ANT) - 11))


def test_summary_rows_are_recognised():
    c = _corpus()
    assert [is_summary_row(m) for m in c[:6]] == [False, True, True, True, True, True]
    assert not is_summary_row(c[6])


def test_a_secret_is_masked():
    turns = eligible_turns([{"role": "user", "content": f"key {ANT} here"}], FILTER)
    assert not leaked(turns[0].text, ANT)


@pytest.mark.parametrize(("name", "parts", "secret"), SPLIT_WINDOWS)
def test_a_key_split_across_two_messages_is_masked(name, parts, secret):
    msgs = [{"role": "user", "content": p} for p in parts]
    out = "\n".join(t.text for t in eligible_turns(msgs, FILTER))
    assert not leaked(out, secret), name
    assert parts[1] not in out


@pytest.mark.parametrize(("name", "parts", "secret"), SPLIT_WINDOWS)
def test_a_key_split_across_a_cut_is_masked_through_the_lead(name, parts, secret):
    # the list was cut between the two halves: the lead supplies the first half, and is never stored
    out = eligible_turns([{"role": "user", "content": parts[1]}], FILTER, lead=parts[0])
    assert not leaked("\n".join(t.text for t in out), secret), name
    assert len(out) == 1
    assert parts[0] not in out[0].text and parts[1] not in out[0].text


def test_a_refusing_egress_fails_closed():
    f = SecretFilter(
        exact_values=lambda: (), egress=lambda t: "[redaction-unavailable]"
    )
    with pytest.raises(FilterRefused):
        eligible_turns([{"role": "user", "content": "hello there"}], f)


def test_keys_and_job_ids_are_deterministic():
    a, b = eligible_turns(_corpus(), FILTER), eligible_turns(_corpus(), FILTER)
    assert [t.key for t in a] == [t.key for t in b]
    keys = [t.key for t in a]
    jid = job_id_for("p", "extract_v1", keys)
    assert re.fullmatch(r"xb-[0-9a-f]{40}", jid)
    assert jid == job_id_for("p", "extract_v1", reversed(keys))
    assert jid != job_id_for("q", "extract_v1", keys)
    assert jid != job_id_for("p", "extract_v2", keys)


def test_split_windows_caps_size_and_renumbers():
    turns = eligible_turns(
        [{"role": "user", "content": f"{i:03d}" + "a" * 997} for i in range(100)],
        FILTER,
    )
    wins = split_windows(turns, max_chars=40_000)
    assert len(wins) == 3
    assert all(sum(len(t.text) for t in w) <= 40_000 for w in wins)
    assert all([t.index for t in w] == list(range(len(w))) for w in wins)
    assert sum(len(w) for w in wins) == 100
    big = [Turn(0, "user", "b" * 50_000, "k", False), Turn(1, "user", "c", "k2", False)]
    assert [len(w) for w in split_windows(big)] == [1, 1]
    assert split_windows([]) == []


def test_worth_extracting():
    def t(role, n):
        return Turn(0, role, "a" * n, "k", role == "tool")

    assert worth_extracting([t("user", 200), t("assistant", 200)])
    assert not worth_extracting([t("user", 100), t("assistant", 100)])
    assert not worth_extracting([t("assistant", 500)])
    assert not worth_extracting([t("user", 100), t("tool", 5000)])


def test_spool_round_trip_with_owner_only_permissions(tmp_path):
    turns = eligible_turns(_corpus(), FILTER)
    spool = Spool(tmp_path / "spool")
    job = Job(
        job_id_for("p", "extract_v1", [t.key for t in turns]),
        "window",
        "p",
        "s1",
        "extract_v1",
        datetime(2026, 12, 15, 10, 0, tzinfo=UTC),
        tuple(turns),
    )
    path = spool.write(job)
    assert spool.load(job.job_id) == job
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert [p.name for p in path.parent.iterdir()] == [path.name]
    assert not leaked(path.read_text(), GHP)


def test_canon_concept():
    assert canon_concept("  ELSTER ") == "elster"
    assert canon_concept("ＴａｘＯｎ") == "taxon"
    with pytest.raises(ValueError):
        canon_concept("   ")


def test_actor_id():
    assert actor_id("cli", "cell") == "cli:cell"
    long = actor_id("chat", "x" * 200)
    assert re.fullmatch(r"chat:h-[0-9a-f]{40}", long)
    assert parse_id(long) == long
    cred = actor_id("chat", "sk-ant-" + "a" * 40)
    assert re.fullmatch(r"chat:h-[0-9a-f]{40}", cred)
    assert "sk-ant" not in cred
    assert actor_id("chat", ANT).startswith("chat:h-")
    with pytest.raises(ValueError, match="kind") as e:
        actor_id("root", "secret-raw")
    assert "secret-raw" not in str(e.value)


def test_extraction_package_is_hermes_driver_and_network_free():
    banned = {"typedb", "agent", "hermes_cli", "plugins", "session_rules"}
    banned |= {"urllib", "http", "socket", "ssl", "httpx", "requests", "aiohttp"}
    files = sorted((_PKG / "extraction").glob("*.py"))
    assert len(files) >= 3
    for path in files:
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names = [node.module]
            elif isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            else:
                continue
            assert not [n for n in names if n.split(".")[0] in banned], path.name


def test_a_raw_cut_tool_row_is_dropped_unless_its_text_stays_far_from_the_cut():
    from typedb_brain.extraction.window import RAW_CUT_KEY, TOOL_CAP, TOOL_MARGIN

    short, long_ = "t" * 500, "t" * (TOOL_CAP + TOOL_MARGIN + 1)
    msgs = [
        {"role": "user", "content": "one"},
        {"role": "tool", "content": short, RAW_CUT_KEY: True},  # shrunk: dropped
        {
            "role": "tool",
            "content": long_,
            RAW_CUT_KEY: True,
        },  # the cut is far beyond the 2 KB kept
        {"role": "tool", "content": short},  # never cut: kept
    ]
    turns = eligible_turns(msgs, FILTER)
    assert [(t.index, t.role, len(t.text)) for t in turns] == [
        (0, "user", 3),
        (1, "tool", TOOL_CAP),
        (2, "tool", 500),
    ]
