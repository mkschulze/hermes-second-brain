"""Driver value types, built in one place."""

import calendar
import datetime as dtm
import re

from typedb.driver import Datetime


class UtcDatetime(Datetime):
    """Datetime value that binds as UTC whatever the process time zone is (D-10).

    The stock driver (typedb/common/datetime.py lines 67 and 72) serialises through a naive
    datetime's .timestamp(), which shifts every value by the local offset.
    """

    def __init__(self, dt: dtm.datetime):
        if dt.tzinfo is None:
            raise ValueError("datetime must be timezone-aware")
        dt = dt.astimezone(dtm.UTC).replace(tzinfo=None)
        self._epoch = calendar.timegm(dt.timetuple())
        super().__init__(self._epoch, dt.microsecond * 1000)

    def _to_seconds_and_nanos(self):
        return (self._epoch, self._nanos)


def utc_now() -> dtm.datetime:
    return dtm.datetime.now(dtm.UTC)


_SERVER_DATETIME = re.compile(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d{1,9}))?")


def parse_server_datetime(text: str) -> dtm.datetime:
    """Server fetch output (UTC, no zone, up to nanoseconds) as an aware UTC datetime, truncated to microseconds."""
    m = _SERVER_DATETIME.fullmatch(text) if isinstance(text, str) else None
    if m is None:
        raise ValueError("not a server datetime")
    micros = int((m[2] or "").ljust(9, "0")[:6])
    return dtm.datetime.fromisoformat(m[1]).replace(microsecond=micros, tzinfo=dtm.UTC)
