"""Connection settings and the one place that opens a TypeDB driver."""

import os
from collections.abc import Mapping
from dataclasses import dataclass, field

from typedb.driver import Credentials, DriverOptions, DriverTlsConfig, TypeDB

_VARS = ("TYPEDB_BRAIN_ADDRESS", "TYPEDB_BRAIN_USERNAME", "TYPEDB_BRAIN_PASSWORD")


class SettingsError(ValueError):
    pass


@dataclass(frozen=True)
class Settings:
    address: str
    username: str
    password: str = field(repr=False)

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> "Settings":
        missing = [v for v in _VARS if not env.get(v)]
        if missing:
            raise SettingsError("missing settings: " + ", ".join(missing))
        return cls(*(env[v] for v in _VARS))


def connect(settings: Settings, *, timeout_ms: int = 5000):
    # TLS is off because the ports are bound to 127.0.0.1 only.
    return TypeDB.driver(
        settings.address,
        Credentials(settings.username, settings.password),
        DriverOptions(DriverTlsConfig.disabled(), request_timeout_millis=timeout_ms),
    )
