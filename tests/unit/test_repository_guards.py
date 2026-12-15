"""run_write retry rules and the Repository's validation, with fake drivers (no server)."""

import datetime as dtm
import hashlib
import logging

import pytest
from conftest import TEST_EMBEDDING
from typedb.driver import TypeDBDriverException

from typedb_brain.adapters.typedb import queries
from typedb_brain.adapters.typedb.connection import OpenProject
from typedb_brain.adapters.typedb.errors import WriteFailed
from typedb_brain.adapters.typedb.repository import Repository, run_write
from typedb_brain.core.canon import canon_concept
from typedb_brain.core.extraction_model import (
    BatchMark,
    CommitPlan,
    PlannedDerivation,
    PlannedLink,
    PlannedNote,
)
from typedb_brain.core.identifiers import (
    Decision,
    EvidenceRole,
    ExtractionState,
    LinkKind,
    NoteKind,
    Origin,
    SourceKind,
)
from typedb_brain.core.secrets import SecretFilter

T = dtm.datetime(2026, 12, 13, 12, 0, tzinfo=dtm.UTC)
NAIVE = dtm.datetime(2026, 12, 13, 12, 0)
GOOD = [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8]
CLEAN = SecretFilter(exact_values=tuple).clean("text")


class FakeAnswer:
    def __init__(self, rows):
        self._rows = rows

    def as_concept_rows(self):
        return iter(range(self._rows))


class FakeTx:
    def __init__(self, driver):
        self.driver = driver
        self.last = ""

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def query(self, text, given_rows=None):
        self.driver.queries.append((text, given_rows))
        self.last = text
        return self

    def resolve(self):
        return FakeAnswer(0 if self.last in self.driver.empty else 1)

    def commit(self):
        failures = self.driver.commit_failures
        if failures:
            raise TypeDBDriverException(failures.pop(0))


class FakeDriver:
    def __init__(self, commit_failures=(), empty=()):
        self.empty = frozenset(empty)  # query texts that answer with zero rows
        self.commit_failures = list(commit_failures)
        self.opened = 0
        self.queries = []

    def transaction(self, db_name, tx_type):
        self.opened += 1
        return FakeTx(self)


def work(q):
    return q("insert x", [{"a": 1}])


def test_stc2_is_retried_then_succeeds():
    d = FakeDriver(["[STC2] conflict", "[STC2] conflict"])
    assert run_write(d, "test_x", work, backoff_s=0) == 1
    assert d.opened == 3


def test_other_code_fails_after_one_attempt():
    d = FakeDriver(["[CNT9] key 'secret-value' violated"])
    with pytest.raises(WriteFailed) as e:
        run_write(d, "test_x", work, backoff_s=0)
    assert e.value.code == "CNT9"
    assert str(e.value) == "write failed (CNT9)"
    assert e.value.__cause__ is None
    assert d.opened == 1


def test_stc2_every_attempt_gives_up():
    d = FakeDriver(["[STC2] a"] * 5)
    with pytest.raises(WriteFailed) as e:
        run_write(d, "test_x", work, attempts=3, backoff_s=0)
    assert e.value.code == "STC2"
    assert d.opened == 3


def test_failure_logs_code_only(caplog):
    d = FakeDriver(["[CNT9] key 'secret-value' violated"])
    with caplog.at_level(logging.DEBUG), pytest.raises(WriteFailed):
        run_write(d, "test_x", work, backoff_s=0)
    assert "CNT9" in caplog.text
    assert "secret-value" not in caplog.text


# --- validation happens before any query is sent (SAFE-02) ---


class ExplodingDriver:
    def __getattr__(self, name):
        raise AssertionError("driver touched")


@pytest.fixture
def guarded():
    return Repository(ExplodingDriver(), OpenProject("test_x", 1, TEST_EMBEDDING))


def note(repo, **over):
    args = {
        "note_id": "n1",
        "kind": NoteKind.PROJECT_FACT,
        "content": CLEAN,
        "valid_from": T,
        "origin": Origin.USER,
    }
    args.update(over)
    return repo.add_note(
        args.pop("note_id"), args.pop("kind"), args.pop("content"), **args
    )


