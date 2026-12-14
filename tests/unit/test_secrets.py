"""Contract of the secret filter: one choke point, local layer first, fail closed (SAFE-01)."""

import pytest
from secret_corpus import ALNUM, ANT, draw, leaked

from typedb_brain.core.secrets import (
    EGRESS_UNAVAILABLE,
    REDACTED,
    CleanText,
    FilterRefused,
    SecretFilter,
    ensure_clean,
    env_secret_values,
)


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
