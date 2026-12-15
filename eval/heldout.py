"""The heldout set: out-of-tree plaintext, an in-repo manifest, and a loader that refuses by default (D-21).

The heldout eval is a single-use gate. Phase 3 only seals the file and checks the manifest; it has no
heldout run path. The Phase 3 confirmation is the Python keyword `confirm=True` on `load_heldout`. The
`--confirm-heldout` flag belongs to the Phase 6 gate command (EVAL-03); no Phase 3 CLI defines it.

    uv run python -m eval.heldout seal PATH [--manifest PATH] [--authored YYYY-MM-DD]
    uv run python -m eval.heldout check-manifest [--manifest PATH]    (reads only the manifest)
"""

import argparse
import hashlib
import json
import re
import stat
import sys
from collections.abc import Sequence
from datetime import UTC, date, datetime
from pathlib import Path

from eval import fixtures

FORMAT = "typedb-brain-heldout-manifest/1"
MANIFEST_PATH = Path(__file__).parent / "heldout" / "MANIFEST.json"
_KEYS = (
    "format",
    "file",
    "sha256",
    "authored",
    "queries",
    "per_category",
    "negative",
    "clusters",
)


def heldout_path() -> Path:
    """Where the plaintext lives; computed per call so a changed HOME is honoured."""
    return Path.home() / ".local/share/typedb_brain/heldout/heldout-v1.jsonl"


HELDOUT_PATH = heldout_path()


class HeldoutRefused(Exception):
    """The heldout was not loaded; the message never contains heldout content."""


def _check_modes(path: Path) -> None:
    for what, p in (("file", path), ("directory", path.parent)):
        try:
            loose = stat.S_IMODE(p.stat().st_mode) & 0o077
        except OSError:
            raise HeldoutRefused(f"heldout {what} is not accessible") from None
        if loose:
            raise HeldoutRefused(
                f"heldout {what} is group or other accessible (want 0600 file, 0700 directory)"
            )


def seal(path: Path, manifest_path: Path, *, authored: date) -> dict:
    """Write the manifest for a heldout file with strict modes and a valid fixture structure."""
    path = Path(path)
    _check_modes(path)
    data = path.read_bytes()  # hashed and parsed from this one read (WR-03)
    ds = fixtures.load_bytes(data, str(path))
    if problems := fixtures.validate(ds):
        raise ValueError(
            f"heldout file has {len(problems)} fixture problems; run eval.fixtures check"
        )
    counts = dict.fromkeys(fixtures.CATEGORIES, 0)
    negative = dict.fromkeys(fixtures.NEGATIVE_KINDS, 0)
    for q in ds.queries:
        counts[q.category] += 1
        if q.negative_kind in negative:
            negative[q.negative_kind] += 1
    manifest = {
        "format": FORMAT,
        "file": path.name,
        "sha256": hashlib.sha256(data).hexdigest(),
        "authored": authored.isoformat(),
        "queries": len(ds.queries),
        "per_category": counts,
        "negative": negative,
        "clusters": sorted(c.id for c in ds.clusters),
    }
    manifest_path = Path(manifest_path)
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", "utf-8")
    return manifest


def check_manifest(m: object) -> list[str]:
    """Shape problems of a manifest dict; reads nothing but the dict."""
    if not isinstance(m, dict):
        return ["manifest is not an object"]
    if missing := [k for k in _KEYS if k not in m]:
        return [f"missing key {k}" for k in missing]
    out = []
    if m["format"] != FORMAT:
        out.append("unknown format")
    if not isinstance(m["sha256"], str) or not re.fullmatch(
        r"[0-9a-f]{64}", m["sha256"]
    ):
        out.append("sha256 is not 64 lower-case hex characters")
    try:
        date.fromisoformat(m["authored"])
    except (TypeError, ValueError):
        out.append("authored is not an ISO date")
    per, neg = m["per_category"], m["negative"]
    if not (isinstance(per, dict) and set(per) == set(fixtures.CATEGORIES)):
        return [*out, "per_category must hold exactly the eight categories"]
    if not (isinstance(neg, dict) and set(neg) == set(fixtures.NEGATIVE_KINDS)):
        return [*out, "negative must hold exactly offdomain and near"]
    if not all(
        type(v) is int and v >= 0 for v in (*per.values(), *neg.values(), m["queries"])
    ):
        return [*out, "counts must be non-negative integers"]
    if sum(per.values()) != m["queries"]:
        out.append("per_category does not sum to queries")
    if sum(neg.values()) != per["negative"]:
        out.append("negative sub-lines do not sum to the negative count")
    clusters = m["clusters"]
    if not (isinstance(clusters, list) and clusters == sorted(set(clusters))):
        out.append("clusters must be a sorted list of unique ids")
    return out


def load_heldout(
    path: Path, manifest_path: Path, *, confirm: bool = False
) -> fixtures.Dataset:
    """Parse the heldout, but only after confirmation, strict modes and a hash match, in that order."""
    if confirm is not True:
        raise HeldoutRefused(
            "heldout is a single-use gate: pass confirm=True only from the Phase 6 gate run, "
            "after the user confirms"
        )
    path = Path(path)
    _check_modes(path)
    try:
        manifest = json.loads(Path(manifest_path).read_text("utf-8"))
    except (OSError, ValueError):
        raise HeldoutRefused("heldout manifest is missing or unreadable") from None
    if check_manifest(manifest):
        raise HeldoutRefused("heldout manifest is malformed")
    try:
        data = path.read_bytes()
    except OSError:
        raise HeldoutRefused("heldout file is not accessible") from None
    if hashlib.sha256(data).hexdigest() != manifest["sha256"]:
        raise HeldoutRefused("heldout file does not match the manifest sha256")
    return fixtures.load_bytes(data, str(path))  # the verified bytes, not a second read


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m eval.heldout")
    sub = parser.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("seal", help="write the manifest for a heldout file")
    s.add_argument("path", type=Path)
    s.add_argument("--manifest", type=Path, default=MANIFEST_PATH)
    s.add_argument(
        "--authored", type=date.fromisoformat, default=datetime.now(UTC).date()
    )
    c = sub.add_parser(
        "check-manifest", help="check the manifest shape; reads no plaintext"
    )
    c.add_argument("--manifest", type=Path, default=MANIFEST_PATH)
    args = parser.parse_args(argv)

    if args.cmd == "seal":
        try:
            manifest = seal(args.path, args.manifest, authored=args.authored)
        except (HeldoutRefused, fixtures.FixtureError, ValueError, OSError) as e:
            print(f"seal refused: {e}", file=sys.stderr)
            return 1
        print(
            json.dumps(
                {
                    k: manifest[k]
                    for k in ("sha256", "queries", "per_category", "negative")
                },
                indent=2,
            )
        )
        return 0
    if not args.manifest.exists():
        print("no manifest", file=sys.stderr)
        return 1
    try:
        manifest = json.loads(args.manifest.read_text("utf-8"))
    except ValueError:
        print("manifest is not valid JSON", file=sys.stderr)
        return 1
    problems = check_manifest(manifest)
    for p in problems:
        print(f"problem: {p}", file=sys.stderr)
    if not problems:
        print(
            f"manifest ok: {manifest['queries']} queries, {len(manifest['clusters'])} clusters"
        )
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
