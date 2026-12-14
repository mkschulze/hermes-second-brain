"""Restore on a truly fresh server, through the real `brain` console script.

Two throwaway containers (own OS-assigned loopback ports, removed afterwards). Production naming
(hermes_memory_*) is used here and only here: these servers are not the shared brain server.
Run: uv run pytest -m rehearsal
"""

import contextlib
import os
import re
import socket
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pytest
from populate import populate
from typedb.driver import TransactionType

from typedb_brain.adapters.typedb.connection import open_project
from typedb_brain.adapters.typedb.export import count_instances
from typedb_brain.adapters.typedb.repository import Repository
from typedb_brain.core.boundary import threshold_literal
from typedb_brain.core.project import PRODUCTION_NAMING, EmbeddingConfig
from typedb_brain.core.secrets import SecretFilter
from typedb_brain.infra import pins
from typedb_brain.infra.settings import Settings, connect

pytestmark = pytest.mark.rehearsal

FORBIDDEN_PORTS = {1760, 1761, 1734, 1740, 1741, 1750, 1751}
NAME_PREFIX = "brain-rehearsal-"
_ROOT = Path(__file__).resolve().parents[2]
BRAIN = Path(sys.executable).with_name("brain")
EMBEDDING = EmbeddingConfig(
    model_id="test/rehearsal-8", dim=8, doc_prefix="d: ", query_prefix="q: "
)
INIT_FLAGS = [
    "--dim",
    "8",
    "--embedding-model",
    "test/rehearsal-8",
    "--doc-prefix",
    "d: ",
    "--query-prefix",
    "q: ",
]
QUERY_VECTOR = [0.5, -0.25, 0.75, 0.1, -0.6, 0.3, 0.2, -0.4]
SEARCH = (
    'given $q: vector(8,"float32"); '
    f"match let $e,$s in cosine_similarity_search(embedding,$q,{threshold_literal(-1.0)}); "
    "$n isa note, has embedding $e, has note_id $i; select $i,$s; sort $s desc; limit 10;"
)


def _free_loopback_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _docker(*args: str) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(
            ["docker", *args], check=False, capture_output=True, text=True
        )
    except FileNotFoundError:
        pytest.fail("docker is not installed; the rehearsal needs it", pytrace=False)


@contextlib.contextmanager
def throwaway_server():
    """Yield '127.0.0.1:PORT' of a fresh TypeDB container; the container is removed on exit."""
    server = pins.load(_ROOT / "versions.toml")["server"]
    port = _free_loopback_port()
    name = NAME_PREFIX + uuid.uuid4().hex[:8]
    assert port not in FORBIDDEN_PORTS, f"port {port} is occupied or a brain port"
    assert name.startswith(NAME_PREFIX)
    address = f"127.0.0.1:{port}"
    try:
        run = _docker(
            *("run", "-d", "--rm", "--name", name, "-p", f"127.0.0.1:{port}:1729"),
            f"{server['image']}@{server['digest']}",
            "--diagnostics.reporting.metrics=false",
            "--diagnostics.reporting.errors=false",
        )
        if run.returncode != 0:
            pytest.fail(f"docker run failed: {run.stderr.strip()}", pytrace=False)
        deadline = time.monotonic() + 120
        last = None
        while time.monotonic() < deadline:
            try:
                d = connect(Settings(address, "admin", "password"), timeout_ms=3000)
                try:
                    d.server_version()
                    break
                finally:
                    d.close()
            except Exception as e:  # noqa: BLE001 - not ready yet
                last = e
                time.sleep(1)
        else:
            pytest.fail(f"{name} not ready after 120 s: {last}", pytrace=False)
        yield address
    finally:
        _docker("rm", "-f", name)


