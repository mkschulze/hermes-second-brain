"""Contract of the secret filter: one choke point, local layer first, fail closed (SAFE-01)."""

import re
import time

import pytest
from secret_corpus import (
    ACCEPTED_FALSE_NEGATIVES,
    ALNUM,
    ANT,
    BENIGN,
    GHP,
    SINGLE,
    SPLIT,
    SPLIT_WINDOWS,
    draw,
    leaked,
)

from typedb_brain.core.secrets import (
    EGRESS_UNAVAILABLE,
    MAX_TEXT_CHARS,
    REDACTED,
    CleanText,
    FilterRefused,
    SecretFilter,
    detect,
    ensure_clean,
    env_secret_values,
    redact,
    redact_window,
)


def hermes_like_egress(text):
    """Imitates Hermes' head/tail masking: the middle of every 20+ character token goes."""
    return re.sub(r"\S{20,}", lambda m: m.group()[:6] + "***" + m.group()[-4:], text)


@pytest.mark.parametrize("name,text,secret", SINGLE, ids=[c[0] for c in SINGLE])
def test_single_credentials_are_masked(name, text, secret):
    assert not leaked(redact(text), secret, text)
    assert not leaked(make().clean(text), secret, text)


@pytest.mark.parametrize("name,text,secret", SPLIT, ids=[c[0] for c in SPLIT])
def test_split_credentials_are_masked(name, text, secret):
    assert not leaked(make().clean(text), secret)
    assert not leaked(make(egress=hermes_like_egress).clean(text), secret)


@pytest.mark.parametrize(
    "name,parts,secret", SPLIT_WINDOWS, ids=[c[0] for c in SPLIT_WINDOWS]
)
def test_credentials_split_across_chunks_are_masked_in_every_part(name, parts, secret):
    out = redact_window(parts)
    assert len(out) == len(parts)
    assert not any(leaked(p, secret) for p in out)
    assert not leaked("".join(out), secret)
    cleaned = make().clean_window(parts)
    assert [type(c) for c in cleaned] == [CleanText] * len(parts)
    assert not any(leaked(c, secret) for c in cleaned)
    egressed = make(egress=hermes_like_egress).clean_window(parts)
    assert not any(leaked(c, secret) for c in egressed)


@pytest.mark.parametrize("text", BENIGN, ids=[f"benign{i}" for i in range(len(BENIGN))])
def test_benign_text_is_unchanged(text):
    assert redact(text) == text
    assert make().clean(text) == text


@pytest.mark.parametrize(
    "name,text,secret,reason",
    ACCEPTED_FALSE_NEGATIVES,
    ids=[c[0] for c in ACCEPTED_FALSE_NEGATIVES],
)
def test_accepted_false_negatives_still_pass_through(name, text, secret, reason):
    assert reason
    # pinned: if a filter change starts catching one, move the entry to SINGLE
    assert leaked(redact(text), secret)


def test_leaked_sees_short_fragments_and_stuck_tails():
    secret = "Winter24!!"
    assert leaked(REDACTED + "!!", secret)  # stuck to the marker
    assert leaked("x " + secret[:6] + " y", secret)  # 4+ characters survive
    assert leaked("x Wint y", secret) and not leaked("x Wint y", secret, "x Wint y")
    assert not leaked("password=" + REDACTED + " ok", secret)


def test_window_with_a_benign_neighbour_keeps_it_intact():
    out = redact_window(["hello there", "pa-ra-graph and more words"])
    assert out == ["hello there", "pa-ra-graph and more words"]


def test_clean_window_refuses_on_egress_placeholder():
    with pytest.raises(FilterRefused):
        make(egress=lambda t: EGRESS_UNAVAILABLE).clean_window(["a", "b"])


def make(**kw):
    return SecretFilter(exact_values=kw.pop("exact_values", lambda: ()), **kw)


def test_anthropic_key_is_masked_and_result_is_cleantext():
    out = make().clean("my key is " + ANT)
    assert type(out) is CleanText
    assert not leaked(out, ANT)
    assert REDACTED in out


def test_cleantext_cannot_be_constructed_directly():
    with pytest.raises(TypeError):
        CleanText("x")


def test_ensure_clean_rejects_plain_str_and_passes_cleantext():
    with pytest.raises(TypeError):
        ensure_clean("x")
    ok = make().clean("hi")
    assert ensure_clean(ok) is ok


def test_nul_is_stripped_and_nul_split_key_is_masked():
    f = make()
    assert f.clean("a\x00b") == "ab"
    out = f.clean(ANT[:20] + "\x00" + ANT[20:])
    assert not leaked(out, ANT)


class Recorder:
    def __init__(self, result=None, exc=None):
        self.seen, self.result, self.exc = [], result, exc

    def __call__(self, text):
        self.seen.append(text)
        if self.exc:
            raise self.exc
        return text if self.result is None else self.result


def test_egress_sees_only_locally_redacted_text():
    rec = Recorder()
    make(egress=rec).clean("k " + ANT)
    assert len(rec.seen) == 1 and not leaked(rec.seen[0], ANT)


def _refusals():
    return [
        ("hello", Recorder(result=EGRESS_UNAVAILABLE)),
        ("hello", Recorder(exc=RuntimeError("secret text hello"))),
        ("lone \ud800 surrogate hello", None),
    ]


