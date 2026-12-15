"""SAFE-01 and SAFE-02 on the wire: hostile text round-trips inertly, no corpus secret reaches query
text, bound values or storage, and driver errors leak nothing into exceptions, tracebacks or logs."""

import datetime as dtm
import logging
import traceback

import pytest
from conftest import TEST_EMBEDDING, TEST_NAMING, Scratch
from secret_corpus import ANT, SINGLE, SPLIT, SPLIT_WINDOWS, leaked
from typedb.driver import TransactionType, TypeDBDriverException

from typedb_brain.adapters.typedb.connection import open_project
from typedb_brain.adapters.typedb.errors import WriteFailed
from typedb_brain.adapters.typedb.repository import Repository, run_write
from typedb_brain.core.canon import canon_concept
from typedb_brain.core.identifiers import NoteKind, Origin

from .test_bound_params import PAYLOADS

pytestmark = pytest.mark.integration

T = dtm.datetime(2026, 12, 13, 12, 30, tzinfo=dtm.UTC)
VEC = [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8]
LITERAL_TIMES = (
    "has valid_from 2026-01-01T00:00:00, has recorded_at 2026-01-01T00:00:00, "
    "has origin 'user'"
)


class SpyTx:
    """Records every query and its rows; dunders are explicit because lookups bypass __getattr__."""

    def __init__(self, tx, log):
        self._tx = tx
        self._log = log

    def __enter__(self):
        self._tx.__enter__()
        return self

    def __exit__(self, *exc):
        return self._tx.__exit__(*exc)

    def query(self, text, given_rows=None):
        self._log.append((text, given_rows))
        return self._tx.query(text, given_rows=given_rows)

    def __getattr__(self, name):
        return getattr(self._tx, name)


class SpyDriver:
    def __init__(self, driver):
        self._driver = driver
        self.log = []

    def transaction(self, *args, **kwargs):
        return SpyTx(self._driver.transaction(*args, **kwargs), self.log)

    def __getattr__(self, name):
        return getattr(self._driver, name)


