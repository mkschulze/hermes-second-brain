"""Docker-free checks: pin logic, compose/versions.toml drift, loopback-only ports."""

import re
from importlib.metadata import version
from pathlib import Path

import pytest

from typedb_brain.infra import pins

ROOT = Path(__file__).resolve().parents[2]
GOOD = {
    "driver_version": "3.16.0rc0",
    "server_distribution": "TypeDB CE",
    "server_version": "3.16.0-rc1",
}


@pytest.fixture(scope="module")
def pin_data():
    return pins.load(ROOT / "versions.toml")


def test_check_accepts_exact_pins(pin_data):
    assert pins.check(pin_data, **GOOD) is None


@pytest.mark.parametrize(
    "field, wrong",
    [
        ("driver_version", "3.15.0"),
        ("server_version", "3.16.0-rc2"),
        ("server_distribution", "TypeDB Cloud"),
    ],
)
def test_check_names_the_wrong_value(pin_data, field, wrong):
    with pytest.raises(pins.PinMismatch, match=re.escape(wrong)):
        pins.check(pin_data, **{**GOOD, field: wrong})


def test_check_reports_every_mismatch(pin_data):
    with pytest.raises(pins.PinMismatch) as e:
        pins.check(
            pin_data, driver_version="1", server_distribution="x", server_version="2"
        )
    assert all(v in str(e.value) for v in ("'1'", "'x'", "'2'"))


def test_installed_driver_matches_versions_toml(pin_data):
    assert version("typedb-driver") == pin_data["driver"]["version"]


def test_compose_image_equals_versions_toml(pin_data):
    compose = (ROOT / "docker-compose.yml").read_text()
    expected = f"{pin_data['server']['image']}@{pin_data['server']['digest']}"
    assert re.search(rf"^\s*image:\s*{re.escape(expected)}\s*$", compose, re.MULTILINE)


def test_compose_ports_are_exactly_the_two_loopback_mappings():
    compose = (ROOT / "docker-compose.yml").read_text()
    items = re.findall(r'^\s*-\s*"?([\d.:]+)"?\s*$', compose, re.MULTILINE)
    assert sorted(items) == ["127.0.0.1:1760:1729", "127.0.0.1:1761:8000"]


def test_compose_disables_diagnostics():
    compose = (ROOT / "docker-compose.yml").read_text()
    assert "--diagnostics.reporting.metrics=false" in compose
    assert "--diagnostics.reporting.errors=false" in compose


def test_settings_keeps_one_loopback_rule():
    # IN-01: a second, unused loopback set suggested a rule that no longer exists
    from typedb_brain.infra import settings

    assert not hasattr(settings, "_LOOPBACK")
    assert settings._LOOPBACK_ADDRESS.fullmatch("[::1]:1760")
