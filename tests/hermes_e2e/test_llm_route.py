"""Spike leg 2 (D-01): Hermes' real call_llm routes typedb_brain_extraction to the fixture LLM; Hermes venv, no TypeDB."""

import json
import subprocess
from pathlib import Path

from hermes_e2e.fixture_llm import FixtureLLM

_SRC = Path(__file__).resolve().parents[2] / "src" / "typedb_brain"
_DRIVER = Path(__file__).resolve().parent / "drive_llm.py"
OBJ = {"notes": [{"text": "from the fixture"}]}


def test_the_real_call_route_reaches_the_fixture_llm(hermes_venv_python, tmp_path):
    home = tmp_path / "hermes-home"
    (home / "plugins").mkdir(parents=True)
    (home / "plugins" / "typedb_brain").symlink_to(_SRC)
    (tmp_path / "home").mkdir()
    server = FixtureLLM(structured=OBJ)
    try:
        # JSON is YAML; the auxiliary block is what the user would put in config.yaml or set in the picker
        (home / "config.yaml").write_text(
            json.dumps(
                {
                    "memory": {"provider": "typedb_brain"},
                    "auxiliary": {
                        "typedb_brain_extraction": {
                            "provider": "custom",
                            "base_url": server.url,
                            "api_key": "fixture",
                            "model": "fixture-extraction",
                        }
                    },
                }
            )
        )
        config = tmp_path / "llm.json"
        config.write_text(json.dumps({"text": "Note: use scripts/brain-up."}))
        env = {
            "PATH": "/usr/bin:/bin",
            "HOME": str(tmp_path / "home"),
            "HERMES_HOME": str(home),
        }
        assert Path(env["HERMES_HOME"]).resolve().is_relative_to(tmp_path.resolve())
        proc = subprocess.run(
            [str(hermes_venv_python), "-I", str(_DRIVER), str(config)],
            env=env,
            cwd=tmp_path,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        events = [
            json.loads(line)
            for line in proc.stdout.splitlines()
            if line.startswith('{"event"')
        ]
        assert events, f"no event; output:\n{proc.stdout}\n{proc.stderr}"
        assert events[-1]["event"] == "result", events
        assert events[-1]["parsed"] == OBJ
        structured = [r for r in server.requests if "response_format" in r]
        assert len(structured) == 1
        assert structured[0]["response_format"]["type"] == "json_schema"
        assert structured[0]["model"] == "fixture-extraction"
    finally:
        server.stop()
