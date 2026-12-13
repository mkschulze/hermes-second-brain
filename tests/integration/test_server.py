"""Tracer round trip against the real brain server as the brain user."""

from pathlib import Path

import pytest
from typedb.driver import TypeDBDriverException

from typedb_brain.infra import pins
from typedb_brain.infra.settings import Settings, connect

ROOT = Path(__file__).resolve().parents[2]

pytestmark = pytest.mark.integration

SCHEMA = """define
  attribute note_id, value string;
  attribute content, value string;
  entity note, owns note_id @key, owns content @card(1);
"""

NASTY = 'say "hi" \\ done; $x isa note'


def test_brain_user_bound_roundtrip_in_scratch_db(settings, scratch):
    assert settings.username != "admin"
    scratch.define(SCHEMA)
    rows = [
        {"i": "plain", "c": "hello"},
        {"i": "nasty", "c": NASTY},
    ]
    scratch.write(
        "given $i: string, $c: string; "
        "insert $n isa note, has note_id == $i, has content == $c;",
        rows,
    )
    for row in rows:
        got = scratch.read(
            "given $i: string; "
            "match $n isa note, has note_id == $i, has content $c; select $c;",
            [{"i": row["i"]}],
        )
        assert got == [{"c": row["c"]}]


def test_server_and_driver_match_pins(driver):
    pins.check_live(pins.load(ROOT / "versions.toml"), driver)


def test_default_admin_credentials_rejected(settings):
    with pytest.raises(TypeDBDriverException, match="Invalid credential"):
        connect(Settings(settings.address, "admin", "password"))


def test_suite_user_is_not_admin(driver, settings):
    assert settings.username != "admin"
    with pytest.raises(TypeDBDriverException, match="SRV2"):
        driver.users.all()
