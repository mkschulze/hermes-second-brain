"""Version pins from versions.toml, checked against the live server and installed driver."""

import tomllib
from importlib.metadata import version as dist_version
from pathlib import Path


class PinMismatch(RuntimeError):
    pass


def load(path: Path) -> dict:
    return tomllib.loads(path.read_text())


def check(
    pins: dict, *, driver_version: str, server_distribution: str, server_version: str
) -> None:
    """Raise one PinMismatch listing every difference; never a skip."""
    wanted = (
        ("driver", driver_version, pins["driver"]["version"]),
        ("server distribution", server_distribution, pins["server"]["distribution"]),
        ("server", server_version, pins["server"]["version"]),
    )
    problems = [
        f"{name} {got!r} != pinned {want!r}"
        for name, got, want in wanted
        if got != want
    ]
    if problems:
        raise PinMismatch("; ".join(problems))


def check_live(pins: dict, driver) -> None:
    # typedb.driver has no version attribute; the distribution metadata is the source
    sv = driver.server_version()
    check(
        pins,
        driver_version=dist_version("typedb-driver"),
        server_distribution=sv.distribution,
        server_version=sv.version,
    )
