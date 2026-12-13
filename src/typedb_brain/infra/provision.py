"""Idempotent first-start provisioning: .env, admin password rotation, brain user."""

import os
import re
import secrets
import stat
import sys
import time
from importlib.metadata import version as dist_version
from pathlib import Path

from typedb.driver import TypeDBDriverException

from . import pins
from .settings import Settings, SettingsError, connect

_DEFAULT_ADMIN_PASSWORD = "password"
_MIN_PASSWORD_LEN = 16
_RETRY_SECONDS = 30


class ProvisionError(RuntimeError):
    pass


def ensure_env_file(path: Path) -> bool:
    """Create .env (mode 600) with fresh passwords only if missing; never overwrite."""
    if path.exists():
        if stat.S_IMODE(path.stat().st_mode) & 0o077:
            raise ProvisionError(
                f"{path} is readable by group/other: run chmod 600 {path}"
            )
        return False
    lines = (
        "TYPEDB_BRAIN_ADDRESS=127.0.0.1:1760",
        "TYPEDB_BRAIN_USERNAME=brain",
        f"TYPEDB_BRAIN_PASSWORD={secrets.token_urlsafe(32)}",
        f"TYPEDB_BRAIN_ADMIN_PASSWORD={secrets.token_urlsafe(32)}",
    )
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write("\n".join(lines) + "\n")
    return True


_UNSAFE_VALUE = re.compile(r"""["'\s$\\]""")


def read_env_file(path: Path) -> dict[str, str]:
    """Plain KEY=value lines only. Anything dotenv (uv --env-file) would read differently is rejected."""
    env = {}
    for n, line in enumerate(path.read_text().splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, eq, value = line.partition("=")
        # errors name the line, never the value: it may be a secret
        if not eq or not key.isidentifier() or _UNSAFE_VALUE.search(value):
            raise ProvisionError(
                f"{path} line {n}: expected KEY=value with no quotes, whitespace, $ or backslash"
            )
        if key in env:  # uv keeps the first value, a dict the last
            raise ProvisionError(f"{path} line {n}: duplicate key {key}")
        env[key] = value
    return env


def _login(address: str, username: str, password: str):
    """Driver, or None when the server rejects the credentials; retries an unreachable server."""
    deadline = time.monotonic() + _RETRY_SECONDS
    while True:
        try:
            return connect(Settings(address, username, password))
        except TypeDBDriverException as e:
            if "Invalid credential" in str(e):
                return None
            if time.monotonic() >= deadline:
                raise ProvisionError(
                    f"TypeDB at {address} is not reachable: run scripts/brain-up"
                ) from None
            time.sleep(1)


def provision(
    address: str, admin_password: str, username: str, password: str
) -> list[str]:
    """Rotate the default admin password, then create or sync the brain user. Returns status lines."""
    if username == "admin":
        raise ProvisionError("TYPEDB_BRAIN_USERNAME must not be admin")
    if admin_password == _DEFAULT_ADMIN_PASSWORD:
        raise ProvisionError(
            "TYPEDB_BRAIN_ADMIN_PASSWORD must not be the default password"
        )
    # an empty or hand-shortened .env value must never become a server password
    for var, value in (
        ("TYPEDB_BRAIN_ADMIN_PASSWORD", admin_password),
        ("TYPEDB_BRAIN_PASSWORD", password),
    ):
        if len(value) < _MIN_PASSWORD_LEN:
            raise ProvisionError(
                f"{var} must not be shorter than {_MIN_PASSWORD_LEN} characters"
            )
    status = []
    driver = _login(address, "admin", _DEFAULT_ADMIN_PASSWORD)
    if driver is not None:
        try:
            driver.users.get("admin").update_password(admin_password)
        finally:
            driver.close()  # a pre-rotation driver is unusable afterwards
        status.append("admin password rotated")
    driver = _login(address, "admin", admin_password)
    if driver is None:
        raise ProvisionError("TYPEDB_BRAIN_ADMIN_PASSWORD does not match this volume")
    try:
        if username in [u.name for u in driver.users.all()]:
            driver.users.get(username).update_password(password)
            status.append(f"user {username} password synced")
        else:
            driver.users.create(username, password)
            status.append(f"user {username} created")
    finally:
        driver.close()
    check = _login(address, username, password)
    if check is None:
        raise ProvisionError(f"login as {username} was rejected after provisioning")
    check.close()
    status.append(f"login as {username} ok")
    return status


def main() -> int:
    path = Path(".env")
    try:
        created = ensure_env_file(path)
        env = read_env_file(path)
        settings = Settings.from_env(env)
        if "TYPEDB_BRAIN_ADMIN_PASSWORD" not in env:
            raise SettingsError("missing settings: TYPEDB_BRAIN_ADMIN_PASSWORD")
        lines = provision(
            settings.address,
            env["TYPEDB_BRAIN_ADMIN_PASSWORD"],
            settings.username,
            settings.password,
        )
        driver = connect(settings)
        try:
            pins.check_live(pins.load(Path("versions.toml")), driver)
            sv = driver.server_version()
        finally:
            driver.close()
    except (ProvisionError, SettingsError) as e:
        print(f"brain-up: {e}", file=sys.stderr)
        return 1
    except (TypeDBDriverException, OSError) as e:
        print(f"brain-up: {type(e).__name__}: {e}", file=sys.stderr)
        return 1
    except pins.PinMismatch as e:
        print(f"brain-up: version pin mismatch: {e}", file=sys.stderr)
        return 1
    if created:
        print(".env created (mode 600)")
    for line in lines:
        print(line)
    print(
        f"server {sv.distribution} {sv.version} and driver "
        f"{dist_version('typedb-driver')} match versions.toml"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
