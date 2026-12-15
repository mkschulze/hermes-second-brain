"""Breaker: closed, open, single half-open probe, immediate trip."""

import threading

import pytest

from typedb_brain.core.breaker import Breaker


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def br(clock):
    return Breaker(threshold=2, cooloff_s=30.0, clock=clock)


def test_new_breaker_allows(br):
    assert br.allow() and not br.is_open


def test_threshold_consecutive_failures_open_it(br):
    assert br.fail() is False and br.allow()
    assert br.fail() is True
    assert br.is_open and not br.allow()
    assert br.fail() is False  # already open


def test_trip_opens_at_once_and_reports_only_the_first(br):
    assert br.trip() is True
    assert not br.allow()
    assert br.trip() is False


def test_probe_is_admitted_once_at_exactly_open_until(br, clock):
    br.trip()  # open_until == 130.0
    clock.t = 129.999
    assert not br.allow()
    clock.t = 130.0
    assert br.allow()  # the probe
    assert not br.allow()  # the probe re-armed the cool-off
    clock.t = 160.0
    assert br.allow()  # next cool-off, next probe


def test_failing_probe_reopens_immediately(br, clock):
    br.trip()
    clock.t = 130.0
    assert br.allow()
    br.fail()
    assert br.is_open and not br.allow()
    clock.t = 159.9
    assert not br.allow()
    clock.t = 160.0
    assert br.allow()


def test_ok_after_probe_closes_and_resets_the_count(br, clock):
    br.trip()
    clock.t = 130.0
    br.allow()
    assert br.ok() is True
    assert br.allow() and br.allow() and not br.is_open
    assert br.fail() is False  # the count restarted from zero


def test_ok_on_a_closed_breaker_is_false_and_clears_failures(br):
    br.fail()
    assert br.ok() is False
    assert br.fail() is False  # one failure again, still closed


def test_constructor_validates():
    with pytest.raises(ValueError):
        Breaker(threshold=0)
    with pytest.raises(ValueError):
        Breaker(cooloff_s=0)
    assert Breaker().cooloff_s == 30.0


def test_concurrent_use_stays_consistent(br):
    errors = []

    def work():
        try:
            for _ in range(500):
                br.fail()
                br.allow()
                br.ok()
        except Exception as e:  # noqa: BLE001 - the test only counts failures
            errors.append(type(e).__name__)

    threads = [threading.Thread(target=work) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    br.ok()
    assert br._fails == 0
