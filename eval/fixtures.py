"""Eval fixture format v1 (JSON Lines): loader, validator, token-overlap report and `check` CLI.

Records: cluster, note, link, supersession, review, retraction, query (see the plan 03-04 interface
block). Unknown or missing keys are an error. Every problem names file:line and a rule, and carries
ids and numbers only, never note or query text, so checking the sealed heldout file cannot leak its
plaintext into a log (D-21). Texts the secret filter would change are refused (D-16).

    uv run python -m eval.fixtures check PATH... [--expect-per-category N] [--expect-offdomain N]
        [--expect-near N] [--expect-gated-reasons N] [--fail-on-flagged CATS] [--disjoint-from DIR]
"""

import argparse
import hashlib
import json
import re
import statistics
import sys
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from functools import cached_property
from pathlib import Path

from typedb_brain.core.identifiers import Decision, LinkKind, NoteKind, parse_id
from typedb_brain.core.secrets import FilterRefused, SecretFilter

CATEGORIES = (
    "direct",
    "paraphrase",
    "cross-lingual",
    "anaphora",
    "temporal-current",
    "multihop",
    "gated",
    "negative",
)
NEGATIVE_KINDS = ("offdomain", "near")
GATE_REASONS = ("candidate", "rejected", "retracted")
LANGS = ("de", "en")
JACCARD_CEILING = 0.30
_AUTO_APPROVED = frozenset({NoteKind.PROJECT_FACT, NoteKind.LEARNED_WORKFLOW})

Src = tuple[str, int]


class FixtureError(Exception):
    def __init__(self, path: str, line: int, rule: str) -> None:
        super().__init__(f"{path}:{line}: {rule}")
        self.path, self.line, self.rule = path, line, rule


@dataclass(frozen=True)
class Cluster:
    id: str
    topic: str
    src: Src = field(default=("", 0), compare=False)


@dataclass(frozen=True)
class Note:
    id: str
    cluster: str
    kind: NoteKind
    lang: str
    text: str
    valid_from: str
    recorded_at: str
    last_used_at: str | None = None
    concepts: tuple[str, ...] = ()
    src: Src = field(default=("", 0), compare=False)


@dataclass(frozen=True)
class Link:
    cluster: str
    kind: LinkKind
    source: str
    target: str
    src: Src = field(default=("", 0), compare=False)


@dataclass(frozen=True)
class Supersession:
    cluster: str
    newer: str
    older: str
    src: Src = field(default=("", 0), compare=False)


@dataclass(frozen=True)
class Review:
    cluster: str
    note: str
    decision: Decision
    src: Src = field(default=("", 0), compare=False)


@dataclass(frozen=True)
class Retraction:
    cluster: str
    note: str
    src: Src = field(default=("", 0), compare=False)


@dataclass(frozen=True)
class Query:
    id: str
    cluster: str
    category: str
    negative_kind: str | None
    lang: str
    text: str
    context: str | None = None
    gold: tuple[str, ...] = ()
    acceptable: tuple[str, ...] = ()
    forbidden: tuple[str, ...] = ()
    src: Src = field(default=("", 0), compare=False)


@dataclass(eq=False)
class Dataset:
    clusters: tuple[Cluster, ...] = ()
    notes: tuple[Note, ...] = ()
    links: tuple[Link, ...] = ()
    supersessions: tuple[Supersession, ...] = ()
    reviews: tuple[Review, ...] = ()
    retractions: tuple[Retraction, ...] = ()
    queries: tuple[Query, ...] = ()

    @cached_property
    def _by_id(self) -> dict[str, Note]:
        out: dict[str, Note] = {}
        for n in self.notes:
            out.setdefault(n.id, n)
        return out

    @cached_property
    def _accepted(self) -> frozenset[str]:
        return frozenset(
            r.note for r in self.reviews if r.decision == Decision.ACCEPTED
        )

    @cached_property
    def _rejected(self) -> frozenset[str]:
        return frozenset(
            r.note for r in self.reviews if r.decision == Decision.REJECTED
        )

    @cached_property
    def _retracted(self) -> frozenset[str]:
        return frozenset(r.note for r in self.retractions)

    def note(self, note_id: str) -> Note | None:
        return self._by_id.get(note_id)

    def approved(self, note_id: str) -> bool:
        """Python mirror of is_approved (D-03)."""
        n = self._by_id[note_id]
        return (
            (n.kind in _AUTO_APPROVED or note_id in self._accepted)
            and note_id not in self._rejected
            and note_id not in self._retracted
        )

    def gate_reason(self, note_id: str) -> str | None:
        """Why a note is gated, ignoring supersession: retracted, rejected, candidate (first that applies)."""
        if note_id in self._retracted:
            return "retracted"
        if note_id in self._rejected:
            return "rejected"
        return None if self.approved(note_id) else "candidate"

    def exclusion_reason(self, note_id: str) -> str | None:
        """Python mirror of the is_recallable complement: a gate reason, 'superseded' or None."""
        if reason := self.gate_reason(note_id):
            return reason
        for s in self.supersessions:
            if s.older == note_id and s.newer in self._by_id and self.approved(s.newer):
                return "superseded"
        return None

    def recallable_ids(self) -> frozenset[str]:
        return frozenset(i for i in self._by_id if self.exclusion_reason(i) is None)


