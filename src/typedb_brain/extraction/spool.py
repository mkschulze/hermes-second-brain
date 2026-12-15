"""Durable job spool: secret-filtered JSONL under the plugin data directory, owner-only (D-09).

Layout: <root>/jobs/<job_id>.jsonl, one header line then one line per turn. Only text that went
through SecretFilter is accepted. Errors are OSError and propagate (the plugin hook catches them).
"""

import json
import os
import re
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from ..core.secrets import ensure_clean
from .window import Turn

_JOB_ID = re.compile(r"x[bm]-[0-9a-f]{40}")
_ROLES = ("user", "assistant", "tool")


@dataclass(frozen=True)
class MirrorOp:
    action: str
    content: str
    previous_content: str | None


@dataclass(frozen=True)
class Job:
    job_id: str
    kind: str  # "window" | "mirror"
    project: str
    session_id: str
    version: str
    captured_at: datetime
    turns: tuple[Turn, ...] = ()
    mirror: MirrorOp | None = None


def _check_id(job_id: str) -> str:
    if not isinstance(job_id, str) or not _JOB_ID.fullmatch(job_id):
        raise ValueError("invalid job id")
    return job_id


def _write_new(path: Path, data: str) -> None:
    """Temp file in the same directory (0600, O_EXCL), fsync, then rename: no half-written file."""
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    fd = os.open(tmp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


class Spool:
    def __init__(self, root: Path) -> None:
        self._root = Path(root)

    def _dir(self, name: str) -> Path:
        d = self._root / name
        d.mkdir(parents=True, exist_ok=True)
        d.chmod(0o700)
        return d

    def write(self, job: Job) -> Path:
        path = self._dir("jobs") / f"{_check_id(job.job_id)}.jsonl"
        if path.exists():  # same id means same content
            return path
        header = {
            "job_id": job.job_id,
            "kind": job.kind,
            "project": job.project,
            "session_id": job.session_id,
            "version": job.version,
            "captured_at": job.captured_at.isoformat(),
            "mirror": None,
        }
        if job.mirror is not None:
            m = job.mirror
            header["mirror"] = {
                "action": m.action,
                "content": ensure_clean(m.content),
                "previous_content": None
                if m.previous_content is None
                else ensure_clean(m.previous_content),
            }
        lines = [json.dumps(header, ensure_ascii=False)]
        lines += [
            json.dumps(
                {
                    "index": t.index,
                    "role": t.role,
                    "text": ensure_clean(t.text),
                    "key": t.key,
                    "untrusted": t.untrusted,
                },
                ensure_ascii=False,
            )
            for t in job.turns
        ]
        _write_new(path, "\n".join(lines) + "\n")
        return path

    def load(self, job_id: str) -> Job | None:
        path = self._root / "jobs" / f"{_check_id(job_id)}.jsonl"
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except FileNotFoundError:
            return None
        except UnicodeDecodeError:
            return None
        try:
            head = json.loads(lines[0])
            if head["job_id"] != job_id:
                return None
            m = head["mirror"]
            turns = []
            for line in lines[1:]:
                t = json.loads(line)
                if t["role"] not in _ROLES:
                    return None
                turns.append(
                    Turn(
                        int(t["index"]),
                        t["role"],
                        str(t["text"]),
                        str(t["key"]),
                        bool(t["untrusted"]),
                    )
                )
            return Job(
                job_id,
                head["kind"],
                head["project"],
                head["session_id"],
                head["version"],
                datetime.fromisoformat(head["captured_at"]),
                tuple(turns),
                None
                if m is None
                else MirrorOp(m["action"], m["content"], m["previous_content"]),
            )
        except (
            ValueError,
            KeyError,
            TypeError,
            IndexError,
        ):  # corrupt file: a cache miss
            return None
