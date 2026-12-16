"""brain spool (H-4, A-1): count the extraction spool and re-queue this project's failed jobs.

Lists and retries only. Nothing here deletes a file: failed jobs stay until brain purge removes a
purged value from them or the user removes them by hand. Output is counts and job ids, never contents.
"""

from pathlib import Path

from ..core.identifiers import ExtractionState
from ..extraction.schema import EXTRACTION_VERSION
from ..extraction.spool import Spool, scan_files


def run(slug: str, roots: list[Path], *, retry: bool, backend, out) -> int:
    def say(text: str) -> None:
        print(text, file=out)

    for root in roots:
        files = scan_files(root)
        jobs = [f for f in files if f.kind == "job"]
        mine = [f for f in jobs if f.project == slug]
        failed = [f for f in mine if f.area == "failed"]
        say(
            f"{root}: jobs {sum(f.area == 'jobs' for f in mine)}, failed {len(failed)}, "
            f"orphan tmp {sum(f.kind == 'tmp' for f in files)}, "
            f"unreadable {sum(f.project is None for f in jobs)}, "
            f"other projects {sum(f.project not in (None, slug) for f in jobs)}"
        )
        if not retry:
            continue
        spool = Spool(root)
        moved = done = blocked = 0
        for f in failed:
            job_id = f.path.stem
            if f.header.get("kind") == "window":
                session = f.header.get("session_id")
                if not isinstance(session, str) or not session:
                    blocked += 1
                    say(f"not requeued (no session id): {job_id}")
                    continue
                reset = backend.mark_batch(
                    job_id,
                    session,
                    state=ExtractionState.PENDING,
                    attempts=0,
                    version=EXTRACTION_VERSION,
                )
                if (
                    not reset
                ):  # the batch is already done: extracting again would add nothing
                    done += 1
                    say(f"already done, left in failed/: {job_id}")
                    continue
            elif f.header.get("kind") != "mirror":
                blocked += 1
                say(f"not requeued (unknown kind): {job_id}")
                continue
            if spool.requeue(job_id):
                moved += 1
            else:
                blocked += 1
                say(f"not moved (a job with that id is pending): {job_id}")
        say(f"requeued {moved}, already done {done}, not moved {blocked}")
    return 0