@pytest.mark.parametrize(
    "bad",
    [
        {"kind": "project_fact"},
        {"origin": "user"},
        {"content": "plain str"},
        {"external_refs": "taxkg:a"},
        {"embedding": "01234567"},
    ],
)
def test_type_errors_before_the_driver(guarded, bad):
    with pytest.raises(TypeError):
        note(guarded, **bad)


@pytest.mark.parametrize(
    "bad",
    [
        {"note_id": "a b"},
        {"note_id": "taxon\n"},
        {"note_id": "x\x00"},
        {"embedding": GOOD[:7]},
        {"embedding": [*GOOD, 0.9]},
        {"embedding": [float("nan"), *GOOD[1:]]},
        {"embedding": [0.0] * 8},
        {"valid_from": NAIVE},
        {"external_refs": ("Tax:x",)},
    ],
)
def test_value_errors_before_the_driver(guarded, bad):
    with pytest.raises(ValueError):
        note(guarded, **bad)


def test_type_errors_in_other_methods(guarded):
    with pytest.raises(TypeError):
        guarded.add_link("supports", "a", "b", origin=Origin.USER)
    with pytest.raises(TypeError):
        guarded.add_link("supports; delete $n isa note;", "a", "b", origin=Origin.USER)
    with pytest.raises(TypeError):
        guarded.add_derivation("n1", source_kind="session", source_id="s1")
    with pytest.raises(TypeError):
        guarded.record_review("n1", "accepted", decided_by="u")
    with pytest.raises(TypeError):
        guarded.add_mention("n1", "plain concept")
    with pytest.raises(TypeError):
        guarded.add_concept("plain concept")
    with pytest.raises(TypeError):
        guarded.add_episode("e1", "s1", "plain transcript")
    with pytest.raises(TypeError):
        guarded.restore_retraction("n1", retracted_at=T, retracted_by="u", reason="x")


def test_value_errors_in_other_methods(guarded):
    with pytest.raises(ValueError):
        guarded.add_link(LinkKind.SUPPORTS, "a", "a", origin=Origin.USER)
    with pytest.raises(ValueError):
        guarded.supersede("a", "a", origin=Origin.USER)
    with pytest.raises(ValueError):
        guarded.touch_last_used("n1", NAIVE)
    with pytest.raises(ValueError):
        guarded.record_review("n1", Decision.ACCEPTED, decided_by="u", decided_at=NAIVE)
    with pytest.raises(ValueError):
        guarded.add_derivation("n1", source_kind=SourceKind.SESSION, source_id="s 1")


def _repo(**kw):
    driver = FakeDriver(**kw)
    return driver, Repository(driver, OpenProject("test_x", 1, TEST_EMBEDDING))


CLEAN_FILTER = SecretFilter(exact_values=tuple).clean
# a credential shape written in fullwidth characters: only NFKC folding turns it into ASCII
FULLWIDTH_KEY = "".join(chr(ord(c) + 0xFEE0) for c in "sk-ant-api03-" + "Ab1" * 14)


def test_concept_names_must_be_canonical_at_the_write_boundary():
    driver, repo = _repo()
    with pytest.raises(ValueError, match="canon_concept") as e:
        repo.add_concept(CLEAN_FILTER("Elster"))
    assert "Elster" not in str(e.value)
    for bad in ("  elster ", "ＴａｘＯｎ"):  # unstripped, fullwidth
        with pytest.raises(ValueError):
            repo.add_concept(CLEAN_FILTER(bad))
    assert driver.queries == []
    repo.add_concept(CLEAN_FILTER(canon_concept("Elster")))
    repo.add_concept(CLEAN_FILTER(canon_concept("ＴａｘＯｎ")))
    assert [rows for _, rows in driver.queries] == [[{"n": "elster"}], [{"n": "taxon"}]]
    with pytest.raises(ValueError):
        repo.add_concept(CLEAN_FILTER("   "))


def test_add_mention_and_commit_refuse_non_canonical_names_before_any_query():
    driver, repo = _repo()
    with pytest.raises(ValueError, match="canon_concept"):
        repo.add_mention("n1", CLEAN_FILTER("Elster"))
    planned = PlannedNote(
        "n1",
        NoteKind.PROJECT_FACT,
        CLEAN_FILTER("a fact"),
        T,
        Origin.EXTRACTION,
        concepts=(CLEAN_FILTER("Elster"),),
    )
    with pytest.raises(ValueError, match="canon_concept"):
        repo.commit(CommitPlan(Origin.EXTRACTION, T, notes=(planned,)))
    assert driver.queries == []


