"""run_write retry rules and the Repository's validation, with fake drivers (no server)."""

import logging

import pytest
from typedb.driver import TypeDBDriverException

from typedb_brain.adapters.typedb.errors import WriteFailed
from typedb_brain.adapters.typedb.repository import run_write


class FakeAnswer:
    def __init__(self, rows):
        self._rows = rows

    def as_concept_rows(self):
        return iter(range(self._rows))


class FakeTx:
    def __init__(self, driver):
        self.driver = driver

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def query(self, text, given_rows=None):
        self.driver.queries.append((text, given_rows))
        return self

    def resolve(self):
        return FakeAnswer(1)

    def commit(self):
        failures = self.driver.commit_failures
        if failures:
            raise TypeDBDriverException(failures.pop(0))


class FakeDriver:
    def __init__(self, commit_failures=()):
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