# ---------------------------------------------------------------- loading

_KEYS = {
    "cluster": ("id", "topic"),
    "note": (
        "id",
        "cluster",
        "kind",
        "lang",
        "text",
        "valid_from",
        "recorded_at",
        "last_used_at",
        "concepts",
    ),
    "link": ("cluster", "kind", "source", "target"),
    "supersession": ("cluster", "newer", "older"),
    "review": ("cluster", "note", "decision"),
    "retraction": ("cluster", "note"),
    "query": (
        "id",
        "cluster",
        "category",
        "negative_kind",
        "lang",
        "text",
        "context",
        "gold",
        "acceptable",
        "forbidden",
    ),
}


def _parse(obj: object, src: Src) -> object:
    def bad(rule: str):
        raise FixtureError(src[0], src[1], rule)

    if not isinstance(obj, dict):
        bad("record is not an object")
    rec = obj.get("rec")
    if not isinstance(rec, str) or rec not in _KEYS:
        bad("unknown rec")
    keys = set(_KEYS[rec])
    if set(obj) - keys - {"rec"}:
        bad("unknown key")
    if keys - set(obj):
        bad("missing key")

    def ident(k: str) -> str:
        try:
            return parse_id(obj[k])
        except (TypeError, ValueError):
            bad(f"{k} is not a valid id")

    def ids(k: str) -> tuple[str, ...]:
        v = obj[k]
        if not isinstance(v, list):
            bad(f"{k} must be a list")
        try:
            return tuple(parse_id(i) for i in v)
        except (TypeError, ValueError):
            bad(f"{k} holds an invalid id")

    def text(k: str, *, nullable: bool = False) -> str | None:
        v = obj[k]
        if v is None and nullable:
            return None
        if not isinstance(v, str) or not v.strip():
            bad(f"{k} must be a non-empty string")
        return v

    def enum(k: str, cls):
        try:
            return cls(obj[k])
        except (TypeError, ValueError):
            bad(f"{k} is not a valid {cls.__name__}")

    def choice(k: str, allowed: Sequence[str], *, nullable: bool = False) -> str | None:
        v = obj[k]
        if v is None and nullable:
            return None
        if v not in allowed:
            bad(f"{k} is not one of the allowed values")
        return v

    def stamp(k: str, *, nullable: bool = False) -> str | None:
        v = obj[k]
        if v is None and nullable:
            return None
        try:
            if not isinstance(v, str) or not v.endswith("Z"):
                raise ValueError
            datetime.fromisoformat(v)
        except ValueError:
            bad(f"{k} is not an ISO UTC timestamp ending in Z")
        return v

    def concepts() -> tuple[str, ...]:
        v = obj["concepts"]
        if not isinstance(v, list):
            bad("concepts must be a list")
        for c in v:
            if (
                not isinstance(c, str)
                or not 1 <= len(c) <= 64
                or c != c.strip()
                or c != c.lower()
                or c != unicodedata.normalize("NFKC", c)
            ):
                bad("concept must be lower case NFKC, 1-64 characters, no edge space")
        return tuple(v)

    match rec:
        case "cluster":
            return Cluster(ident("id"), text("topic"), src)
        case "note":
            return Note(
                ident("id"),
                ident("cluster"),
                enum("kind", NoteKind),
                choice("lang", LANGS),
                text("text"),
                stamp("valid_from"),
                stamp("recorded_at"),
                stamp("last_used_at", nullable=True),
                concepts(),
                src,
            )
        case "link":
            return Link(
                ident("cluster"),
                enum("kind", LinkKind),
                ident("source"),
                ident("target"),
                src,
            )
        case "supersession":
            return Supersession(ident("cluster"), ident("newer"), ident("older"), src)
        case "review":
            return Review(
                ident("cluster"), ident("note"), enum("decision", Decision), src
            )
        case "retraction":
            return Retraction(ident("cluster"), ident("note"), src)
        case _:
            return Query(
                ident("id"),
                ident("cluster"),
                choice("category", CATEGORIES),
                choice("negative_kind", NEGATIVE_KINDS, nullable=True),
                choice("lang", LANGS),
                text("text"),
                text("context", nullable=True),
                ids("gold"),
                ids("acceptable"),
                ids("forbidden"),
                src,
            )