def brain(args: list[str], address: str, cwd: Path) -> subprocess.CompletedProcess:
    host, _, port = address.partition(":")
    assert host == "127.0.0.1" and int(port) not in FORBIDDEN_PORTS
    env = {
        **os.environ,
        "TYPEDB_BRAIN_ADDRESS": address,
        "TYPEDB_BRAIN_USERNAME": "admin",
        "TYPEDB_BRAIN_PASSWORD": "password",
    }
    return subprocess.run(
        [str(BRAIN), *args],
        check=False,
        capture_output=True,
        text=True,
        env=env,
        cwd=cwd,
    )


def ok(proc: subprocess.CompletedProcess) -> str:
    assert proc.returncode == 0, f"{proc.args}: {proc.stdout}{proc.stderr}"
    return proc.stdout


def ranking(driver, db_name: str) -> list[tuple[str, float]]:
    with driver.transaction(db_name, TransactionType.READ) as tx:
        rows = tx.query(SEARCH, given_rows=[{"q": QUERY_VECTOR}]).resolve()
        return [
            (
                r.get("i").try_get_value(),
                r.get("s").try_get_value(),
            )
            for r in rows.as_concept_rows()
        ]


def assert_same(driver_a, name_a, driver_b, name_b):
    assert count_instances(driver_a, name_a) == count_instances(driver_b, name_b)
    a, b = ranking(driver_a, name_a), ranking(driver_b, name_b)
    assert len(a) == 10
    assert [i for i, _ in a] == [i for i, _ in b]
    assert all(abs(x - y) < 1e-9 for (_, x), (_, y) in zip(a, b, strict=True))


def test_export_all_then_restore_native_and_jsonl_on_a_fresh_server(tmp_path):
    started = time.monotonic()
    exports = tmp_path / "exports"
    name = PRODUCTION_NAMING.db_name("rehearsal")
    with throwaway_server() as addr_a, throwaway_server() as addr_b:
        assert addr_a != addr_b
        ok(brain(["init", "rehearsal", *INIT_FLAGS], addr_a, tmp_path))
        ok(brain(["init", "second", *INIT_FLAGS], addr_a, tmp_path))
        driver_a = connect(Settings(addr_a, "admin", "password"), timeout_ms=20_000)
        driver_b = connect(Settings(addr_b, "admin", "password"), timeout_ms=20_000)
        try:
            repo = Repository(
                driver_a,
                open_project(
                    driver_a, PRODUCTION_NAMING, "rehearsal", embedding=EMBEDDING
                ),
            )
            populate(repo, SecretFilter(exact_values=tuple))
            counts = count_instances(driver_a, name)
            assert counts["note.embedding"] == 24

            out = ok(
                brain(["export", "--all", "--out", str(exports)], addr_a, tmp_path)
            )
            lines = [ln for ln in out.splitlines() if ln.startswith("exported ")]
            assert len(lines) == 2, out
            dirs = {
                m.group(1): Path(m.group(2))
                for m in (re.fullmatch(r"exported (\S+) to (.+)", ln) for ln in lines)
            }
            assert set(dirs) == {name, PRODUCTION_NAMING.db_name("second")}

            src = dirs[name]
            ok(brain(["restore", "rehearsal", "--from", str(src)], addr_b, tmp_path))
            assert_same(driver_a, name, driver_b, name)

            ok(
                brain(
                    ["restore", "rehearsal_jsonl", "--from", str(src)]
                    + ["--format", "jsonl"],
                    addr_b,
                    tmp_path,
                )
            )
            assert_same(
                driver_a, name, driver_b, PRODUCTION_NAMING.db_name("rehearsal_jsonl")
            )

            assert "nothing to apply" in ok(
                brain(["migrate", "rehearsal"], addr_b, tmp_path)
            )
            print(f"REHEARSAL counts={counts}")
        finally:
            driver_a.close()
            driver_b.close()
    print(f"REHEARSAL duration={time.monotonic() - started:.1f}s")
    assert (
        _docker("ps", "-a", "--filter", f"name={NAME_PREFIX}", "-q").stdout.strip()
        == ""
    )