def strings(value):
    """Every str inside a given_rows value, however nested."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for k, v in value.items():
            yield from strings(k)
            yield from strings(v)
    elif isinstance(value, list | tuple):
        for v in value:
            yield from strings(v)


@pytest.fixture
def spy(driver, project_slug):
    s = SpyDriver(driver)
    project = open_project(driver, TEST_NAMING, project_slug, embedding=TEST_EMBEDDING)
    return Repository(s, project), s, Scratch(driver, TEST_NAMING.db_name(project_slug))


# --- payload round trip (SAFE-02) ---


@pytest.mark.parametrize("n", range(len(PAYLOADS)))
def test_hostile_text_round_trips_inertly(n, secret_filter, repo, db):
    p = PAYLOADS[n]
    assert (
        secret_filter.clean(p) == p
    )  # nothing in the payload set looks like a credential
    clean = secret_filter.clean(p)
    assert repo.add_note(
        "n1", NoteKind.PROJECT_FACT, clean, valid_from=T, origin=Origin.USER
    )
    assert repo.add_episode("e1", "s1", clean)
    [row] = db.read("match $n isa note, has note_id 'n1', has content $c; select $c;")
    assert row["c"] == p and row["c"].encode("utf-8") == p.encode("utf-8")
    [row] = db.read("match $e isa episode, has transcript $t; select $t;")
    assert row["t"].encode("utf-8") == p.encode("utf-8")
    if p.strip():
        name = canon_concept(p)  # callers fold first (D-15)
        assert repo.add_mention("n1", secret_filter.clean(name))
        [row] = db.read("match $c isa concept, has concept_name $n; select $n;")
        assert row["n"].encode("utf-8") == name.encode("utf-8")
    assert db.read('match $n isa note, has note_id "pwn"; select $n;') == []


def test_nul_is_stripped_not_stored(secret_filter, repo, db):
    clean = secret_filter.clean("nul\x00inside")
    repo.add_note("n1", NoteKind.PROJECT_FACT, clean, valid_from=T, origin=Origin.USER)
    [row] = db.read("match $n isa note, has content $c; select $c;")
    assert row["c"] == "nulinside"


# --- wire spy over the secret corpus (SAFE-01) ---


def _fragment_survives(blob: str, secret: str, around: str) -> bool:
    if secret in blob:
        return True
    grams = {secret[i : i + 8] for i in range(len(secret) - 7)}
    return any(blob.count(g) > around.count(g) for g in grams)


def test_no_corpus_secret_reaches_the_wire_or_storage(spy, secret_filter):
    repo, s, db = spy
    secrets = {secret for _, _, secret in SINGLE + SPLIT} | {
        secret for _, _, secret in SPLIT_WINDOWS
    }
    written = []
    texts = [text for _, text, _ in SINGLE + SPLIT]
    for i, text in enumerate(texts):
        clean = secret_filter.clean(text)
        written.append(clean)
        assert repo.add_note(
            f"n{i}",
            NoteKind.PROJECT_FACT,
            clean,
            valid_from=T,
            origin=Origin.USER,
            embedding=VEC if i % 5 == 0 else None,
        )
        assert repo.add_episode(f"e{i}", "s1", clean)
    for name, parts, _ in SPLIT_WINDOWS:
        for j, chunk in enumerate(secret_filter.clean_window(parts)):
            written.append(chunk)
            assert repo.add_episode(f"w-{name}-{j}", "s1", chunk)
    for i, text in enumerate([t for _, t, _ in SINGLE][:10]):
        clean = secret_filter.clean(canon_concept(text))  # fold, then filter (D-15)
        written.append(clean)
        # a masked name is not canonical and is refused (AR-04); masked texts can coincide, and a
        # replayed mention returns False (IN-06)
        try:
            repo.add_mention("n0", clean)
        except ValueError:
            assert clean != canon_concept(clean)

    assert s.log, "spy recorded nothing"
    query_blob = "\n".join(text for text, _ in s.log)
    value_blob = "\n".join(v for _, rows in s.log for v in strings(rows))
    # The strict per-text check (4-grams against each source text) is the unit corpus test. Across
    # one blob of all texts, short fragments recur between texts by design (an `sk-ant-` placeholder,
    # quotes next to [REDACTED]), so here: no secret and no 8-char fragment of it beyond what the
    # source texts already contain outside their secrets.
    sources = "\n".join(
        [text for _, text, _ in SINGLE + SPLIT]
        + ["\n".join(p) for _, p, _ in SPLIT_WINDOWS]
    )
    for secret in secrets:
        around = sources.replace(secret, "")
        for blob in (query_blob, value_blob):
            assert not _fragment_survives(blob, secret, around)
    for text in written:
        if len(text) > 12:
            assert text not in query_blob  # free text travels only as a bound value

    stored = "\n".join(
        row["v"]
        for q in (
            "match $n isa note, has content $v; select $v;",
            "match $e isa episode, has transcript $v; select $v;",
            "match $c isa concept, has concept_name $v; select $v;",
        )
        for row in db.read(q)
    )
    assert stored
    for secret in secrets:
        assert not _fragment_survives(stored, secret, sources.replace(secret, ""))


# --- log and traceback hygiene (D-13) ---


def raw_insert(extra_given="", extra_has=""):
    return (
        "given $i: string, $c: string" + extra_given + "; "
        "insert $n isa project_fact, has note_id == $i, has content == $c, "
        f"has content_hash 'h', {LITERAL_TIMES}{extra_has};"
    )


CASES = {
    "CNT9": (raw_insert(), [{"i": ANT, "c": "a"}, {"i": ANT, "c": "b"}]),
    "GVN7": (
        raw_insert(', $v: vector(8, "float32")', ", has embedding == $v"),
        [{"i": "k", "c": ANT, "v": [1.0, 2.0, 3.0]}],
    ),
}


@pytest.mark.parametrize("code", CASES)
def test_driver_errors_leak_nothing(code, driver, project_slug, caplog):
    query, rows = CASES[code]
    caplog.set_level(logging.DEBUG)
    with (
        pytest.raises(TypeDBDriverException) as raw,
        driver.transaction(
            TEST_NAMING.db_name(project_slug), TransactionType.WRITE
        ) as tx,
    ):
        tx.query(query, given_rows=rows).resolve()
        tx.commit()
    if code == "CNT9":  # premise: the driver echoes the key, so the test can fail
        assert leaked(raw.value.message, ANT)
    with pytest.raises(WriteFailed) as info:
        run_write(driver, TEST_NAMING.db_name(project_slug), lambda q: q(query, rows))
    exc = info.value
    assert exc.code == code
    assert exc.__cause__ is None
    rendered = "\n".join(
        [str(exc), "".join(traceback.format_exception(exc)), caplog.text]
    )
    assert code in caplog.text
    assert not leaked(rendered, ANT)