_BUCKETS = {
    Cluster: "clusters",
    Note: "notes",
    Link: "links",
    Supersession: "supersessions",
    Review: "reviews",
    Retraction: "retractions",
    Query: "queries",
}


def _parse_bytes(data: bytes, label: str, buckets: dict[str, list]) -> None:
    try:
        raw = data.decode("utf-8")
    except UnicodeDecodeError:
        raise FixtureError(label, 0, "unreadable or not UTF-8") from None
    seen = 0
    for n, line in enumerate(raw.split("\n"), 1):
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            raise FixtureError(label, n, "invalid JSON") from None
        rec = _parse(obj, (label, n))
        buckets[_BUCKETS[type(rec)]].append(rec)
        seen += 1
    if not seen:
        raise FixtureError(label, 0, "empty fixture file")


def load_bytes(data: bytes, label: str) -> Dataset:
    """Parse one fixture file's bytes; lets a caller hash and parse the very same bytes."""
    buckets: dict[str, list] = {name: [] for name in _BUCKETS.values()}
    _parse_bytes(data, label, buckets)
    return Dataset(**{k: tuple(v) for k, v in buckets.items()})


def load(paths: Iterable[str | Path]) -> Dataset:
    """Parse the files into one Dataset; the first malformed line raises FixtureError."""
    buckets: dict[str, list] = {name: [] for name in _BUCKETS.values()}
    for p in map(Path, paths):
        try:
            data = p.read_bytes()
        except OSError:
            raise FixtureError(str(p), 0, "unreadable or not UTF-8") from None
        _parse_bytes(data, str(p), buckets)
    return Dataset(**{k: tuple(v) for k, v in buckets.items()})


# ------------------------------------------------------------ token overlap


def tokens(text: str) -> set[str]:
    """Unicode \\w+ runs of NFKC text, lower-cased (umlauts and the sharp s stay word characters).

    shortcut: lower(), not casefold(): casefold would turn the sharp s into "ss"; upgrade if a fixture
    ever needs "STRASSE" to equal "Straße".
    """
    return set(re.findall(r"\w+", unicodedata.normalize("NFKC", text).lower()))


def jaccard(a: set[str], b: set[str]) -> float:
    union = a | b
    return len(a & b) / len(union) if union else 0.0


def jaccard_report(ds: Dataset, threshold: float = JACCARD_CEILING) -> dict:
    """Per-category median token Jaccard between each query and the union of its gold notes (D-06)."""
    values: dict[str, list[float]] = {c: [] for c in CATEGORIES}
    flagged = []
    for q in sorted(ds.queries, key=lambda q: q.id):
        gold = [n for g in q.gold if (n := ds.note(g))]
        if not gold:
            continue
        j = jaccard(tokens(q.text), set().union(*(tokens(n.text) for n in gold)))
        values[q.category].append(j)
        if j > threshold:
            flagged.append(
                {"query": q.id, "category": q.category, "jaccard": round(j, 4)}
            )
    return {
        "threshold": threshold,
        "per_category": {
            c: {"n": len(v), "median": round(statistics.median(v), 4) if v else None}
            for c, v in values.items()
        },
        "flagged": flagged,
    }


def gated_reasons(ds: Dataset) -> dict[str, int]:
    """Gated queries per gating reason of their forbidden notes; one count per distinct reason."""
    out = dict.fromkeys(GATE_REASONS, 0)
    for q in ds.queries:
        if q.category != "gated":
            continue
        for reason in {ds.gate_reason(f) for f in q.forbidden if ds.note(f)} - {None}:
            out[reason] += 1
    return out


def manifest_sha256(paths: Iterable[str | Path]) -> str:
    """Hash of path and per-file sha256 in sorted path order, so listing order does not matter."""
    h = hashlib.sha256()
    for p in sorted(Path(p).as_posix() for p in paths):
        h.update(f"{p}\0{hashlib.sha256(Path(p).read_bytes()).hexdigest()}\n".encode())
    return h.hexdigest()


# ------------------------------------------------------------- validation

_FILTER = SecretFilter(exact_values=lambda: ())


