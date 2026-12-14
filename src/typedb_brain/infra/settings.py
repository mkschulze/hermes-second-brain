"""Connection settings and the one place that opens a TypeDB driver."""

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field

from typedb.driver import Credentials, DriverOptions, DriverTlsConfig, TypeDB

_VARS = ("TYPEDB_BRAIN_ADDRESS", "TYPEDB_BRAIN_USERNAME", "TYPEDB_BRAIN_PASSWORD")

# the WHOLE address, so nothing after the host (userinfo, "]junk", a second host) slips past
_LOOPBACK_ADDRESS = re.compile(r"(?:127\.0\.0\.1|localhost|\[::1\])(?::(\d{1,5}))?|::1")


class SettingsError(ValueError):
    pass


@dataclass(frozen=True)
class Settings:
    address: str
    username: str
    password: str = field(repr=False)

    def __post_init__(self) -> None:
        # every construction path (from_env, provision, the plugin later) passes here
        m = _LOOPBACK_ADDRESS.fullmatch(self.address)
        if not m or (m.group(1) and not 0 < int(m.group(1)) < 65536):
            raise SettingsError(
                # never echo the address: a malformed one can carry user:password@
                "TypeDB address is not loopback (127.0.0.1, localhost or [::1], optional port); "
                "TLS is disabled, so credentials would travel in plaintext"
            )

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