def test_a_fullwidth_credential_name_is_masked_then_refused():
    # AR-04: fold first, so the filter sees the ASCII credential and masks it; the masked name is
    # not canonical, so nothing (no folded credential either) reaches the wire
    folded = canon_concept(FULLWIDTH_KEY)
    assert folded.isascii() and folded.startswith("sk-ant-")
    masked = CLEAN_FILTER(folded)
    assert folded not in masked
    driver, repo = _repo()
    with pytest.raises(ValueError, match="canon_concept"):
        repo.add_concept(masked)
    with pytest.raises(ValueError, match="canon_concept"):
        repo.add_mention("n1", masked)
    assert driver.queries == []


def test_repository_needs_an_open_project():
    with pytest.raises(TypeError):
        Repository(ExplodingDriver(), "test_x")


# --- content_hash is restore-only and validated (D-19, R-2) ---


def test_content_hash_must_be_64_lowercase_hex(guarded):
    for bad in ("xyz", "A" * 64, "a" * 63, "a" * 65, 7):
        with pytest.raises(ValueError):
            note(guarded, content_hash=bad)


def test_content_hash_is_bound_as_h():
    driver, repo = _repo()
    note(repo, content_hash="ab" * 32)
    note(repo)
    (_, [first]), (_, [second]) = driver.queries
    assert first["h"] == "ab" * 32
    assert second["h"] == hashlib.sha256(b"text").hexdigest()


# --- the write path binds every value (SAFE-02, T-05-47) ---

NOTE_ID, TEXT, MKEY, BKEY, SID = (
    "note-zq1",
    "distinctive-content-zq2",
    "mkey-zq3",
    "batch-zq4",
    "sess-zq5",
)


def assert_all_bound(driver, *values):
    texts = "\n".join(text for text, _ in driver.queries)
    bound = {v for _, rows in driver.queries for r in rows or () for v in r.values()}
    for v in values:
        assert v not in texts, v
        assert v in bound, v


def test_commit_binds_every_value():
    driver, repo = _repo(
        empty={
            queries.BATCH_DONE,
            queries.BATCH_EXISTS,
            queries.MENTION_EXISTS,
            queries.CONCEPT_EXISTS,
        }
    )
    plan = CommitPlan(
        Origin.EXTRACTION,
        T,
        batch=BatchMark(BKEY, SID, "v1", (MKEY,)),
        notes=(
            PlannedNote(
                NOTE_ID,
                NoteKind.PROJECT_FACT,
                CLEAN_FILTER(TEXT),
                T,
                Origin.EXTRACTION,
                concepts=(CLEAN_FILTER("concept-zq6"),),
            ),
            PlannedNote(
                "note-zq7", NoteKind.PROJECT_FACT, CLEAN_FILTER("other"), T, Origin.USER
            ),
        ),
        links=(PlannedLink(LinkKind.SUPPORTS, NOTE_ID, "note-zq7"),),
        derivations=(PlannedDerivation(NOTE_ID, SID, EvidenceRole.USER),),
    )
    assert repo.commit(plan)
    assert_all_bound(driver, NOTE_ID, TEXT, MKEY, BKEY, SID, "concept-zq6", "note-zq7")
    assert any(text == queries.ADD_BATCH_KEY for text, _ in driver.queries)


def test_mark_batch_binds_every_value():
    driver, repo = _repo(empty={queries.BATCH_DONE, queries.BATCH_EXISTS})
    assert repo.mark_batch(
        BKEY, SID, state=ExtractionState.FAILED, attempts=1, version="v1"
    )
    assert_all_bound(driver, BKEY, SID)


def test_retract_binds_every_value():
    driver, repo = _repo(empty={queries.EXCLUDED_RETRACTED})
    assert repo.retract(NOTE_ID, retracted_by="user-zq8", reason=CLEAN_FILTER(TEXT))
    assert_all_bound(driver, NOTE_ID, TEXT, "user-zq8")
    assert any(text == queries.RETRACT_CONTENT for text, _ in driver.queries)