def _dirty(text: str) -> bool:
    try:
        return _FILTER.clean(text) != text
    except FilterRefused:
        return True


def validate(
    ds: Dataset,
    *,
    per_category: dict[str, int] | None = None,
    offdomain: int | None = None,
    near: int | None = None,
    disjoint_from: Dataset | None = None,
    gated_min: int | None = None,
    fail_on_flagged: Iterable[str] = (),
) -> list[str]:
    """Problems as 'path:line: rule' strings; never any note or query text."""
    out: list[str] = []

    def add(src: Src, rule: str) -> None:
        out.append(f"{src[0]}:{src[1]}: {rule}")

    clusters = {c.id for c in ds.clusters}
    for label, items in (
        ("cluster", ds.clusters),
        ("note", ds.notes),
        ("query", ds.queries),
    ):
        seen: set[str] = set()
        for r in items:
            if r.id in seen:
                add(r.src, f"duplicate {label} id {r.id}")
            seen.add(r.id)

    for n in ds.notes:
        if n.cluster not in clusters:
            add(n.src, "note cluster is not defined")
    for rec, label, refs in (
        *((x, "link", (x.source, x.target)) for x in ds.links),
        *((x, "supersession", (x.newer, x.older)) for x in ds.supersessions),
        *((x, "review", (x.note,)) for x in ds.reviews),
        *((x, "retraction", (x.note,)) for x in ds.retractions),
    ):
        if rec.cluster not in clusters:
            add(rec.src, f"{label} cluster is not defined")
        for ref in refs:
            if (n := ds.note(ref)) is None:
                add(rec.src, f"{label} references a note that does not exist")
            elif n.cluster != rec.cluster:
                add(rec.src, f"{label} references a note outside its cluster")

    texts = [(c.src, c.topic) for c in ds.clusters]
    texts += [(n.src, n.text) for n in ds.notes]
    texts += [(q.src, q.text) for q in ds.queries]
    texts += [(q.src, q.context) for q in ds.queries if q.context]
    for src, t in texts:
        if _dirty(t):
            add(src, "text would be changed by the secret filter")

    recallable = ds.recallable_ids()
    linked = {frozenset((x.source, x.target)) for x in ds.links}
    for q in ds.queries:
        if q.cluster not in clusters:
            add(q.src, "query cluster is not defined")
        positive = q.category != "negative"
        if positive:
            if not q.gold:
                add(q.src, "positive query needs at least one gold id")
            if q.negative_kind is not None:
                add(q.src, "negative_kind is only for negative queries")
        else:
            if q.negative_kind not in NEGATIVE_KINDS:
                add(q.src, "negative query needs negative_kind offdomain or near")
            if q.gold or q.acceptable:
                add(q.src, "negative query must have empty gold and acceptable")
        for label, ids in (
            ("gold", q.gold),
            ("acceptable", q.acceptable),
            ("forbidden", q.forbidden),
        ):
            if any(ds.note(i) is None for i in ids):
                add(q.src, f"{label} id is not in the dataset")
        gold = [n for i in q.gold if (n := ds.note(i))]
        acceptable = [n for i in q.acceptable if (n := ds.note(i))]
        if any(n.cluster != q.cluster for n in gold):
            add(q.src, "gold note is outside the query's cluster")
        if any(n.id not in recallable for n in gold):
            add(q.src, "gold note is not recallable")
        if any(ds.note(i) and i in recallable for i in q.forbidden):
            add(q.src, "forbidden note is recallable")
        if set(q.gold) & set(q.forbidden):
            add(q.src, "gold and forbidden overlap")
        gold_ids = {n.id for n in gold}
        match q.category:
            case "temporal-current":
                if not any(
                    s.older in q.forbidden and s.newer in gold_ids
                    for s in ds.supersessions
                ):
                    add(
                        q.src,
                        "temporal-current forbidden is not superseded by a gold note",
                    )
            case "gated":
                if not any(ds.note(i) and ds.gate_reason(i) for i in q.forbidden):
                    add(
                        q.src,
                        "gated forbidden has no candidate, rejected or retracted note",
                    )
            case "anaphora":
                if not (q.context and q.context.strip()):
                    add(q.src, "anaphora needs a non-empty context")
            case "cross-lingual":
                if any(n.lang == q.lang for n in gold):
                    add(q.src, "cross-lingual query has the language of a gold note")
            case "multihop":
                if not acceptable:
                    add(q.src, "multihop needs a non-empty acceptable list")
                for g in gold:
                    if acceptable and not any(
                        frozenset((g.id, a.id)) in linked
                        or set(g.concepts) & set(a.concepts)
                        for a in acceptable
                    ):
                        add(
                            q.src,
                            "multihop gold is not linked to or sharing a concept with an acceptable note",
                        )

    counts = dict.fromkeys(CATEGORIES, 0)
    sub = dict.fromkeys(NEGATIVE_KINDS, 0)
    for q in ds.queries:
        counts[q.category] += 1
        if q.category == "negative" and q.negative_kind in sub:
            sub[q.negative_kind] += 1
    for cat, want in (per_category or {}).items():
        if counts.get(cat) != want:
            out.append(
                f"dataset: category {cat} has {counts.get(cat)} queries, expected {want}"
            )
    for kind, want in (("offdomain", offdomain), ("near", near)):
        if want is not None and sub[kind] < want:
            out.append(
                f"dataset: negative {kind} has {sub[kind]} queries, expected at least {want}"
            )

    if gated_min is not None:
        for reason, n in gated_reasons(ds).items():
            if n < gated_min:
                out.append(
                    f"dataset: gated reason {reason} has {n} queries, expected at least {gated_min}"
                )

    if fail_on_flagged:
        wanted = set(fail_on_flagged)
        src_of = {q.id: q.src for q in reversed(ds.queries)}
        for f in jaccard_report(ds)["flagged"]:
            if f["category"] in wanted:
                add(
                    src_of[f["query"]],
                    f"query overlaps its gold notes above {JACCARD_CEILING} (jaccard {f['jaccard']})",
                )

    if disjoint_from is not None:
        for label, mine, theirs in (
            ("cluster id", ds.clusters, disjoint_from.clusters),
            ("note id", ds.notes, disjoint_from.notes),
            ("query id", ds.queries, disjoint_from.queries),
        ):
            other = {r.id for r in theirs}
            for r in mine:
                if r.id in other:
                    add(r.src, f"{label} {r.id} also appears in the other set")
        other_texts = {n.text.strip() for n in disjoint_from.notes}
        for n in ds.notes:
            if n.text.strip() in other_texts:
                add(n.src, "note text is identical to a note in the other set")
    return out


