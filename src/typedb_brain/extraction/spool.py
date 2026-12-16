"""Durable job spool: secret-filtered JSONL under the plugin data directory, owner-only (D-09).

Layout: <root>/jobs/<job_id>.jsonl, one header line then one line per turn. Only text that went
through SecretFilter is accepted. Errors are OSError and propagate (the plugin hook catches them).
"""

import hashlib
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


def mirror_job_id(session_id: str, op: MirrorOp, captured_at: datetime) -> str:
    blob = "\x1f".join(
        [
            session_id,
            op.action,
            op.content,
            op.previous_content or "",
            captured_at.isoformat(),
        ]
    )
    return "xm-" + hashlib.sha256(blob.encode()).hexdigest()[:40]


def _check_id(job_id: str) -> str:
    if not isinstance(job_id, str) or not _JOB_ID.fullmatch(job_id):
        raise ValueError("invalid job id")
    return job_id


def _atomic_write(path: Path, data: str) -> None:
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


def _jsonl_lines(path: Path) -> list[str]:
    """Lines split on "\\n" only: str.splitlines also splits on U+0085/U+2028/U+2029, which json.dumps leaves raw."""
    return Path(path).read_text("utf-8").rstrip("\n").split("\n")


def read_header(path: Path) -> dict | None:
    """The first line of a spool file as a JSON object; None when it cannot be read or parsed."""
    try:
        with Path(path).open(encoding="utf-8") as f:
            head = json.loads(f.readline())
    except (OSError, ValueError):  # UnicodeDecodeError is a ValueError
        return None
    return head if isinstance(head, dict) else None


@dataclass(frozen=True)
class SpoolFile:
    path: Path
    area: str  # "jobs" | "failed" | "ledger"
    kind: str  # "job" | "tmp"
    header: dict | None

    @property
    def project(self) -> str | None:
        p = (self.header or {}).get("project")
        return p if isinstance(p, str) else None


def scan_files(root: Path) -> list[SpoolFile]:
    """Every job file and orphan temp file under jobs/, failed/ and ledger/, sorted by path; read only."""
    found = []
    for area in ("jobs", "failed", "ledger"):
        d = Path(root) / area
        if not d.is_dir():
            continue
        for p in d.iterdir():
            if p.suffix == ".jsonl" and _JOB_ID.fullmatch(p.stem):
                kind = "job"
            elif p.name.startswith(".") and p.suffix == ".tmp":
                kind = "tmp"
            else:  # ledger json and anything foreign
                continue
            found.append(SpoolFile(p, area, kind, read_header(p)))
    return sorted(found, key=lambda f: f.path)


def scrub_job(path: Path, value: str, placeholder: str) -> None:
    """Rewrite a job file with every case-insensitive copy of value in its turn and mirror texts replaced.

    Header, job_id and every other field stay, so the job still loads. ValueError when the file is
    not a job (nothing is written); OSError when it cannot be read or written.
    """
    pattern = re.compile(re.escape(value), re.IGNORECASE)

    def sub(text):
        return (
            pattern.sub(lambda _: placeholder, text) if isinstance(text, str) else text
        )

    try:
        head, *turns = (json.loads(line) for line in _jsonl_lines(path))
    except ValueError as e:  # empty file: unpack error
        raise ValueError("not a job file") from e
    if not isinstance(head, dict) or not all(isinstance(t, dict) for t in turns):
        raise ValueError("not a job file")
    mirror = head.get("mirror")
    for holder, keys in ((mirror, ("content", "previous_content")),) + tuple(
        (t, ("text",)) for t in turns
    ):
        for k in keys:
            if isinstance(holder, dict) and k in holder:
                holder[k] = sub(holder[k])
    lines = [json.dumps(x, ensure_ascii=False) for x in (head, *turns)]
    _atomic_write(Path(path), "\n".join(lines) + "\n")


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
        _atomic_write(path, "\n".join(lines) + "\n")
        return path

    def load(self, job_id: str) -> Job | None:
        path = self._root / "jobs" / f"{_check_id(job_id)}.jsonl"
        try:
            lines = _jsonl_lines(path)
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

    @staticmethod
    def _project_of(path: Path) -> str | None:
        """The project in a job file's header line; None when it cannot be read."""
        head = read_header(path)
        return str(head["project"]) if head and "project" in head else None

    def pending(self, project: str | None = None) -> list[str]:
        """Job ids, oldest first; temporary files are ignored. With `project`, other projects' jobs and
        unreadable ones are left out (and left on disk: they are never deleted here)."""
        jobs = self._root / "jobs"
        if not jobs.is_dir():
            return []
        found = []
        for p in jobs.iterdir():
            if p.suffix == ".jsonl" and _JOB_ID.fullmatch(p.stem):
                if project is not None and self._project_of(p) != project:
                    continue
                try:
                    found.append((p.stat().st_mtime_ns, p.stem))
                except FileNotFoundError:  # taken by done() meanwhile
                    pass
        return [job_id for _, job_id in sorted(found)]

    def _ledger(self, session_id: str) -> Path:
        digest = hashlib.sha256(session_id.encode("utf-8", "replace")).hexdigest()
        return self._root / "ledger" / f"{digest[:32]}.json"

    def covered(self, session_id: str) -> frozenset[str]:
        try:
            return frozenset(json.loads(self._ledger(session_id).read_text())["keys"])
        except (FileNotFoundError, ValueError, KeyError, TypeError):  # a cache
            return frozenset()

    def done(self, job: Job) -> None:
        """Ledger first, then unlink: a crash in between only repeats work, never loses progress (R-1)."""
        if job.turns:
            self._dir("ledger")
            keys = self.covered(job.session_id) | {t.key for t in job.turns}
            # shortcut: one file per session holding every key; rotate beyond ~50,000 keys
            _atomic_write(
                self._ledger(job.session_id), json.dumps({"keys": sorted(keys)})
            )
        (self._root / "jobs" / f"{_check_id(job.job_id)}.jsonl").unlink(missing_ok=True)

    def quarantine(self, job_id: str) -> None:
        """Move a job that can no longer succeed to failed/: kept for inspection, retried only by
        `brain spool --retry`, never deleted here."""
        name = f"{_check_id(job_id)}.jsonl"
        src = self._root / "jobs" / name
        if src.exists():
            os.replace(src, self._dir("failed") / name)

    def requeue(self, job_id: str) -> bool:
        """Inverse of quarantine: failed/X back to jobs/X. False when failed/X is absent or jobs/X
        exists (a pending job is never overwritten). Never deletes."""
        name = f"{_check_id(job_id)}.jsonl"
        src = self._root / "failed" / name
        dst = self._root / "jobs" / name
        if not src.exists() or dst.exists():
            return False
        try:
            # shortcut: exists-then-replace can race a writer of the same id; a single-user CLI, fine
            os.replace(src, self._dir("jobs") / name)
        except FileNotFoundError:
            return False
        return True