@pytest.mark.parametrize("text,egress", _refusals())
def test_failures_raise_filterrefused_without_text_or_cause(text, egress):
    with pytest.raises(FilterRefused) as ei:
        make(egress=egress).clean(text)
    exc = ei.value
    assert "hello" not in str(exc) and "surrogate" not in str(exc)
    assert exc.__cause__ is None and exc.__suppress_context__ is True


def test_exact_values_are_masked_without_a_known_prefix():
    v = draw(ALNUM, 24)
    out = make(exact_values=lambda: [v]).clean("x " + v + " y")
    assert v not in out and REDACTED in out


def test_env_secret_values_picks_long_secret_named_values():
    long1, long2 = "A" * 12, "B" * 9
    env = {
        "ANTHROPIC_API_KEY": long1,
        "DB_PASS": long2,
        "HOME": "/Users/x",
        "SHORT_TOKEN": "abc",
    }
    assert sorted(env_secret_values(env)) == sorted([long1, long2])


def test_exact_value_split_across_window_parts_is_masked_in_every_part():
    v = draw(ALNUM, 24)
    parts = [v[:12], v[12:]]
    for out in (
        redact_window(parts, [v]),
        make(exact_values=lambda: [v]).clean_window(parts),
    ):
        assert not any(leaked(p, v) for p in out)
        assert not any(v[:8] in p or v[-8:] in p for p in out)


def test_exact_value_with_interleaved_separators_is_masked():
    v = draw(ALNUM, 24)
    zw = chr(0x200B)
    out = make(exact_values=lambda: [v]).clean(f"x {v[:12]}{zw}{v[12:]} y")
    assert not leaked(out, v) and v[:8] not in out and v[-8:] not in out


def test_exact_value_that_is_short_once_separators_are_stripped_still_matches_literally():
    v = "ab1+cd2+e"  # fake; 9 characters, 7 once the "+" separators are stripped
    f = make(exact_values=lambda: [v])
    assert v not in f.clean("x " + v + " y")
    assert v not in redact("x " + v + " y", [v])
    parts = ["x ab1+c", "d2+e y"]  # the literal value only exists in the glued parts
    out = f.clean_window(parts)
    assert not any("ab1" in p or "d2+e" in p for p in out)


# Pathological inputs: every one is 100k-200k characters and must clean in well under two seconds.
_PATHOLOGICAL = {
    "sk-": "sk-" * 67_000,
    "sk-ant-": "sk-ant-" * 30_000,
    "sk-ant-split": "sk-ant-a1 " * 20_000,
    "pa-": "pa-1" * 50_000,
    "eyJ": "eyJ" * 67_000,
    "eyJ-dots": "eyJaaaaaaaaaaaa." * 12_000,
    "token=": "token=" * 34_000,
    "token-run": "token" * 40_000,
    "password-words": "password: " * 20_000,
    "letters": "ab" * 100_000,
    "spaced": "a " * 100_000,
    "bearer": "bearer " + "a" * 200_000,
    "basic": "Authorization: Basic " * 10_000,
    "pwd": "pwd=" * 50_000,
    "pwd-upper": "PWD=" * 50_000,
    "password-run": "password=" * 100_000,
    "api-key-run": "api_key=Ab1" * 80_000,
    "sk-ant-long-run": "sk-ant-" + "a1" * 400_000,
    "zero-width-keyword": ("pass" + chr(0x200B)) * 50_000,
    "zero-width-assign": ("password" + chr(0x200B) + ":") * 20_000,
    "uri": "://a:" * 40_000,
    "pem-headers": "-----BEGIN PRIVATE KEY-----\n" * 10_000,
    "pem-open": "-----BEGIN " * 20_000,
    "quotes": '"' * 200_000,
}


@pytest.mark.parametrize("name", list(_PATHOLOGICAL))
def test_pathological_input_is_cleaned_in_bounded_time(name):
    text = _PATHOLOGICAL[name]
    start = time.perf_counter()
    make().clean(text)
    make().clean_window([text[: len(text) // 2], text[len(text) // 2 :]])
    assert time.perf_counter() - start < 2.0


def test_over_limit_input_is_refused():
    f = make()
    with pytest.raises(FilterRefused):
        f.clean("a" * (MAX_TEXT_CHARS + 1))
    with pytest.raises(FilterRefused):
        f.clean_window(["a" * MAX_TEXT_CHARS, "b"])
    assert f.clean("a" * MAX_TEXT_CHARS) == "a" * MAX_TEXT_CHARS


def test_detect_names_the_families():
    assert detect("here: " + ANT) == ["anthropic"]
    assert "github" in detect("export GITHUB_TOKEN=" + GHP)
    assert detect("nothing here") == []
    assert detect("[REDACTED] and sk-ant...wxyz") == []


def test_detect_reports_known_values_and_split_keys():
    assert "known_value" in detect("x " + ANT[:8] + "+" + ANT[8:] + " y", exact=(ANT,))
    half = len(ANT) // 2
    assert set(detect("see " + ANT[:half] + "' + '" + ANT[half:])) & {
        "split",
        "anthropic",
    }


def test_detect_agrees_with_redact_on_every_corpus_text():
    texts = [t for _, t, _ in SINGLE] + [t for _, t, _ in SPLIT] + BENIGN
    texts += [t for _, t, _, _ in ACCEPTED_FALSE_NEGATIVES]
    for t in texts:
        assert bool(detect(t)) == (redact(t) != t), t[:40]
    v = "ab1+cd2+e"
    assert bool(detect("x " + v, (v,))) == (redact("x " + v, (v,)) != "x " + v)


def test_detect_returns_names_only():
    assert ANT not in "".join(detect("here: " + ANT))