# -------------------------------------------------------------------- CLI


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m eval.fixtures")
    sub = parser.add_subparsers(dest="cmd", required=True)
    chk = sub.add_parser("check", help="validate fixture files")
    chk.add_argument("paths", nargs="+", type=Path)
    chk.add_argument("--expect-per-category", type=int, metavar="N")
    chk.add_argument("--expect-offdomain", type=int, metavar="N")
    chk.add_argument("--expect-near", type=int, metavar="N")
    chk.add_argument("--expect-gated-reasons", type=int, metavar="N")
    chk.add_argument("--fail-on-flagged", default="", metavar="CATS")
    chk.add_argument("--disjoint-from", type=Path, metavar="DIR")
    args = parser.parse_args(argv)

    flagged_cats = tuple(c for c in args.fail_on_flagged.split(",") if c)
    unknown = [c for c in flagged_cats if c not in CATEGORIES]
    if unknown:
        parser.error("--fail-on-flagged: unknown category name")
    other = None
    if args.disjoint_from is not None:
        files = sorted(args.disjoint_from.glob("*.jsonl"))
        if not files:
            parser.error("--disjoint-from: no .jsonl files in that directory")
    summary: dict = {"files": [p.as_posix() for p in args.paths]}
    try:
        ds = load(args.paths)
        if args.disjoint_from is not None:
            other = load(files)
        summary["manifest_sha256"] = manifest_sha256(args.paths)
        problems = validate(
            ds,
            per_category=(
                None
                if args.expect_per_category is None
                else dict.fromkeys(CATEGORIES, args.expect_per_category)
            ),
            offdomain=args.expect_offdomain,
            near=args.expect_near,
            disjoint_from=other,
            gated_min=args.expect_gated_reasons,
            fail_on_flagged=flagged_cats,
        )
        counts = dict.fromkeys(CATEGORIES, 0)
        negative = dict.fromkeys(NEGATIVE_KINDS, 0)
        for q in ds.queries:
            counts[q.category] += 1
            if q.negative_kind in negative:
                negative[q.negative_kind] += 1
        summary |= {
            "clusters": len(ds.clusters),
            "notes": len(ds.notes),
            "queries": len(ds.queries),
            "per_category": counts,
            "negative": negative,
            "jaccard": jaccard_report(ds),
            "gated_reasons": gated_reasons(ds),
        }
    except FixtureError as e:
        problems = [str(e)]
    summary["problems"] = problems
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    for p in problems:
        print(f"problem: {p}", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
